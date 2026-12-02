#!/usr/bin/env python3
"""Run the packaged MinerU VietOCR pipeline and verify the Vietnamese output."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import unicodedata
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "examples/mineru_vi_test.png"
EXPECTED = ROOT / "examples/expected/mineru_vi_test.md"


def normalized_text(path: Path) -> str:
    return unicodedata.normalize("NFC", path.read_text(encoding="utf-8")).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs/package-smoke",
    )
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()

    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        value
        for value in (str(ROOT), environment.get("PYTHONPATH", ""))
        if value
    )
    command = [
        sys.executable,
        "-m",
        "mineru.cli.client",
        "-p",
        str(INPUT),
        "-o",
        str(args.output_dir),
        "-b",
        "pipeline",
        "-m",
        "ocr",
        "-l",
        "vi",
    ]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        timeout=args.timeout,
        check=False,
    )
    if completed.returncode != 0:
        print(completed.stdout)
        print(completed.stderr, file=sys.stderr)
        return completed.returncode

    actual_path = (
        args.output_dir
        / "mineru_vi_test/ocr/mineru_vi_test.md"
    )
    if not actual_path.is_file():
        raise FileNotFoundError(f"MinerU did not create expected output: {actual_path}")
    content_list_path = actual_path.with_name("mineru_vi_test_content_list.json")
    if not content_list_path.is_file():
        raise FileNotFoundError(
            f"MinerU did not create expected content list: {content_list_path}"
        )

    expected = normalized_text(EXPECTED)
    for path in (actual_path, content_list_path):
        raw = path.read_text(encoding="utf-8")
        if raw != unicodedata.normalize("NFC", raw):
            raise SystemExit(f"Smoke OCR output is not Unicode NFC: {path}")
        if "\ufffd" in raw or "\u25a1" in raw:
            raise SystemExit(f"Smoke OCR output contains a replacement glyph: {path}")
    actual_raw = actual_path.read_text(encoding="utf-8")
    actual = actual_raw.strip()
    if actual != expected:
        print("EXPECTED:\n" + expected)
        print("ACTUAL:\n" + actual)
        raise SystemExit("Smoke OCR output did not match expected Vietnamese text")
    print("PASS: MinerU VietOCR end-to-end output matches 5/5 Vietnamese lines")
    print(f"input: {INPUT}")
    print(f"output: {actual_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
