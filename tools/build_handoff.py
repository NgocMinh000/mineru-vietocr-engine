#!/usr/bin/env python3
"""Copy a reviewed source/runtime into a prepared handoff template; never delete."""
import argparse
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from verify_handoff import inventory, sha256, verify

VERSION = {"mineru": "3.4.0", "vietocr": "0.3.13", "torch": "2.11.0+cu130",
           "server": "1.0.0", "python": "3.12"}
EXCLUDE_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
                ".ruff_cache", "engine-data", "node_modules", "dist", "build"}


def excluded(path):
    return any(part in EXCLUDE_DIRS or part.endswith(".egg-info") for part in path.parts) or (
        path.name == ".env" or path.suffix in {".pyc", ".pyo", ".sqlite3", ".db", ".log", ".pem", ".key"})


def files_under(root):
    import os
    for directory, dirs, names in os.walk(root, followlinks=False):
        current = Path(directory)
        for name in list(dirs):
            path = current / name
            if excluded(path.relative_to(root)):
                dirs.remove(name)
            elif path.is_symlink():
                raise ValueError(f"Refusing symlink: {path}")
        for name in sorted(names):
            path = current / name
            if excluded(path.relative_to(root)):
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Not regular file: {path}")
            yield path


def check_runtime(root):
    count = 0
    for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        relative = PurePosixPath(name)
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Invalid upstream manifest")
        path = root / name
        if path.is_symlink() or not path.is_file() or sha256(path) != digest:
            raise ValueError(f"Upstream runtime integrity failed: {name}")
        count += 1
    if not count:
        raise ValueError("Empty upstream runtime manifest")
    return count


def compare_wheel(source, runtime):
    wheels = list((runtime / "wheels").glob("mineru-3.4.0-*.whl"))
    if len(wheels) != 1:
        raise ValueError("Expected exactly one MinerU 3.4.0 wheel")
    compared = 0
    with zipfile.ZipFile(wheels[0]) as archive:
        for name in archive.namelist():
            if name.endswith("/") or not name.startswith(("mineru/", "mineru_vietocr_engine/", "web_demo/")):
                continue
            path = source / name
            if not path.is_file() or archive.read(name) != path.read_bytes():
                raise ValueError(f"Source and runtime wheel differ: {name}")
            compared += 1
    if compared == 0:
        raise ValueError("Empty source-wheel comparison")
    return {"wheel": wheels[0].name, "sha256": sha256(wheels[0]),
            "compared_files": compared, "different_files": 0}


def copy_snapshot(source, destination):
    destination.mkdir(parents=True, exist_ok=False)
    count = 0
    for path in files_under(source):
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        count += 1
    return count


def build(source, runtime, output):
    source, runtime, output = source.resolve(), runtime.resolve(), output.resolve()
    if not (output / "README.md").is_file() or not (output / "tools/verify_handoff.py").is_file():
        raise ValueError("Output must be a prepared handoff template with README/docs/tools")
    if (output / "engine").exists() or (output / "source").exists():
        raise ValueError("Refusing to overwrite existing engine/source; choose a fresh template")
    if output.is_relative_to(source) or output.is_relative_to(runtime):
        raise ValueError("Output cannot be nested within an input")
    print("Verifying existing runtime checksums...", flush=True)
    checked = check_runtime(runtime)
    matched = compare_wheel(source, runtime)
    print("Copying models/wheels independently (no hardlinks/venv)...", flush=True)
    engine_count = copy_snapshot(runtime, output / "engine")
    source_count = copy_snapshot(source, output / "source/mineru-vietocr")
    check_runtime(output / "engine")
    compare_wheel(output / "source/mineru-vietocr", output / "engine")
    floor = (0, 0)
    for wheel in (output / "engine/wheels").glob("*.whl"):
        tags = [tuple(map(int, match)) for match in re.findall(r"manylinux_(\d+)_(\d+)", wheel.name)]
        if tags:
            # A wheel may advertise multiple supported baselines; the oldest wins.
            floor = max(floor, min(tags))
    report = {"schema_version": 1, "runtime_manifest_files_verified": checked,
              "runtime_files_copied": engine_count, "source_files_copied": source_count,
              "source_wheel_comparison": matched, "wheelhouse_manylinux_glibc_floor": list(floor),
              "snapshot_method": "independent copy2, no hardlinks or external symlinks",
              "excluded": sorted(EXCLUDE_DIRS) + ["user OCR data", "training datasets", "private documents"],
              "legacy_source_retained_not_activated": ["service", "deploy", "docs/service"],
              "engine_algorithm_modified": False, "gpu_ocr_retested_in_this_handoff": False}
    verification = output / "verification"
    verification.mkdir(exist_ok=True)
    (verification / "package_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


def finalize(root):
    root = root.resolve()
    for required in ("README.md", "HUONG_DAN_TOAN_BO_DU_AN.md", "docs/KNOWN_ISSUES.md",
                     "engine/SHA256SUMS", "source/mineru-vietocr/pyproject.toml",
                     "verification/package_report.json", "tools/verify_handoff.py"):
        if not (root / required).is_file():
            raise ValueError(f"Missing handoff component: {required}")
    matched = compare_wheel(root / "source/mineru-vietocr", root / "engine")
    tests_file = root / "verification/unit-tests.json"
    tests = json.loads(tests_file.read_text(encoding="utf-8")) if tests_file.exists() else {"status": "not_run"}
    release = {"schema_version": 1, "handoff_date": "2026-12-02", "timezone": "Asia/Saigon",
               "name": "MinerU-VietOCR project handoff", "versions": VERSION,
               "target": "Ubuntu 24.04 x86_64 / NVIDIA CUDA 13.0",
               "ubuntu_20_04_supported_by_this_wheelhouse": False,
               "authentication": "none; localhost/trusted internal network only",
               "external_storage_required": False, "docker_required": False, "finetuning": False,
               "source_wheel_comparison": matched, "unit_tests": tests,
               "known_issues": "docs/KNOWN_ISSUES.md", "new_gpu_ocr_acceptance": "not_run",
               "target_rtx3090_acceptance": "not_verified", "includes_user_documents": False}
    (root / "RELEASE.json").write_text(json.dumps(release, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    paths = inventory(root)
    (root / "SHA256SUMS").write_text("".join(f"{sha256(path)}  {name}\n" for name, path in sorted(paths.items())), encoding="utf-8")
    print(f"Finalized and verified {verify(root)} files", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--finalize", type=Path)
    args = parser.parse_args()
    try:
        if args.finalize:
            finalize(args.finalize)
        elif args.source and args.runtime and args.output:
            build(args.source, args.runtime, args.output)
        else:
            parser.error("Provide --source/--runtime/--output or --finalize")
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
