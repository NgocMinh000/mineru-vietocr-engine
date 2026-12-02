from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from PIL import Image

from ocr_service.errors import (
    CorruptSourceError,
    ImageTooLargeError,
    MultiFrameImageError,
    UnsafeArchiveError,
)
from ocr_service.processing import DocumentProcessor, PreparedBundle, safe_segment
from ocr_service.settings import Settings


class FakeStorage:
    def __init__(self, source: bytes = b"") -> None:
        self.source = source
        self.calls: list[tuple[str, str]] = []
        self.last_json: dict[str, Any] | None = None

    def download_source(self, _job: dict[str, Any], destination: Path) -> None:
        destination.write_bytes(self.source)

    def upload_file(
        self, bucket: str, object_key: str, path: Path
    ) -> dict[str, Any]:
        self.calls.append((bucket, object_key))
        return {
            "bucket": bucket,
            "object_key": object_key,
            "size": path.stat().st_size,
            "sha256": "0" * 64,
            "content_type": "application/octet-stream",
        }

    def upload_json(
        self, bucket: str, object_key: str, value: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls.append((bucket, object_key))
        self.last_json = value
        payload = json.dumps(value).encode()
        return {
            "bucket": bucket,
            "object_key": object_key,
            "size": len(payload),
            "sha256": "1" * 64,
            "content_type": "application/json",
        }


def settings(tmp_path: Path, **overrides: Any) -> Settings:
    return Settings(
        internal_token="0123456789abcdef0123456789abcdef",
        output_tmp_root=tmp_path,
        _env_file=None,
        **overrides,
    )


def text_job() -> dict:
    return {
        "id": uuid4(),
        "document_id": "Tài liệu/01",
        "source_bucket": "documents",
        "source_object_key": "incoming/test.txt",
        "source_version_id": None,
        "source_etag": "etag",
        "source_size_bytes": 32,
        "parse_method": "auto",
    }


def test_txt_passthrough_is_utf8_nfc_and_manifest_is_uploaded_last(tmp_path: Path) -> None:
    fake = FakeStorage("Cộng hòa\r\nViệt Nam".encode("utf-8"))
    processor = DocumentProcessor(settings(tmp_path), fake)  # type: ignore[arg-type]
    job = text_job()
    bundle = processor.prepare(job)
    try:
        assert bundle.processor == "text_passthrough"
        assert bundle.final_files["document.md"].read_text(encoding="utf-8") == "Cộng hòa\nViệt Nam"
        content = json.loads(bundle.final_files["content_list.json"].read_text())
        assert content[0]["bbox"] is None
        result = processor.upload(job, bundle)
        assert result["manifest_object_key"].endswith("/manifest.json")
        assert fake.calls[-1][1].endswith("/manifest.json")
        assert fake.last_json is not None
        assert fake.last_json["effective_parse_method"] is None
        assert len(fake.last_json["engine"]["vietocr_config_sha256"]) == 64
    finally:
        bundle.cleanup()


def test_invalid_txt_encoding_is_rejected(tmp_path: Path) -> None:
    fake = FakeStorage(b"\xff\xfe\x00")
    processor = DocumentProcessor(settings(tmp_path), fake)  # type: ignore[arg-type]
    with pytest.raises(CorruptSourceError, match="UTF-8"):
        processor.prepare(text_job())


def test_image_pixel_limit(tmp_path: Path) -> None:
    source = tmp_path / "large.png"
    Image.new("RGB", (10, 10)).save(source)
    processor = DocumentProcessor(
        settings(tmp_path / "work", max_image_pixels=50), FakeStorage()
    )  # type: ignore[arg-type]
    with pytest.raises(ImageTooLargeError):
        processor._validate_source(source, "png")


def test_multi_frame_image_is_rejected_instead_of_silently_truncated(
    tmp_path: Path,
) -> None:
    source = tmp_path / "animated.gif"
    first = Image.new("RGB", (2, 2), "white")
    second = Image.new("RGB", (2, 2), "black")
    first.save(source, save_all=True, append_images=[second], format="GIF")
    processor = DocumentProcessor(settings(tmp_path / "work"), FakeStorage())  # type: ignore[arg-type]
    with pytest.raises(MultiFrameImageError):
        processor._validate_source(source, "gif")


def write_office_archive(path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def test_office_archive_validation_accepts_bounded_docx(tmp_path: Path) -> None:
    source = tmp_path / "safe.docx"
    write_office_archive(
        source,
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"<document/>",
        },
    )
    processor = DocumentProcessor(settings(tmp_path / "work"), FakeStorage())  # type: ignore[arg-type]
    assert processor._validate_source(source, "docx") == 0


@pytest.mark.parametrize(
    "members",
    [
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"<document/>",
            "../outside": b"bad",
        },
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"A" * 10_000,
        },
    ],
)
def test_office_archive_rejects_unsafe_paths_and_compression_bombs(
    tmp_path: Path, members: dict[str, bytes]
) -> None:
    source = tmp_path / "unsafe.docx"
    write_office_archive(source, members)
    processor = DocumentProcessor(
        settings(tmp_path / "work", max_office_compression_ratio=10), FakeStorage()
    )  # type: ignore[arg-type]
    with pytest.raises(UnsafeArchiveError):
        processor._validate_source(source, "docx")


