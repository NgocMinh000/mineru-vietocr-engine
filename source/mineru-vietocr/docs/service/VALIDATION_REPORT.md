# Báo cáo xác minh triển khai OCR service

Ngày kiểm tra: 2026-09-14–15  
Thiết bị: NVIDIA GeForce RTX 4060 Laptop GPU, 8 GB VRAM  
Phạm vi: control plane, GPU worker, MinerU‑VietOCR inference, contracts, artifact
và các failure mode chính trên Docker Compose một máy.

## Kết luận

Luồng document-level đã chạy end-to-end đúng kiến trúc:

```text
POST API → PostgreSQL/outbox → RabbitMQ → GPU worker → do_parse(document)
→ MinIO manifest cuối → PostgreSQL completed → terminal event
```

Không có page queue, external splitter/aggregator hoặc fine-tune. Worker gọi trực
tiếp MinerU pipeline và VietOCR Transformer pretrained. Các bài đã chạy không
phát hiện lỗi OCR dấu tiếng Việt trên fixture exact; soak 200 trang không OOM;
lease recovery sau process death hoàn tất ở attempt kế tiếp.

## Bằng chứng đã chạy

| Hạng mục | Kết quả |
|---|---|
| API/control stack | PostgreSQL, RabbitMQ, Redis, MinIO, API, dispatcher healthy; migration và storage-init exit 0 |
| Warm-up GPU | Exact 5/5 dòng tiếng Việt trước khi worker nhận queue |
| Offline inference | Container `--network none` exact 5/5, model chỉ đọc từ volume |
| E2E Compose | Upload fixture → POST → outbox → worker → artifacts → completed event: pass |
| Duplicate delivery | Publish lại command cho job completed: attempt vẫn 1, không artifact mới |
| Storage init | Chạy lặp không nhân lifecycle rule; source versioning enabled; đúng một rule `expire-debug-artifacts` |
| Soak 200 trang | Completed attempt 1 trong 93,109 s; 3.996.918 artifact bytes; khoảng 2,17–2,19 GiB GPU memory quan sát |
| Soak integrity | 200/200 tiêu đề exact; page index 0..199; NFC; không `�`/`□`; mọi checksum đúng |
| Lease recovery | Kill worker khi processing: attempt 1 `WORKER_LEASE_EXPIRED`; attempt 2 completed 88,09 s |
| Source immutability | Source bucket versioning và source ETag/version được ghi/kiểm trước xử lý |
| OpenAPI | Static spec khớp runtime paths/methods và artifact/result schema qua contract test |
| Sơ đồ | Cả bốn file PlantUML compile thành công bằng PlantUML 1.2026.8 |
| Packaging | MinerU/VietOCR configs, service migration và docs nằm trong inventory/verifier |
| Code gates | 77 test pass, 1 integration test skip ở suite mặc định; integration GPU được chạy riêng và pass; Ruff phạm vi service/test, Bandit và control `pip-audit` đều pass |
| Image provenance | SHA-256 `worker.py`/`settings.py` trong image khớp source; control/worker chạy UID 10001; runtime không còn pip/setuptools (control cũng không còn wheel) |
| Image vulnerability | Trivy hiện tại: control 0 HIGH/CRITICAL; worker OS 0 HIGH/CRITICAL, Python 3 HIGH và 0 CRITICAL |
| IaC và secret | Trivy Dockerfile misconfiguration 0 HIGH/CRITICAL; repository secret scan không phát hiện secret |

Result thật của fixture chứa nguyên dấu:

```text
KIỂM THỬ OCR TIẾNG VIỆT
Cộng hòa xã hội chủ nghĩa Việt Nam
Mã số thuế: 0312345678
Địa chỉ: 12 Nguyễn Trãi, Quận 1, TP. Hồ Chí Minh
Tổng tiền thanh toán: 1.250.000 đồng
```

## Dependency/security audit

- Control-plane constraints: chạy `pip-audit`; không có vulnerability được báo.
  Scan lần đầu đã phát hiện base Python 3.12.3 cũ; image được nâng lên Python
  3.12.14 Bookworm theo digest, áp dụng OS updates trong build và loại metadata
  `pip`/`setuptools`/`wheel` khỏi runtime. Trivy scan cuối báo 0 HIGH và 0
  CRITICAL cho cả OS/Python của control image.
- Worker inference-only: đã loại training dependencies cũ, nâng `gdown 5.2.2`,
  `Pillow 12.3.0`, áp dụng OS updates và gỡ pip/setuptools khỏi runtime; exact
  smoke offline vẫn pass. Trivy scan cuối báo 0 HIGH/CRITICAL ở lớp Ubuntu.
- Worker còn đúng ba HIGH, 0 CRITICAL ở `transformers 4.57.6`:
  `CVE-2026-4372`, `CVE-2026-5241`, `CVE-2026-9856`. Các fixed version do
  scanner cung cấp lần lượt là 5.3.0, 5.5.0 và 5.10.0, không tương thích constraint
  `transformers <5` của MinerU 3.4.0. Mitigation và yêu cầu release review nằm tại
  [SECURITY.md](SECURITY.md).
- Docker Scout không chạy được khi chưa có Docker ID login; không được ghi nhận
  là pass. Trivy đã được dùng làm bằng chứng image scan cục bộ; SBOM và scan image
  theo registry digest vẫn là release gate.

## Các kiểm tra chưa phải bằng chứng production

Những mục sau chưa được diễn tập đầy đủ trong phiên kiểm tra này và vẫn phải chạy
trên staging trước go-live:

- outage có kiểm soát riêng cho RabbitMQ, MinIO và PostgreSQL tại đúng transaction
  boundary;
- GPU OOM chủ động và xác minh chính xác chỉ một OOM retry;
- poison command/DLQ end-to-end;
- backup/restore PostgreSQL + MinIO theo cùng recovery point;
- lifecycle chờ đủ 7 ngày trên đồng hồ thật (configuration/idempotency đã kiểm);
- corpus production có bảng, công thức, scan xấu và DOCX/PPTX/XLSX thực tế;
- tạo/lưu SBOM, ký image và scan lại đúng registry digest sẽ deploy.

Không nên chuyển các mục này thành “pass” chỉ từ unit test. Checklist phát hành
đầy đủ ở [TESTING.md](TESTING.md); thủ tục sự cố và diễn tập ở
[RUNBOOK.md](RUNBOOK.md).

## Điều kiện trước go-live

1. Pin cả application/base image bằng digest sau image scan và review residual
   Transformers risk.
2. Chuẩn bị model volume offline, đặt `OCR_MODEL_DOWNLOAD_ENABLED=false`, giữ
   warm-up/checksum bắt buộc.
3. Dùng MinIO/PostgreSQL/RabbitMQ credentials riêng theo least privilege và TLS.
4. Chạy acceptance corpus của tổ chức, fault injection còn thiếu và restore drill.
5. Lưu OpenAPI/event/artifact contract version cùng release; consumer dedupe
   terminal event theo `event_id`.
