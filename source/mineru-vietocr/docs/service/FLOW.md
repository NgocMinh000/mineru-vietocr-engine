# Luồng xử lý OCR document-level

## Luồng thành công

1. Tầng trên xác thực người dùng, upload source vào MinIO và giữ quyền sở hữu
   vòng đời document.
2. API xác thực Bearer token, `Idempotency-Key`, host, body và cú pháp bucket/key.
3. API kiểm tra idempotency trước khi HEAD source. Nếu key và payload đã tồn tại,
   API trả lại job cũ mà không phụ thuộc source còn tồn tại hay không.
4. Với job mới, API kiểm extension, allowlist, kích thước và ETag/version; sau đó
   một transaction PostgreSQL tạo `ocr_jobs(status=queued)` và command trong
   `outbox_events`.
5. Dispatcher claim outbox bằng lock có hạn, publish persistent message với
   publisher confirm rồi đánh dấu `published_at`.
6. GPU worker nhận message, đọc canonical job từ PostgreSQL và claim nguyên tử.
   Claim tăng `attempt_count`, tạo `ocr_attempts` và cấp lease.
7. Worker HEAD lại source và tải đúng `version_id`, hoặc dùng `If-Match` với ETag.
   Source thay đổi làm job fail vĩnh viễn với `SOURCE_CHANGED`.
8. Worker kiểm tra nội dung: số trang PDF, pixel ảnh, một frame, cấu trúc OOXML
   và giới hạn giải nén. TXT được decode UTF‑8/BOM.
9. PDF, ảnh và OOXML gọi `do_parse` đúng một lần cho toàn document. MinerU tự
   render/chia window/batch/giữ thứ tự. TXT đi qua processor passthrough.
10. Worker chuyển trạng thái `storing`, upload Markdown/JSON/images/debug, rồi
    upload `manifest.json` cuối cùng.
11. Một transaction chuyển job sang `completed`, đóng attempt và thêm
    `ocr.job.completed.v1` vào outbox.
12. Chỉ sau transaction trên worker mới ACK command. Dispatcher publish terminal
    event; downstream tải artifact theo manifest.

## State machine

```text
queued ──claim──> processing ──OCR xong──> storing ──commit──> completed
                    │                         │
                    └──── lỗi retryable ──────┴──> retrying ──claim──> processing
                    └──── lỗi permanent / hết attempt ───────────────> failed

queued  ──cancel──> canceled
retrying ─cancel──> canceled
```

`processing` và `storing` luôn có `lease_owner` và `lease_expires_at`.
`completed`, `failed`, `canceled` luôn có `completed_at`. Database constraint
không cho ghi trạng thái mâu thuẫn.

## Retry và lease

- Tổng cộng tối đa 4 attempt: lần đầu, rồi 60 giây, 5 phút, 30 phút.
- Retry được lập lịch bằng `outbox_events.available_at`, không cần RabbitMQ
  delayed-message plugin.
- Heartbeat gia hạn lease mỗi 30 giây; lease mặc định 120 giây.
- Dispatcher quét lease hết hạn mỗi 30 giây. Trước khi chuyển job sang
  `retrying`/`failed`, dispatcher khóa hàng và kiểm tra lại lease vẫn hết hạn
  bằng đồng hồ PostgreSQL; heartbeat vừa gia hạn sẽ làm recovery bỏ qua.
- CUDA OOM chỉ retry một lần. Sau OOM hoặc timeout 60 phút, worker tự kết thúc để
  Compose khởi động process sạch.

## Duplicate delivery

RabbitMQ và outbox cung cấp at-least-once, vì vậy duplicate là bình thường:

- Job terminal, `processing` hoặc `storing`: worker ACK và không OCR lại.
- Hai consumer cùng claim: chỉ một `UPDATE ... WHERE status IN (...)` thành công.
- Completion consumer phải lưu/dedupe `event_id` trước side effect.
- Artifact dùng prefix theo `job_id`; retry không tạo một document result mới.

## Cancel

Cancel chỉ là pre-execution cancellation:

- `queued|retrying`: transaction chuyển `canceled` và tạo canceled event.
- `processing|storing|terminal`: trả HTTP 409.
- Command đã nằm trong RabbitMQ vẫn có thể đến worker sau cancel; worker thấy
  trạng thái terminal và ACK mà không chạy OCR.

## Failure trước và sau upload

- Lỗi trước upload: local temp directory được dọn trong `finally`.
- Lỗi giữa upload: job retry; attempt sau ghi lại cùng prefix.
- Khi job fail vĩnh viễn, worker xóa best-effort đúng final prefix của job.
- Debug bucket có lifecycle 7 ngày; `manifest.json` không được xem là completion
  của hệ thống cho tới khi PostgreSQL cũng ở `completed`.

Xem sequence chi tiết tại [document_sequence.puml](diagrams/document_sequence.puml).
