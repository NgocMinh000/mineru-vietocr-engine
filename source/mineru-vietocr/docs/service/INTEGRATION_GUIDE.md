# Hướng dẫn tích hợp

## Trách nhiệm hai phía

Tầng gọi API chịu trách nhiệm:

- xác thực user/tenant và phân quyền document;
- upload source vào MinIO đúng bucket/prefix;
- tạo `document_id` và `Idempotency-Key` ổn định;
- giữ source không đổi cho tới khi job terminal;
- tiêu thụ status/event và quản lý vòng đời final artifacts.

OCR service chịu trách nhiệm:

- kiểm tra source, điều phối bền vững và retry;
- gọi pipeline MinerU‑VietOCR nguyên khối;
- tạo artifact/manifest có checksum;
- phát terminal event và cung cấp trạng thái truy vấn.

OCR service không triển khai user auth, tenant isolation, upload proxy, search
index hoặc xóa document business-level.

## Bước 1 — Chuẩn bị source

Mặc định chỉ cho phép `documents/incoming/`. Tên bucket phải theo cú pháp S3;
object key không bắt đầu bằng `/` và không chứa control character.

Extension được chấp nhận:

```text
.pdf
.png .jpg .jpeg .jp2 .webp .gif .bmp .tif .tiff
.docx .pptx .xlsx
.txt
```

`DOC/PPT/XLS/RTF/ODT` bị từ chối. GIF động/TIFF nhiều trang cũng bị từ chối để
không âm thầm chỉ OCR frame đầu.

Khuyến nghị bật versioning cho source bucket, lưu `VersionId` và ETag trả về từ
PUT. Với source không versioning, service dùng ETag/`If-Match` để phát hiện thay
đổi.

## Bước 2 — Tạo job

```http
POST /v1/ocr/jobs HTTP/1.1
Host: ocr-api
Authorization: Bearer <service-token>
Idempotency-Key: tenant42-document123-revision7
Content-Type: application/json

{
  "document_id": "document123",
  "source": {
    "bucket": "documents",
    "object_key": "incoming/tenant42/document123-r7.pdf",
    "version_id": "optional-version-id",
    "etag": "optional-etag-without-or-with-quotes"
  },
  "parse_method": "auto"
}
```

Chọn parse method:

| Giá trị | Dùng khi | Hành vi |
|---|---|---|
| `auto` | Mặc định; có hiệu lực với PDF | MinerU tự chọn text extraction hoặc OCR |
| `ocr` | PDF scan hoặc cần ép nhận dạng | MinerU OCR toàn bộ nội dung |

Ảnh luôn có effective method `ocr`. Office native và TXT không dùng parse
method; manifest ghi `effective_parse_method=null` cho hai processor này.

Response `202`:

```json
{
  "job": {
    "id": "6d1b9e8f-f23c-465d-b9fc-02980d29c6ad",
    "document_id": "document123",
    "status": "queued",
    "parse_method": "auto",
    "detected_format": null,
    "processor": null,
    "attempt_count": 0,
    "max_attempts": 4,
    "result_manifest_key": null,
    "error_code": null,
    "error_message": null,
    "created_at": "2026-09-14T01:00:00Z",
    "updated_at": "2026-09-14T01:00:00Z",
    "started_at": null,
    "completed_at": null
  },
  "reused": false,
  "status_url": "http://ocr-api:8080/v1/ocr/jobs/...",
  "result_url": "http://ocr-api:8080/v1/ocr/jobs/.../result"
}
```

## Idempotency đúng cách

Key phải dài 8–255 ký tự, không blank/control character. Nên tạo từ identity và
revision business, không dùng UUID mới mỗi lần retry HTTP.

- Cùng key + cùng payload chuẩn hóa: trả đúng job cũ, `reused=true`; không HEAD
  lại source.
- Cùng key + payload khác: HTTP 409 `IDEMPOTENCY_CONFLICT`.
- Timeout client sau POST: gọi lại cùng key/payload; không tự tạo key mới.
- Muốn OCR lại cùng document: tăng revision và dùng key mới.

## Bước 3 — Theo dõi

Polling:

```http
GET /v1/ocr/jobs/{job_id}
Authorization: Bearer <service-token>
```

Backoff polling khuyến nghị: 1s, 2s, 5s, sau đó mỗi 10–15s. Không suy diễn page
progress vì MinerU không cung cấp callback ổn định; chỉ dùng trạng thái công bố.

Event-driven: bind queue riêng của hệ thống tích hợp vào topic exchange
`ocr.events` với routing key `ocr.job.*.v1`. Xem
[MESSAGE_CONTRACTS.md](MESSAGE_CONTRACTS.md).

## Bước 4 — Lấy kết quả

Khi completed:

```http
GET /v1/ocr/jobs/{job_id}/result
Authorization: Bearer <service-token>
```

```json
{
  "job_id": "6d1b9e8f-f23c-465d-b9fc-02980d29c6ad",
  "document_id": "document123",
  "status": "completed",
  "manifest_bucket": "ocr-results",
  "manifest_object_key": "document123/6d1b9e8f-f23c-465d-b9fc-02980d29c6ad/manifest.json",
  "manifest": {
    "bucket": "ocr-results",
    "object_key": "document123/6d1b9e8f-f23c-465d-b9fc-02980d29c6ad/manifest.json",
    "size": 2480,
    "sha256": "<64 lowercase hex characters>",
    "content_type": "application/json; charset=utf-8"
  },
  "processor": "mineru_pipeline",
  "detected_format": "pdf",
  "metrics": {"duration_seconds": 12.8, "page_count": 3, "artifact_bytes": 42031},
  "artifacts": {
    "document.md": {
      "bucket": "ocr-results",
      "object_key": "document123/.../document.md",
      "size": 8032,
      "sha256": "<64 lowercase hex characters>",
      "content_type": "text/markdown"
    }
  }
}
```

Download manifest trước, xác minh `job_id`, `document_id`, source ETag/version và
checksum. Sau đó tải artifact và so SHA‑256. Không dựng key bằng nối chuỗi nếu
đã có `object_key` canonical trong response/manifest.

Nếu job chưa terminal, endpoint trả `202`. Nếu failed/canceled, trả `409` cùng
error code.

## Bước 5 — Index downstream

- Dùng `document.md` cho hiển thị/tìm kiếm văn bản tổng hợp.
- Dùng `content_list.json` cho search unit theo page/element và bounding box.
- Dùng `images/*` cho phần tử ảnh/bảng được MinerU tham chiếu.
- Chỉ index sau terminal event hoặc status `completed`, không chỉ vì nhìn thấy
  object `manifest.json`.
- Dedupe side effect theo `event_id`; mapping business theo `document_id` và
  revision do tầng trên quản lý.

## Tương thích và versioning

- REST prefix `/v1`; Rabbit event có hậu tố `.v1`; manifest có
  `schema_version: 1`.
- Consumer phải bỏ qua field JSON chưa biết để cho phép bổ sung tương thích.
- Thay đổi field bắt buộc/ý nghĩa/routing key phải phát hành V2 song song.
- Không dựa vào thứ tự key JSON hoặc error message; dựa vào `code`.

Checklist tích hợp cuối tài liệu nằm trong [TESTING.md](TESTING.md).
