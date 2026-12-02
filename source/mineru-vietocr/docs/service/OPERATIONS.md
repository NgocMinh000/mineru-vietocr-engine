# Vận hành OCR service

Tài liệu này là quick operational guide. Tham chiếu đầy đủ:
[configuration](CONFIGURATION.md), [security](SECURITY.md),
[runbook](RUNBOOK.md), [testing](TESTING.md).

## Khởi động development stack

Yêu cầu Docker Compose, NVIDIA Container Toolkit và GPU có ít nhất 8 GB VRAM.
Hai image ứng dụng khóa Python 3.12; package `mineru-vietocr-service` cũng chỉ
công bố tương thích Python 3.12 để tránh cài nhầm runtime thấp hơn.

```bash
cd deploy
cp .env.example .env
# Thay toàn bộ secret trong .env
docker compose --env-file .env config
docker compose --env-file .env up --build
```

Các password dùng trong PostgreSQL/RabbitMQ connection URL phải là chuỗi URL-safe
(khuyến nghị chỉ gồm chữ, số, `_` và `-`). `OCR_INTERNAL_TOKEN` phải dài tối
thiểu 32 ký tự. Compose dừng ngay nếu thiếu secret bắt buộc; file `.env` đã được
gitignore.

Các biến `OCR_*_PORT` trong `.env` chỉ đổi host port, không đổi port nội bộ giữa
container. Nếu máy đã dùng 5432/9000/15672/9101/9102, chọn port loopback khác;
không đổi bind address thành `0.0.0.0`.

Lần đầu, `model-init` tải MinerU pipeline models và VietOCR Transformer vào
volume `model-data`. Worker chỉ bắt đầu sau khi migration, bucket init và model
init hoàn tất. Production nên chuẩn bị volume model trước, mount read-only và đặt
`OCR_MODEL_DOWNLOAD_ENABLED=false`.

Model pipeline hiện khoảng 2,6 GB, chưa gồm image/layer CUDA. Lần build/pull đầu
cần dung lượng Docker đáng kể và network ổn định; theo dõi cả dung lượng image,
build cache và volume model. Không chạy prune toàn host như một bước deploy tự
động. `minio-init` có tính idempotent: bảo đảm bucket tồn tại, bật versioning cho
source bucket và thay đúng một lifecycle rule có ID `expire-debug-artifacts`.

Đưa file nguồn vào MinIO:

```bash
docker compose --env-file .env cp /absolute/path/document.pdf minio:/tmp/document.pdf
docker compose --env-file .env exec minio sh -c \
  'mc alias set local http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"'
docker compose --env-file .env exec minio \
  mc cp /tmp/document.pdf local/documents/incoming/document.pdf
```

Lệnh `compose cp` ở trên là ví dụ development. Tích hợp thực tế upload qua S3
SDK bằng identity của tầng trên, không chia sẻ MinIO root credential với caller.

Tạo job:

```bash
export OCR_INTERNAL_TOKEN='<giá trị OCR_INTERNAL_TOKEN trong .env>'
curl -sS http://127.0.0.1:8080/v1/ocr/jobs \
  -H "Authorization: Bearer $OCR_INTERNAL_TOKEN" \
  -H "Idempotency-Key: document-001-v1" \
  -H "Content-Type: application/json" \
  -d '{
    "document_id": "document-001",
    "source": {
      "bucket": "documents",
      "object_key": "incoming/document.pdf"
    },
    "parse_method": "auto"
  }'
```

## Cấu hình production quan trọng

```text
MINERU_PROCESSING_WINDOW_SIZE=16
MINERU_VIETOCR_BATCH_SIZE=16
MINERU_VIETOCR_DEVICE=cuda:0
OCR_RABBITMQ_PREFETCH=1
OCR_MAX_PDF_PAGES=200
OCR_MAX_SOURCE_BYTES=262144000
OCR_MAX_IMAGE_PIXELS=80000000
OCR_MAX_OFFICE_ENTRIES=10000
OCR_MAX_OFFICE_UNCOMPRESSED_BYTES=536870912
OCR_MAX_OFFICE_COMPRESSION_RATIO=200
OCR_MAX_API_BODY_BYTES=65536
OCR_MAX_COMMAND_BYTES=16384
OCR_HARD_TIMEOUT_SECONDS=3600
```

`OCR_SOURCE_ALLOWLIST` là danh sách `bucket:prefix` phân cách bằng dấu phẩy.
Service không nhận URL hoặc filesystem path từ request.

