"""Resident document runner: one configured MinerU model cache for a GPU process."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unicodedata
import uuid
from pathlib import Path

from . import cli
from .settings import Settings

SERVE_VERSION = "1.0.0"


class DocumentEngine:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.model_instance_id = uuid.uuid4().hex
        self.model_dir = settings.bundle / "models/mineru-pipeline"
        self.weights = settings.bundle / "models/vietocr/vgg_transformer.pth"
        cli.verify_assets(self.model_dir, self.weights, cli.VIETOCR_SHA256)
        self.device = cli._check_device(settings.device)
        cli.configure_runtime(self.model_dir, self.weights, device=self.device,
                              batch_size=settings.batch_size, window_size=settings.window_size,
                              config_path=settings.data / "runtime/mineru.json")
        os.environ["MINERU_DEVICE_MODE"] = self.device
        os.environ["MINERU_ENABLE_PIPELINE_INFERENCE_LOCKS"] = "true"
        from mineru.cli.common import do_parse, read_fn
        self.do_parse, self.read_fn = do_parse, read_fn

    def details(self):
        import torch
        return dict(engine_version=SERVE_VERSION, architecture="resident-document-worker",
                    inference_runtime="pytorch", model="mineru-vietocr", backend="pipeline", language="vi",
                    mineru=cli._version("mineru"), vietocr=cli._version("vietocr"), torch=torch.__version__,
                    gpu=torch.cuda.get_device_name(self.device), device=self.device,
                    gpu_memory_bytes=torch.cuda.memory_allocated(self.device),
                    worker_pid=os.getpid(), model_instance_id=self.model_instance_id,
                    checkpoint_sha256=cli.VIETOCR_SHA256,
                    window_size=self.settings.window_size, batch_size=self.settings.batch_size)

    def warmup(self):
        fixture = self.settings.bundle / "examples/mineru_vi_test.png"
        expected = self.settings.bundle / "examples/expected/mineru_vi_test.md"
        with tempfile.TemporaryDirectory(prefix="warmup-", dir=self.settings.data) as temp:
            destination = Path(temp) / "result"
            self.process(fixture, destination, parse_method="ocr", inspection=False)
            text = (destination / "document.md").read_text(encoding="utf-8")
            lines = [line.strip() for line in expected.read_text(encoding="utf-8").splitlines() if line.strip()]
            if len(lines) != 5 or any(line not in text for line in lines):
                raise RuntimeError("Vietnamese startup acceptance failed: expected exact 5/5 lines")

    def process(self, source: Path, destination: Path, *, parse_method="auto", inspection=False, storing=lambda: None):
        settings = self.settings
        started = time.perf_counter()
        suffix = cli._validate_input(source, settings.max_bytes, settings.max_pages, settings.max_pixels)
        if parse_method not in {"auto", "ocr"}:
            raise ValueError("parse_method must be auto or ocr")
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="partial-", dir=destination.parent) as scratch:
            work = Path(scratch)
            snapshot = work / f"input{suffix}"
            shutil.copyfile(source, snapshot)
            final = work / "final"
            final.mkdir()
            recorder = None
            original_recognizer = None
            if inspection:
                from web_demo.engine_runner import CropRecorder
                from mineru.model.ocr.vietocr_recognizer import VietOCRRecognizer, _to_pil_rgb
                recorder = CropRecorder(final / "inspection")
                original_recognizer = recorder.install(VietOCRRecognizer, _to_pil_rgb)
            try:
                if suffix == ".txt":
                    text = unicodedata.normalize("NFC", snapshot.read_text(encoding="utf-8-sig")).replace("\r\n", "\n").replace("\r", "\n")
                    if "\ufffd" in text or "\u25a1" in text:
                        raise ValueError("Input contains replacement or missing-character glyphs")
                    (final / "document.md").write_text(text, encoding="utf-8")
                    (final / "content_list.json").write_text(json.dumps([dict(type="text", text=text, page_idx=0, bbox=None)], ensure_ascii=False), encoding="utf-8")
                    processor, effective_method = "text_passthrough", None
                    artifacts = {name: dict(sha256=cli.sha256_file(final / name), size=(final / name).stat().st_size) for name in ("document.md", "content_list.json")}
                    storing()
                else:
                    raw = work / "raw"
                    effective_method = "ocr" if suffix in cli.IMAGE_SUFFIXES else parse_method
                    self.do_parse(output_dir=str(raw), pdf_file_names=["document"],
                                  pdf_bytes_list=[self.read_fn(snapshot, file_suffix="tiff" if suffix == ".tif" else suffix.lstrip("."))],
                                  p_lang_list=["vi"], backend="pipeline", parse_method=effective_method,
                                  formula_enable=True, table_enable=True, f_draw_layout_bbox=inspection,
                                  f_draw_span_bbox=inspection, f_dump_md=True, f_dump_middle_json=False,
                                  f_dump_model_output=False, f_dump_orig_pdf=False, f_dump_content_list=True)
                    storing()
                    artifacts = cli._extract_artifacts(raw, final)
                    processor = "office_native" if suffix in {".docx", ".pptx", ".xlsx"} else "mineru_pipeline"
                    if processor == "office_native":
                        effective_method = None
                    if recorder:
                        for mode in ("layout", "span"):
                            matches = list(raw.rglob(f"document_{mode}.pdf"))
                            if len(matches) == 1:
                                cli._copy_artifact(matches[0], final / "inspection" / f"{mode}.pdf", raw)
                                recorder.visualizations.append(mode)
                if recorder:
                    recorder.flush()
                    for file in (final / "inspection").iterdir():
                        if file.is_file() and not file.is_symlink():
                            name = file.relative_to(final).as_posix()
                            artifacts[name] = dict(sha256=cli.sha256_file(file), size=file.stat().st_size)
                manifest = dict(schema_version=1, input=dict(name=source.name, sha256=cli.sha256_file(snapshot), size=snapshot.stat().st_size),
                                engine={**self.details(), "table_enable": True, "formula_enable": True},
                                processor=processor, parse_method=effective_method,
                                duration_seconds=round(time.perf_counter() - started, 3), artifacts=artifacts)
                marker = final / "manifest.json"
                marker.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                # Ensure the completion marker and files are durable before SQLite completion.
                for file in final.rglob("*"):
                    if file.is_file():
                        with file.open("rb") as stream:
                            os.fsync(stream.fileno())
                for directory in [*sorted((p for p in final.rglob("*") if p.is_dir()), reverse=True), final]:
                    fd = os.open(directory, os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                os.replace(final, destination)
                fd = os.open(destination.parent, os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
                return manifest
            finally:
                if original_recognizer is not None:
                    VietOCRRecognizer.__call__ = original_recognizer
