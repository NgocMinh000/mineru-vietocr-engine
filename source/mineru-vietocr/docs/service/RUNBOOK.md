# Runbook vận hành

## Khởi động và xác minh

```bash
cd deploy
docker compose --env-file .env config --quiet
docker compose --env-file .env up --build -d
docker compose --env-file .env ps
docker compose --env-file .env logs --tail=100 model-init migrate ocr-worker
```

Thứ tự kỳ vọng:

1. PostgreSQL/RabbitMQ/Redis/MinIO healthy.
2. `minio-init`, `migrate`, `model-init` exit code 0.
3. API readiness 200.
4. Dispatcher metrics port 9102 hoạt động.
5. Worker chỉ healthy sau GPU check, model/checksum và warm-up 5/5.
6. MinIO source bucket có versioning; debug bucket có đúng một lifecycle rule ID
   `expire-debug-artifacts` với số ngày khớp cấu hình.

Không bypass failed model-init/warm-up bằng cách tắt healthcheck. Nếu production
đã chuẩn bị model offline, đặt `OCR_MODEL_DOWNLOAD_ENABLED=false` và vẫn giữ
checksum/warm-up.

## Truy vấn chẩn đoán PostgreSQL

Chạy bên trong container để không đưa password lên command line:

```bash
docker compose --env-file .env exec postgres \
  psql -U ocr -d ocr -c "select status,count(*) from ocr_jobs group by status order by status"

docker compose --env-file .env exec postgres \
  psql -U ocr -d ocr -c "select id,document_id,status,attempt_count,error_code,updated_at from ocr_jobs order by created_at desc limit 20"

docker compose --env-file .env exec postgres \
  psql -U ocr -d ocr -c "select event_type,count(*),min(created_at) from outbox_events where published_at is null group by event_type"

docker compose --env-file .env exec postgres \
  psql -U ocr -d ocr -c "select id,lease_owner,lease_expires_at,heartbeat_at from ocr_jobs where status in ('processing','storing')"
```

Không sửa trực tiếp status khi chưa hiểu outbox/attempt/lease invariants.

## Metrics

| Metric | Nguồn | Ý nghĩa/alert gợi ý |
|---|---|---|
| `ocr_jobs_created_total` | API | Submission rate |
| `ocr_jobs_reused_total` | API | HTTP retry/idempotency rate |
| `ocr_jobs_completed_total` | Worker | Throughput thành công |
| `ocr_jobs_failed_total{error_code}` | Worker | Alert theo code |
| `ocr_jobs_retried_total{error_code}` | Worker | Hạ tầng/model bất ổn |
| `ocr_job_duration_seconds` | Worker | Duration histogram; cảnh báo >30 phút |
| `ocr_document_pages` | Worker | Workload distribution |
| `ocr_artifact_bytes_total` | Worker | Storage volume |
| `ocr_worker_ready` | Worker | Phải là 1 khi nhận job |
| `ocr_gpu_memory_allocated_bytes` | Worker | Torch allocated memory |
| `ocr_gpu_memory_reserved_bytes` | Worker | Torch reserved memory |
| `ocr_outbox_pending` | Dispatcher | Backlog publish; alert nếu tăng liên tục |
| `ocr_command_queue_depth` | Dispatcher | Backlog OCR document |

Kết hợp RabbitMQ queue consumer count, PostgreSQL trạng thái và worker readiness;
không kết luận chỉ từ một metric.

## Job ở `queued` lâu

Kiểm tra theo thứ tự:

1. Có command outbox chưa publish không.
2. Dispatcher có kết nối RabbitMQ và publisher confirm không.
3. Queue `ocr.jobs.v1` có consumer/ready messages không.
4. Worker có healthy/warm-up pass không.
5. `prefetch=1` và một document lớn có đang chiếm worker không.

Nếu RabbitMQ mất dữ liệu nhưng PostgreSQL còn job queued và outbox đã
`published_at`, cần tạo command outbox phục hồi bằng công cụ/migration vận hành đã
review; không publish message thủ công với metadata source. Command chỉ gồm
schema/event/job/command và phải dùng event UUID mới.

## Job ở `processing`/`storing` lâu

- Xem `heartbeat_at` và `lease_expires_at`.
- Heartbeat còn tiến: OCR/upload còn sống; cảnh báo sau 30 phút.
- Heartbeat dừng: dispatcher sẽ phục hồi sau lease + reconcile interval.
- Recovery khóa hàng và kiểm tra lại expiry theo đồng hồ PostgreSQL; heartbeat
  vừa gia hạn không bị thu hồi nhầm.
- Quá 60 phút cho inference + upload: watchdog persist retry, kết thúc worker;
  Compose restart và retry bằng outbox.
- Không cancel job đang chạy bằng API. Nếu buộc phải dừng do incident, stop
  container; để lease recovery xử lý, không UPDATE DB thủ công.

## Retry tăng hoặc job failed

Tra `ocr_attempts` theo job:

```sql
SELECT attempt_number, worker_id, status, error_code,
       started_at, completed_at, error_message
FROM ocr_attempts
WHERE job_id = '<uuid>'
ORDER BY attempt_number;
```

