# Hướng dẫn toàn bộ dự án MinerU–VietOCR

Tài liệu bàn giao ngày 02/12/2026. Các đường dẫn dưới đây tương đối với thư mục
bàn giao; thay đường dẫn ví dụ bằng đường dẫn thật trên máy của bạn.

## 1. Mục tiêu, phạm vi và quyết định đã khóa

Pipeline phân tích tài liệu của MinerU kết hợp recognizer pretrained VietOCR
VGG Transformer để nhận dạng dấu tiếng Việt. Không fine-tune. VietOCR nhận ảnh
dòng chữ, **không thay thế layout model, text detector hay toàn bộ MinerU**.

- Nhận nguyên document, gọi `do_parse` một lần; MinerU tự xử lý window, batch,
  thứ tự trang, bảng, công thức và formatter. Không có page queue bên ngoài.
- `backend=pipeline`, `lang=vi`, table/formula bật; PDF mặc định `auto`, cho phép `ocr`.
- Hai cách dùng: CLI một file hoặc server thường trực có API và web demo.
- Không PostgreSQL/MinIO/Redis/RabbitMQ/embedding, không URL download do caller cung cấp.
- Không token/đăng nhập. Chỉ vận hành localhost hoặc mạng nội bộ được kiểm soát.
- SQLite và local disk của server chỉ phục vụ hàng đợi, phục hồi, upload và kết
  quả tạm vận hành. Caller tự tích hợp lưu trữ/lifecycle về sau.
- Không chuyển DOCX sang PDF; DOCX native không có layout/span/crop như PDF.

## 2. Nội dung bàn giao và nguồn chuẩn

`engine/` dùng để **chạy**. Có checkpoint, model MinerU, wheelhouse offline,
constraints, installer, launcher, cấu hình systemd mẫu, fixture và Python client.
Không chứa Python interpreter/driver/OS libraries/venv.

`source/mineru-vietocr/` dùng để **đọc, sửa và kiểm thử**. Giữ toàn bộ `mineru/`
vì có phụ thuộc chéo, kể cả các module không được dùng trong route production.
Giữ tests, scripts, tài liệu và phần service cũ để không mất lịch sử thiết kế.
Không chạy Docker Compose hoặc yêu cầu token theo tài liệu service cũ.

Tài liệu bàn giao này và `engine/docs/` mô tả route hiện hành. `source/.../docs/`
chứa thêm benchmark/nghiên cứu và lịch sử; hướng dẫn tải model online hoặc
`pip install -e '.[vietocr]'` trong docs cũ không thay thế installer offline.

## 3. Kiến trúc xử lý

```text
CLI: local file → validate/snapshot → do_parse → MinerU → final artifacts

Server:
Caller/Web → FastAPI → SQLite/local document FIFO
                        ↓
                một GPU worker thường trực
                        ↓
             runtime.py → do_parse(whole document)
                        ↓
       MinerU layout → detector/crop → VietOCR → formatter
                        ↓
             atomic local result + manifest
                        ↓
          API trạng thái/kết quả → caller xử lý tiếp
```

API không tải model Torch trong process nhận HTTP. GPU worker giữ model giữa các
job, xử lý serial document. Cách chia vai API/worker chỉ tham khảo kiến trúc
serving; **không dùng vLLM, PagedAttention hoặc OpenAI chat-completions runtime**.

Trong `auto`, PDF có text layer có thể lấy chữ trực tiếp, không nhận dạng lại
từng dòng bằng VietOCR. Ảnh luôn OCR. Ép PDF `ocr` để kiểm tra recognizer thực.
Các vùng không có text hợp lệ vẫn có thể kích hoạt OCR fallback trong nhánh auto.

## 4. Bản đồ mã nguồn

Các đường dẫn sau nằm trong `source/mineru-vietocr/`:

