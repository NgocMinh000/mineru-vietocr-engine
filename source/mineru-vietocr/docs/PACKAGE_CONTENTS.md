# Nội dung và ranh giới gói

## Thành phần được đưa vào

| Đường dẫn | Lý do |
|---|---|
| `mineru/` | Toàn bộ runtime MinerU; pipeline/layout/table có phụ thuộc chéo |
| `mineru/model/ocr/vietocr_recognizer.py` | Adapter VietOCR |
| `mineru/model/ocr/resources/vietocr_*.yml` | Config/vocab local, tránh tải config từ xa |
| `pyproject.toml`, `MANIFEST.in` | Build và dependency metadata |
| `examples/` | Một fixture nhỏ và expected raw output để smoke test |
| `tests/` | Chỉ test VietOCR/benchmark liên quan |
| `scripts/` | Benchmark, smoke và package verifier |
| `benchmarks/*.json` | Chỉ aggregate metric/provenance, không chứa crop/dataset |
| `docs/` | Cài đặt, API/event/artifact/error contracts, luồng, kiến trúc, security, runbook, testing và PUML |
| `service/` | REST API, dispatcher, GPU worker, persistence và service tests |
| `service/constraints.txt` | Dependency lock của control plane đã audit |
| `deploy/` | Control/GPU images và full Docker Compose stack |
| `LICENSE.md`, `THIRD_PARTY_NOTICES.md` | License và attribution |

## Thành phần cố ý không đưa vào

| Thành phần | Lý do loại |
|---|---|
| `.venv/` | 8+ GB, phụ thuộc máy, không phân phối được |
| Model weights | 86–145 MB+, tải/kiểm soát checksum riêng |
| `paddleocr-src/` | Source checkout phục vụ nghiên cứu, runtime gói dùng PytorchOCR trong `mineru/` |
| Dataset/crop/PDF nguồn | Hàng trăm MB, provenance và quyền sử dụng riêng |
| Prediction TSV đầy đủ | Artifact nghiên cứu; aggregate JSON đủ cho gói runtime |
| Output PDF/JSON/Markdown lớn | Sinh lại được, không phải source/runtime |
| `.audit-cache/`, `.pytest_cache/`, `__pycache__/`, `*.pyc` | Cache/bytecode không tái lập |
| `build/`, `dist/`, `*.egg-info/`, `*.whl`, `*.tar.gz` | Artefact build cục bộ; wheel/sdist phải tạo ra ngoài source package |
| Upstream demo/docs/docker/tests | Không cần cho runtime VietOCR; tài liệu/test chuyên biệt đã thay thế |
| Script Stage 3–7 | Pipeline xây dataset, không cần để cài/chạy OCR |

## Cấu trúc mong đợi

```text
mineru-vietocr/
├── mineru/                    # runtime source
├── benchmarks/               # aggregate JSON only
├── configs/                  # template nghiên cứu, dịch vụ V1 không sử dụng
├── docs/
│   └── diagrams/             # PlantUML sources
├── examples/
│   └── expected/
├── scripts/
├── service/                  # document-level OCR service
├── deploy/                   # Docker Compose and images
├── tests/
├── LICENSE.md
├── MANIFEST.in
├── PACKAGE_MANIFEST.sha256
├── README.md
├── THIRD_PARTY_NOTICES.md
└── pyproject.toml
```

`PACKAGE_MANIFEST.sha256` không tự chứa checksum của chính nó. Mọi thay đổi sau
đóng gói phải chạy lại `scripts/generate_manifest.py`.
