# RabbitMQ message contracts

## Topology

| Exchange/queue | Kiểu | Routing key |
|---|---|---|
| `ocr.commands` | direct durable | `ocr.process.v1` |
| `ocr.jobs.v1` | quorum durable | bind `ocr.process.v1` |
| `ocr.events` | topic durable | event type |
| `ocr.dead` | direct durable | `ocr.dead.v1` |
| `ocr.dead.v1` | quorum durable | malformed/poison command |

## Process command

```json
{
  "schema_version": 1,
  "event_id": "79cfbde8-b97d-49b7-8fb4-a68166c470b1",
  "job_id": "6d1b9e8f-f23c-465d-b9fc-02980d29c6ad",
  "command": "process_ocr"
}
```

Message không chứa source hoặc engine options. Worker đọc các giá trị canonical
từ PostgreSQL.

Field contract:

| Field | Kiểu | Bắt buộc | Ý nghĩa |
|---|---|---:|---|
| `schema_version` | integer literal `1` | Có | Reject version khác |
| `event_id` | UUID | Có | Identity của command publication |
| `job_id` | UUID | Có | Lookup canonical `ocr_jobs` |
| `command` | literal `process_ocr` | Có | Không chấp nhận command khác |

Rabbit properties do dispatcher đặt:

```text
content_type=application/json
delivery_mode=persistent
message_id=<event_id>
correlation_id=<job_id>
mandatory=true
```

Command body tối đa 16 KiB. Schema/body sai hoặc job không tồn tại bị dead-letter,
không requeue.

## Completion event

```json
{
  "schema_version": 1,
  "event_id": "b1af4485-e2b5-42a7-86bb-5312f0719d0d",
  "event_type": "ocr.job.completed.v1",
  "occurred_at": "2026-09-14T04:00:00Z",
  "job_id": "6d1b9e8f-f23c-465d-b9fc-02980d29c6ad",
  "document_id": "document-001",
  "status": "completed",
  "result_manifest_key": "document-001/6d1b9e8f-f23c-465d-b9fc-02980d29c6ad/manifest.json",
  "error_code": null
}
```

`ocr.job.failed.v1` và `ocr.job.canceled.v1` dùng cùng envelope. Consumers phải
dedupe theo `event_id`; transactional outbox cung cấp at-least-once delivery.

Field terminal event:

| Field | Completed | Failed | Canceled |
|---|---:|---:|---:|
| `schema_version`, `event_id`, `event_type` | Có | Có | Có |
| `occurred_at`, `job_id`, `document_id`, `status` | Có | Có | Có |
| `result_manifest_key` | Có | null | null |
| `error_code` | null | Có | null |

`occurred_at` là UTC ISO-8601 do application tạo. Event không nhúng OCR text hay
artifact bytes.

## Tích hợp consumer

Mỗi hệ thống downstream tạo durable queue riêng và bind vào `ocr.events`; không
consume chung một queue nếu mỗi hệ thống đều cần nhận event.

Routing key gợi ý:

```text
ocr.job.completed.v1       # chỉ kết quả thành công
ocr.job.failed.v1          # cảnh báo/UX lỗi
ocr.job.*.v1               # mọi terminal event
```

Consumer transaction pattern:

1. Parse strict `schema_version/event_type`, nhưng bỏ qua field chưa biết.
2. Bắt đầu transaction downstream.
3. Insert `event_id` vào inbox table có unique constraint.
4. Nếu duplicate, commit/no-op và ACK.
5. Ghi/update business state; với completed, có thể gọi `/result` hoặc dùng
   `result_manifest_key` cùng results bucket đã cấu hình.
6. Commit downstream rồi ACK RabbitMQ.

Không ACK trước downstream commit. Lỗi tạm thời thì NACK/requeue theo policy của
consumer; poison event phải vào DLQ riêng của consumer, không phải `ocr.dead.v1`.

## Ordering

Không cam kết global ordering giữa document. Với một job chỉ có một terminal
state transition, nhưng at-least-once có thể phát duplicate. Nếu tầng trên tạo
nhiều job/revision cùng `document_id`, thứ tự business phải dựa vào revision của
tầng trên, không dựa vào Rabbit arrival time.

## Evolution

Thêm field optional không đổi version. Thay field bắt buộc, kiểu hoặc semantics
phải tạo routing/event V2 và chạy song song trong migration window. Consumer
không được bind wildcard bỏ qua version mà không validate schema.
