# Hướng dẫn sử dụng

## CLI cơ bản

Ảnh:

```bash
mineru -p input.png -o outputs/result -b pipeline -m ocr -l vi
```

PDF:

```bash
mineru -p input.pdf -o outputs/result -b pipeline -m ocr -l vi
```

Output tiêu chuẩn của MinerU gồm Markdown, content-list JSON, middle JSON,
model JSON và các PDF visualization. Raw text để đánh giá OCR phải đọc từ
Markdown/JSON, không suy CER từ ảnh visualization.

## Chọn model VietOCR

Quality track, mặc định:

```bash
export MINERU_VIETOCR_CONFIG=vgg_transformer
```

Throughput track:

```bash
export MINERU_VIETOCR_CONFIG=vgg_seq2seq
```

Trong benchmark hiện tại, Transformer đạt CER tốt hơn; Seq2Seq nhanh khoảng
3,4 lần trên cùng GPU nhưng giảm exact-line accuracy.

## Biến môi trường

| Biến | Mặc định | Tác dụng |
|---|---|---|
| `MINERU_OCR_RECOGNIZER` | `paddle` | Chọn `paddle` hoặc `vietocr` khi caller vẫn dùng `-l ch` |
| `MINERU_VIETOCR_CONFIG` | `vgg_transformer` | Chọn Transformer hoặc Seq2Seq |
| `MINERU_VIETOCR_WEIGHTS` | URL upstream | Checkpoint local/URL tương thích |
| `MINERU_VIETOCR_DEVICE` | device MinerU | `cuda:0`, `cuda`, `cpu`, ... |
| `MINERU_VIETOCR_BATCH_SIZE` | `16` | Số crop mỗi batch nhận dạng |
| `MINERU_VIETOCR_BEAMSEARCH` | `false` | Beam search; chạy tuần tự và không có confidence hữu ích |

Ví dụ cấu hình production:

```bash
export MINERU_VIETOCR_CONFIG=vgg_transformer
export MINERU_VIETOCR_WEIGHTS=/opt/models/vietocr/vgg_transformer.pth
export MINERU_VIETOCR_DEVICE=cuda:0
export MINERU_VIETOCR_BATCH_SIZE=16

mineru -p /data/in/document.pdf -o /data/out -b pipeline -m ocr -l vi
```

## Dùng adapter trong Python

Nhận dạng full image qua detector MinerU:

```python
import cv2

from mineru.backend.pipeline.model_init import ocr_model_init

engine = ocr_model_init(lang="vi")
image = cv2.imread("input.png")
result = engine.ocr(image, det=True, rec=True)

for box, (text, confidence) in result[0] or []:
    print(box, confidence, text)
```

Nhận dạng các line crop đã có:

```python
import cv2

from mineru.model.ocr.vietocr_recognizer import VietOCRRecognizer

recognizer = VietOCRRecognizer.from_env(default_device="cuda")
crops = [cv2.imread("line_01.png"), cv2.imread("line_02.png")]
results, elapsed = recognizer(crops)
print(results, elapsed)
```

Adapter trả về danh sách `(text, score)` theo đúng thứ tự input và chuẩn hóa text
về Unicode NFC.

## Benchmark nghiên cứu (không dùng trong dịch vụ V1)

Dataset benchmark không được đóng gói. Truyền manifest TSV của bạn:

```bash
python scripts/benchmark_vietocr.py \
  --manifest /data/evaluation/test.tsv \
  --weights /opt/models/vietocr/domain_checkpoint.pth \
  --output-dir benchmarks/runs/domain-v1
```

TSV tối thiểu cần `sample_id`, `crop_path`, `ground_truth`; nếu có
`baseline_prediction`, báo cáo sẽ tính phần cải thiện so với baseline.

Khả năng truyền checkpoint khác chỉ phục vụ đánh giá ngoại tuyến. Worker dịch
vụ khóa checkpoint pretrained đã xác minh checksum và không nhận tùy chọn này
từ caller.

## Quy tắc vận hành

- Tái sử dụng một recognizer instance, không khởi tạo theo từng trang.
- Đặt đường dẫn checkpoint cố định và lưu checksum khi deploy.
- Dùng raw Markdown/JSON để đánh giá Unicode.
- Không bật beam search nếu chưa benchmark lại latency và confidence.
- Không fine-tune hoặc thay checkpoint production ngoài quy trình change control.
- Canary mọi thay đổi model/dependency, đặc biệt với trường số và biểu mẫu.
