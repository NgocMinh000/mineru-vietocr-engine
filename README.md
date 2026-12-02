# MinerU–VietOCR — bộ bàn giao độc lập

Ngày bàn giao: **02/12/2026**, múi giờ Asia/Saigon.

Đây là snapshot pipeline hiện có, **không phải một phiên bản nâng cấp model**.
Không Docker, không token, không fine-tune và không yêu cầu hệ thống lưu trữ ngoài.

## Bắt đầu ở đâu?

1. Đọc [hướng dẫn toàn bộ dự án](HUONG_DAN_TOAN_BO_DU_AN.md).
2. Đọc [các giới hạn/lỗi đã biết](docs/KNOWN_ISSUES.md) trước khi đánh giá kết quả.
3. Chuyển **toàn bộ thư mục này**, không chuyển `.venv` từ máy khác.
4. Kiểm tra SHA, môi trường, cài offline, rồi chạy:

```bash
cd /duong/dan/mineru-vietocr-20261202
python3 tools/verify_handoff.py
python3 tools/preflight.py
cd engine
bash bin/install.sh
bash bin/engine.sh doctor
bash bin/serve.sh --host 127.0.0.1 --port 8765
```

Web tại `http://127.0.0.1:8765/`. Chờ `/health/ready` trả 200 trước khi OCR.
Chỉ kiểm tra/cài đặt không tự khởi động web; lệnh `serve.sh` mới khởi động.

## Cấu trúc

```text
mineru-vietocr-20261202/
├── README.md                       Đọc trước
├── HUONG_DAN_TOAN_BO_DU_AN.md       Cài đặt, kiến trúc, CLI/API/web, phát triển
├── docs/                          Bàn giao và giới hạn đã biết
├── engine/                        Gói chạy offline: models, wheels, bin, config
├── source/mineru-vietocr/          Snapshot mã nguồn, tests và toàn bộ docs gốc
├── tools/                         Kiểm tra môi trường, checksum và tạo snapshot
├── verification/                  Kết quả kiểm tra bản bàn giao
├── RELEASE.json                   Phiên bản/phạm vi và trạng thái nghiệm thu
└── SHA256SUMS                     SHA-256 tất cả file bàn giao, trừ chính nó
```

`engine/` là gói server **1.0.0**, MinerU **3.4.0**, VietOCR **0.3.13**,
Torch **2.11.0+cu130**, Python **3.12**, nhắm Ubuntu **24.04 x86_64** và NVIDIA.
Không phải executable chạy trên mọi OS. Ubuntu 20.04 không tương thích wheelhouse
hiện tại; Conda Python không thay thế glibc của hệ điều hành.

Không chứa CV cá nhân, tài liệu upload, kết quả OCR thực, database job, log của
người dùng, `.venv`, secrets hoặc dataset huấn luyện. Chỉ có fixture kiểm thử mẫu.
Các thư mục `source/mineru-vietocr/service/`, `deploy/`, `docs/service/` là phần
thiết kế/triển khai cũ, **không tham gia luồng chạy mặc định**. Xem
[phạm vi và cách chuyển giao](docs/HANDOFF.md).

Giữ nguyên `engine/LICENSE.md`, `engine/THIRD_PARTY_NOTICES.md` và các giấy phép
trong source/wheel; kiểm tra điều kiện phân phối model khi chia sẻ tiếp.
