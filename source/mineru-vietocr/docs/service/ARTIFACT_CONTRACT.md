# Artifact và manifest contract

## Namespace

Final bucket mặc định `ocr-results`:

```text
{safe_document_id}/{job_id}/
├── document.md
├── content_list.json
├── content_list_v2.json       # optional, tùy output MinerU
├── images/                    # optional
│   └── ...
└── manifest.json              # upload cuối
```

`safe_document_id` chỉ giữ ASCII `[A-Za-z0-9._-]`; nếu phải biến đổi sẽ nối 12
ký tự đầu SHA‑256 để tránh collision đơn giản. Consumer không được tự tính prefix;
hãy dùng object key trả về.

Debug bucket mặc định `ocr-debug`:

```text
{job_id}/middle.json
{job_id}/model.json
```

Debug có lifecycle 7 ngày và không phải public contract để index. Tên/nội dung
debug có thể thay đổi cùng MinerU minor version.

## `manifest.json` schema V1

```json
{
  "schema_version": 1,
  "job_id": "uuid",
  "document_id": "business-id",
  "source": {
    "bucket": "documents",
    "object_key": "incoming/document.pdf",
    "version_id": null,
    "etag": "source-etag",
    "size": 123456
  },
  "processor": "mineru_pipeline",
  "detected_format": "pdf",
  "requested_parse_method": "auto",
  "effective_parse_method": "auto",
  "page_count": 3,
  "engine": {
    "language": "vi",
    "backend": "pipeline",
    "table_enable": true,
    "formula_enable": true,
    "mineru_version": "3.4.0",
    "vietocr_version": "0.3.13",
    "torch_version": "...",
    "vietocr_config": "vgg_transformer",
    "vietocr_config_sha256": "...",
    "vietocr_weights_sha256": "380512..."
  },
  "artifacts": {
    "document.md": {
      "bucket": "ocr-results",
      "object_key": ".../document.md",
      "size": 8032,
      "sha256": "...",
      "content_type": "text/markdown"
    }
  },
  "debug_artifacts": {},
  "metrics": {
    "duration_seconds": 12.8,
    "page_count": 3,
    "artifact_bytes": 42031
  }
}
```

Processor:

| Giá trị | Input |
|---|---|
| `mineru_pipeline` | PDF hoặc ảnh |
| `office_native` | DOCX/PPTX/XLSX qua processor MinerU có sẵn |
| `text_passthrough` | TXT UTF‑8/BOM, normalize newline/NFC |

`effective_parse_method` là `ocr` cho ảnh, method caller yêu cầu cho PDF và null
cho Office/TXT vì processor native/passthrough không dùng tùy chọn đó.
`page_count` của Office được suy ra từ `page_idx` trong content list.

## Artifact bắt buộc và optional

| Artifact | PDF/ảnh/Office | TXT | Stability |
|---|---:|---:|---|
| `document.md` | Bắt buộc | Bắt buộc | Public V1 |
| `content_list.json` | Bắt buộc | Bắt buộc | Public V1 |
| `content_list_v2.json` | Optional | Không | Forward-compatible |
| `images/*` | Optional | Không | Theo reference trong MinerU output |
| `middle.json` | Debug optional | Không | Không ổn định |
| `model.json` | Debug optional | Không | Không ổn định |

## `content_list.json`

Đây là danh sách element theo thứ tự đọc do MinerU tổng hợp. Các field phụ thuộc
loại element; consumer cần tolerant reader:

- dùng `type` để phân nhánh;
- dùng `page_idx` zero-based để nhóm trang;
- dùng `bbox` khi có, không giả định mọi element đều có bbox;
- giữ field chưa biết và bỏ qua type chưa hỗ trợ;
- resolve image path thông qua artifact mapping/manifest, không cho phép path đi
  ra ngoài prefix job.

TXT tạo một element `type=text`, `page_idx=0`, `bbox=null`.

## Encoding và integrity

- `document.md` và JSON được ghi UTF‑8, Unicode NFC, newline LF.
- Acceptance không cho replacement glyph `�` hoặc `□` trong fixture chuẩn.
- `size` là byte size, không phải số ký tự.
- SHA‑256 tính trên bytes artifact cuối; consumer nên kiểm sau download.
- Manifest metadata/hash được trả ngoài manifest vì file không thể tự chứa hash
  của chính nó.

## Completion và retention

Thứ tự upload là artifacts → debug → manifest. Tuy nhiên source of truth vẫn là
PostgreSQL: chỉ dùng result khi job `completed` hoặc nhận completion event.

Final artifacts không tự hết hạn; tầng quản lý document quyết định xóa. Khi xóa,
chỉ xóa prefix lấy từ manifest/result và cần giữ audit/event theo chính sách tổ
chức. Debug tự hết hạn sau 7 ngày.
