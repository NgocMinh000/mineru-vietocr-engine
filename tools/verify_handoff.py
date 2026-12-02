#!/usr/bin/env python3
"""Read-only exact-inventory and SHA-256 verification, with no dependencies."""
import argparse
import hashlib
import re
from pathlib import Path, PurePosixPath


def sha256(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def operational(relative):
    # Only these two exact directories may appear after install/startup.
    return relative.parts[:2] in {("engine", ".venv"), ("engine", "engine-data")}


def inventory(root):
    import os
    files = {}
    for directory, dirs, names in os.walk(root, followlinks=False):
        current = Path(directory)
        for name in list(dirs):
            path = current / name
            relative = path.relative_to(root)
            if operational(relative):
                dirs.remove(name)
            elif path.is_symlink():
                raise ValueError(f"Unexpected symlink directory: {relative}")
        for name in names:
            path = current / name
            relative = path.relative_to(root)
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Not a regular release file: {relative}")
            if relative.as_posix() != "SHA256SUMS":
                files[relative.as_posix()] = path
    return files


def verify(root):
    root = Path(root).resolve()
    expected = {}
    for number, line in enumerate((root / "SHA256SUMS").read_text(encoding="utf-8").splitlines(), 1):
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            raise ValueError(f"Malformed checksum line {number}")
        digest, name = match.groups()
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or path.as_posix() != name:
            raise ValueError(f"Unsafe checksum path: {name}")
        if name in expected or name == "SHA256SUMS" or operational(path):
            raise ValueError(f"Duplicate/invalid checksum entry: {name}")
        expected[name] = digest
    if not expected:
        raise ValueError("Empty checksum inventory")
    actual = inventory(root)
    if set(actual) != set(expected):
        raise ValueError(f"Inventory mismatch; missing={sorted(set(expected)-set(actual))}, "
                         f"unexpected={sorted(set(actual)-set(expected))}")
    for index, name in enumerate(sorted(expected), 1):
        if sha256(actual[name]) != expected[name]:
            raise ValueError(f"Checksum mismatch: {name}")
        if index % 100 == 0:
            print(f"Verified {index}/{len(expected)} files", flush=True)
    return len(expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    try:
        print(f"PASS: {verify(args.root)} release files; exact inventory and SHA-256 verified")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
