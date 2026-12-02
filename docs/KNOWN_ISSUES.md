# Giới hạn và vấn đề đã xác định

Snapshot bàn giao giữ nguyên hành vi engine, không bao gồm bản sửa các lỗi dưới đây.

## 1. Chữ đầu trang CV bị xám và không có trong Markdown

Điều tra ngày 03/10/2026 trên một CV một trang: ba dòng tên, chức danh và liên
hệ có nội dung text layer đúng nhưng được PP-DocLayoutV2 dự đoán `header` ngay
trước bước hậu xử lý header/footer. Điểm layout lần tái hiện là 0.8782, 0.7446,
0.8156; đây không phải confidence OCR. Hậu xử lý không đổi ba nhãn này.

`pipeline_magic_model.py` đưa header/footer/aside/page-number/page-footnote vào
`discarded_blocks`. `draw_bbox.py` tô các vùng này màu RGB [158,158,158]. Màu
xám biểu thị vùng loại khỏi phần chính, không có nghĩa là chữ không đọc được.

Formatter Markdown dùng `para_blocks`, không xuất discarded. Content-list JSON
v1 vẫn giữ `type=header`; v2 giữ `type=page_header`. Tên/liên hệ quan trọng của
CV vì thế có thể thiếu khi hệ thống chỉ dùng Markdown.

Lần tái hiện cho checksum Markdown/content-list/v2 trùng kết quả cũ. Không đưa
input CV, nội dung liên hệ, ảnh chân dung hoặc raw forensic artifacts vào bản
bàn giao; phần này chỉ ghi kết luận kỹ thuật đã khử thông tin cá nhân.

Hướng xử lý tương lai: policy xuất giữ header có chủ đích hoặc lớp export ngoài
lõi, có kiểm thử thứ tự và chống lặp. Không cần mặc định fine-tune VietOCR.

## 2. Ảnh chân dung bị nhận thành chữ

Cùng điều tra: ảnh chân dung mang nhãn layout `header_image` (0.8970), sau đó
được normalize thành `BlockType.HEADER` và đi vào nhánh text thay vì image. Crop
được đưa thực sự vào VietOCR, sinh chuỗi `3` với confidence khoảng 0.6533.
Đây là lỗi route loại vùng, khác với trường hợp chữ header được đọc đúng.

Hướng xử lý tương lai: giữ bản chất visual của header_image/footer_image,
không OCR cả vùng ảnh thành dòng chữ một cách mặc định. Cần regression với
ảnh có chữ thực trước khi đổi behavior. **Chưa áp dụng fix trong snapshot.**

## 3. Môi trường máy đích

- Gói offline nhắm Ubuntu 24.04 x86_64/Python 3.12/CUDA 13.0.
- Wheelhouse hiện tại có manylinux_2_34; Ubuntu 20.04/glibc 2.31 không tương thích.
- Python Conda không nâng glibc host. Không tự nâng glibc hệ thống.
- GPU node/driver phải thực sự khả dụng, kể cả khi terminal có lệnh nvidia-smi.
- Driver nhánh >=580 là điều kiện tối thiểu của CUDA 13.x; vẫn phải doctor/warm-up.
- RTX 3090 24 GB và soak 200 trang chưa được xác minh trên máy đích trong lần bàn giao.

## 4. Chất lượng và phạm vi input

VietOCR pretrained vẫn có sai số ở số/ký hiệu/crop khó, không đảm bảo mọi tài
liệu đúng tuyệt đối. Chế độ auto có thể lấy text layer, nên auto đọc đúng không
chứng minh recognizer OCR đọc đúng cùng vùng. Luôn thử thêm force OCR.

Office native không OCR ảnh nhúng, không chuyển LibreOffice và không tạo PDF
annotation. Ảnh nhiều frame bị từ chối. API/CLI hỗ trợ rộng hơn web PDF/DOCX.

## 5. Vận hành và bảo mật

Không xác thực/tenant ACL theo yêu cầu. Bất kỳ ai truy cập được đều có thể gọi
API và đọc kết quả. Không đưa trực tiếp ra Internet. Không có cam kết bộ parser
là sandbox an toàn cho tài liệu độc hại. Chưa thực hiện vulnerability scan mới
cho toàn bộ wheelhouse; pin phiên bản là tái lập hành vi, không chứng nhận an toàn.

Không có storage lifecycle/debug cleanup 7 ngày; đó là ý tưởng service cũ, không
được áp vào engine hiện hành. Quản trị dung lượng, log và backup ở tầng vận hành.
