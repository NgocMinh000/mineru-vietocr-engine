# Web kiểm thử MinerU · VietOCR

Giao diện local để upload PDF/DOCX, xem kết quả tiếng Việt, content-list JSON,
file PDF gốc, nhật ký và tải artifact. Không yêu cầu Docker hay dịch vụ bên ngoài.

## Đối chiếu hai cột

- Trái: toàn bộ các trang PDF gốc cuộn liên tục, chọn trang, zoom 150%/200%.
  Ảnh trang chỉ được tải khi gần vùng đang xem; không chia nhỏ công việc OCR.
- Phải: cùng tài liệu với vùng khoanh **do chính MinerU vẽ**. Chọn **Layout**
  để xem khối nội dung và thứ tự đọc, hoặc **Span** để xem vùng chữ chi tiết.
  Hai khung cuộn riêng, có tùy chọn đồng bộ và tải PDF đã khoanh vùng.
- Kết quả Markdown/JSON toàn tài liệu nằm bên dưới. Mục thu gọn bổ sung lưu
  đúng ảnh dòng chữ đầu vào recognizer VietOCR, không phải crop suy đoán từ bbox.
- DOCX vẫn xử lý Office native, **không có layout/span theo trang** và không
  chuyển DOCX sang PDF. Bên trái dựng DOCX trong iframe sandbox để đọc cuộn,
  gồm bố cục, bảng và ảnh mà thư viện hỗ trợ; không đảm bảo giống Word từng pixel.
  DOCX quá 32 MiB nén / 64 MiB giải nén dùng preview văn bản dự phòng (tối đa
  1 triệu ký tự); nội dung OCR đầy đủ vẫn nằm trong artifact của engine.
- Preview DOCX không gọi mạng, không thực thi altChunk HTML, vô hiệu liên kết
  tài liệu; thư viện được pin và lưu trong `static/vendor/` kèm license.
- Phiên cũ chưa lưu layout/span phải upload/xử lý lại. Không tạo khung giả cho
  các phiên thiếu dữ liệu. PDF auto có text layer vẫn có layout/span dù không
  gọi VietOCR và do đó không có ảnh crop recognizer.

Server mới dùng `mineru_vietocr_engine/runtime.py` bật `f_draw_layout_bbox`/
`f_draw_span_bbox` khi inspection=true, sao chép layout/span và ghi crop bằng
CropRecorder trong `engine_runner.py`. Không sửa `mineru/`.
Office native chủ động tắt hai cờ này trong MinerU; web giữ nguyên hành vi đó.
`preview_runner.py` render PDF bằng Poppler nếu có, hoặc PDFium có sẵn trong
bundle; mỗi lần render được cô lập trong subprocess với timeout 30 giây.

Mỗi job có thư mục `inspection/` riêng: `layout.pdf`, `span.pdf`, `index.json`
và các `crop-*.png`. Crop giới hạn 1.000 ảnh / 64 MiB, crop vượt 8 MP được bỏ
qua; giới hạn chỉ áp dụng bản ghi chẩn đoán, không thay đổi đầu vào OCR. Crop
theo thứ tự gọi recognizer, không có ánh xạ số trang và có thể lặp do bảng.
`preview/` chứa cache ảnh xem trước; inspection thuộc manifest/checksum của server
mới, preview không thuộc manifest. PDF gốc giữ nguyên, không ghi đè.

## Chạy

Engine bundle phải được giải nén và đã chạy `bin/install.sh`.
Từ thư mục source `mineru-vietocr`:

```bash
bash web_demo/run.sh
```

Mở **http://localhost:8765**, không token/không đăng nhập.
Mặc định dùng bundle mới nằm cạnh source:
`../outputs/mineru-vietocr-server-1.0.0-ubuntu24.04-x86_64-cu130`.
Trên máy khác, đặt đường dẫn tương ứng:

```bash
OCR_ENGINE_BUNDLE=/opt/mineru-vietocr-engine \
OCR_ENGINE_DATA=/data/ocr-tests \
bash web_demo/run.sh
```

`OCR_WEB_PORT` đổi port mặc định 8765. Bind cố định 127.0.0.1; đây là công cụ
thử nghiệm local một người dùng, chưa có tài khoản hoặc cơ chế public Internet.
Từ máy khác có thể dùng SSH tunnel `ssh -L 8765:127.0.0.1:8765 user@server`.

## Hành vi

- PDF: chọn `auto` (text layer hoặc OCR) hoặc `ocr` (ép nhận dạng).
- DOCX: dùng `office_native` của MinerU; không OCR riêng ảnh nhúng trong Word.
- Tiếng Việt, table/formula, processing window 16 và VietOCR batch 16 giữ
  theo engine đã đóng gói. Một job là một document.
- Một GPU worker thường trực, giữ model giữa các job, xử lý tuần tự document.
  Gọi Python `do_parse`; không chia page job hay sửa lõi MinerU.
- Tối đa250MiB/file,200trang/PDF,32job pending,4upload đồng thời,60phút/job.
- Kết quả hiển thị dưới dạng văn bản Markdown để kiểm tra dấu chính xác;
  HTML từ tài liệu không được thực thi. Tab JSON giữ cấu trúc MinerU.
- Lịch sử/file/artifact/log trong `OCR_ENGINE_DATA` (mặc định `../outputs/ocr-engine-data`).
  Đây là dữ liệu engine local, không tích hợp kho lưu trữ bên ngoài.
- Job/queue tồn tại qua API restart; worker chết được retry một lần.
- Check GPU/models/checksum và warmup5/5dòng khi khởi động. Nếu chưa sẵn sàng,
  giao diện hiển thị lỗi và khóa việc nhận job mới. Khởi động lại sau khi sửa lỗi.

## Chuyển máy

Web đã nằm trong bundle server mới, không cần copy riêng `web_demo/`.
Sau install, dùng `bin/serve.sh`. Xem [hướng dẫn server](../docs/ENGINE_SERVER.md).
`app.py`/`smoke_web_demo.py` giữ lại để regression legacy local, không phải
entrypoint triển khai production mới; server mới là `mineru_vietocr_engine.serve`.

Kiểm thử API: `PYTHONPATH=. python -m pytest tests/test_web_demo.py`.

Kiểm thử GPU + preview với fixture đã có:
`python scripts/smoke_web_demo.py --reuse-existing`.
Kiểm tra Markdown/crop 5/5 dòng tiếng Việt, PDF gốc, cả hai bản layout/span,
và DOCX native. Test web + portable đã đạt 14 tests ngày 2026-09-30;
PDF scan ba trang đã kiểm tra cuộn tới trang cuối trên trình duyệt.
