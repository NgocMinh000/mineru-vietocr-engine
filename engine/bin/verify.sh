#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
sha256sum --check --strict SHA256SUMS
echo 'Bundle SHA-256 verification passed'
