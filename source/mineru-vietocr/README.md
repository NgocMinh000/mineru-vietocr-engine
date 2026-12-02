# MinerU VietOCR

Bản đóng gói độc lập của MinerU 3.4.0, giữ nguyên pipeline phát hiện bố cục,
bảng, công thức và text detector của MinerU; recognizer có thể chuyển sang
VietOCR để nhận dạng đầy đủ dấu tiếng Việt.

## Quick start

```bash
cd mineru-vietocr
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[vietocr]'

mineru \
  -p examples/mineru_vi_test.png \
  -o outputs/smoke \
  -b pipeline -m ocr -l vi
```

`-l vi` chọn luồng `Paddle detector -> VietOCR recognizer`. Các ngôn ngữ cũ và
luồng Paddle vẫn được giữ để rollback.

## Kết quả đã kiểm chứng

| Dataset | Paddle CER | VietOCR Transformer CER | Exact line VietOCR |
|---|---:|---:|---:|
| Stage 6 test, 423 dòng | 12,97% | **3,96%** | **73,52%** |
| Golden v1, 824 dòng | 12,47% | **1,23%** | **64,68%** |

Smoke fixture trong `examples/` đạt đúng 5/5 dòng. V1 đã khóa VietOCR
Transformer pretrained làm recognizer tiếng Việt và không fine-tune. Hạn chế
digit-line accuracy trên Stage 6 test (88,30%) được theo dõi bằng regression
test theo domain và không làm thay đổi engine mặc định.

## Tài liệu

- [Engine API + web-demo, worker GPU thường trực, cài offline không Docker](docs/ENGINE_SERVER.md)
- [API upload/trạng thái/kết quả để hệ thống bên ngoài tích hợp](docs/engine/API.md)
- [Web upload PDF/DOCX để kiểm thử engine](web_demo/README.md)
- [Engine đóng gói chuyển máy Ubuntu/NVIDIA, không Docker](docs/PORTABLE_ENGINE.md)
- [Cài đặt](docs/INSTALLATION.md)
- [Sử dụng và cấu hình](docs/USAGE.md)
- [Kiến trúc và các điểm tích hợp](docs/ARCHITECTURE.md)
- [Báo cáo phân tích luồng xử lý](docs/PROCESSING_FLOW_REPORT.md)
- [Quyết định không fine-tune](docs/FINETUNING.md)
- [Kiểm thử và tiêu chí nghiệm thu](docs/VALIDATION.md)
- [Nội dung gói và các file bị loại](docs/PACKAGE_CONTENTS.md)
- [Kiến trúc dịch vụ OCR](docs/service/ARCHITECTURE.md)
- [Bộ tài liệu tích hợp dịch vụ](docs/service/README.md)
- [Hướng dẫn tích hợp API/event](docs/service/INTEGRATION_GUIDE.md)
- [Luồng xử lý document-level](docs/service/FLOW.md)
- [REST API reference](docs/service/API_REFERENCE.md)
- [Artifact/manifest contract](docs/service/ARTIFACT_CONTRACT.md)
- [Error catalog](docs/service/ERROR_CATALOG.md)
- [Configuration reference](docs/service/CONFIGURATION.md)
- [PostgreSQL data model](docs/service/DATABASE.md)
- [Security](docs/service/SECURITY.md)
- [Runbook](docs/service/RUNBOOK.md)
- [Testing/release gate](docs/service/TESTING.md)
- [Báo cáo xác minh triển khai](docs/service/VALIDATION_REPORT.md)
- [Triển khai và vận hành Docker](docs/service/OPERATIONS.md)
- [REST OpenAPI](docs/service/openapi.yaml)
- [RabbitMQ message contracts](docs/service/MESSAGE_CONTRACTS.md)
- [Component dịch vụ document-level](docs/service/diagrams/components.puml)
- [Sequence dịch vụ document-level](docs/service/diagrams/document_sequence.puml)
- [Sơ đồ component PlantUML](docs/diagrams/mineru_vietocr_flow.puml)
- [Sơ đồ sequence PlantUML](docs/diagrams/mineru_vietocr_sequence.puml)

## Phạm vi gói

Gói chứa toàn bộ `mineru/` runtime vì các module pipeline có phụ thuộc chéo. Gói
không chứa virtual environment, model weights, dataset huấn luyện, PDF nguồn,
output thử nghiệm lớn, cache, bytecode hoặc source checkout PaddleOCR.

## Chạy dưới dạng dịch vụ

Lớp dịch vụ document-level nằm trong `service/` và full stack nằm trong
`deploy/`. Worker gọi trực tiếp pipeline MinerU hiện tại, không tách PDF thành
page queue:

```bash
cd deploy
cp .env.example .env
docker compose --env-file .env config
docker compose --env-file .env up --build
```

Xem [hướng dẫn vận hành](docs/service/OPERATIONS.md) trước khi dùng production.

## Giấy phép

MinerU tuân theo [LICENSE.md](LICENSE.md). Adapter sử dụng thư viện VietOCR
0.3.13; mã nguồn VietOCR được phát hành theo Apache License 2.0. Xem
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
