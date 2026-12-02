# Changelog

## 3.4.0-vietocr.2 — 2026-09-14

- Thêm REST API nội bộ, PostgreSQL job/outbox và RabbitMQ document worker.
- Giữ nguyên MinerU pipeline; worker gọi trực tiếp `do_parse` cho toàn document.
- Thêm MinIO artifact manifest, retry/lease/reconciler, Redis cache và metrics.
- Thêm full Docker Compose stack, migration, model bootstrap và tài liệu dịch vụ.
- Hỗ trợ PDF/ảnh/OOXML native cùng TXT UTF-8 passthrough.
- Hardening request/message size, trusted host, MinIO conditional download,
  OOXML zip-bomb/path traversal, multi-frame image và atomic model checksum.
- Khóa dependency control plane, nâng FastAPI/Starlette đã vá và thêm security
  scan, structured log, queue/GPU metrics cùng cleanup artifact dở dang.
- Hoàn thiện bộ tài liệu tích hợp gồm API, event, artifact, error, configuration,
  security, runbook, testing và mô tả đầy đủ luồng document-level.
- Sửa idempotency để reuse không phụ thuộc source còn tồn tại, làm phẳng response
  artifact `/result`, kiểm extension trước MinIO và thêm invariant DB.
- Khóa lại lease expiry bên trong row-lock transaction để tránh recovery nhầm
  job vừa heartbeat; xóa lỗi attempt cũ khi cancel và bổ sung constraint dữ liệu.
- Đồng bộ OpenAPI runtime/static, kiểu metadata artifact, provenance parse method
  Office/TXT và tuyên bố hỗ trợ service đúng Python 3.12.
- Chốt rõ VietOCR Transformer pretrained là engine V1; không fine-tune/hybrid.
- Chuyển MinIO/MC sang registry chính thức `quay.io` sau kiểm tra pull thực tế.
- Làm `storage-init` idempotent, bật versioning source và quản lý lifecycle debug
  bằng rule ID ổn định thay vì cộng dồn rule qua mỗi lần deploy.
- Cho phép Compose forward các giới hạn/lease/retry/topology chính; worker ép
  model runtime offline và smoke wrapper dùng cùng cấu hình production.
- Thu gọn worker thành inference-only: bỏ training dependencies VietOCR cũ,
  nâng Pillow/gdown, gỡ build tooling khỏi cả hai image; bổ sung soak 200 trang,
  process-death lease recovery và báo cáo validation/security residual risk.
- Nâng control base từ Python 3.12.3 lên 3.12.14 Bookworm theo digest sau khi
  image scan phát hiện OpenSSL/OS CVE đã có bản vá trong base cũ.
- Áp dụng OS security updates trong cả hai image; Trivy scan cuối xác nhận control
  và lớp OS worker không còn HIGH/CRITICAL. Ghi nhận riêng ba HIGH còn tồn dư ở
  Transformers 4.57.6 do MinerU 3.4.0 chưa tương thích fixed major 5.x.
- Bọc cả inference và artifact upload trong hard-timeout; rebuild image từ đúng
  source, đối chiếu checksum source-image và chạy lại Compose E2E/OCR offline.

## 3.4.0-vietocr.1 — 2026-09-14

- Thêm public OCR language `vi`.
- Thêm adapter batch VietOCR với output `(text, confidence)` tương thích MinerU.
- Giữ detector Paddle/PytorchOCR và bỏ tải Paddle recognizer khi dùng VietOCR.
- Bundle config `vgg_transformer` và `vgg_seq2seq` để không tải config từ xa.
- Thêm cấu hình qua biến môi trường, benchmark, smoke fixture và tài liệu.
- Xác minh end-to-end 5/5 dòng; 175 test và 5 subtest của workspace đã qua.
