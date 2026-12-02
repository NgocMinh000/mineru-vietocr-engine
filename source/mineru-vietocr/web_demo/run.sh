#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
export OCR_ENGINE_BUNDLE="${OCR_ENGINE_BUNDLE:-$(dirname "$ROOT")/outputs/mineru-vietocr-server-1.0.0-ubuntu24.04-x86_64-cu130}"
export PYTHONDONTWRITEBYTECODE=1
export OCR_ENGINE_DATA="${OCR_ENGINE_DATA:-$(dirname "$ROOT")/outputs/ocr-engine-data}"
cd "$ROOT"
exec "$OCR_ENGINE_BUNDLE/.venv/bin/python" -m mineru_vietocr_engine.serve --host 127.0.0.1 --port "${OCR_WEB_PORT:-8765}"
