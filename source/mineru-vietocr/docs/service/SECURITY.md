# Security và trust boundaries

## Mô hình tin cậy

```text
User auth/tenant boundary
        │  (thuộc tầng trên)
        ▼
Internal caller ──Bearer──> OCR API ──> PostgreSQL/MinIO
                                      └─outbox─> RabbitMQ ──> GPU worker
```

OCR API không phải public multi-tenant gateway. Nếu expose qua network khác máy,
phải đặt reverse proxy/mTLS, rate limit và user/tenant authorization ở tầng trên.

## Threat và control

| Rủi ro | Control hiện có |
|---|---|
| URL/SSRF từ caller | API không nhận URL, chỉ MinIO bucket/key |
| Object ngoài phạm vi | Bucket/prefix allowlist + S3 IAM |
| Lifecycle xóa nhầm dữ liệu | Source/result/debug bucket bắt buộc tách biệt; debug lifecycle dùng bucket riêng |
| Path/header injection | Bucket/key/document/idempotency validators, trusted host |
| Request/message memory DoS | Body 64 KiB, command 16 KiB |
| File nén độc hại | OOXML entry/size/ratio/path/encryption/symlink/macro checks + CRC |
| Image decompression bomb | Pixel cap, Pillow warning/error, decode validation |
| Source đổi sau submit | VersionId hoặc ETag + size recheck + `If-Match` |
| Model supply chain | HTTPS, byte cap, SHA‑256 trước atomic replace, no runtime download production |
| Duplicate/early ACK | PostgreSQL atomic claim/outbox; ACK sau durable terminal/retry state |
| Container privilege | UID 10001, cap drop, no-new-privileges, read-only control filesystem |
| Secret leakage | Env/runtime secret, JSON logs không ghi token/DSN/S3 secret |

File OCR vẫn là input không tin cậy. Chạy worker trên host/container cô lập,
không mount Docker socket, home directory hoặc filesystem nhạy cảm.

## Network

- Compose development bind API, PostgreSQL, MinIO, metrics và console vào
  `127.0.0.1`; không đổi thành public bind.
- Production chỉ publish API qua reverse proxy; database/broker/cache/object
  storage ở private network.
- Dùng TLS: HTTPS S3, `amqps`, PostgreSQL TLS và TLS từ caller tới proxy.
- Egress worker/model-init: production worker không cần Internet; model-init
  offline tốt hơn. Chặn egress sau khi model volume được chuẩn bị.

## Service token

- Tối thiểu 32 ký tự, sinh bằng CSPRNG, rotate định kỳ.
- Token đại diện service-to-service, không đại diện user.
- Không đặt token trong URL, source object metadata hoặc idempotency key.
- Vì V1 hỗ trợ một token, rotation không zero-downtime nếu không thực hiện ở
  reverse proxy; lên kế hoạch cửa sổ restart hoặc xác thực kép phía proxy.

## MinIO least privilege

Compose dùng root credential để development thuận tiện. Production tạo identity
riêng. Quyền tối thiểu logic:

| Principal | Bucket | Actions |
|---|---|---|
| API | source allowlist | `GetObject` để HEAD source/version |
| API | results | `ListBucket`/HeadBucket cho readiness |
| Worker | source allowlist | `GetObject`, `GetObjectVersion` |
| Worker | results | `PutObject`, `ListBucket`, `DeleteObject` đúng job prefix |
| Worker | debug | `PutObject` |
| Lifecycle admin | debug | `PutLifecycleConfiguration` |
| Downstream | results | `GetObject` theo document authorization |

IAM policy phải giới hạn cả bucket resource và object ARN/prefix. Không cấp
`DeleteBucket`, policy admin hoặc source write cho OCR worker.

## PostgreSQL least privilege

- Migration role sở hữu schema/tables và chỉ chạy one-shot.
- API role cần SELECT/INSERT trên `ocr_jobs`, SELECT/INSERT trên `outbox_events`
  và UPDATE khi cancel.
- Worker role cần SELECT/UPDATE jobs, INSERT/UPDATE attempts/outbox.
- Dispatcher role cần SELECT/UPDATE/DELETE outbox và SELECT/UPDATE jobs/attempts
  để phục hồi lease.
- Không dùng superuser cho runtime. Connection string nằm trong secret manager.

Compose V1 dùng một role `ocr`; tách role là production hardening và cần test lại
các SQL path kể trên.

## RabbitMQ least privilege

API không cần RabbitMQ. Dispatcher publish command/event; worker consume command.
Hiện cả dispatcher và worker tự khai báo topology khi startup nên cần configure
permission trên các resource `ocr.*`. Production có thể bootstrap topology bằng
admin riêng, sau đó thu hẹp runtime khi code được cấu hình không redeclare.

