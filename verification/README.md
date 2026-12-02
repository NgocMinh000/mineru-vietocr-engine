# Kiểm tra bản bàn giao 02/12/2026

## Đã chạy mới

- Kiểm tra 175 mục SHA trong runtime release gốc trước và sau copy.
- Đối chiếu 260 file runtime trong wheel MinerU với source: không khác byte.
- Copy 176 file runtime (gồm manifest SHA) và 379 file source, không hardlink.
- 31 unit/contract/regression tests **passed**, 1 cảnh báo deprecation
  Starlette TestClient/httpx; không đổi dependency chỉ để dập cảnh báo.
- Test chạy trên source **trong folder bàn giao**, bằng dev venv hiện có.
  Runtime venv không chứa pytest, đúng với phạm vi chỉ phục vụ inference.
- `preflight.py` pass trên môi trường phát triển Ubuntu 24.04.4 x86_64,
  glibc 2.39, Python 3.12.3, driver 621.01, RTX 4060 Laptop 8 GB.
- Doctor dùng dependency của runtime đã cài và assets **trong folder bàn giao**:
  model/checkpoint hash/CUDA pass. Chưa tạo `.venv` trong folder bàn giao.
- Kiểm tra manifest toàn bộ gói bằng `tools/verify_handoff.py` ở bước finalize.

## Không tuyên bố đã chạy mới

- Chưa fresh-install toàn bộ wheelhouse trong một venv mới ở lần bàn giao này.
- Chưa chạy lại GPU OCR fixture hoặc web/browser acceptance; không bật web.
- Chưa thử GPU RTX 3090 24 GB trên server đích, chưa soak 200 trang.
- Chưa benchmark lại datasets và chưa vulnerability scan wheelhouse mới.
- Chưa sửa behavior header/header_image hoặc bất kỳ thuật toán OCR nào.

Kết quả GPU fixture/warm-up 5/5 trước đây có trong
`../engine/docs/VALIDATION.md`, không được coi là kết quả chạy mới ở đây.

## File bằng chứng

- `package_report.json`: kiểm tra source/runtime và phạm vi copy.
- `unit-tests.json`, `unit-tests.txt`: phạm vi/lệnh test và log pytest.
- `preflight.json`: thông tin môi trường phát triển đã kiểm tra.
- `doctor.json`: model/assets/CUDA check, ghi rõ không phải target fresh install.
- `handoff-checks.json`: shell syntax, tài liệu, hygiene và tests của công cụ SHA.

Các log test là log tổng hợp kỹ thuật, không có nội dung OCR tài liệu người dùng.
