# Bộ tài liệu tích hợp OCR service

Tài liệu này dành cho đội tích hợp, vận hành và phát triển lớp dịch vụ quanh
MinerU‑VietOCR. Pipeline OCR bên trong MinerU không bị tách nhỏ: một command
RabbitMQ luôn xử lý một document hoàn chỉnh.

## Đọc theo vai trò

| Vai trò | Nên đọc |
|---|---|
| Kiến trúc sư | [Kiến trúc](ARCHITECTURE.md), [luồng xử lý](FLOW.md), [message contract](MESSAGE_CONTRACTS.md) |
| Đội gọi API | [Hướng dẫn tích hợp](INTEGRATION_GUIDE.md), [API reference](API_REFERENCE.md), [error catalog](ERROR_CATALOG.md) |
| Đội search/index | [Artifact contract](ARTIFACT_CONTRACT.md), [message contract](MESSAGE_CONTRACTS.md) |
| DevOps/SRE | [Vận hành](OPERATIONS.md), [configuration](CONFIGURATION.md), [runbook](RUNBOOK.md), [security](SECURITY.md) |
| QA/release | [Testing](TESTING.md), [báo cáo xác minh](VALIDATION_REPORT.md), [OpenAPI](openapi.yaml) |

## Contract bất biến của V1

- Input là object đã tồn tại trong MinIO; API không nhận upload và không nhận URL.
- Một job là một document; không có page queue hay external aggregator.
- Caller chỉ chọn `parse_method=auto|ocr`. Engine, `lang=vi`, table, formula và
  checkpoint là cấu hình cố định.
- PostgreSQL là nguồn trạng thái. RabbitMQ là transport at-least-once; Redis chỉ
  là cache.
- `manifest.json` được ghi cuối và PostgreSQL chỉ chuyển `completed` sau khi
  manifest đã được upload.
- Completion event cũng là at-least-once; consumer phải dedupe theo `event_id`.
- Markdown và JSON text dùng UTF‑8, Unicode NFC.

## Điểm bắt đầu nhanh

1. Đặt file vào prefix MinIO được allowlist, mặc định `documents/incoming/`.
2. Gọi `POST /v1/ocr/jobs` với Bearer token và `Idempotency-Key` ổn định.
3. Lưu `job.id` và polling `GET /v1/ocr/jobs/{job_id}`, hoặc subscribe completion
   event.
4. Khi `completed`, đọc `GET /result`, tải `manifest.json`, kiểm SHA‑256 rồi tải
   artifact cần dùng.
5. Không xóa source trước khi job terminal; nếu có versioning, nên gửi
   `version_id`.

OpenAPI máy đọc nằm tại [openapi.yaml](openapi.yaml). Sơ đồ nằm trong
[`diagrams/`](diagrams/).

Mô hình dữ liệu và transaction boundaries: [DATABASE.md](DATABASE.md).
