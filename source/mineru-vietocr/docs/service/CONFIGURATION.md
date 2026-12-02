# Configuration reference

Mọi setting dùng prefix `OCR_`; tên Python `max_pdf_pages` tương ứng
`OCR_MAX_PDF_PAGES`. Compose đã đặt baseline cho máy một GPU 8 GB. Không đưa
secret vào image, Git hoặc log.

## Chung và API

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `OCR_ENVIRONMENT` | `development` | Nhãn môi trường |
| `OCR_LOG_LEVEL` | `INFO` | Level structured log |
| `OCR_API_BIND_HOST` | `127.0.0.1` | Chỉ loopback hoặc IPv4 unspecified; Compose dùng unspecified bên trong container |
| `OCR_TRUSTED_HOSTS_CSV` | `localhost,127.0.0.1,ocr-api,test` | Host header được chấp nhận |
| `OCR_INTERNAL_TOKEN` | Không có | Bắt buộc riêng API, tối thiểu 32 ký tự |
| `OCR_MAX_API_BODY_BYTES` | `65536` | Giới hạn toàn bộ request body |

Host port Compose (không phải field của `Settings`): `OCR_API_PORT`,
`OCR_POSTGRES_PORT`, `OCR_RABBITMQ_MANAGEMENT_PORT`, `OCR_MINIO_API_PORT`,
`OCR_MINIO_CONSOLE_PORT`, `OCR_WORKER_METRICS_HOST_PORT` và
`OCR_DISPATCHER_METRICS_HOST_PORT`. Tất cả chỉ bind `127.0.0.1`.

## PostgreSQL, RabbitMQ, Redis

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `OCR_DATABASE_URL` | `postgresql://ocr:ocr@postgres:5432/ocr` | asyncpg DSN |
| `OCR_RABBITMQ_URL` | `amqp://ocr:ocr@rabbitmq:5672/` | AMQP URL; production dùng `amqps` |
| `OCR_REDIS_URL` | `redis://redis:6379/0` | Cache/heartbeat, không durable |
| `OCR_COMMAND_EXCHANGE` | `ocr.commands` | Direct exchange command |
| `OCR_COMMAND_QUEUE` | `ocr.jobs.v1` | Quorum document queue |
| `OCR_COMMAND_ROUTING_KEY` | `ocr.process.v1` | Command binding key |
| `OCR_EVENT_EXCHANGE` | `ocr.events` | Topic terminal events |
| `OCR_DEAD_EXCHANGE` | `ocr.dead` | Direct DLX |
| `OCR_DEAD_QUEUE` | `ocr.dead.v1` | Poison command queue |
| `OCR_RABBITMQ_PREFETCH` | `1` | Một document in-flight mỗi worker |
| `OCR_MAX_COMMAND_BYTES` | `16384` | Command JSON byte limit |

Nếu password có ký tự đặc biệt trong URL, phải percent-encode phần userinfo hoặc
dùng chuỗi password URL-safe. Password thực tế của PostgreSQL/RabbitMQ và giá trị
trong DSN phải tương ứng sau URL decoding.

## MinIO/S3

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `OCR_S3_ENDPOINT_URL` | `http://minio:9000` | Endpoint S3-compatible |
| `OCR_S3_ACCESS_KEY` | `minioadmin` | Runtime access key; chỉ default dev |
| `OCR_S3_SECRET_KEY` | `minioadmin` | Runtime secret; chỉ default dev |
| `OCR_S3_REGION` | `us-east-1` | Signing region |
| `OCR_S3_USE_SSL` | `false` | Bật TLS cho client |
| `OCR_S3_CONNECT_TIMEOUT_SECONDS` | `5` | Timeout kết nối |
| `OCR_S3_READ_TIMEOUT_SECONDS` | `120` | Timeout đọc mỗi operation |
| `OCR_SOURCE_ALLOWLIST` | `documents:incoming/` | CSV `bucket:prefix` |
| `OCR_RESULTS_BUCKET` | `ocr-results` | Final artifact bucket |
| `OCR_DEBUG_BUCKET` | `ocr-debug` | Debug/lifecycle bucket |
| `OCR_DEBUG_RETENTION_DAYS` | `7` | Debug expiration |

Allowlist ví dụ:

```text
documents:incoming/,archive:ready/
```

Prefix là so khớp literal trên object key, bắt buộc khác rỗng và kết thúc bằng
`/`. Source bucket phải khác cả result và debug bucket; nếu trùng, process fail
ngay để lifecycle debug không thể xóa nhầm source/final data. Cấu hình sai làm
process fail ngay khi khởi động.

## Resource/input limits

