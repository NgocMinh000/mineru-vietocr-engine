# MinerU-VietOCR service layer

Package này cung cấp REST API, PostgreSQL outbox dispatcher và RabbitMQ GPU
worker ở cấp document. Nó không thay đổi pipeline OCR trong `mineru/`.

Entrypoint:

- `ocr-api`
- `ocr-dispatcher`
- `ocr-worker`
- `ocr-migrate`
- `ocr-model-init`

Xem hướng dẫn tại [`../docs/service/OPERATIONS.md`](../docs/service/OPERATIONS.md).
