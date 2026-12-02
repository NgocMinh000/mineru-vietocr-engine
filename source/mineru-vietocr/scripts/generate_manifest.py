#!/usr/bin/env python3
"""Generate a deterministic SHA-256 manifest for distributable package files."""

from __future__ import annotations

import hashlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "PACKAGE_MANIFEST.sha256"
EXCLUDED_PARTS = {
    ".git",
    ".pytest_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "models",
    "outputs",
}
BUILD_ARTIFACT_SUFFIXES = (".whl", ".tar.gz")


def is_distributable(path: Path) -> bool:
    relative = path.relative_to(ROOT)
    if path == OUTPUT:
        return False
    if any(part in EXCLUDED_PARTS for part in relative.parts):
        return False
    if any(part.endswith(".egg-info") for part in relative.parts):
        return False
    if path.name.endswith(BUILD_ARTIFACT_SUFFIXES):
        return False
    if relative.parts[:2] == ("benchmarks", "runs"):
        return False
    return path.is_file() and path.suffix not in {".pyc", ".pyo"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    paths = sorted(
        (path for path in ROOT.rglob("*") if is_distributable(path)),
        key=lambda path: path.relative_to(ROOT).as_posix(),
    )
    lines = [
        f"{sha256_file(path)}  {path.relative_to(ROOT).as_posix()}"
        for path in paths
    ]
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(lines)} entries to {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
