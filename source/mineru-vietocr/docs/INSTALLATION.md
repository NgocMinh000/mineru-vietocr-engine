# Cài đặt MinerU VietOCR

## 1. Yêu cầu

- Linux hoặc WSL2.
- Python `>=3.10,<3.14`; bản đóng gói đã kiểm thử với Python 3.12.3.
- Ít nhất 8 GB RAM. GPU NVIDIA được khuyến nghị; smoke/benchmark đã chạy trên
  RTX 4060 Laptop 8 GB.
- Internet ở lần đầu để cài dependency và tải model, trừ khi model đã được
  chuẩn bị offline.

Checkpoint và virtual environment không nằm trong gói để tránh artifact lớn,
khó kiểm soát provenance và phụ thuộc máy.

## 2. Tạo môi trường

Distribution này vẫn mang tên Python package upstream là `mineru`. Vì vậy hãy
cài trong virtual environment riêng; cài chồng lên một môi trường đã có MinerU
khác có thể thay thế code/entry point của bản đó.

```bash
cd /duong-dan/toi/mineru-vietocr
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -e '.[vietocr]'
```

Lệnh trên cài MinerU pipeline và pin `vietocr==0.3.13`. Nếu cần CUDA, nên cài
wheel PyTorch phù hợp driver/CUDA của máy trước, rồi mới cài gói. Kiểm tra:

VietOCR 0.3.13 pin `Pillow==10.2.0`; distribution này nới minimum metadata của
MinerU để resolver tạo được môi trường nhất quán và đã smoke-test đúng 5/5 dòng
với tổ hợp đó. Không tự nâng riêng Pillow trong production nếu chưa chạy lại
toàn bộ smoke/acceptance.

```bash
python - <<'PY'
import torch
import vietocr
import mineru

print("MinerU:", mineru.__file__)
print("VietOCR:", vietocr.__file__)
print("Torch:", torch.__version__)
print("CUDA available:", torch.cuda.is_available())
PY
```

## 3. Chuẩn bị checkpoint VietOCR

Lần đầu, VietOCR có thể tự tải checkpoint upstream vào thư mục tạm. Production
nên lưu model ở đường dẫn cố định:

```bash
mkdir -p models/vietocr
curl -L \
  https://vocr.vn/data/vietocr/vgg_transformer.pth \
  -o models/vietocr/vgg_transformer.pth
sha256sum models/vietocr/vgg_transformer.pth
```

SHA-256 của checkpoint đã benchmark:

```text
380512193a8b6cbf6fad80deacdc9b6939d10d473d199892fc6408d13775ea59
```

Chỉ định checkpoint:

```bash
export MINERU_VIETOCR_WEIGHTS="$PWD/models/vietocr/vgg_transformer.pth"
```

Seq2Seq nhẹ và nhanh hơn có checksum:

```text
0921503a41375a0584268e23ef3d414ea478a8fe8777865c7745d38f2d0bc5db
```

## 4. Smoke test

```bash
mineru \
  -p examples/mineru_vi_test.png \
  -o outputs/smoke \
  -b pipeline -m ocr -l vi
```

Đối chiếu kết quả:

```bash
diff -u \
  examples/expected/mineru_vi_test.md \
  outputs/smoke/mineru_vi_test/ocr/mineru_vi_test.md
```

Không có output từ `diff` nghĩa là khớp chính xác.

## 5. Cài offline

Máy offline phải có sẵn:

1. Wheel/dependency của `.[vietocr]` và PyTorch phù hợp.
2. Model MinerU pipeline trong cache hoặc `models-dir` của `mineru.json`.
3. Checkpoint VietOCR local và `MINERU_VIETOCR_WEIGHTS` trỏ đúng file.

Hai config kiến trúc/vocab VietOCR đã được bundle trong
`mineru/model/ocr/resources/`, nên không cần tải config từ `vocr.vn`.

## 6. Gỡ hoặc rollback

Không cần xóa gói. Dùng Paddle recognizer cũ bằng ngôn ngữ cũ hoặc:

```bash
export MINERU_OCR_RECOGNIZER=paddle
mineru -p input.pdf -o outputs/paddle -b pipeline -m ocr -l ch
```

Lưu ý: `-l vi` luôn chọn VietOCR theo thiết kế.

Nếu cần quay về một distribution MinerU khác, deactivate/xóa virtual environment
của bản này và kích hoạt môi trường cũ; không nên cài hai distribution `mineru`
khác nhau trong cùng một environment.
