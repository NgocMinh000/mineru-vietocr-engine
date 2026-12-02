# Kiểm thử và tiêu chí tích hợp

## Test nhanh không cần hạ tầng

```bash
cd mineru-vietocr
ruff check --no-cache service/src service/tests
PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q service/tests
bandit -q -r service/src
pip-audit -r service/constraints.txt --progress-spinner off
python scripts/verify_package.py
```

Unit/contract test bao phủ auth, trusted host, body/message limit, idempotency,
status/cancel, retry classification, ACK ordering, TXT NFC, image/OOXML guards,
checkpoint atomic replace, manifest và cache fallback.

## OCR smoke qua service wrapper

```bash
ocr-service-smoke \
  --image examples/mineru_vi_test.png \
  --expected examples/expected/mineru_vi_test.md
```

Gate bắt buộc: exact 5/5 dòng, UTF‑8 NFC, không `�`/`□`.

## Compose integration

```bash
cd deploy
cp .env.example .env
# Điền secret
docker compose --env-file .env config --quiet
docker compose --env-file .env up --build -d
docker compose --env-file .env ps
```

Khi worker healthy:

```bash
export RUN_OCR_COMPOSE_INTEGRATION=1
export OCR_INTERNAL_TOKEN='<giống deploy/.env>'
export MINIO_ROOT_USER='<giống deploy/.env>'
export MINIO_ROOT_PASSWORD='<giống deploy/.env>'
export OCR_TEST_DATABASE_URL='postgresql://ocr:<password>@127.0.0.1:5432/ocr'
pytest -q service/tests/integration/test_compose_smoke.py
```

Test thực hiện source upload → API → PostgreSQL outbox → RabbitMQ → GPU worker →
MinIO → completed event, sau đó so Markdown exact và kiểm terminal outbox đã
publish.

## Ma trận nghiệm thu OCR

| Case | Expected processor/method | Gate |
|---|---|---|
| PNG/JPEG tiếng Việt | `mineru_pipeline/ocr` | Đúng dấu, NFC |
| PDF scan `auto` | MinerU quyết định | Có Markdown/content list |
| PDF scan force `ocr` | `mineru_pipeline/ocr` | Toàn document, đúng page order |
| PDF có text layer | `mineru_pipeline/auto` | Không mất text/table/formula |
| DOCX/PPTX/XLSX | `office_native` | Có content list, page count suy ra |
| TXT UTF‑8/BOM | `text_passthrough/null` | LF + NFC |
| Table/formula | MinerU pipeline | Cấu trúc/reference còn nguyên |
| PDF 200 trang, window 16 | MinerU pipeline | Không OOM trên RTX 4060 8 GB |

Các input boundary phải fail đúng code: 201 trang, >250 MiB, >80 MP, multi-frame,
legacy Office, invalid UTF‑8, corrupt PDF/ZIP, zip-bomb và source ETag đổi.

## Reliability/fault injection

Trước production cần chạy trên stack thật:

1. Gửi duplicate command cùng `job_id`: không có attempt/artifact mới.
2. Restart API sau POST: job vẫn tồn tại.
3. Kill worker giữa OCR: lease hết hạn, retry command được tạo.
4. Dừng RabbitMQ lúc dispatcher publish: outbox chưa được đánh dấu thành công.
5. Dừng MinIO lúc upload: command không ACK trước state retry/failed.
6. Dừng PostgreSQL trước completion commit: message không được ACK.
7. Đổi source không versioning sau POST: `SOURCE_CHANGED`.
8. Gây OOM có kiểm soát: restart worker, chỉ một OOM retry.
9. Đưa poison command >16 KiB/schema sai: vào DLQ.
10. Xác nhận lifecycle debug xóa object quá hạn và không xóa final.

## Performance/soak

- Một worker process, prefetch 1, window 16, VietOCR batch 16.
- Ghi duration, pages/document, pages/second, peak GPU allocated/reserved và
  artifact bytes.
- Soak ít nhất một tài liệu 200 trang; theo dõi RAM/disk temp ngoài VRAM.
- V1 chưa có SLA cứng; lưu baseline theo loại tài liệu trước khi đặt alert/SLO.

Baseline đã đo ngày 2026-09-14 trên RTX 4060 Laptop 8 GB với một PDF tổng hợp
200 trang lặp lại fixture tiếng Việt:

| Thuộc tính | Kết quả |
|---|---:|
| Attempt | 1 |
| Duration manifest | 93,109 giây |
| Artifact bytes | 3.996.918 |
| GPU memory quan sát qua `nvidia-smi` | khoảng 2,17–2,19 GiB |
| Page index | đúng dãy 0..199 |
| Dòng tiêu đề exact | 200/200 |
| Unicode/checksum | NFC, không replacement glyph, mọi SHA‑256 đúng |

Đây là baseline tổng hợp có nội dung đồng nhất, không đại diện latency của tài
liệu production nhiều bảng/công thức/ảnh. Cần lập corpus theo domain trước khi
đặt SLA.

Fault injection cùng tài liệu đã xác minh: kill worker ở attempt 1 tạo
`WORKER_LEASE_EXPIRED`, dispatcher đưa job sang retry, attempt 2 hoàn tất trong
88,09 giây; lịch sử attempt là `retrying → completed` và chỉ có một manifest
terminal.

## Release gate

- [ ] Unit/contract/root tests xanh, integration GPU xanh.
- [ ] Smoke exact 5/5 và acceptance corpus không regression đã chấp thuận.
- [ ] Compose config và worker healthcheck xanh.
- [ ] Bandit sạch; control dependency audit sạch; residual worker advisories và
  image scan được security/release owner review.
- [ ] Hai wheel build được và chứa VietOCR configs + migration.
- [ ] `PACKAGE_MANIFEST.sha256` mới và verifier pass.
- [ ] OpenAPI/message/manifest/error docs khớp runtime.
- [ ] Model/config checksum đúng; production không download Internet.
- [ ] Backup/restore, DLQ và lease recovery được diễn tập.

Kết quả thực tế và phần chưa diễn tập được ghi trung thực trong
[VALIDATION_REPORT.md](VALIDATION_REPORT.md).
