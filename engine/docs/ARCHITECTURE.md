# Phạm vi và kiến trúc

```text
System caller / Web-demo
    ↓ raw document + Idempotency-Key (không xác thực)
API process (FastAPI, no model imports)
    ↓ durable local FIFO / job metadata
Resident GPU process (one worker, warm-up 5/5)
    ↓ do_parse(document, pipeline, vi, table/formula)
MinerU internal window/batching/layout/detection → VietOCR pretrained → formatter
    ↓ atomic local result + manifest
API result JSON + artifact downloads
    ↓ caller tự xử lý tiếp
```

Đây là engine triển khai độc lập, không phải hệ thống lưu trữ. SQLite WAL và
thư mục dữ liệu **cục bộ** chỉ để engine quản lý upload/queue/result và phục hồi
khi process chết. Không MinIO/PostgreSQL/Redis/RabbitMQ; không page queue/splitter/
aggregator ngoài MinerU. Không gọi CLI subprocess để OCR từng job.
Preview web dùng subprocess PDFium/Poppler không chứa GPU OCR.

API supervisor giữ một GPU process, model cache MinerU tái sử dụng giữa tài liệu;
heartbeat thread 5s độc lập trong worker. Atomic claim/transition và exclusive
server/gpu lock chống hai instance trong cùng data directory. Job timeout60phút
hoặc mất heartbeat60s: kill và xác nhận worker chết **trước** requeue. Process
death retry1; nếu worker chết sau atomic result rename nhưng trước DB completion,
attempt sau kiểm tra marker/source/artifact checksum rồi adopt kết quả cũ.
Không đảm bảo exactly-once compute ở mọi crash window; kết quả completed ổn định.
Không chia model qua GPU/máy, không continuous token batching/PagedAttention,
không vLLM-native vì VietOCR VGG Transformer dùng runtime riêng.

`runtime.py` cấu hình model path offline trước import MinerU, gọi pipeline hiện
có, snapshot input, copy/normalize output và publish manifest sau cùng.
OCR nhận nguyên document, output bảng/công thức giữ nguyên chuẩn MinerU.
`worker.py` chạy serial document trên GPU; `server.py` upload/status/results/
web; `serve.py` khởi động. API không import Torch cho đến GPU process riêng.

Job input và results giữ trên local disk tới khi operator xử lý; không tự xóa
document vì lifecycle thuộc caller. Không có storage acknowledgement/delete API.
Không coi engine-data là kho tài liệu lâu dài; dung lượng phải được vận hành
đủ lớn, archival/lifecycle phần ngoài do người dùng tự làm sau.
