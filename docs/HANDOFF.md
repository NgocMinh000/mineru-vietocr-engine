# Phạm vi bàn giao và kiểm tra toàn vẹn

## Những gì có trong folder

- `engine/`: bản sao độc lập (không hardlink) của runtime server 1.0.0 hiện có;
  chứa models/wheels/config/examples/docs và scripts offline.
- `source/mineru-vietocr/`: snapshot source hiện tại, không sửa code OCR.
- README/hướng dẫn tiếng Việt/known issues và công cụ kiểm tra mới.
- `verification/`: report đối chiếu wheel-source, kiểm tra package và unit tests.
- `SHA256SUMS`: inventory mọi file bàn giao tĩnh; không gồm chính file checksum.

Không có `.venv`, `.git`, caches, bytecode, OCR job data, database SQLite,
worker logs, source upload, CV cá nhân, forensic CV output, training datasets
hoặc checkpoint fine-tune. Không có Docker daemon/image. Các file `.env.example`
trong source là template, không phải secret thật. Source legacy service được
giữ riêng trong snapshot để đọc, không được cài hoặc khởi động khi chạy engine.

## Xác minh trên máy nhận

```bash
cd /path/to/mineru-vietocr-20261202
python3 tools/verify_handoff.py
python3 tools/preflight.py
cd engine
bash bin/verify.sh
```

Verifier toàn bộ yêu cầu đúng danh sách file tĩnh và checksum. **Chạy trước cài**:
sau khi tạo `.venv`/engine-data sẽ có file vận hành mới. Verifier mặc định bỏ qua
hai thư mục runtime đó, nhưng không bỏ qua thay đổi các file release. Report
ngoài gói không thay thế kiểm tra checksum. SHA không phải chữ ký số; chỉ tin
checksum khi nhận cùng nguồn đã xác minh.

Khi chuyển qua Windows/SMB, không sửa newline shell script. Dùng `bash bin/...`
nếu execute bit mất; line ending CRLF vẫn cần sửa ở quy trình transfer/build,
không sửa tùy tiện rồi giữ nguyên manifest cũ. Không cài trên SMB/NFS nếu data
SQLite nằm ở đó; copy bundle sang local disk Ubuntu trước.

## Gói là độc lập đến mức nào?

Models và Python wheels nằm trong folder, không phụ thuộc absolute path của máy
phát triển. Sau khi copy phải tạo venv tại máy đích. OS, Python 3.12, NVIDIA
driver, GPU allocation và Linux libraries vẫn phải do máy đích chuẩn bị. Không
cam kết chạy trực tiếp trên Ubuntu 20.04 hoặc Windows chỉ bằng đổi tên folder.

Không đổi các file engine release trong lần đóng gói; `engine/SHA256SUMS` gốc
vẫn được kiểm tra. Source modules được đối chiếu byte-for-byte với wheel MinerU.
`tools/build_handoff.py` phục vụ tạo lại phần engine/source trong một folder
template mới với README/docs/tools đã chuẩn bị; không tái build dependency/model.

Ví dụ tạo bản snapshot khác (folder đích template mới, chưa có engine/source):

```bash
python3 tools/build_handoff.py \
  --source /path/to/mineru-vietocr \
  --runtime /path/to/existing-offline-runtime \
  --output /path/to/new-handoff-template
```

Sau đó chạy tests ở source đã copy, bổ sung kết quả verification, và dùng
`python3 tools/build_handoff.py --finalize /path/to/new-handoff-template`
để tạo lại RELEASE/SHA. Chế độ finalize không kiểm thử GPU hoặc cài package;
nó chỉ hoàn tất inventory/checksum và kiểm tra cấu trúc. Không gọi finalize để
hợp thức hóa file không rõ nguồn; phải review và test trước.

## Trạng thái nghiệm thu

`verification/package_report.json`: kiểm tra bundle gốc, đối chiếu source/wheel,
file bị loại và wheel glibc floor. `verification/unit-tests.txt`: log unit tests
mới. `verification/doctor.json`: kiểm tra asset/GPU bằng environment phát triển
hiện có, **không phải fresh install trên RTX 3090**.

Kết quả GPU fixture lịch sử giữ trong `engine/docs/VALIDATION.md`, được ghi rõ
ngày và phần cứng. Chưa chạy lại benchmark/soak RTX 3090 trong lần bàn giao.
Thư mục bàn giao không tự chạy service hoặc cài gì lên máy phát triển.