def test_office_archive_rejects_too_many_members(tmp_path: Path) -> None:
    source = tmp_path / "large.docx"
    write_office_archive(
        source,
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"<document/>",
            "docProps/core.xml": b"<core/>",
        },
    )
    processor = DocumentProcessor(
        settings(tmp_path / "work", max_office_entries=2), FakeStorage()
    )  # type: ignore[arg-type]
    with pytest.raises(UnsafeArchiveError, match="entries"):
        processor._validate_source(source, "docx")


def test_invalid_office_zip_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "invalid.docx"
    source.write_bytes(b"not-a-zip")
    processor = DocumentProcessor(settings(tmp_path / "work"), FakeStorage())  # type: ignore[arg-type]
    with pytest.raises(CorruptSourceError, match="invalid Office archive"):
        processor._validate_source(source, "docx")


def test_page_count_is_inferred_from_mineru_content_list(tmp_path: Path) -> None:
    content = tmp_path / "content_list.json"
    content.write_text(
        json.dumps([{"page_idx": 0}, {"page_idx": 2}, {"type": "image"}]),
        encoding="utf-8",
    )
    assert DocumentProcessor._infer_page_count(content) == 3


@pytest.mark.parametrize(
    ("processor_name", "detected_format", "requested", "expected"),
    [
        ("mineru_pipeline", "pdf", "auto", "auto"),
        ("mineru_pipeline", "pdf", "ocr", "ocr"),
        ("mineru_pipeline", "png", "auto", "ocr"),
        ("office_native", "docx", "ocr", None),
        ("text_passthrough", "txt", "auto", None),
    ],
)
def test_effective_parse_method_reports_only_applied_options(
    tmp_path: Path,
    processor_name: str,
    detected_format: str,
    requested: str,
    expected: str | None,
) -> None:
    processor = DocumentProcessor(settings(tmp_path / "work"), FakeStorage())  # type: ignore[arg-type]
    bundle = PreparedBundle(
        root=tmp_path,
        detected_format=detected_format,
        processor=processor_name,
        page_count=1,
        duration_seconds=0,
        final_files={},
        debug_files={},
    )
    assert processor._effective_parse_method(
        {"parse_method": requested}, bundle
    ) == expected


def test_safe_segment_prevents_object_prefix_injection() -> None:
    segment = safe_segment("../khách/hàng")
    assert "/" not in segment
    assert ".." not in segment
    assert segment.endswith("-" + __import__("hashlib").sha256("../khách/hàng".encode()).hexdigest()[:12])
