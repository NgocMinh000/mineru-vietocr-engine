# Kiểm thử và nghiệm thu

## 1. Kiểm tra gói

```bash
python scripts/verify_package.py
```

Verifier kiểm tra file bắt buộc, file/cache cấm, config VietOCR, public language
`vi` và checksum trong `PACKAGE_MANIFEST.sha256`.

## 2. Unit test

```bash
python -m pytest -q tests
```

Test adapter bao phủ:

- Batch/order.
- Chuyển BGR và grayscale sang RGB.
- Chuẩn hóa score vượt range/NaN.
- Beam-search single-image contract.
- Public language `vi`.
- Metric CER/digit-line cơ bản.

Test lớp dịch vụ:

```bash
python -m pytest -q service/tests
```

Bao phủ API auth/idempotency/body limit, contracts, retry/ACK ordering, Redis
fallback, TXT NFC, image limits, OOXML zip-bomb/path traversal, model checksum
atomic replace và artifact manifest.

## 3. Smoke end-to-end

```bash
python scripts/smoke_test.py --output-dir outputs/package-smoke
```

Script chạy chính source trong gói với `-l vi`, đọc Markdown UTF-8/NFC và so
khớp byte-level normalized với `examples/expected/mineru_vi_test.md`.

Expected:

```text
KIỂM THỬ OCR TIẾNG VIỆT

Cộng hòa xã hội chủ nghĩa Việt Nam

Mã số thuế: 0312345678

Địa chỉ: 12 Nguyễn Trãi, Quận 1, TP. Hồ Chí Minh

Tổng tiền thanh toán: 1.250.000 đồng
```

## 4. Benchmark

Aggregate kết quả đã đo được lưu trong `benchmarks/*.json`. Dataset/crop không
được bundle; benchmark mới phải truyền manifest:

```bash
python scripts/benchmark_vietocr.py \
  --manifest /data/evaluation/test.tsv \
  --output-dir benchmarks/runs/test-v1
```

Không so sánh bằng ảnh visualization. Dùng raw OCR text, Unicode NFC và cùng
manifest/checkpoint cho mọi engine.

## 5. Checklist release

- [ ] `verify_package.py` qua.
- [ ] Wheel/sdist build thành công.
- [ ] Wheel chứa hai config VietOCR bundle.
- [ ] Unit test qua trong môi trường package.
- [ ] Smoke end-to-end khớp 5/5 dòng.
- [ ] Không có `.venv`, weights, dataset, cache, output hoặc bytecode trong gói.
- [ ] `PACKAGE_MANIFEST.sha256` được tạo lại sau thay đổi cuối.
- [ ] Checkpoint production có checksum và đường dẫn cố định.
- [ ] `bandit` không còn finding chưa review và `pip-audit` control lock sạch.
- [ ] `docker compose config` qua; integration Compose/GPU qua trên host có daemon.
- [ ] Đã xem xét digit-line regression trước khi promote.
