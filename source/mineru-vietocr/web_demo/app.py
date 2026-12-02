from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parent
DEFAULT_BUNDLE = ROOT.parents[1] / "outputs/mineru-vietocr-engine-ubuntu24.04-x86_64-cu130"
MAX_BYTES = 250 * 1024 * 1024
MAX_PENDING = 8


def create_app(bundle: Path | None = None, data: Path | None = None) -> FastAPI:
    bundle = Path(bundle or os.environ.get("OCR_ENGINE_BUNDLE", DEFAULT_BUNDLE)).resolve()
    data = Path(data or os.environ.get("OCR_WEB_DATA", ROOT.parents[1] / "outputs/web-demo")).resolve()
    engine_python = bundle / ".venv/bin/python"
    queue: asyncio.Queue[str] = asyncio.Queue()
    jobs: dict[str, dict] = {}
    active_uploads: set[str] = set()
    ready: dict = {"status": "checking"}
    preview_lock = asyncio.Lock()

    def save(job: dict) -> None:
        job["updated_at"] = time.time()
        folder = data / job["id"]
        pending = folder / "status.tmp"
        pending.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        pending.replace(folder / "status.json")
        jobs[job["id"]] = job

    def get_job(job_id: str) -> dict:
        if not re.fullmatch(r"[0-9a-f]{32}", job_id) or job_id not in jobs:
            raise HTTPException(404, "Không tìm thấy phiên xử lý.")
        return jobs[job_id]

    async def stop_process(process) -> None:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), 10)
            except asyncio.TimeoutError:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()

    async def process_queue() -> None:
        while True:
            job_id = await queue.get()
            job = jobs[job_id]
            folder = data / job_id
            process = None
            try:
                job.update(status="processing", started_at=time.time(), error=None)
                save(job)
                command = [str(engine_python), str(ROOT / "engine_runner.py"),
                           "--bundle-root", str(bundle), "run", "--input", str(folder / ("source" + job["suffix"])),
                           "--output", str(folder / "result"), "--parse-method", job["parse_method"]]
                # A fresh process isolates MinerU's global model/config state and releases GPU memory.
                with (folder / "engine.log").open("wb") as log:
                    process = await asyncio.create_subprocess_exec(
                        *command, stdout=log, stderr=asyncio.subprocess.STDOUT,
                        cwd=str(bundle), start_new_session=True,
                        env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
                             "OCR_WEB_INSPECTION": str(folder / "inspection")},
                    )
                    await asyncio.wait_for(process.wait(), timeout=3600)
                if process.returncode != 0:
                    raise RuntimeError("Engine xử lý không thành công. Xem nhật ký để biết chi tiết.")
                manifest = json.loads((folder / "result/manifest.json").read_text(encoding="utf-8"))
                job.update(status="completed", manifest=manifest, finished_at=time.time())
                save(job)
            except asyncio.CancelledError:
                if process:
                    await stop_process(process)
                job.update(status="failed", error="Máy chủ đã dừng trong khi xử lý. Vui lòng tải lại file.")
                save(job)
                raise
            except Exception as exc:
                if process:
                    await stop_process(process)
                job.update(status="failed", error="Quá thời gian xử lý 60 phút." if isinstance(exc, asyncio.TimeoutError) else str(exc), finished_at=time.time())
                save(job)
            finally:
                queue.task_done()

    @asynccontextmanager
    async def lifespan(app):
        data.mkdir(parents=True, exist_ok=True)
        # A single server process owns this local queue and GPU.
        import fcntl
        lock = (data / ".server.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        doctor = None
        try:
            for path in data.glob("*/status.json"):
                try:
                    job = json.loads(path.read_text(encoding="utf-8"))
                    if not re.fullmatch(r"[0-9a-f]{32}", job["id"]) or path.parent.name != job["id"]:
                        continue
                    if job["status"] in {"processing", "queued"}:
                        job.update(status="failed", error="Phiên trước bị gián đoạn. Vui lòng tải lại file.")
                        save(job)
                    jobs[job["id"]] = job
                except (ValueError, KeyError, OSError):
                    continue
            try:
                doctor = await asyncio.create_subprocess_exec(
                    str(engine_python), "-m", "mineru_vietocr_engine.cli", "--bundle-root", str(bundle), "doctor",
                    cwd=str(bundle), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True,
                )
                stdout, stderr = await asyncio.wait_for(doctor.communicate(), 60)
                if doctor.returncode:
                    raise RuntimeError(stderr.decode(errors="replace")[-2000:])
                ready.update(json.loads(stdout.decode().strip().splitlines()[-1]))
            except Exception as exc:
                if doctor:
                    await stop_process(doctor)
                ready.update(status="unavailable", error=str(exc))
            worker = asyncio.create_task(process_queue())
            try:
                yield
            finally:
                worker.cancel()
                try:
                    await worker
                except asyncio.CancelledError:
                    pass
        finally:
            lock.close()

    app = FastAPI(title="MinerU · VietOCR Lab", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"])

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Reject cross-origin browser uploads to the unauthenticated local test UI.
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Origin không hợp lệ."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-src 'self'; object-src 'none'; frame-ancestors 'none'"
        if request.url.path == "/docx-viewer.html":
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src data: blob:; font-src data: blob:; connect-src 'none'; "
                "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; "
                "frame-ancestors 'self'; sandbox allow-scripts")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    async def health():
        return {**ready, "max_bytes": MAX_BYTES, "pending": sum(j["status"] in {"queued", "processing"} for j in jobs.values())}

    @app.get("/api/jobs")
    async def list_jobs():
        return [{k: v for k, v in job.items() if k != "manifest"} for job in sorted(jobs.values(), key=lambda j: j["created_at"], reverse=True)[:100]]

    @app.post("/api/jobs", status_code=202)
    async def upload(request: Request, filename: str, parse_method: str = "auto"):
        if ready["status"] != "ready":
            raise HTTPException(503, "Engine chưa sẵn sàng. Kiểm tra thông báo GPU/model.")
        if len(filename) > 240 or not filename or "/" in filename or "\\" in filename or any(ord(c) < 32 for c in filename):
            raise HTTPException(400, "Tên file không hợp lệ.")
        suffix = Path(filename).suffix.lower()
        if suffix not in {".pdf", ".docx"}:
            raise HTTPException(415, "Chỉ hỗ trợ PDF và DOCX.")
        if parse_method not in {"auto", "ocr"}:
            raise HTTPException(400, "Chế độ không hợp lệ.")
        if len(active_uploads) + sum(j["status"] in {"queued", "processing"} for j in jobs.values()) >= MAX_PENDING:
            raise HTTPException(429, "Hàng đợi đã đầy (8 file). Vui lòng chờ.")
        if shutil.disk_usage(data).free < 2 * 1024**3:
            raise HTTPException(507, "Cần tối thiểu 2 GiB dung lượng trống.")
        job_id = uuid.uuid4().hex
        active_uploads.add(job_id)
        folder = data / job_id
        folder.mkdir(mode=0o700)
        source = folder / ("source" + suffix)
        accepted = False
        try:
            size = 0
            async with asyncio.timeout(300):
                with source.open("wb") as target:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise HTTPException(413, "File vượt quá 250 MiB.")
                        target.write(chunk)
            if not size:
                raise HTTPException(400, "File rỗng.")
            with source.open("rb") as stream:
                signature = stream.read(5)
            if (suffix == ".pdf" and signature != b"%PDF-") or (suffix == ".docx" and not signature.startswith(b"PK")):
                raise HTTPException(415, "Nội dung file không khớp định dạng PDF/DOCX.")
            job = dict(id=job_id, filename=filename, suffix=suffix, size=size, parse_method=parse_method,
                       status="queued", created_at=time.time(), error=None)
            save(job)
            queue.put_nowait(job_id)
            accepted = True
            return job
        except TimeoutError:
            raise HTTPException(408, "Upload quá thời gian 5 phút.")
        finally:
            active_uploads.discard(job_id)
            if not accepted:
                shutil.rmtree(folder)

    @app.get("/api/jobs/{job_id}")
    async def status(job_id: str):
        return get_job(job_id)

    @app.get("/api/jobs/{job_id}/log")
    async def log_tail(job_id: str):
        get_job(job_id)
        path = data / job_id / "engine.log"
        if not path.exists():
            return {"text": "Đang chờ engine…"}
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 16000))
            value = stream.read().decode("utf-8", errors="replace")
        return {"text": re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", value)}

    @app.get("/api/jobs/{job_id}/source")
    async def original(job_id: str):
        job = get_job(job_id)
        return FileResponse(data / job_id / ("source" + job["suffix"]),
                            media_type="application/pdf" if job["suffix"] == ".pdf" else "application/octet-stream",
                            filename=job["filename"], content_disposition_type="inline" if job["suffix"] == ".pdf" else "attachment")

    async def source_preview(job: dict, page: int | None = None, mode: str = "source") -> Path:
        folder = data / job["id"]
        previews = folder / "preview"
        target = previews / (f"{mode}.json" if page is None else f"{mode}-page-{page}.png")
        source = folder / ("source" + job["suffix"]) if mode == "source" else folder / "inspection" / f"{mode}.pdf"
        if mode != "source" and (source.is_symlink() or not source.is_file()):
            raise HTTPException(404, "Chưa có bản khoanh vùng MinerU. Hãy xử lý lại tài liệu.")
        async with preview_lock:
            if not target.exists():
                previews.mkdir(mode=0o700, exist_ok=True)
                pending = target.with_suffix(".tmp")
                command = [str(engine_python), str(ROOT / "preview_runner.py"),
                           str(source), str(pending)]
                if page is not None:
                    command += ["--page", str(page)]
                process = await asyncio.create_subprocess_exec(
                    *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                    start_new_session=True)
                try:
                    await asyncio.wait_for(process.wait(), 30)
                    if process.returncode != 0 or not pending.is_file():
                        raise HTTPException(422, "Không xem trước được file này. Bạn vẫn có thể tải file gốc.")
                    pending.replace(target)
                finally:
                    await stop_process(process)
                    pending.unlink(missing_ok=True)
        return target

    @app.get("/api/jobs/{job_id}/preview")
    async def preview_info(job_id: str):
        try:
            path = await source_preview(get_job(job_id))
        except asyncio.TimeoutError:
            raise HTTPException(504, "Xem trước quá thời gian 30 giây.")
        return json.loads(path.read_text(encoding="utf-8"))

    @app.get("/api/jobs/{job_id}/pages/{page}")
    async def preview_page(job_id: str, page: int, mode: str = Query("source", pattern="^(source|layout|span)$")):
        job = get_job(job_id)
        if job["suffix"] != ".pdf" or not 1 <= page <= 200:
            raise HTTPException(404, "Trang không tồn tại.")
        try:
            info = json.loads((await source_preview(job, mode=mode)).read_text(encoding="utf-8"))
            if page > info["pages"]:
                raise HTTPException(404, "Trang không tồn tại.")
            path = await source_preview(job, page, mode)
        except asyncio.TimeoutError:
            raise HTTPException(504, "Xem trước quá thời gian 30 giây.")
        return FileResponse(path, media_type="image/png")

    @app.get("/api/jobs/{job_id}/visualizations/{mode}")
    async def visualization_pdf(job_id: str, mode: str):
        index = inspection_index(job_id)
        if mode not in {"layout", "span"} or mode not in index.get("visualizations", []):
            raise HTTPException(404, "Chưa có bản khoanh vùng MinerU.")
        path = data / job_id / "inspection" / f"{mode}.pdf"
        if path.is_symlink() or not path.is_file():
            raise HTTPException(404, "Không tìm thấy bản khoanh vùng.")
        return FileResponse(path, media_type="application/pdf", filename=f"mineru-{mode}.pdf", content_disposition_type="attachment")

    def inspection_index(job_id: str):
        job = get_job(job_id)
        path = data / job_id / "inspection/index.json"
        if not path.is_file():
            return dict(available=False, crops=[], total=0, captured=0, truncated=False,
                        reason="Đang chờ engine tạo crop." if job["status"] in {"queued", "processing"}
                        else "Phiên này chưa lưu crop. Upload và xử lý lại để xem crop thực tế.")
        result = json.loads(path.read_text(encoding="utf-8"))
        result["available"] = True
        return result

    @app.get("/api/jobs/{job_id}/inspection")
    async def inspection(job_id: str, offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100)):
        result = inspection_index(job_id)
        result["crops"] = result["crops"][offset:offset + limit]
        result["offset"] = offset
        return result

    @app.get("/api/jobs/{job_id}/crops/{filename}")
    async def crop_image(job_id: str, filename: str):
        index = inspection_index(job_id)
        if not re.fullmatch(r"crop-[0-9]{6,}\.png", filename) or filename not in {c["filename"] for c in index["crops"]}:
            raise HTTPException(404, "Crop không tồn tại.")
        base = data / job_id / "inspection"
        path = base / filename
        if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()) or not path.is_file():
            raise HTTPException(404, "Crop không tồn tại.")
        return FileResponse(path, media_type="image/png")

    @app.get("/api/jobs/{job_id}/artifacts/{name:path}")
    async def artifact(job_id: str, name: str, download: bool = False):
        job = get_job(job_id)
        if job["status"] != "completed":
            raise HTTPException(409, "Chưa có kết quả.")
        allowed = set(job["manifest"]["artifacts"]) | {"manifest.json"}
        base = data / job_id / "result"
        path = base / name
        if name not in allowed or not path.resolve().is_relative_to(base.resolve()) or path.is_symlink() or not path.is_file():
            raise HTTPException(404, "Không tìm thấy artifact.")
        media = "application/json" if path.suffix == ".json" else "text/plain; charset=utf-8" if path.suffix == ".md" else None
        return FileResponse(path, media_type=media, filename=path.name, content_disposition_type="attachment" if download else "inline")

    app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="ui")
    return app


app = create_app()
