#!/usr/bin/env python3
"""Read-only environment checks; does not install, load Torch or start the web."""
import argparse
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path


def check_environment(root):
    results = []

    def add(name, ok, detail, warning=False):
        results.append({"check": name, "status": "WARN" if warning else "PASS" if ok else "FAIL",
                        "detail": detail})

    add("platform", platform.system() == "Linux" and platform.machine() in {"x86_64", "AMD64"},
        f"{platform.system()} {platform.machine()}; release targets Ubuntu 24.04 x86_64")
    libc_name, libc_version = platform.libc_ver()
    parts = tuple(int(x) for x in libc_version.split(".")[:2]) if libc_version.replace(".", "").isdigit() else ()
    add("glibc", libc_name == "glibc" and parts >= (2, 34),
        f"{libc_name} {libc_version}; wheelhouse requires glibc >=2.34")
    release = Path("/etc/os-release")
    if release.is_file():
        values = dict(line.split("=", 1) for line in release.read_text().splitlines() if "=" in line)
        supported = values.get("ID", "").strip('"') == "ubuntu" and values.get("VERSION_ID", "").strip('"') == "24.04"
        add("os_target", supported, values.get("PRETTY_NAME", "unknown"), warning=not supported)
    python = shutil.which("python3.12")
    if python:
        try:
            check = subprocess.run([python, "-I", "-c", "import sys,venv; assert sys.version_info[:2]==(3,12); print(sys.version)"],
                                   capture_output=True, text=True, timeout=15)
            add("python_venv", check.returncode == 0, (check.stdout or check.stderr).strip())
        except (OSError, subprocess.TimeoutExpired) as exc:
            add("python_venv", False, str(exc))
    else:
        add("python_venv", False, "python3.12 not found on PATH; not bundled")
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            check = subprocess.run([smi, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=15)
            rows = [line.split(",") for line in check.stdout.splitlines() if line.strip()]
            supported = check.returncode == 0 and bool(rows) and all(
                len(row) == 3 and row[1].strip().split(".")[0].isdigit()
                and int(row[1].strip().split(".")[0]) >= 580 for row in rows)
            add("nvidia_driver", supported, (check.stdout or check.stderr).strip())
        except (OSError, subprocess.TimeoutExpired) as exc:
            add("nvidia_driver", False, str(exc))
    else:
        add("nvidia_driver", False, "nvidia-smi not found; obtain GPU allocation / check host driver")
    add("cuda_visible_devices", True, repr(os.getenv("CUDA_VISIBLE_DEVICES")) +
        "; doctor/warm-up must confirm actual Torch GPU access", warning=True)
    free = shutil.disk_usage(root).free
    add("free_disk", free >= 25 * 1024 ** 3, f"{free / 1024**3:.1f} GiB free; allow >=25 GiB plus job data")
    engine = root / "engine"
    add("assets", (engine / "models/vietocr/vgg_transformer.pth").is_file()
        and (engine / "models/mineru-pipeline").is_dir() and (engine / "wheels").is_dir(),
        "Model/checkpoint/wheelhouse presence only; SHA verification is a separate step")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    results = check_environment(args.root.resolve())
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for row in results:
            print(f"{row['status']:4} {row['check']}: {row['detail']}")
        print("No installation or web startup performed. Passing is not GPU OCR acceptance.")
    raise SystemExit(int(any(row["status"] == "FAIL" for row in results)))
