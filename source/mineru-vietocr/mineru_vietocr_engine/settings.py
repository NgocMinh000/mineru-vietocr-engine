"""Serving configuration; importing this module never imports Torch/MinerU."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    bundle: Path
    data: Path
    device: str = "cuda:0"
    batch_size: int = 64
    window_size: int = 16
    max_pending: int = 32
    max_bytes: int = 250 * 1024 * 1024
    max_pages: int = 200
    max_pixels: int = 80_000_000
    job_timeout: int = 3600
    startup_timeout: int = 300
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1", "[::1]")
    public_origin: str = ""
    # Server-side folders the web UI may browse and submit from (empty = feature off).
    server_file_roots: tuple[Path, ...] = ()

    def __post_init__(self):
        if not self.device.startswith("cuda"):
            raise ValueError("Serving requires an NVIDIA CUDA GPU")
        for field in ("batch_size", "window_size", "max_pending", "max_bytes", "max_pages", "max_pixels", "job_timeout", "startup_timeout"):
            if getattr(self, field) <= 0:
                raise ValueError(f"{field} must be positive")
        if not self.allowed_hosts:
            raise ValueError("Set OCR_ENGINE_ALLOWED_HOSTS to the server hostname/IP")
        if self.public_origin:
            origin = urlsplit(self.public_origin)
            if origin.scheme not in {"http", "https"} or not origin.netloc or origin.path or origin.query or origin.fragment or origin.username:
                raise ValueError("OCR_ENGINE_PUBLIC_ORIGIN must be an exact http(s) origin without path")
        roots = []
        for root in self.server_file_roots:
            root = Path(root)
            if not root.is_absolute() or not root.is_dir():
                raise ValueError(f"OCR_ENGINE_SERVER_FILE_ROOTS entry must be an existing absolute directory: {root}")
            roots.append(root.resolve())
        object.__setattr__(self, "server_file_roots", tuple(dict.fromkeys(roots)))

    @classmethod
    def from_env(cls):
        return cls(
            bundle=Path(os.getenv("OCR_ENGINE_BUNDLE", ".")).resolve(),
            data=Path(os.getenv("OCR_ENGINE_DATA", "./engine-data")).resolve(),
            device=os.getenv("OCR_ENGINE_DEVICE", "cuda:0"),
            batch_size=int(os.getenv("OCR_ENGINE_BATCH_SIZE", "64")),
            window_size=int(os.getenv("OCR_ENGINE_WINDOW_SIZE", "16")),
            max_pending=int(os.getenv("OCR_ENGINE_MAX_PENDING", "32")),
            job_timeout=int(os.getenv("OCR_ENGINE_JOB_TIMEOUT", "3600")),
            startup_timeout=int(os.getenv("OCR_ENGINE_STARTUP_TIMEOUT", "300")),
            allowed_hosts=tuple(s.strip() for s in os.getenv("OCR_ENGINE_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",") if s.strip()),
            public_origin=os.getenv("OCR_ENGINE_PUBLIC_ORIGIN", ""),
            server_file_roots=tuple(Path(s.strip()) for s in os.getenv("OCR_ENGINE_SERVER_FILE_ROOTS", "").split(os.pathsep) if s.strip()),
        )
