"""Web-only instrumentation: capture real recognizer inputs without editing MinerU."""
from __future__ import annotations

import io
import json
import os
import shutil
import threading
from pathlib import Path


class CropRecorder:
    MAX_CROPS = 1000
    MAX_BYTES = 64 * 1024 * 1024

    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.records = []
        self.total = self.bytes = 0
        self.error = None
        self.visualizations = []
        self.flush()

    def flush(self):
        with self.lock:
            payload = dict(schema_version=1, provenance="vietocr_recognizer_input",
                           total=self.total, captured=len(self.records),
                           truncated=self.total > len(self.records), error=self.error,
                           crops=self.records, visualizations=self.visualizations)
            pending = self.directory / "index.tmp"
            pending.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            pending.replace(self.directory / "index.json")

    def begin(self, images, convert):
        records = []
        with self.lock:
            for image in images:
                self.total += 1
                record = None
                if len(self.records) < self.MAX_CROPS and self.bytes < self.MAX_BYTES:
                    pil = convert(image)
                    # Reject oversized diagnostic images; inference still uses the original.
                    if pil.width * pil.height <= 8_000_000:
                        output = io.BytesIO()
                        pil.save(output, format="PNG")
                        payload = output.getvalue()
                        if self.bytes + len(payload) <= self.MAX_BYTES:
                            filename = f"crop-{self.total:06d}.png"
                            (self.directory / filename).write_bytes(payload)
                            self.bytes += len(payload)
                            record = dict(id=self.total, filename=filename, width=pil.width,
                                          height=pil.height, text=None, confidence=None)
                            self.records.append(record)
                records.append(record)
            self.flush()
        return records

    def install(self, recognizer, convert):
        original = recognizer.__call__
        recorder = self

        def capture(instance, images, *args, **kwargs):
            records = []
            try:
                records = recorder.begin(images, convert)
            except Exception as exc:
                recorder.error = f"Không lưu được một số crop: {type(exc).__name__}"
            # Preserve the exact inference return value, exceptions, options and ordering.
            result = original(instance, images, *args, **kwargs)
            try:
                with recorder.lock:
                    for record, (text, confidence) in zip(records, result[0]):
                        if record is not None:
                            record.update(text=text, confidence=float(confidence))
                    recorder.flush()
            except Exception as exc:
                recorder.error = f"Không cập nhật được crop: {type(exc).__name__}"
            return result

        recognizer.__call__ = capture
        return original


def main():
    from mineru_vietocr_engine import cli

    recorder = CropRecorder(Path(os.environ["OCR_WEB_INSPECTION"]))
    configure = cli.configure_runtime

    def configure_and_capture(*args, **kwargs):
        value = configure(*args, **kwargs)
        # Import only AFTER the engine configures environment/global model paths.
        from mineru.model.ocr.vietocr_recognizer import VietOCRRecognizer, _to_pil_rgb
        recorder.install(VietOCRRecognizer, _to_pil_rgb)
        from mineru.cli import common
        original_parse = common.do_parse

        def parse_with_visualizations(*parse_args, **parse_kwargs):
            # Use MinerU's own exported visualization options and drawing routines.
            parse_kwargs.update(f_draw_layout_bbox=True, f_draw_span_bbox=True)
            result = original_parse(*parse_args, **parse_kwargs)
            raw = Path(parse_kwargs["output_dir"])
            for mode in ("layout", "span"):
                matches = list(raw.rglob(f"document_{mode}.pdf"))
                if len(matches) == 1 and not matches[0].is_symlink() and matches[0].resolve().is_relative_to(raw.resolve()):
                    shutil.copyfile(matches[0], recorder.directory / f"{mode}.pdf")
                    recorder.visualizations.append(mode)
            recorder.flush()
            return result

        common.do_parse = parse_with_visualizations
        return value

    cli.configure_runtime = configure_and_capture
    try:
        return cli.main()
    finally:
        try:
            recorder.flush()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
