from __future__ import annotations

import hashlib
import io
import urllib.request
from pathlib import Path

import pytest

from ocr_service.model_init import download_checkpoint, mineru_pipeline_configured


def test_checkpoint_is_verified_before_atomic_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "vgg_transformer.pth"
    destination.write_bytes(b"known-good-old-checkpoint")
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: io.BytesIO(b"corrupt-download"),
    )
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        download_checkpoint(
            "https://models.example/vgg_transformer.pth",
            destination,
            "0" * 64,
        )
    assert destination.read_bytes() == b"known-good-old-checkpoint"


def test_valid_checkpoint_is_atomically_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"verified-checkpoint"
    destination = tmp_path / "vgg_transformer.pth"
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: io.BytesIO(payload),
    )
    download_checkpoint(
        "https://models.example/vgg_transformer.pth",
        destination,
        hashlib.sha256(payload).hexdigest(),
    )
    assert destination.read_bytes() == payload


def test_checkpoint_download_requires_https(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="HTTPS"):
        download_checkpoint(
            "http://models.example/vgg_transformer.pth",
            tmp_path / "checkpoint.pth",
            "0" * 64,
        )


def test_checkpoint_download_enforces_byte_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: io.BytesIO(b"too-large"),
    )
    with pytest.raises(RuntimeError, match="exceeds"):
        download_checkpoint(
            "https://models.example/vgg_transformer.pth",
            tmp_path / "checkpoint.pth",
            "0" * 64,
            max_bytes=4,
        )
    assert not (tmp_path / "checkpoint.pth").exists()


def test_mineru_model_config_requires_nonempty_pipeline_directory(tmp_path: Path) -> None:
    config = tmp_path / "mineru.json"
    model_dir = tmp_path / "pipeline"
    model_dir.mkdir()
    config.write_text(
        '{"models-dir":{"pipeline":"' + str(model_dir) + '"}}',
        encoding="utf-8",
    )
    assert not mineru_pipeline_configured(config)

    (model_dir / "model.bin").write_bytes(b"model")
    assert mineru_pipeline_configured(config)
