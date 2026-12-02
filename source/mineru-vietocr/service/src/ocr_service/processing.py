from __future__ import annotations

import hashlib
import importlib.metadata
import json
import re
import shutil
import tempfile
import time
import unicodedata
import warnings
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from PIL import Image, UnidentifiedImageError

from .errors import (
    CorruptSourceError,
    DocumentTooLongError,
    GpuOutOfMemoryError,
    ImageTooLargeError,
    MultiFrameImageError,
    RetryableServiceError,
    UnsafeArchiveError,
    UnsupportedFormatError,
)
from .settings import Settings
from .storage import ObjectStorage, sha256_file


PIPELINE_FORMATS = {"pdf", "png", "jpeg", "jpg", "jp2", "webp", "gif", "bmp", "tiff"}
IMAGE_FORMATS = PIPELINE_FORMATS - {"pdf"}
OFFICE_FORMATS = {"docx", "pptx", "xlsx"}
TEXT_FORMATS = {"txt", "text"}


def safe_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-")[:80]
    if cleaned == value and cleaned:
        return cleaned
    suffix = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"{cleaned or 'document'}-{suffix}"


def normalize_text_file(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    normalized = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    path.write_text(normalized, encoding="utf-8", newline="\n")


def package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


@dataclass
class PreparedBundle:
    root: Path
    detected_format: str
    processor: str
    page_count: int
    duration_seconds: float
    final_files: dict[str, Path]
    debug_files: dict[str, Path]

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


class DocumentProcessor:
    def __init__(self, settings: Settings, storage: ObjectStorage) -> None:
        self.settings = settings
        self.storage = storage

    def prepare(self, job: dict[str, Any]) -> PreparedBundle:
        self.settings.output_tmp_root.mkdir(parents=True, exist_ok=True)
        root = Path(
            tempfile.mkdtemp(
                prefix=f"{job['id']}-", dir=str(self.settings.output_tmp_root)
            )
        )
        source_suffix = Path(job["source_object_key"]).suffix[:16]
        source_path = root / f"source{source_suffix}"
        output_dir = root / "output"
        try:
            self.storage.download_source(job, source_path)
            detected_format = self._detect_format(source_path)
            page_count = self._validate_source(source_path, detected_format)
            started = time.perf_counter()
            if detected_format in TEXT_FORMATS:
                bundle = self._prepare_text(source_path, output_dir)
                processor = "text_passthrough"
            else:
                bundle = self._prepare_mineru(
                    source_path,
                    output_dir,
                    detected_format,
                    requested_parse_method=job["parse_method"],
                )
                processor = (
                    "office_native"
                    if detected_format in OFFICE_FORMATS
                    else "mineru_pipeline"
                )
                if page_count == 0:
                    page_count = self._infer_page_count(bundle[0]["content_list.json"])
            duration = time.perf_counter() - started
            return PreparedBundle(
                root=root,
                detected_format=detected_format,
                processor=processor,
                page_count=page_count,
                duration_seconds=duration,
                final_files=bundle[0],
                debug_files=bundle[1],
            )
        except Exception:
            shutil.rmtree(root, ignore_errors=True)
            raise

    def _detect_format(self, source_path: Path) -> str:
        if source_path.suffix.lower() == ".txt":
            return "txt"
        try:
            from mineru.utils.guess_suffix_or_lang import guess_suffix_by_path

            detected = str(guess_suffix_by_path(source_path)).lower()
        except Exception as exc:
            raise CorruptSourceError(f"failed to identify source format: {exc}") from exc
        if detected == "jpeg":
            return "jpeg"
        if detected not in PIPELINE_FORMATS | OFFICE_FORMATS | TEXT_FORMATS:
            raise UnsupportedFormatError(f"unsupported source format: {detected}")
        return detected

    def _validate_source(self, source_path: Path, detected_format: str) -> int:
        if detected_format == "pdf":
            try:
                import pypdfium2 as pdfium

                document = pdfium.PdfDocument(str(source_path))
                try:
                    page_count = len(document)
                finally:
                    document.close()
            except Exception as exc:
                raise CorruptSourceError(f"invalid PDF: {exc}") from exc
            if page_count > self.settings.max_pdf_pages:
                raise DocumentTooLongError(
                    f"PDF has {page_count} pages; limit is {self.settings.max_pdf_pages}"
                )
            if page_count == 0:
                raise CorruptSourceError("PDF contains no pages")
            return page_count

        if detected_format in IMAGE_FORMATS:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(source_path) as image:
                        frame_count = int(getattr(image, "n_frames", 1))
                        if frame_count != 1:
                            raise MultiFrameImageError(
                                "animated or multi-page images are not supported; "
                                "submit each frame/page as a separate source"
                            )
                        pixels = image.width * image.height
                        if pixels > self.settings.max_image_pixels:
                            raise ImageTooLargeError(
                                f"image has {pixels} pixels; limit is "
                                f"{self.settings.max_image_pixels}"
                            )
                        # Decode now so truncated/corrupt payloads fail before MinerU starts.
                        image.load()
            except (Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
                raise ImageTooLargeError("image exceeds Pillow decompression limits") from exc
            except (ImageTooLargeError, MultiFrameImageError):
                raise
            except (UnidentifiedImageError, OSError, EOFError) as exc:
                raise CorruptSourceError(f"invalid image: {exc}") from exc
            return 1

        if detected_format in OFFICE_FORMATS:
            self._validate_office_archive(source_path, detected_format)
            return 0
        if detected_format in TEXT_FORMATS:
            return 1
        raise UnsupportedFormatError(f"unsupported source format: {detected_format}")

    @staticmethod
    def _infer_page_count(content_list: Path) -> int:
        try:
            items = json.loads(content_list.read_text(encoding="utf-8"))
            page_indexes = [
                int(item["page_idx"])
                for item in items
                if isinstance(item, dict) and item.get("page_idx") is not None
            ]
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise CorruptSourceError(
                f"MinerU produced an invalid content list: {exc}"
            ) from exc
        return max(page_indexes, default=-1) + 1

    def _validate_office_archive(self, source_path: Path, detected_format: str) -> None:
        required_member = {
            "docx": "word/document.xml",
            "pptx": "ppt/presentation.xml",
            "xlsx": "xl/workbook.xml",
        }[detected_format]
        try:
            with zipfile.ZipFile(source_path) as archive:
                members = archive.infolist()
                if len(members) > self.settings.max_office_entries:
                    raise UnsafeArchiveError(
                        f"Office archive has {len(members)} entries; limit is "
                        f"{self.settings.max_office_entries}"
                    )
                total_uncompressed = 0
                normalized_names: set[str] = set()
                for member in members:
                    normalized_name = member.filename.replace("\\", "/")
                    path = PurePosixPath(normalized_name)
                    if (
                        path.is_absolute()
                        or ".." in path.parts
                        or any(ord(character) < 32 for character in normalized_name)
                    ):
                        raise UnsafeArchiveError(
                            "Office archive contains an unsafe member path"
                        )
                    if member.flag_bits & 0x1:
                        raise UnsafeArchiveError(
                            "encrypted Office archive members are not supported"
                        )
                    if normalized_name in normalized_names:
                        raise UnsafeArchiveError(
                            "Office archive contains duplicate member names"
                        )
                    lowered_name = normalized_name.lower()
                    if (
                        lowered_name.endswith("vbaproject.bin")
                        or "/activex/" in lowered_name
                        or "/embeddings/" in lowered_name
                    ):
                        raise UnsafeArchiveError(
                            "Office macros, ActiveX, and embedded objects are not supported"
                        )
                    unix_mode = (member.external_attr >> 16) & 0o170000
                    if unix_mode == 0o120000:
                        raise UnsafeArchiveError(
                            "Office archive symbolic links are not supported"
                        )
                    total_uncompressed += member.file_size
                    if total_uncompressed > self.settings.max_office_uncompressed_bytes:
                        raise UnsafeArchiveError(
                            "Office archive exceeds the uncompressed byte limit"
                        )
                    if member.file_size:
                        if member.compress_size == 0:
                            raise UnsafeArchiveError(
                                "Office archive contains an invalid compressed member"
                            )
                        ratio = member.file_size / member.compress_size
                        if ratio > self.settings.max_office_compression_ratio:
                            raise UnsafeArchiveError(
                                "Office archive contains a suspicious compression ratio"
                            )
                    normalized_names.add(normalized_name)
                if "[Content_Types].xml" not in normalized_names:
                    raise CorruptSourceError(
                        "Office archive is missing [Content_Types].xml"
                    )
                if required_member not in normalized_names:
                    raise CorruptSourceError(
                        f"Office archive is missing {required_member}"
                    )
                corrupt_member = archive.testzip()
                if corrupt_member is not None:
                    raise CorruptSourceError(
                        f"Office archive member failed CRC validation: {corrupt_member}"
                    )
        except (UnsafeArchiveError, CorruptSourceError):
            raise
        except (zipfile.BadZipFile, OSError, EOFError) as exc:
            raise CorruptSourceError(f"invalid Office archive: {exc}") from exc

    def _prepare_text(
        self, source_path: Path, output_dir: Path
    ) -> tuple[dict[str, Path], dict[str, Path]]:
        try:
            text = source_path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise CorruptSourceError("TXT input must be UTF-8 or UTF-8 with BOM") from exc
        text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
        output_dir.mkdir(parents=True, exist_ok=True)
        markdown = output_dir / "document.md"
        content_list = output_dir / "content_list.json"
        markdown.write_text(text, encoding="utf-8", newline="\n")
        content_list.write_text(
            json.dumps(
                [
                    {
                        "type": "text",
                        "text": text,
                        "bbox": None,
                        "page_idx": 0,
                    }
                ],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return {"document.md": markdown, "content_list.json": content_list}, {}

    def _prepare_mineru(
        self,
        source_path: Path,
        output_dir: Path,
        detected_format: str,
        *,
        requested_parse_method: str,
    ) -> tuple[dict[str, Path], dict[str, Path]]:
        from mineru.cli.common import do_parse, read_fn

        parse_method = "ocr" if detected_format in IMAGE_FORMATS else requested_parse_method
        stem = "document"
        try:
            do_parse(
                output_dir=str(output_dir),
                pdf_file_names=[stem],
                pdf_bytes_list=[read_fn(source_path, file_suffix=detected_format)],
                p_lang_list=["vi"],
                backend="pipeline",
                parse_method=parse_method,
                formula_enable=True,
                table_enable=True,
                f_draw_layout_bbox=False,
                f_draw_span_bbox=False,
                f_dump_md=True,
                f_dump_middle_json=True,
                f_dump_model_output=True,
                f_dump_orig_pdf=False,
                f_dump_content_list=True,
            )
        except Exception as exc:
            message = str(exc).lower()
            if "out of memory" in message and "cuda" in message:
                raise GpuOutOfMemoryError(str(exc)) from exc
            raise RetryableServiceError(
                f"MinerU processing failed: {exc}"
            ) from exc

        markdown = self._find_required(output_dir, "document.md")
        content_list = self._find_required(output_dir, "document_content_list.json")
        content_list_v2 = self._find_optional(output_dir, "document_content_list_v2.json")
        middle = self._find_optional(output_dir, "document_middle.json")
        model = self._find_optional(output_dir, "document_model.json")

        final_files: dict[str, Path] = {
            "document.md": markdown,
            "content_list.json": content_list,
        }
        if content_list_v2:
            final_files["content_list_v2.json"] = content_list_v2
        debug_files: dict[str, Path] = {}
        if middle:
            debug_files["middle.json"] = middle
        if model:
            debug_files["model.json"] = model

        for path in [*final_files.values(), *debug_files.values()]:
            normalize_text_file(path)

        for images_dir in sorted(output_dir.rglob("images")):
            if not images_dir.is_dir():
                continue
            for image in sorted(item for item in images_dir.rglob("*") if item.is_file()):
                final_files[f"images/{image.relative_to(images_dir).as_posix()}"] = image
        return final_files, debug_files

    @staticmethod
    def _find_required(root: Path, name: str) -> Path:
        result = DocumentProcessor._find_optional(root, name)
        if result is None:
            raise CorruptSourceError(f"MinerU did not produce required artifact {name}")
        return result

    @staticmethod
    def _find_optional(root: Path, name: str) -> Path | None:
        matches = sorted(root.rglob(name))
        return matches[0] if matches else None

    def upload(self, job: dict[str, Any], bundle: PreparedBundle) -> dict[str, Any]:
        from mineru.model.ocr.vietocr_recognizer import CONFIG_FILES

        document_segment = safe_segment(job["document_id"])
        result_prefix = f"{document_segment}/{job['id']}"
        debug_prefix = str(job["id"])
        artifacts: dict[str, Any] = {}
        total_bytes = 0

        for relative_name, path in sorted(bundle.final_files.items()):
            metadata = self.storage.upload_file(
                self.settings.results_bucket,
                f"{result_prefix}/{relative_name}",
                path,
            )
            artifacts[relative_name] = metadata
            total_bytes += metadata["size"]

        debug_artifacts: dict[str, Any] = {}
        for relative_name, path in sorted(bundle.debug_files.items()):
            metadata = self.storage.upload_file(
                self.settings.debug_bucket,
                f"{debug_prefix}/{relative_name}",
                path,
            )
            debug_artifacts[relative_name] = metadata
            total_bytes += metadata["size"]

        manifest = {
            "schema_version": 1,
            "job_id": str(job["id"]),
            "document_id": job["document_id"],
            "source": {
                "bucket": job["source_bucket"],
                "object_key": job["source_object_key"],
                "version_id": job.get("source_version_id"),
                "etag": job["source_etag"],
                "size": job["source_size_bytes"],
            },
            "processor": bundle.processor,
            "detected_format": bundle.detected_format,
            "requested_parse_method": job["parse_method"],
            "effective_parse_method": self._effective_parse_method(job, bundle),
            "page_count": bundle.page_count,
            "engine": {
                "language": "vi",
                "backend": "pipeline",
                "table_enable": True,
                "formula_enable": True,
                "mineru_version": package_version("mineru"),
                "vietocr_version": package_version("vietocr"),
                "torch_version": package_version("torch"),
                "vietocr_config": "vgg_transformer",
                "vietocr_config_sha256": sha256_file(
                    CONFIG_FILES["vgg_transformer"]
                ),
                "vietocr_weights_sha256": self.settings.vietocr_weights_sha256,
            },
            "artifacts": artifacts,
            "debug_artifacts": debug_artifacts,
            "metrics": {
                "duration_seconds": round(bundle.duration_seconds, 3),
                "page_count": bundle.page_count,
                "artifact_bytes": total_bytes,
            },
        }
        manifest_key = f"{result_prefix}/manifest.json"
        manifest_metadata = self.storage.upload_json(
            self.settings.results_bucket, manifest_key, manifest
        )
        return {
            "manifest_bucket": self.settings.results_bucket,
            "manifest_object_key": manifest_key,
            "manifest": manifest_metadata,
            "artifacts": artifacts,
            "processor": bundle.processor,
            "detected_format": bundle.detected_format,
            "metrics": manifest["metrics"],
        }

    @staticmethod
    def _effective_parse_method(
        job: dict[str, Any], bundle: PreparedBundle
    ) -> str | None:
        if bundle.processor != "mineru_pipeline":
            return None
        if bundle.detected_format in IMAGE_FORMATS:
            return "ocr"
        return str(job["parse_method"])

    def cleanup_failed_result(self, job: dict[str, Any]) -> None:
        document_segment = safe_segment(job["document_id"])
        self.storage.delete_prefix(
            self.settings.results_bucket,
            f"{document_segment}/{job['id']}/",
        )


def verify_weights(path: Path, expected_sha256: str) -> None:
    if not path.is_file():
        raise RuntimeError(f"VietOCR checkpoint is missing: {path}")
    actual = sha256_file(path)
    if actual != expected_sha256:
        raise RuntimeError(
            f"VietOCR checkpoint checksum mismatch: expected {expected_sha256}, got {actual}"
        )
