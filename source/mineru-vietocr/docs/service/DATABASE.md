# PostgreSQL data model

PostgreSQL là source of truth cho state machine và ý định publish. Application
dùng UUID tự sinh; JSONB được encode/decode trực tiếp bằng asyncpg codec.

## `ocr_jobs`

| Nhóm | Columns |
|---|---|
| Identity | `id`, `document_id`, `idempotency_key`, `request_hash` |
| Source snapshot | `source_bucket`, `source_object_key`, `source_version_id`, `source_etag`, `source_size_bytes`, `source_content_type` |
| Option/route | `parse_method`, `detected_format`, `processor` |
| State/retry | `status`, `attempt_count`, `max_attempts`, `oom_count` |
| Lease | `lease_owner`, `lease_expires_at`, `heartbeat_at` |
| Result/error | `result_manifest_key`, `result_summary`, `error_code`, `error_message` |
| Time | `created_at`, `updated_at`, `started_at`, `completed_at` |

`idempotency_key` unique toàn service. `request_hash` là SHA‑256 của payload đã
được Pydantic chuẩn hóa, không gồm metadata HEAD được resolve. Vì vậy retry cùng
key/payload trả job cũ kể cả source sau đó đã bị xóa/đổi.

Invariant migrations `002` và `003`:

- `attempt_count <= max_attempts`;
- chỉ `processing|storing` có lease owner/expiry, và bắt buộc phải có;
- chỉ terminal state có `completed_at`, và terminal bắt buộc có;
- `completed` bắt buộc có manifest key + result summary.
- request hash đúng 64 lowercase hex, source key/ETag không rỗng/quá giới hạn;
- processor chỉ nhận ba giá trị công bố;
- `failed` luôn có error code, còn `completed|canceled` không mang lỗi cũ;
- attempt number/status/completion timestamp và outbox JSON/lock luôn nhất quán.

Index hỗ trợ status scan, lease recovery và lookup theo document.

## `ocr_attempts`

Primary key `(job_id, attempt_number)`. Mỗi claim tạo đúng một row với worker và
start time. Completion ghi metrics; failure/retry ghi status, code, message và
completed time. Dùng bảng này cho audit/performance, không dùng để suy ra current
state thay cho `ocr_jobs`.

## `outbox_events`

| Column | Ý nghĩa |
|---|---|
| `id` | Event/command UUID, đồng thời là message ID |
| `aggregate_id` | Job UUID |
| `event_type` | Command nội bộ hoặc terminal event |
| `exchange_name`, `routing_key` | Destination canonical |
| `payload` | JSONB schema-versioned |
| `available_at` | Lập lịch publish/retry |
| `published_at` | Có nghĩa publisher confirm đã thành công |
| `publish_attempts`, `last_error` | Operational audit |
| `locked_by`, `locked_until` | Claim có thời hạn cho nhiều dispatcher |

State change và insert outbox nằm cùng PostgreSQL transaction. Publish và đánh
dấu `published_at` không atomic với RabbitMQ, nên duplicate vẫn có thể xảy ra nếu
confirm thành công nhưng DB update thất bại.

## Migration

`schema_migrations` ghi filename đã áp dụng. Migration chạy theo thứ tự lexical
trong một transaction/file:

```text
001_initial.sql
002_job_invariants.sql
003_data_contract_constraints.sql
```

Không chỉnh nội dung migration đã deploy; thêm file số mới. Migration service là
one-shot và phải hoàn tất trước API/dispatcher/worker.

## Transaction boundaries

| Operation | Một transaction gồm |
|---|---|
| Create | Job queued + process command outbox |
| Cancel | Job canceled + canceled event outbox |
| Claim | Job processing/lease + attempt row |
| Retry/fail | Job state + attempt close + retry command hoặc failed event |
| Complete | Job result/terminal + attempt close + completed event |

Artifact upload không nằm trong DB transaction. Worker chuyển `storing`, upload
manifest, rồi mới commit completion.

## Retention

V1 không tự xóa job, attempt hay published outbox vì retention/audit policy thuộc
deployment. SRE phải đặt policy sau khi xác định thời hạn pháp lý và downstream
replay window. Chỉ purge `published_at IS NOT NULL`; không xóa pending outbox.
