# REST API reference

Base URL development: `http://127.0.0.1:8080`. API chỉ dành cho service nội bộ.
Mọi business endpoint yêu cầu:

```http
Authorization: Bearer <OCR_INTERNAL_TOKEN>
```

Health và metrics không yêu cầu token nhưng chỉ được expose trong network vận
hành. Response business có `Cache-Control: no-store` và
`X-Content-Type-Options: nosniff`.

## `POST /v1/ocr/jobs`

Tạo job từ object MinIO đã tồn tại. Request JSON tối đa 64 KiB.

Headers:

| Header | Bắt buộc | Quy tắc |
|---|---:|---|
| `Authorization` | Có | Bearer service token, so sánh constant-time |
| `Idempotency-Key` | Có | 8–255 ký tự, không blank/control character |
| `Content-Type` | Có | `application/json` |

Body fields:

| Field | Kiểu | Bắt buộc | Mô tả |
|---|---|---:|---|
| `document_id` | string 1–200 | Có | ID business, không control character |
| `source.bucket` | string 3–63 | Có | S3-compatible bucket name |
| `source.object_key` | string 1–1024 | Có | Relative key trong allowlist |
| `source.version_id` | string/null | Không | Phiên bản immutable ưu tiên |
| `source.etag` | string/null | Không | ETag caller đã biết để optimistic check |
| `parse_method` | `auto|ocr` | Không | Mặc định `auto` |

Không cho phép extra field. API kiểm tra extension trước MinIO, sau đó HEAD để
chốt size/ETag/version. Response luôn `202` cho job mới hoặc idempotently reused.

HTTP status chính: `202`, `400`, `401`, `403`, `404`, `409`, `413`, `415`,
`422`, `503`.

## `GET /v1/ocr/jobs/{job_id}`

Đọc trạng thái durable. Cache Redis tối đa 15 giây và fallback PostgreSQL.

Các trạng thái:

| Status | Terminal | Ý nghĩa |
|---|---:|---|
| `queued` | Không | Đã commit, chờ command/worker |
| `processing` | Không | Worker đã claim và đang parse |
| `storing` | Không | Đang ghi artifacts/manifest |
| `retrying` | Không | Đợi `available_at` của retry command |
| `completed` | Có | DB commit result và completion outbox |
| `failed` | Có | Lỗi permanent hoặc hết retry |
| `canceled` | Có | Bị hủy trước khi chạy |

`attempt_count` tăng khi worker claim, không tăng khi dispatcher publish.
`started_at` là thời điểm attempt đầu tiên; `completed_at` chỉ có ở terminal.

## `GET /v1/ocr/jobs/{job_id}/result`

- `200`: completed, trả direct artifact mapping và manifest reference.
- `202`: job chưa terminal, body chỉ có `job_id` và `status`.
- `409`: failed/canceled, `detail.code` là stable error code.
- `404`: job không tồn tại.

API không proxy/download bytes và không phát presigned URL. Caller dùng MinIO
service identity của mình để tải object.

## `POST /v1/ocr/jobs/{job_id}/cancel`

Không cần body. Thành công khi status tại thời điểm transaction là `queued` hoặc
`retrying`; trả JobView đã canceled. Các trạng thái khác trả 409. API không kill
GPU process đang chạy.

## `GET /health/live`

Trả `200 {"status":"alive"}` khi process HTTP còn hoạt động. Không khẳng định
dependency sẵn sàng.

## `GET /health/ready`

Kiểm tra PostgreSQL, Redis và MinIO. Readiness chỉ phụ thuộc PostgreSQL + MinIO;
Redis được báo trong `checks` nhưng mất Redis không làm service unready.

```json
{
  "status": "ready",
  "checks": {"postgres": true, "redis": true, "minio": true}
}
```

## `GET /metrics`

Prometheus text format. Endpoint API ở port 8080; worker/dispatcher mở metrics
riêng ở 9101/9102. Xem danh mục metric trong [RUNBOOK.md](RUNBOOK.md).

## Error envelope

Validation/FastAPI và service error dùng dạng:

```json
{
  "detail": {
    "code": "SOURCE_CHANGED",
    "message": "source ETag does not match the submitted ETag"
  }
}
```

Một số validation framework có `detail` dạng danh sách. Client nên xử lý HTTP
status, ưu tiên stable `detail.code` khi tồn tại và không parse message để ra
quyết định. Danh mục đầy đủ: [ERROR_CATALOG.md](ERROR_CATALOG.md).

Machine-readable contract: [openapi.yaml](openapi.yaml).