- `SOURCE_*`, `CORRUPT_SOURCE`, limit/archive: chuyển cho producer sửa source.
- `GPU_OOM`: xác nhận chỉ một document, window/batch=16, xem peak GPU; OOM lần hai
  không retry.
- `WORKER_LEASE_EXPIRED`: kiểm tra DB latency, event loop/heartbeat và container
  restart.
- `WORKER_ERROR`: xem structured exception; phân biệt MinerU/model và hạ tầng.

Không submit job mới trong khi job cũ `retrying`.

## Outbox backlog

Kiểm tra `last_error`, `publish_attempts`, `locked_by`, `locked_until`:

```sql
SELECT id,event_type,available_at,publish_attempts,locked_by,locked_until,last_error
FROM outbox_events
WHERE published_at IS NULL
ORDER BY created_at
LIMIT 100;
```

Publisher failure tự release và thử lại sau 5 giây. Lock quá hạn được dispatcher
khác claim. Không đánh dấu `published_at` bằng tay nếu chưa có bằng chứng broker
đã nhận message.

## DLQ

Queue `ocr.dead.v1` chứa command schema sai/quá lớn/job không tồn tại.

1. Lưu body/header làm bằng chứng, không log secret.
2. Đối chiếu `message_id`, `correlation_id`, outbox row và job.
3. Sửa producer/DB inconsistency.
4. Nếu replay, tạo event ID mới và publish đúng schema; dedupe side effect vẫn
   theo event ID.
5. Không requeue poison message nguyên trạng.

## MinIO/artifact

- `manifest.json` có nhưng DB chưa completed: chờ/kiểm tra lease; không index.
- DB completed nhưng object mất: incident durability; restore MinIO theo manifest
  reference/checksum, không tự OCR lại dưới cùng job ID.
- Job failed còn partial final: worker cleanup là best-effort. SRE có thể xóa đúng
  prefix lấy từ job/document mapping sau khi xác nhận status `failed`; không dùng
  wildcard/bucket-wide delete.
- Debug lifecycle phải hiện rule expire 7 ngày sau `minio-init`.

## Redis

Mất Redis không làm mất job. API fallback PostgreSQL; cache miss/stale tối đa 15
giây. Khôi phục Redis rồi theo dõi warning, không cần replay/rebuild dữ liệu.

## Backup và disaster recovery

Nguồn bền vững là PostgreSQL + MinIO; RabbitMQ quorum queue giữ command in-flight.

- Backup PostgreSQL transactionally và MinIO/versioned source/final theo policy.
- RabbitMQ data volume phải persistent; quorum queue không thay thế backup liên
  máy khi Compose chỉ có một node.
- Restore PostgreSQL và MinIO từ cùng recovery window nếu có thể.
- Sau restore, kiểm tra queued/retrying/outbox/lease. Active lease cũ sẽ hết hạn
  và dispatcher phục hồi.
- Nếu RabbitMQ restore rỗng, audit queued jobs có command outbox đã publish trước
  khi tạo recovery commands.
- Chạy một canary fixture và xác minh manifest checksum trước mở traffic.

## Upgrade/rollback

1. Backup DB/MinIO và lưu image/model digest hiện tại.
2. Build/scan image mới; chạy unit, integration, OCR acceptance.
3. Migration phải backward-compatible trong giai đoạn rollout.
4. Dừng nhận job mới hoặc drain `ocr.jobs.v1`; chỉ nâng khi không có active job
   nếu thay model/runtime.
5. Deploy model-init/migration rồi một worker canary.
6. So sánh exact/CER, error/retry, duration/GPU metrics.
7. Rollout; rollback image + model đồng bộ nếu gate fail. Không downgrade schema
   bằng thao tác phá hủy không có migration riêng.

## Shutdown có kiểm soát

Ngừng producer trước, đợi queue/active job về 0, rồi stop worker → dispatcher →
API. `stop_grace_period` worker là 2 phút nhưng một OCR dài không đảm bảo kết thúc;
nếu bị cắt, lease/retry phục hồi khi khởi động lại.

## Diễn tập lease recovery

Chỉ chạy trên môi trường test có source/artifact tách biệt:

1. Có thể rút ngắn tạm `OCR_LEASE_SECONDS`, `OCR_HEARTBEAT_SECONDS`,
   `OCR_RECONCILE_INTERVAL_SECONDS` và retry delays; luôn giữ heartbeat < lease.
2. Submit một document đủ dài, xác nhận DB là `processing`, rồi kill container
   worker.
3. Không sửa DB và không publish message bằng tay. Chờ dispatcher ghi attempt cũ
   `WORKER_LEASE_EXPIRED` và job `retrying`.
4. Khởi động worker, xác nhận attempt kế tiếp được claim và hoàn tất.
5. Kiểm `ocr_attempts`, chỉ một manifest terminal, checksum/page order và terminal
   event; sau đó trả cấu hình production về mặc định.

Bài diễn tập 2026-09-14 với PDF 200 trang đã đi đúng chuỗi attempt
`1/retrying/WORKER_LEASE_EXPIRED → 2/completed`.
