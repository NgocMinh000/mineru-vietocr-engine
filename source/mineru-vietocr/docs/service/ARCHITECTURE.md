# Kiến trúc dịch vụ OCR

## Quyết định chính

RabbitMQ vận chuyển job theo document, không theo page. Worker gọi trực tiếp
`mineru.cli.common.do_parse`; MinerU tiếp tục sở hữu PDF rendering, processing
window, batching, layout, detector, VietOCR recognition, page ordering và output
generation.

Không sử dụng async task manager của `mineru-api` vì trạng thái của nó nằm trong
RAM và sẽ tạo thêm một tầng queue không bền vững. PostgreSQL là nguồn trạng thái
duy nhất; Redis chỉ là cache và heartbeat phụ trợ.

## Thành phần

| Thành phần | Vai trò |
|---|---|
| `ocr-api` | Validate source, idempotency, tạo job và đọc trạng thái |
| `ocr-dispatcher` | Publish PostgreSQL outbox và phục hồi lease hết hạn |
| `ocr-worker` | Một process/GPU, chạy một document tại một thời điểm |
| PostgreSQL | Job, attempt, lease và transactional outbox |
| RabbitMQ | Durable document command và completion events |
| MinIO | Source cùng final/debug artifacts |
| Redis | Cache trạng thái và worker liveness, không tham gia correctness |

## Invariant

- `manifest.json` được upload sau mọi artifact và là completion marker.
- RabbitMQ message chỉ chứa `job_id`; worker đọc canonical state từ PostgreSQL.
- ACK chỉ xảy ra sau transaction `completed`, `retrying` hoặc `failed`.
- Duplicate delivery không chạy OCR lại khi job đã terminal/đang có lease.
- Final prefix trở thành immutable khi job `completed`; nếu job fail vĩnh viễn,
  worker xóa best-effort đúng prefix của job để không giữ artifact dở dang.
  Partial/debug được lifecycle xóa sau 7 ngày.
- `lang=vi`, table/formula bật và VietOCR Transformer pretrained là cấu hình cố
  định của service.
- Redis cache GET có TTL 15 giây và luôn fallback PostgreSQL; mất Redis không
  ảnh hưởng state machine.

## Biên an toàn đầu vào

- Request JSON tối đa 64 KiB; RabbitMQ command tối đa 16 KiB.
- Bucket/key bị kiểm tra cú pháp, control character, trusted host và allowlist.
- OOXML bị kiểm tra số entry, tổng byte giải nén, compression ratio, encryption,
  symlink, path traversal, macro/ActiveX và embedded object trước khi giao cho
  Office processor.
- Ảnh phải là một frame và không quá 80 megapixel. GIF động/TIFF nhiều trang bị
  từ chối rõ ràng để tránh trường hợp MinerU chỉ OCR frame đầu nhưng job lại báo
  thành công.
- Checkpoint chỉ tải qua HTTPS, có giới hạn byte và được kiểm checksum trước khi
  atomic replace.

Xem [component diagram](diagrams/components.puml) và
[sequence diagram](diagrams/document_sequence.puml).

## Data ownership

| Dữ liệu | Source of truth | Ghi bởi | Đọc bởi |
|---|---|---|---|
| Job/status/lease/attempt | PostgreSQL | API/worker/dispatcher | API/SRE |
| Command/terminal transport | RabbitMQ | Dispatcher | Worker/downstream |
| Source/final/debug bytes | MinIO | Tầng trên/worker | Worker/downstream |
| Cache/liveness phụ trợ | Redis | API/worker/dispatcher | API/monitoring |
| Model/checkpoint | Read-only model volume | model-init/release | GPU worker |

PostgreSQL outbox giải quyết atomicity giữa thay đổi state và ý định publish.
Không có distributed transaction giữa PostgreSQL và MinIO: manifest upload xảy
ra trước completion transaction, nên consumer vẫn phải kiểm tra terminal state.

## Scale và giới hạn topology V1

- Baseline một máy, một GPU, một worker process, prefetch 1.
- Có thể chạy nhiều API/dispatcher; advisory lock, outbox lock và atomic claim bảo
  vệ cạnh tranh. Mỗi dispatcher phải có ID riêng.
- Chỉ tăng worker khi có GPU riêng hoặc cơ chế GPU scheduling; không đặt nhiều
  process cùng GPU 8 GB.
- RabbitMQ Compose là một node dù queue là quorum; HA thực sự cần cluster từ ba
  node trở lên ngoài baseline này.
- Không có page progress/page retry. Unit retry là toàn document.

## Ranh giới với MinerU

Worker chỉ chuẩn bị local source, gọi `do_parse`, phân loại/upload output. Detector,
crop, layout, table, formula, processing window, batching, page ordering và
formatter thuộc MinerU. Bất kỳ thay đổi callback/page queue nào đều là thay đổi
kiến trúc, không phải extension V1.

Luồng chi tiết: [FLOW.md](FLOW.md). Contract artifact:
[ARTIFACT_CONTRACT.md](ARTIFACT_CONTRACT.md).
