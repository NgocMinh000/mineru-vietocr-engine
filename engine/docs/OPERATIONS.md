# Vận hành engine

Chỉ một instance/GPU/data directory; chạy service bằng user thường có quyền GPU.
Ví dụ systemd ở `config/mineru-vietocr.service`, env ở `config/engine.env.example`
trong bundle (`portable/server/` trong source). Điều chỉnh absolute path/User,
tạo user `ocr`, đặt bundle ở /opt/mineru-vietocr và data writable /var/lib/mineru-vietocr.
Cài venv tại đường dẫn cuối cùng; không di chuyển .venv đã cài vì shebang absolute.
Không token/API login. Người có network access tới engine có quyền gọi toàn bộ API.
Mount model chỉ đọc được nếu muốn; dữ liệu và HOME/cache của worker phải writable.
`ProtectSystem=strict`/NoNewPrivileges không thay thế sandbox cho parser tài liệu.
Không tự cài systemd/unit/driver vào máy trong quá trình build.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now mineru-vietocr
sudo journalctl -u mineru-vietocr -f
curl --fail http://127.0.0.1:8765/health/ready
```

CLI hỗ trợ --host/--port/--bundle-root/--data-dir. Env:

| Biến | Mặc định |
|---|---|
| OCR_ENGINE_BUNDLE | đường dẫn bundle |
| OCR_ENGINE_DATA | bundle/engine-data qua bin/serve.sh |
| OCR_ENGINE_ALLOWED_HOSTS | localhost,127.0.0.1,[::1] |
| OCR_ENGINE_DEVICE | cuda:0 |
| OCR_ENGINE_WINDOW_SIZE / BATCH_SIZE | 16 / 64 |
| OCR_ENGINE_MAX_PENDING | 32 |
| OCR_ENGINE_JOB_TIMEOUT / STARTUP_TIMEOUT | 3600 / 300 giây |
| OCR_ENGINE_PUBLIC_ORIGIN | rỗng; exact HTTPS origin khi reverse proxy |
| OCR_ENGINE_SERVER_FILE_ROOTS | rỗng (tắt); các thư mục tuyệt đối, ngăn cách bằng `:` |

Chọn file có sẵn trên server (tab "Trên server" của web): khởi động bằng
`./bin/serve.sh --host 127.0.0.1 --port 8765 --server-files /đường/dẫn/thư-mục`
(lặp lại cờ cho nhiều thư mục; cờ ghi đè `OCR_ENGINE_SERVER_FILE_ROOTS`). Web chỉ duyệt
và đọc được file trong các thư mục này: đường dẫn được resolve, symlink trỏ ra ngoài và `..`
bị từ chối (403), file/thư mục ẩn không hiện, chỉ liệt kê định dạng engine hỗ trợ. API không
có xác thực, nên chỉ khai báo thư mục chứa tài liệu cần OCR, không khai báo `/` hay home.

Batch 64 đã benchmark trên Tesla V100 32GB: kết quả giống hệt batch 16, nhanh hơn
~1.36 lần, VRAM đỉnh ~3.9GB. Window chỉ tăng sau benchmark tài liệu thực. `/metrics`
có readiness, jobs theo trạng thái, GPU allocated bytes và diskfree;
không phải tổng VRAM machine. `/api/health` có phiên bản/PID/model_instance_id để
kiểm tra worker thường trực. `engine-data/worker.log` chứa startup/error,
`jobs/{job_id}/engine.log` có job/document/attempt/worker identifiers và pipeline log.
Log local không tự rotate; theo dõi dung lượng, rotate khi service đã dừng.
Không bật Uvicorn access log chứa tên tài liệu/query.

## Mạng / reverse proxy

Không có xác thực hoặc tenant/user ACL. Dùng internal firewall và
HTTPS khi đi qua mạng; mặc định API bindloopback. Với reverseproxy, preserve Host
(allowlist chứa hostname public/internal), proxy không rewrite URL prefix, proxy
upstream dùng http://127.0.0.1:8765. API không tin X-Forwarded-*; đặt
`OCR_ENGINE_PUBLIC_ORIGIN=https://ocr.internal.example` (không dấu / cuối) và
giữ nguyên Origin để web HTTPS gọi API đúng. Origin khác bị từ chối;
không xóa/rewrite Origin tại proxy. Có thể dùng SSH tunnel localhost cho web test.
Server-to-server clients không cần Origin. Đặt maxbody250MiB, timeoutupload≥300s, proxy
không buffer toàn bộ upload trong RAM; giới hạn request tại proxy.
Không wildcard allowedhosts cho Internet. Nếu cần xác thực, triển khai tại reverse
proxy/tầng trên do người dùng quản lý. Không CORS cross-origin; không fetch URL do caller gửi.

## Phục hồi

Startup failed/warmup không5/5 → unavailable, không tự loop retry model sai;
xem worker.log, sửa config/driver/models và restartserver. Worker lost/OOM trong
job → restart model warmup, retry1. Timeout → failed JOB_TIMEOUT. Queue không mất
khi API restart; job đang chạy được requeue sau khi chắc chắn worker cũ đã chết.
Server crash SIGKILL có thể để GPU orphan còn sống; lần khởi động mới từ chối
exclusive gpu.lock để tránh duplicate. Dùng systemd KillMode=control-group;
khi chạy shell, dừng đúng worker PID còn lại rồi restart, không kill GPUprocess
khác máy. Nếu service unavailable sauwarmupfail, restart sau khi sửa lỗi.

Đĩa đầu vào/queue/result nằm cùng local data volume, không dùng NFS/SMB cho WAL.
Filesystem phải hỗ trợ atomic rename/fsync. Completed chỉ sau file và marker
fsync + rename + SQLite commit; artifact chỉ phục vụ whitelist manifest.
Không tự xóa partial/debug vì bản engine này không triển khai lifecycle lưu trữ.
Theo dõi đĩa, dừng service trước khi backup/snapshot data nhất quán hoặc bảo trì
thư mục jobs; không sửa engine.sqlite3/jobfile khi worker đang chạy.
Không tự triển khai delete result/ack-storage endpoint.