| Biến | Mặc định | Ý nghĩa |
|---|---:|---|
| `OCR_MAX_SOURCE_BYTES` | 262144000 | 250 MiB/object |
| `OCR_MAX_PDF_PAGES` | 200 | Số trang PDF tối đa |
| `OCR_MAX_IMAGE_PIXELS` | 80000000 | Pixel của ảnh một frame |
| `OCR_MAX_OFFICE_ENTRIES` | 10000 | Số ZIP member OOXML |
| `OCR_MAX_OFFICE_UNCOMPRESSED_BYTES` | 536870912 | Tổng byte giải nén OOXML |
| `OCR_MAX_OFFICE_COMPRESSION_RATIO` | 200 | Ratio tối đa mỗi member |

Giới hạn phải là số dương. Thay đổi cần đánh giá RAM, disk tạm, thời gian lease
và soak test tương ứng.

## Lease, retry và process

| Biến | Mặc định | Ý nghĩa |
|---|---:|---|
| `OCR_DISPATCHER_POLL_SECONDS` | 0.5 | Chu kỳ lấy outbox |
| `OCR_RECONCILE_INTERVAL_SECONDS` | 30 | Chu kỳ phục hồi lease |
| `OCR_OUTBOX_LOCK_SECONDS` | 30 | Lock dispatcher hữu hạn |
| `OCR_OUTBOX_RETRY_SECONDS` | 5 | Backoff publish failure |
| `OCR_LEASE_SECONDS` | 120 | Thời hạn claim nếu không heartbeat |
| `OCR_HEARTBEAT_SECONDS` | 30 | Chu kỳ gia hạn lease |
| `OCR_HARD_TIMEOUT_SECONDS` | 3600 | Watchdog một document |
| `OCR_MAX_ATTEMPTS` | 4 | Tổng attempt gồm lần đầu |
| `OCR_RETRY_DELAYS_SECONDS` | `60,300,1800` | Phải có `max_attempts - 1` số dương |
| `OCR_WORKER_ID` | `ocr-worker-1` | Lease/log identity, phải duy nhất nếu scale |
| `OCR_DISPATCHER_ID` | `ocr-dispatcher-1` | Outbox lock identity |
| `OCR_WORKER_METRICS_PORT` | 9101 | Prometheus port worker |
| `OCR_DISPATCHER_METRICS_PORT` | 9102 | Prometheus port dispatcher |
| `OCR_OUTPUT_TMP_ROOT` | OS temp + `/mineru-vietocr-jobs` | Local per-job workspace |

Invariant bắt buộc: `heartbeat_seconds < lease_seconds`; cấu hình vi phạm sẽ
fail startup. Khuyến nghị heartbeat không lớn hơn 1/3 lease và
`outbox_lock_seconds` lớn hơn publish latency thông thường. Retry schedule được
parse/kiểm tra đủ `max_attempts - 1` phần tử ngay khi process khởi động.

## Model và warm-up

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `OCR_WARMUP_ENABLED` | `true` | Chạy exact Vietnamese fixture trước consume |
| `OCR_WARMUP_IMAGE` | `/opt/mineru-vietocr/examples/mineru_vi_test.png` | Fixture |
| `OCR_WARMUP_EXPECTED` | `/opt/mineru-vietocr/examples/expected/mineru_vi_test.md` | Expected 5 dòng |
| `OCR_VIETOCR_WEIGHTS` | `/models/vietocr/vgg_transformer.pth` | Checkpoint local |
| `OCR_VIETOCR_WEIGHTS_URL` | URL HTTPS upstream | Chỉ model-init/dev |
| `OCR_VIETOCR_WEIGHTS_SHA256` | checksum đã benchmark | Fail startup nếu lệch |
| `OCR_MINERU_CONFIG` | `/models/mineru.json` | MinerU local model config |
| `OCR_MODEL_DOWNLOAD_ENABLED` | `true` | Production đặt `false` |
| `OCR_MAX_CHECKPOINT_BYTES` | 1073741824 | Download checkpoint cap |
| `OCR_MODEL_DOWNLOAD_TIMEOUT_SECONDS` | 3600 | Timeout MinerU downloader |
| `OCR_MIGRATIONS_DIR` | package migrations | Chỉ override khi phát triển |

Worker luôn ép `MINERU_VIETOCR_DEVICE=cuda:0`, config `vgg_transformer` và
beam-search false. Các tuning env được hỗ trợ:

```text
MINERU_PROCESSING_WINDOW_SIZE=16
MINERU_VIETOCR_BATCH_SIZE=16
```

Không expose engine/model/table/formula/language qua REST. Thay đổi model là một
deployment mới và phải chạy acceptance trước rollout.
