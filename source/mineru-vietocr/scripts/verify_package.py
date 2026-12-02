#!/usr/bin/env python3
"""Audit package completeness, boundaries, configs, and checksums."""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mineru.utils.ocr_language import validate_public_ocr_lang  # noqa: E402


REQUIRED = {
    "LICENSE.md",
    "MANIFEST.in",
    "PACKAGE_MANIFEST.sha256",
    "README.md",
    "THIRD_PARTY_NOTICES.md",
    "pyproject.toml",
    "examples/mineru_vi_test.png",
    "examples/expected/mineru_vi_test.md",
    "mineru/backend/pipeline/model_init.py",
    "mineru/model/ocr/pytorch_paddle.py",
    "mineru/model/ocr/vietocr_recognizer.py",
    "mineru/model/ocr/resources/vietocr_vgg_transformer.yml",
    "mineru/model/ocr/resources/vietocr_vgg_seq2seq.yml",
    "mineru/model/utils/tools/infer/predict_system.py",
    "mineru/utils/ocr_language.py",
    "scripts/benchmark_vietocr.py",
    "scripts/generate_manifest.py",
    "scripts/smoke_test.py",
    "benchmarks/README.md",
    "configs/vietocr_finetune_template.yml",
    "docs/INSTALLATION.md",
    "docs/PORTABLE_ENGINE.md",
    "mineru_vietocr_engine/cli.py",
    "mineru_vietocr_engine/serve.py",
    "mineru_vietocr_engine/server.py",
    "mineru_vietocr_engine/runtime.py",
    "mineru_vietocr_engine/worker.py",
    "mineru_vietocr_engine/store.py",
    "mineru_vietocr_engine/settings.py",
    "tests/test_engine_server.py",
    "scripts/smoke_engine_server.py",
    "scripts/export_engine_openapi.py",
    "docs/engine/openapi.json",
    "docs/ENGINE_SERVER.md",
    "docs/engine/API.md",
    "docs/engine/OPERATIONS.md",
    "docs/engine/ARCHITECTURE.md",
    "docs/engine/VALIDATION.md",
    "examples/engine/client.py",
    "portable/serve.sh",
    "portable/server/engine.env.example",
    "portable/server/mineru-vietocr.service",
    "portable/build_bundle.py",
    "portable/constraints.txt",
    "portable/install.sh",
    "portable/engine.sh",
    "portable/verify.sh",
    "portable/smoke.sh",
    "tests/test_portable_engine.py",
    "web_demo/app.py",
    "web_demo/engine_runner.py",
    "web_demo/preview_runner.py",
    "web_demo/static/docx-viewer.html",
    "web_demo/static/docx-viewer.js",
    "web_demo/static/docx-viewer.css",
    "web_demo/static/vendor/docx-preview-0.4.1.min.js",
    "web_demo/static/vendor/jszip-3.10.1.min.js",
    "web_demo/static/vendor/docx-preview.LICENSE",
    "web_demo/static/vendor/jszip.LICENSE",
    "web_demo/run.sh",
    "web_demo/README.md",
    "web_demo/static/index.html",
    "web_demo/static/app.js",
    "web_demo/static/style.css",
    "tests/test_web_demo.py",
    "scripts/smoke_web_demo.py",
    "docs/ARCHITECTURE.md",
    "docs/FINETUNING.md",
    "docs/PACKAGE_CONTENTS.md",
    "docs/PROCESSING_FLOW_REPORT.md",
    "docs/USAGE.md",
    "docs/VALIDATION.md",
    "docs/diagrams/mineru_vietocr_flow.puml",
    "docs/diagrams/mineru_vietocr_sequence.puml",
    "docs/service/ARCHITECTURE.md",
    "docs/service/API_REFERENCE.md",
    "docs/service/ARTIFACT_CONTRACT.md",
    "docs/service/CONFIGURATION.md",
    "docs/service/DATABASE.md",
    "docs/service/ERROR_CATALOG.md",
    "docs/service/FLOW.md",
    "docs/service/INTEGRATION_GUIDE.md",
    "docs/service/MESSAGE_CONTRACTS.md",
    "docs/service/OPERATIONS.md",
    "docs/service/README.md",
    "docs/service/RUNBOOK.md",
    "docs/service/SECURITY.md",
    "docs/service/TESTING.md",
    "docs/service/VALIDATION_REPORT.md",
    "docs/service/openapi.yaml",
    "docs/service/diagrams/components.puml",
    "docs/service/diagrams/document_sequence.puml",
    "deploy/compose.yaml",
    "deploy/Dockerfile.control",
    "deploy/Dockerfile.worker",
    "deploy/.env.example",
    "service/pyproject.toml",
    "service/constraints.txt",
    "service/src/ocr_service/api.py",
    "service/src/ocr_service/database.py",
    "service/src/ocr_service/dispatcher.py",
    "service/src/ocr_service/processing.py",
    "service/src/ocr_service/storage_init.py",
    "service/src/ocr_service/worker.py",
    "service/tests/integration/test_compose_smoke.py",
    "service/tests/test_openapi_contract.py",
    "service/src/ocr_service/migrations/001_initial.sql",
    "service/src/ocr_service/migrations/002_job_invariants.sql",
    "service/src/ocr_service/migrations/003_data_contract_constraints.sql",
    "examples/README.md",
}
FORBIDDEN_DIRS = {
    ".git",
    ".pytest_cache",
    ".venv",
    "__pycache__",
    "build",
    "datasets",
    "dist",
    "models",
    "outputs",
    "paddleocr-src",
}
MANIFEST_EXCLUDED_DIRS = FORBIDDEN_DIRS - {"datasets", "paddleocr-src"}
BUILD_ARTIFACT_SUFFIXES = (".whl", ".tar.gz")
MANIFEST_PATTERN = re.compile(r"^([0-9a-f]{64})  (.+)$")
VIETNAMESE_SENTINELS = set("ăâđêôơưĂÂĐÊÔƠƯếệễểềốộỗổồớợỡởờứựữửừ")
REQUIRED_OPENAPI_PATHS = {
    "/v1/ocr/jobs",
    "/v1/ocr/jobs/{job_id}",
    "/v1/ocr/jobs/{job_id}/result",
    "/v1/ocr/jobs/{job_id}/cancel",
    "/health/live",
    "/health/ready",
    "/metrics",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fail(message: str) -> None:
    raise RuntimeError(message)


def is_generated_or_excluded(relative: Path) -> bool:
    return (
        any(part in MANIFEST_EXCLUDED_DIRS for part in relative.parts)
        or any(part.endswith(".egg-info") for part in relative.parts)
        or relative.parts[:2] == ("benchmarks", "runs")
    )


def main() -> int:
    missing = sorted(path for path in REQUIRED if not (ROOT / path).is_file())
    if missing:
        fail("Missing required files: " + ", ".join(missing))

    forbidden = []
    for path in ROOT.rglob("*"):
        relative = path.relative_to(ROOT)
        if path.is_dir() and (
            relative.name in FORBIDDEN_DIRS or relative.name.endswith(".egg-info")
        ):
            forbidden.append(relative.as_posix())
        if path.is_file() and path.suffix in {".pyc", ".pyo"}:
            forbidden.append(relative.as_posix())
        if path.is_file() and path.name.endswith(BUILD_ARTIFACT_SUFFIXES):
            forbidden.append(relative.as_posix())
    if forbidden:
        fail("Forbidden package artifacts: " + ", ".join(sorted(forbidden)))

    for config_name in ("vietocr_vgg_transformer.yml", "vietocr_vgg_seq2seq.yml"):
        config_path = ROOT / "mineru/model/ocr/resources" / config_name
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        vocab = set(config["vocab"])
        if not VIETNAMESE_SENTINELS.issubset(vocab):
            fail(f"Vietnamese vocab is incomplete in {config_path}")
        if config["cnn"].get("pretrained") is not False:
            fail(f"cnn.pretrained must be false in {config_path}")

    if validate_public_ocr_lang("vi") != "vi":
        fail("Public OCR language vi is unavailable")

    for diagram in (
        ROOT / "docs/diagrams/mineru_vietocr_flow.puml",
        ROOT / "docs/diagrams/mineru_vietocr_sequence.puml",
        ROOT / "docs/service/diagrams/components.puml",
        ROOT / "docs/service/diagrams/document_sequence.puml",
    ):
        source = diagram.read_text(encoding="utf-8")
        if source.count("@startuml") != 1 or source.count("@enduml") != 1:
            fail(f"Invalid PlantUML envelope: {diagram.relative_to(ROOT)}")

    openapi = yaml.safe_load(
        (ROOT / "docs/service/openapi.yaml").read_text(encoding="utf-8")
    )
    if set(openapi.get("paths", {})) != REQUIRED_OPENAPI_PATHS:
        fail("Service OpenAPI path inventory does not match the public contract")
    result_properties = (
        openapi.get("components", {})
        .get("schemas", {})
        .get("ResultView", {})
        .get("properties", {})
    )
    if "artifacts" not in result_properties or "manifest" not in result_properties:
        fail("Service OpenAPI ResultView is missing artifact/manifest contracts")

    markdown_link = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    for document in ROOT.rglob("*.md"):
        for target in markdown_link.findall(document.read_text(encoding="utf-8")):
            if "://" in target or target.startswith(("#", "mailto:")):
                continue
            relative_target = target.split("#", 1)[0].strip("<>")
            resolved = (document.parent / relative_target).resolve()
            try:
                resolved.relative_to(ROOT.resolve())
            except ValueError:
                fail(
                    f"Markdown link escapes package: {document.relative_to(ROOT)} -> {target}"
                )
            if not resolved.exists():
                fail(
                    f"Broken Markdown link: {document.relative_to(ROOT)} -> {target}"
                )

    manifest_path = ROOT / "PACKAGE_MANIFEST.sha256"
    expected_paths = set()
    for line_number, line in enumerate(
        manifest_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        match = MANIFEST_PATTERN.fullmatch(line)
        if not match:
            fail(f"Invalid manifest line {line_number}")
        expected_hash, relative_name = match.groups()
        artifact = ROOT / relative_name
        if not artifact.is_file():
            fail(f"Manifest artifact missing: {relative_name}")
        actual_hash = sha256_file(artifact)
        if actual_hash != expected_hash:
            fail(f"Checksum mismatch: {relative_name}")
        expected_paths.add(relative_name)

    actual_paths = {
        path.relative_to(ROOT).as_posix()
        for path in ROOT.rglob("*")
        if path.is_file()
        and path != manifest_path
        and path.suffix not in {".pyc", ".pyo"}
        and not path.name.endswith(BUILD_ARTIFACT_SUFFIXES)
        and not is_generated_or_excluded(path.relative_to(ROOT))
    }
    if actual_paths != expected_paths:
        unlisted = sorted(actual_paths - expected_paths)
        stale = sorted(expected_paths - actual_paths)
        fail(f"Manifest inventory mismatch; unlisted={unlisted}, stale={stale}")

    print(f"PASS: package verified ({len(expected_paths)} checksummed files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
