# Smoke-test fixture

`mineru_vi_test.png` là ảnh kiểm thử nhỏ có chữ, dấu và số tiếng Việt. Kết quả
chuẩn để kiểm tra raw OCR text nằm trong `expected/mineru_vi_test.md`; content
list chuẩn nằm cạnh file Markdown.

Chạy từ thư mục gốc package:

```bash
python scripts/smoke_test.py --output-dir outputs/package-smoke
```

Script so sánh Unicode NFC và báo lỗi nếu output chứa ký tự thay thế `�` hoặc ô
vuông `□`. Ảnh visualization chỉ dùng để xem bố cục, không dùng làm ground truth
cho độ đúng ký tự.