| Đường dẫn | Vai trò |
|---|---|
| `mineru_vietocr_engine/cli.py` | CLI, kiểm tra input/model, cấu hình offline, artifact/manifest |
| `mineru_vietocr_engine/runtime.py` | Document runtime tái sử dụng model, inspection, output atomic |
| `mineru_vietocr_engine/server.py` | HTTP upload/status/result/artifacts và web |
| `mineru_vietocr_engine/serve.py` | Entrypoint server/supervisor |
| `mineru_vietocr_engine/worker.py` | GPU process, warm-up, job processing/heartbeat |
| `mineru_vietocr_engine/store.py` | SQLite, idempotency, state/claim/recovery |
| `mineru_vietocr_engine/settings.py` | Cấu hình server từ môi trường |
| `mineru/cli/common.py` | `do_parse`, routing và xuất kết quả MinerU |
| `mineru/backend/pipeline/pipeline_analyze.py` | Window/batch và phân tích document |
| `mineru/backend/pipeline/model_init.py` | Tạo detector và inject VietOCR khi `vi` |
| `mineru/model/ocr/vietocr_recognizer.py` | Adapter recognizer: ảnh RGB, batch, NFC, score |
| `mineru/model/ocr/pytorch_paddle.py` | Detector/crop, sử dụng recognizer được inject |
| `mineru/model/utils/tools/infer/predict_system.py` | Callable contract nhận recognizer ngoài |
| `mineru/utils/ocr_language.py` | Ngôn ngữ `vi` và lựa chọn OCR backend |
| `mineru/model/layout/pp_doclayoutv2.py` | Dự đoán layout và hậu xử lý nhãn |
| `mineru/backend/pipeline/pipeline_magic_model.py` | Ánh xạ layout, ghép spans, discarded blocks |
| `mineru/backend/pipeline/pipeline_middle_json_mkcontent.py` | Markdown/content-list formatter |
| `mineru/utils/draw_bbox.py` | Vẽ layout/span; xám là discarded, không phải confidence |
| `web_demo/static/` | UI dùng chung; PDF đối chiếu hai bên và OCR bên dưới |
| `web_demo/engine_runner.py` | Instrumentation của web demo standalone cũ |
| `tests/` | Unit/regression/contract tests |

Hợp đồng recognizer: sequence ảnh → `(list[(text, score)], elapsed_seconds)`;
phải giữ số lượng và thứ tự crop. Không tự sửa dấu bằng heuristic. Checkpoint
production không nhận từ HTTP caller. Những module Office/VLM có trong source
không đồng nghĩa tất cả các backend đó có model/dependency trong gói offline.

## 5. Môi trường và kiểm tra trước cài

Mục tiêu gói: Ubuntu 24.04 x86_64, Python 3.12, NVIDIA GPU. RTX 3090 24 GB là
cấu hình dự kiến; kiểm thử GPU lịch sử dùng RTX 4060 Laptop 8 GB.