Không cho producer ngoài dispatcher publish vào `ocr.commands`. Downstream chỉ
cần read queue do chính nó bind vào `ocr.events`.

## Dependency và image supply chain

- `service/constraints.txt` khóa control dependencies và được `pip-audit`.
- Dockerfile pin Python/pip/Torch/VietOCR/MinerU versions; production nên mirror
  và pin base image bằng digest sau vulnerability scan.
- Control base khóa Python 3.12.14 Bookworm bằng digest. Build áp dụng các OS
  update hiện có trước khi cài runtime package. Cả control và worker
  image đều gỡ `pip`/`setuptools` (và control gỡ cả `wheel`) sau build. Image worker
  chỉ cài đường inference của VietOCR 0.3.13 bằng `--no-deps`, sau
  đó cài `einops 0.8.1`, `gdown 5.2.2` và `Pillow 12.3.0`. Các dependency chỉ
  phục vụ training cũ (`imgaug`, `albumentations`, LMDB, prefetch-generator,
  scikit-image) không có trong image.
- Việc thay pin Pillow của VietOCR đã được kiểm tra bằng exact OCR 5/5 trong
  container không có network. Nâng bất kỳ package/model nào vẫn được coi là
  thay đổi model runtime và phải chạy lại acceptance.
- Không bake checkpoint hoặc secret vào image. Ghi checksum/config checksum trong
  result manifest để truy vết.

### Rủi ro dependency còn tồn dư

Trivy scan ngày 2026-09-15 báo control image 0 HIGH/CRITICAL và lớp Ubuntu của
worker 0 HIGH/CRITICAL sau OS update. Worker còn ba HIGH, 0 CRITICAL trên
`transformers 4.57.6`: `CVE-2026-4372` (remote code execution),
`CVE-2026-5241` (override `trust_remote_code`) và `CVE-2026-9856`
(`save_pretrained` path traversal). Fixed version do scanner cung cấp lần lượt là
5.3.0, 5.5.0 và 5.10.0. MinerU 3.4.0 khóa `transformers <5`; vì vậy không được
nâng ép major riêng lẻ khi chưa có compatibility/acceptance test đầy đủ.

Các đường khai thác được advisory mô tả liên quan tới model/checkpoint hoặc
trainer state không tin cậy, tải remote code/model, hay các model family không
được OCR pipeline này gọi. Runtime giảm bề mặt bằng các invariant:

- model/config/checkpoint chỉ đến từ volume local do operator chuẩn bị;
- checksum VietOCR bắt buộc, config/model version được ghi vào manifest;
- `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, không download lúc worker chạy;
- API không cho caller truyền model ID, checkpoint, config hay URL;
- image không chứa training toolchain và chạy user không đặc quyền.

Đây là mitigation, không phải tuyên bố hết CVE. Release owner phải review và ghi
nhận residual risk cho tới khi MinerU tương thích Transformers đã sửa. Ba đường
API bị nêu không được lớp OCR service gọi với dữ liệu do caller điều khiển; tuy
vậy operator vẫn phải chỉ mount model/checkpoint từ nguồn nội bộ đã xác minh.
Torch và Torchvision bản CUDA có local version suffix nên `pip-audit` không ánh
xạ được; chúng phải được kiểm bằng scanner image/registry và NVIDIA/PyTorch advisory.
Docker Scout cần đăng nhập Docker ID trong môi trường kiểm thử hiện tại nên chưa
được dùng làm bằng chứng pass; CI production phải dùng scanner được cấp quyền
(ví dụ Trivy hoặc scanner registry) và lưu SBOM/kết quả theo image digest.

## Dữ liệu và retention

- OCR có thể chứa PII; mã hóa volume/object/database at rest theo chính sách tổ
  chức.
- Final artifact retention do hệ thống document quản lý; debug mặc định 7 ngày.
- Log không nên chứa OCR text hoặc source bytes. `error_message` có thể chứa tên
  object/path kỹ thuật, vì vậy hạn chế quyền đọc DB/log.
- Backup PostgreSQL và MinIO cùng policy; kiểm thử restore định kỳ.

## Kiểm tra release

Chạy `bandit`, `pip-audit`, unit/integration, image CVE scan, secret scan và xác
minh manifest/checkpoint. Không waive advisory chỉ dựa vào smoke test. Chi tiết
tại [TESTING.md](TESTING.md) và [báo cáo xác minh](VALIDATION_REPORT.md).
