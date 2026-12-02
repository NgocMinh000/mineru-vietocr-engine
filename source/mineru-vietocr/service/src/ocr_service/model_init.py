from __future__ import annotations

import json
import os
import shutil
# Only a resolved MinerU executable with a fixed argument vector is invoked.
import subprocess  # nosec B404
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from .processing import sha256_file, verify_weights
from .settings import get_settings


def download_checkpoint(
    url: str,
    destination: Path,
    expected_sha256: str,
    max_bytes: int = 1024 * 1024 * 1024,
) -> None:
    if urlparse(url).scheme != "https":
        raise RuntimeError("VietOCR checkpoint URL must use HTTPS")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix="vietocr-", suffix=".pth", dir=destination.parent, delete=False
    ) as handle:
        temporary = Path(handle.name)
    try:
        # The initial URL and the final redirect target are both restricted to HTTPS.
        with urllib.request.urlopen(  # nosec B310
            url, timeout=120
        ) as response, temporary.open(
            "wb"
        ) as output:
            final_url = getattr(response, "geturl", lambda: url)()
            if urlparse(final_url).scheme != "https":
                raise RuntimeError("VietOCR checkpoint redirect must use HTTPS")
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise RuntimeError(
                        f"VietOCR checkpoint exceeds {max_bytes} bytes"
                    )
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        actual_sha256 = sha256_file(temporary)
        if actual_sha256 != expected_sha256:
            raise RuntimeError(
                "downloaded VietOCR checkpoint checksum mismatch: "
                f"expected {expected_sha256}, got {actual_sha256}"
            )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def mineru_pipeline_configured(config_path: Path) -> bool:
    if not config_path.is_file():
        return False
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        pipeline_path = Path(config["models-dir"]["pipeline"])
    except (KeyError, TypeError, ValueError, OSError):
        return False
    try:
        return pipeline_path.is_dir() and any(pipeline_path.iterdir())
    except OSError:
        return False


def main() -> None:
    settings = get_settings()
    settings.mineru_config.parent.mkdir(parents=True, exist_ok=True)
    if not settings.vietocr_weights.is_file():
        if not settings.model_download_enabled:
            raise RuntimeError("VietOCR checkpoint is missing and downloads are disabled")
        download_checkpoint(
            settings.vietocr_weights_url,
            settings.vietocr_weights,
            settings.vietocr_weights_sha256,
            settings.max_checkpoint_bytes,
        )
    verify_weights(settings.vietocr_weights, settings.vietocr_weights_sha256)

    if not mineru_pipeline_configured(settings.mineru_config):
        if not settings.model_download_enabled:
            raise RuntimeError("MinerU pipeline models are missing and downloads are disabled")
        inherited_names = (
            "PATH",
            "HOME",
            "HF_HOME",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "NO_PROXY",
            "SSL_CERT_FILE",
            "REQUESTS_CA_BUNDLE",
        )
        environment = {
            name: os.environ[name] for name in inherited_names if name in os.environ
        }
        environment["MINERU_TOOLS_CONFIG_JSON"] = str(settings.mineru_config)
        environment["MINERU_MODEL_SOURCE"] = "huggingface"
        executable = shutil.which("mineru-models-download", path=environment.get("PATH"))
        if executable is None:
            raise RuntimeError("mineru-models-download executable was not found")
        subprocess.run(  # nosec B603
            [executable, "-s", "huggingface", "-m", "pipeline"],
            check=True,
            env=environment,
            timeout=settings.model_download_timeout_seconds,
        )
        if not mineru_pipeline_configured(settings.mineru_config):
            raise RuntimeError(
                "MinerU model download finished without a usable pipeline config"
            )


if __name__ == "__main__":
    main()