Torch 2.11.0+cu130 và torchvision 0.26.0+cu130 được khóa trong bundle. CUDA 13.x
cần driver NVIDIA tối thiểu nhánh 580 theo [NVIDIA compatibility](https://docs.nvidia.com/deploy/cuda-compatibility/latest/minor-version-compatibility.html).
Đây là điều kiện tối thiểu, không thay thế kiểm tra Torch, doctor và warm-up.
Không cần cài CUDA toolkit riêng để chạy các wheel có runtime đi kèm.

Wheelhouse có `cryptography-50.0.1-...-manylinux_2_34_x86_64.whl`, yêu cầu glibc
ít nhất 2.34 theo [chuẩn manylinux](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/#manylinux).
Ubuntu 20.04 với glibc 2.31 không dùng trực tiếp gói này; cài Conda Python 3.12
không giải quyết glibc. Không tự nâng glibc hệ thống hoặc đổi driver trên server dùng chung.
Muốn hỗ trợ Ubuntu 20.04 phải build/kiểm thử wheelhouse khác theo OS/driver thật.

```bash
cat /etc/os-release
uname -m
ldd --version | head -n 1
python3.12 --version
nvidia-smi
python3 tools/preflight.py
```

`preflight.py` chỉ đọc môi trường, không cài gì và không chạy OCR. Trên máy CPU
hoặc login node không có GPU, bước này sẽ fail có chủ đích. Cần khoảng 25 GiB
trống cho cài đặt và thử nghiệm, cộng dung lượng input/results thực tế.

### Cụm Slurm

Nếu `nvidia-smi` lỗi và `lspci -nn -d 10de:` không có output, chưa thể kết luận
driver cần cài lại. Có thể đang ở node không có GPU hoặc chưa được cấp tài nguyên.

```bash
sinfo -N -o "%20N %20P %35G %10t"
```

Hỏi quản trị viên partition/account/GRES đúng. Ví dụ **phải thay placeholders**:

```bash
srun --partition=TEN_PARTITION --gres=gpu:1 --time=01:00:00 --pty bash
hostname
cat /etc/os-release
nvidia-smi
```

Không giả định compute node có cùng OS, driver hoặc mount path với login node.
Thời gian allocation hết sẽ dừng web/job. Kiểm tra trên chính compute node rồi
mới cài và chạy. SSH tunnel tới web compute node có thể cần jump host theo cấu hình cụm.

## 6. Cài offline ở đường dẫn cuối cùng

Chuyển nguyên thư mục bàn giao, giữ quyền file nếu có thể. Không copy `.venv`.

```bash
cd /duong/dan/mineru-vietocr-20261202
python3 tools/verify_handoff.py
python3 tools/preflight.py
cd engine
bash bin/verify.sh
bash bin/install.sh
bash bin/engine.sh doctor
```

Installer dùng `--no-index` và wheel trong `engine/wheels/`, từ chối ghi đè venv
đã tồn tại. Không tự cài driver/Python/apt package. Trên Ubuntu 24.04, nếu được
quản trị viên cho phép và có apt network, OS prerequisites có thể chuẩn bị bằng:

```bash
sudo apt install python3.12 python3.12-venv libgl1 libglib2.0-0
```

`poppler-utils` tùy chọn cho PDF preview; có PDFium fallback. Môi trường không
có mạng cần chuẩn bị các OS packages riêng. Model-init/download không cần chạy.
VietOCR có legacy dependency pin; installer cố ý cài VietOCR `--no-deps` sau
các dependency đã khóa. Không tự `pip install -U` hoặc để resolver thay Pillow.
Đây không phải cam kết bộ dependency không có lỗ hổng mới; phải rà soát lại trước production.

Nếu `.venv` cũ tồn tại, không xóa bừa; xác nhận đường dẫn và di chuyển/backup
riêng trước khi cài lại. Đổi vị trí engine sau cài đặt cần tạo lại venv do shebang
có absolute path. Không sửa SHA256SUMS để bỏ qua file bị thay đổi.

## 7. Chạy một file bằng CLI

Từ `engine/` sau khi cài:

```bash
bash bin/engine.sh run --input /data/input.pdf --output /data/result-auto --parse-method auto
bash bin/engine.sh run --input /data/input.pdf --output /data/result-ocr --parse-method ocr --debug
bash bin/engine.sh run --input /data/input.docx --output /data/result-docx
```

Mỗi `--output` phải là thư mục mới, chưa tồn tại. Không chạy CLI OCR đồng thời
với resident server trên cùng GPU. CLI khởi tạo process/model cho mỗi lần gọi;
server phù hợp nếu nhận nhiều tài liệu liên tiếp.

Output cơ bản: `document.md`, `content_list.json`, `content_list_v2.json` nếu
processor tạo, `images/` nếu có, `manifest.json`. `--debug` giữ thêm
`debug/middle.json` và `debug/model.json`. Manifest chứa checksum, phiên bản,
checkpoint, processor, parse method, timing; server có thêm worker/attempt metadata.
TXT passthrough có thể không có content-list v2. Không giả định artifact nào cũng có ở mọi route.

## 8. Web demo

```bash
cd engine
bash bin/serve.sh --host 127.0.0.1 --port 8765
```

Giữ terminal này chạy. Terminal khác:

```bash
curl --fail http://127.0.0.1:8765/health/ready
```

HTTP 503 lúc warm-up là bình thường; 200 sau khi fixture đạt đúng 5/5 dòng.
Mở `http://127.0.0.1:8765/`, upload PDF/DOCX. PDF có nguồn bên trái, layout/span
bên phải, kết quả OCR bên dưới; crop thực tế là đầu vào recognizer, không phải
mọi bbox layout. DOCX giữ native và không có khoanh vùng.

Từ máy cá nhân, dùng VS Code Remote Port Forwarding hoặc SSH tunnel:

```bash
ssh -N -L 8765:127.0.0.1:8765 USER@MAY_CHAY_ENGINE
```

Mở localhost trên máy cá nhân. `MAY_CHAY_ENGINE` phải là máy thật sự chạy web,
không mặc định là login node Slurm. Dừng server bằng Ctrl+C trong terminal của
nó; không kill các process GPU của người khác.

## 9. HTTP API để tích hợp

Không token/Bearer. `Idempotency-Key` là khóa chống trùng, **không phải xác thực**.
Upload raw binary, không multipart/JSON/URL:

```bash
curl --fail --request POST \
  -H 'Idempotency-Key: document-123-revision-1' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @/data/input.pdf \
  'http://127.0.0.1:8765/v1/ocr/jobs?filename=input.pdf&document_id=123&parse_method=auto&inspection=true'
```

Lưu `job_id` trả về; poll trạng thái rồi lấy kết quả:

```bash
curl --fail 'http://127.0.0.1:8765/v1/ocr/jobs/JOB_ID'
curl --fail 'http://127.0.0.1:8765/v1/ocr/jobs/JOB_ID/result'
curl --fail 'http://127.0.0.1:8765/v1/ocr/jobs/JOB_ID/result?include_content=false'
```

Artifact URL trả về tương đối với base URL engine. Kiểm tra SHA/size khi tải.
Trùng key + cùng file/options trả job cũ; khác payload trả 409. Nếu mất phản hồi
upload, gửi lại cùng key. Header key dài 1–200 ký tự ASCII không whitespace.

Các endpoint khác: `/v1/models`, `/v1/ocr/jobs`, `.../{id}/cancel`, `.../{id}/log`,
`.../{id}/artifacts/{name}`, `/health/live`, `/health/ready`, `/metrics`,
`/openapi.json`. Chỉ hủy job `queued`; không giết OCR đang chạy. Swagger `/docs`
có thể cần CDN network, trong khi web demo/model inference vẫn offline.

Schema và HTTP errors đầy đủ: [API hiện hành](engine/docs/API.md),
[OpenAPI](engine/docs/openapi.json). Python client: `engine/examples/client/client.py`.

## 10. Định dạng, giới hạn và trạng thái

| Input | Route |
|---|---|
| PDF | Pipeline `auto` hoặc ép `ocr` |
| PNG/JPEG/JPG/JP2/WebP/GIF/BMP/TIFF/TIF | Pipeline OCR; từ chối nhiều frame |
| DOCX/PPTX/XLSX | Office native; không OCR ảnh nhúng |
| TXT UTF-8/BOM | Chuẩn hóa newline/NFC, passthrough |
| DOC/PPT/XLS/RTF/ODT và khác | Không hỗ trợ |

Giới hạn: file 250 MiB; PDF 200 trang; ảnh 80 megapixel. Office ZIP tối đa 10.000
entry, giải nén 1 GiB, ratio 1000, từ chối encrypted. Web UI chỉ nhận PDF/DOCX,
không đồng nghĩa API/CLI chỉ hỗ trợ hai định dạng đó.

Server: `queued → processing → storing → completed`, hoặc `failed`, `canceled`.
`storing` là ghi artifact cục bộ, không tích hợp storage ngoài. GPU/process chết
được restart và retry một lần; có thể quay về queued. Timeout 60 phút fail.
Không có callback page progress, webhook/event completion hoặc multi-tenant ACL.

## 11. Cấu hình và vận hành

Mặc định một GPU process, pre-warm models, document serial; processing window 16,
VietOCR batch 64, beam search false, device cuda:0. Batch 64 đã benchmark trên V100:
kết quả giống hệt batch 16 và nhanh hơn ~1.36 lần; window chỉ tăng sau benchmark thực. Không chạy Uvicorn nhiều workers hoặc `--reload`.

Biến server chính: `OCR_ENGINE_DEVICE`, `OCR_ENGINE_BATCH_SIZE`,
`OCR_ENGINE_WINDOW_SIZE`, `OCR_ENGINE_DATA`, `OCR_ENGINE_ALLOWED_HOSTS`,
`OCR_ENGINE_PUBLIC_ORIGIN`, `OCR_ENGINE_MAX_PENDING` (32),
`OCR_ENGINE_JOB_TIMEOUT` (3600s), `OCR_ENGINE_STARTUP_TIMEOUT` (300s).

```bash
export OCR_ENGINE_DATA=/data/mineru-engine-local
bash bin/serve.sh --host 127.0.0.1 --port 8765
```

Dùng local filesystem hỗ trợ SQLite WAL, fsync và atomic rename; không đặt job
data trên NFS/SMB. Data cần writable; models có thể read-only. Model/config phải
được đặt offline trước import MinerU (xem `configure_runtime`). Không thay config
model sau import trong process dài hạn rồi giả định model đã đổi.

Logs: `engine-data/worker.log`, `engine-data/jobs/{job_id}/engine.log` khi dùng
data mặc định. API log endpoint trả 16 KiB cuối. Theo dõi disk; không tự rotate
log/xóa partial hoặc thực hiện lifecycle 7 ngày như service Docker cũ.
Không sửa database/file job khi worker đang chạy. Dừng service trước backup.

Systemd template: `engine/config/mineru-vietocr.service`; chỉnh User/absolute
paths và env tại máy đích trước khi tự cài unit. Template không tự enable.
Ưu tiên `KillMode=control-group` để không để GPU orphan. Chi tiết:
[vận hành](engine/docs/OPERATIONS.md), [kiến trúc server](engine/docs/ARCHITECTURE.md).

Không public engine không xác thực ra Internet. Khi cần LAN/reverse proxy,
quản trị firewall/HTTPS và allowlist Host/Origin đúng; không wildcard chỉ để
bỏ qua lỗi 400/403. Bất kỳ client có access đều có thể xem lịch sử/kết quả.
Parser tài liệu không phải security sandbox; chỉ dùng dữ liệu tin cậy cho demo.

## 12. Phát triển và build lại

Chỉnh source không làm wheel đã cài tự đổi. Không nhầm `mineru-src/` ở workspace
nghiên cứu với snapshot `source/mineru-vietocr/` của bản bàn giao.

Để kiểm thử source với dependency đã cài của engine:

```bash
cd source/mineru-vietocr
PYTHONDONTWRITEBYTECODE=1 ../../engine/.venv/bin/python -m pytest -p no:cacheprovider \
  tests/test_engine_server.py tests/test_portable_engine.py tests/test_web_demo.py
```

`pytest` là dev dependency, không cam kết nằm trong runtime wheelhouse; chuẩn bị
dev environment có pytest trước khi chạy. Adapter/benchmark tests bổ sung ở
`tests/test_vietocr_recognizer.py`, `tests/test_benchmark_vietocr.py`. Các tests
không thay thế GPU acceptance trên model thật.

Build wheel trong môi trường phát triển riêng, không ghi đè wheel release cũ:

```bash
python -m build --wheel source/mineru-vietocr --outdir /data/new-wheel
```

Cần `build`, setuptools/wheel/dev dependencies được chuẩn bị riêng. Sau sửa
code phải rebuild wheel, pin lại constraints nếu cần, tạo SHA manifest mới và
kiểm thử fresh install + GPU fixture. Không sửa đồng thời source/wheel rồi
giữ nguyên tuyên bố checksum/version của snapshot này.

API OpenAPI generator: `source/mineru-vietocr/scripts/export_engine_openapi.py`.
Smoke script thật có thể khởi động service/tạo job; đọc tham số trước chạy và
không chạy trên instance production. Source `scripts/verify_package.py` kiểm
tra source package cũ; `tools/verify_handoff.py` kiểm tra **toàn bộ bản bàn giao**.

## 13. Kiểm thử và nghiệm thu

Kết quả kiểm tra mới của bản bàn giao nằm trong `verification/`; không suy diễn
unit tests thành GPU test. Report ghi rõ test nào chạy mới, test nào là lịch sử.

Trước production trên máy đích:

1. SHA khớp, preflight pass, cài offline từ venv mới và doctor pass.
2. Server warm-up 5/5 dòng; thử PDF auto, PDF OCR, ảnh, DOCX và TXT.
3. Dùng PDF scan thực và PDF có text layer, kiểm tra dấu/số và chữ đầu trang.
4. So sánh raw JSON với Markdown; không đánh giá OCR chỉ qua màu bbox.
5. Bảng/công thức còn cấu trúc; content UTF-8 NFC, không có ký tự thay thế.
6. Hai job liên tiếp cùng model_instance_id; duplicate upload không chạy lại.
7. Recovery khi worker chết, đầy disk, timeout và restart API được kiểm tra có kiểm soát.
8. Soak 200 trang trên máy GPU đích, ghi latency/VRAM; chưa có SLA hay cam kết
   RTX 3090/200 trang đã đạt chỉ từ kết quả RTX 4060 fixture.

Benchmark nghiên cứu và quyết định không fine-tune nằm trong
`source/mineru-vietocr/docs/FINETUNING.md`, `docs/VALIDATION.md`, `benchmarks/`.
Dataset gốc không bàn giao; các số liệu cũ không được coi là benchmark chạy lại ngày bàn giao.

## 14. Lỗi thường gặp

| Hiện tượng | Kiểm tra/xử lý |
|---|---|
| Python 3.12 không có | Chuẩn bị interpreter/venv đúng OS; không mặc định apt 20.04 có 3.12 |
| `not a supported wheel` / GLIBC lỗi | OS/glibc không đúng wheelhouse; không sửa tên wheel hoặc ép pip |
| `nvidia-smi` lỗi, không thấy PCI NVIDIA | Kiểm tra GPU allocation/node trước, không tự cài driver |
| Torch CUDA unavailable | Driver/GPU allocation/wheel/device; chạy doctor trên đúng node |
| Checkpoint SHA mismatch | Dừng, xác minh transfer/model; không bỏ checksum gate |
| `/health/ready` 503 | Đang warm-up hoặc worker lỗi; xem worker.log và startup timeout |
| HTTP 400/403 từ mạng ngoài | Host/Origin policy; dùng tunnel hoặc cấu hình đúng, không thêm token |
| HTTP 409 idempotency | Key đã gắn payload khác; sửa chính sách key phía caller |
| Chữ bị xám, thiếu ở Markdown | Xem `header`, `discarded_blocks`; JSON có thể vẫn giữ chữ |
| Crop trả `3` trên ảnh chân dung | Lỗi header_image đi vào nhánh text; xem KNOWN_ISSUES |
| DOCX không có bbox/crop | Đúng thiết kế native, không phải OCR bị tắt nhầm |
| Cài ở đường dẫn mới nhưng launcher lỗi | Tạo venv lại tại đường dẫn cuối cùng, không tái dùng venv copy |

## 15. Tài liệu chuyên sâu và giới hạn chưa sửa

- [Lỗi header/header_image, môi trường, bảo mật](docs/KNOWN_ISSUES.md).
- [Phạm vi, cấu trúc và quy trình bàn giao](docs/HANDOFF.md).
- [Tích hợp recognizer và luồng nội bộ](source/mineru-vietocr/docs/ARCHITECTURE.md).
- [Báo cáo luồng processing](source/mineru-vietocr/docs/PROCESSING_FLOW_REPORT.md).
- [API](engine/docs/API.md), [OpenAPI](engine/docs/openapi.json).
- [Validation lịch sử](engine/docs/VALIDATION.md), [kiểm tra mới](verification/).
- Sơ đồ PUML trong `source/mineru-vietocr/docs/diagrams/`.
- `source/mineru-vietocr/docs/service/` và `deploy/` là **legacy/ngoài phạm vi**,
  không phải yêu cầu triển khai của engine này.

Chưa sửa lỗi giữ header trong Markdown hay route header_image trong lần đóng
gói này; không tự thay đổi thuật toán đã được người dùng kiểm thử. Không đính
kèm CV/ảnh chân dung/log cá nhân trong gói bàn giao.