`OCR_HARD_TIMEOUT_SECONDS` bao trùm cả MinerU inference và upload artifact; khi
hết hạn, attempt được persist để retry rồi container tự kết thúc nhằm dừng thread
native còn treo và giải phóng CUDA state.

GIF động và TIFF nhiều trang bị từ chối với
`MULTI_FRAME_IMAGE_UNSUPPORTED`; hãy gửi từng frame/trang thành một source riêng.
OOXML có archive bất thường bị từ chối với `UNSAFE_ARCHIVE` trước khi parser mở
nội dung.

## Hardening production

- API chỉ bind ra `127.0.0.1` trong Compose; đặt reverse proxy/mTLS phía trước
  nếu caller nằm ngoài máy Docker và cập nhật `OCR_TRUSTED_HOSTS_CSV`.
- Tạo identity MinIO riêng: API chỉ cần HEAD source; worker cần GET source,
  PUT/LIST/DELETE đúng hai bucket kết quả. Không dùng root credentials ngoài dev.
- Production mount model volume read-only, đặt
  `OCR_MODEL_DOWNLOAD_ENABLED=false` và xác minh checksum trước deploy.
- Worker ép Hugging Face/Transformers offline; thiếu model phải fail readiness,
  không mở egress tạm thời để “tự chữa” lúc đang phục vụ.
- Pin image bằng digest trong registry nội bộ sau khi CI quét CVE; các tag trong
  Compose là baseline development.
- App container chạy UID 10001, drop Linux capabilities và bật
  `no-new-privileges`; API/dispatcher dùng root filesystem read-only.
- Không log bearer token, database URL hoặc S3 secret. Structured worker logs
  mang `job_id`, `document_id`, `attempt`, `worker_id`, `correlation_id`.

## Trạng thái và retry

State path chính:

```text
queued -> processing -> storing -> completed
```

Lỗi hạ tầng được retry sau 60 giây, 5 phút và 30 phút. Input hỏng, format không
hỗ trợ, quá giới hạn hoặc source thay đổi sẽ fail ngay. GPU OOM chỉ retry một
lần và worker restart để giải phóng CUDA state.

Chỉ job `queued` hoặc `retrying` được cancel. Job đang chạy không bị kill theo
yêu cầu người dùng; watchdog 60 phút chỉ xử lý worker treo.

## Health và metrics

- API: `/health/live`, `/health/ready`, `/metrics` trên port 8080.
- Worker metrics: port 9101.
- Dispatcher metrics: port 9102.
- RabbitMQ management: `127.0.0.1:15672`.
- MinIO console: `127.0.0.1:9001`.

Redis không nằm trong API readiness bắt buộc. Mất Redis làm mất cache tạm nhưng
không làm mất job; PostgreSQL và MinIO phải healthy.

## Cleanup

Bucket `ocr-debug` có lifecycle 7 ngày. Final artifacts trong `ocr-results`
không tự xóa; tầng quản lý document phải xóa prefix tương ứng khi xóa document.
Các thư mục tạm local được worker dọn trong `finally`; thư mục còn lại sau crash
nằm trong container ephemeral filesystem.

## Kiểm tra trước release

```bash
ruff check service/src service/tests
pytest -q service/tests
bandit -q -r service/src
pip-audit -r service/constraints.txt --progress-spinner off
docker compose --env-file .env config --quiet
```

`service/constraints.txt` khóa dependency control plane. Image worker bỏ training
dependencies do metadata VietOCR kéo vào, dùng Pillow 12.3.0 và đã smoke OCR
offline exact 5/5. Transformers 4.57.6 còn advisory có mitigation nhưng chưa có
đường nâng tương thích MinerU; xem [SECURITY.md](SECURITY.md). Khi nâng package
hoặc model phải chạy lại smoke trước khi đổi image production.

Sau khi stack healthy, chạy smoke integration thật (upload fixture → API →
outbox → RabbitMQ → GPU worker → MinIO → completion outbox):

```bash
export RUN_OCR_COMPOSE_INTEGRATION=1
export OCR_TEST_DATABASE_URL='postgresql://ocr:...@127.0.0.1:5432/ocr'
pytest -q service/tests/integration/test_compose_smoke.py
```

Compose development bind PostgreSQL/MinIO vào loopback để test chạy từ host.
Không đổi các binding này sang interface public.
