from __future__ import annotations

import argparse
import shutil
import unicodedata
from pathlib import Path
from typing import Any
from uuid import uuid4

from .processing import DocumentProcessor
from .settings import get_settings
from .worker import configure_mineru_environment


class LocalFixtureStorage:
    def __init__(self, image: Path) -> None:
        self.image = image

    def download_source(self, _job: dict[str, Any], destination: Path) -> None:
        shutil.copyfile(self.image, destination)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the service wrapper against the bundled Vietnamese fixture"
    )
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--expected", type=Path, required=True)
    arguments = parser.parse_args()
    settings = get_settings()
    configure_mineru_environment(settings)
    processor = DocumentProcessor(settings, LocalFixtureStorage(arguments.image))  # type: ignore[arg-type]
    job = {
        "id": uuid4(),
        "document_id": "service-wrapper-smoke",
        "source_bucket": "documents",
        "source_object_key": f"incoming/{arguments.image.name}",
        "source_version_id": None,
        "source_etag": "local-fixture",
        "source_size_bytes": arguments.image.stat().st_size,
        "parse_method": "ocr",
    }
    bundle = processor.prepare(job)
    try:
        for name in ("document.md", "content_list.json"):
            raw = bundle.final_files[name].read_text(encoding="utf-8")
            if raw != unicodedata.normalize("NFC", raw):
                raise SystemExit(f"FAIL: {name} is not Unicode NFC")
            if "�" in raw or "□" in raw:
                raise SystemExit(f"FAIL: {name} contains replacement glyphs")
        actual_raw = bundle.final_files["document.md"].read_text(encoding="utf-8")
        actual = actual_raw.strip()
        expected = unicodedata.normalize(
            "NFC", arguments.expected.read_text(encoding="utf-8")
        ).strip()
        if actual != expected:
            raise SystemExit("FAIL: wrapper OCR output differs from expected Markdown")
        print("PASS: service wrapper output matches 5/5 Vietnamese lines")
    finally:
        bundle.cleanup()


if __name__ == "__main__":
    main()
