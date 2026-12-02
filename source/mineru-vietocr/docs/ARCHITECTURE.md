# Kiến trúc MinerU VietOCR

## Mục tiêu thiết kế

VietOCR là recognizer cho ảnh dòng chữ, không phải page text detector. Vì vậy
gói không thay toàn bộ MinerU OCR stack. Nó giữ detector/crop/layout đã ổn định
và thay đúng thành phần gây mất dấu tiếng Việt.

## Thành phần

| Thành phần | Trách nhiệm | Trạng thái |
|---|---|---|
| MinerU CLI/API | Nhận input, lập batch, quản lý output | Giữ nguyên |
| Layout/MFR/Table | Phân loại block, công thức và bảng | Giữ nguyên |
| PytorchOCR detector | Phát hiện polygon/bbox dòng chữ | Giữ nguyên model `ch` |
| Crop/rotate | Perspective crop, xoay line đứng, sort/merge box | Giữ nguyên |
| `VietOCRRecognizer` | BGR/PIL → RGB, batch, infer, NFC, score | Thành phần mới |
| Formatter | Ghép OCR vào layout và xuất Markdown/JSON | Giữ nguyên |

## Điểm tích hợp trong source

- `mineru/utils/ocr_language.py`: công khai language `vi`.
- `mineru/backend/pipeline/model_init.py`: `vi` ánh xạ detector về `ch` và tạo
  `VietOCRRecognizer`.
- `mineru/model/utils/tools/infer/predict_system.py`: cho phép inject recognizer
  theo cùng callable contract.
- `mineru/model/ocr/pytorch_paddle.py`: không tải Paddle recognizer khi đã inject
  recognizer ngoài; mọi logic detector/crop/filter vẫn giữ nguyên.
- `mineru/model/ocr/vietocr_recognizer.py`: adapter và cấu hình runtime.
- `mineru/model/ocr/resources/vietocr_*.yml`: config/vocab bundle offline.

## Luồng xử lý

1. CLI/API nhận `-l vi` và chọn pipeline backend.
2. Layout model phát hiện block text, table, formula và các vùng đặc biệt.
3. `model_init` tạo detector `ch` hiện có và VietOCR recognizer.
4. Detector trả polygon; MinerU sort, merge, mask formula và crop/rotate ảnh.
5. Adapter đổi BGR/BGRA/grayscale sang PIL RGB.
6. Crop được gom batch; VietOCR tự bucket theo chiều rộng và suy luận.
7. Adapter ép score về `[0,1]`, xử lý NaN và chuẩn hóa text Unicode NFC.
8. MinerU lọc theo `drop_score`, ghép bbox/text vào block và table.
9. Formatter xuất Markdown, content-list JSON và các artifact chuẩn.

Sơ đồ nguồn:

- [Component/data flow](diagrams/mineru_vietocr_flow.puml)
- [Sequence flow](diagrams/mineru_vietocr_sequence.puml)

Render bằng PlantUML:

```bash
plantuml -tsvg docs/diagrams/*.puml
```

## Hợp đồng recognizer

Input:

```text
Sequence[np.ndarray | PIL.Image]
```

Output:

```text
(list[tuple[str, float]], elapsed_seconds)
```

Số output phải bằng số crop và giữ nguyên order. Việc này quan trọng vì bbox và
text được ghép bằng `zip` ở nhiều nhánh pipeline/table.

## Khởi tạo và cache

`AtomModelSingleton` đưa backend, config, weights, device, batch size và beam
search vào cache key. Thay cấu hình tạo instance mới thay vì tái sử dụng nhầm
model cũ trong process dài hạn.

Config được bundle local. Checkpoint không bundle; có thể tải upstream ở lần đầu
hoặc trỏ đường dẫn local qua `MINERU_VIETOCR_WEIGHTS`.

## Failure và rollback

- Thiếu dependency: adapter dừng với thông báo cài extra `vietocr`.
- Config/backend không hợp lệ: dừng sớm bằng `ValueError`.
- Sai số lượng output: dừng bằng `RuntimeError`, tránh ghép nhầm bbox/text.
- Score NaN/vô hạn: chuyển về `0.0`.
- Rollback: dùng backend `paddle` và language `ch`; code/model cũ vẫn còn.

## Giới hạn đã biết

- Config pretrained resize line về chiều cao 32 và tối đa width 512.
- Transformer chậm hơn Seq2Seq.
- Confidence VietOCR không đồng nghĩa xác suất đã calibration.
- Regression tập trung ở crop một chữ số, ký hiệu, số mũ và biểu mẫu khó.
- Font visualization là vấn đề độc lập; metric phải dùng raw text.
