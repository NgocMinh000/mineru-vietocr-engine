# MinerU–VietOCR portable engine (Ubuntu, NVIDIA GPU)

This bundle runs the repository's existing `do_parse` document pipeline directly. It is **not** the REST/RabbitMQ service and does not require Docker or network access on the destination machine. MinerU retains its own page windows, batching, ordering, table/formula processing and document aggregation. VietOCR uses the verified pretrained VGG Transformer; no fine-tuning is required.

## Target and prerequisites

- Ubuntu x86_64, Python 3.12 and `python3.12-venv`.
- NVIDIA GPU (tested on RTX 4060; intended destination RTX 3090). The included PyTorch 2.11 CUDA 13.0 wheel requires a compatible NVIDIA driver. Run `nvidia-smi`; if the driver is too old, update it **before** installation. The engine never silently falls back to CPU.
- OS libraries: `libgl1`, `libglib2.0-0`, `fontconfig`, `fonts-noto-core`, `fonts-noto-cjk`, `ca-certificates`. Example on Ubuntu 24.04: `sudo apt-get install python3.12 python3.12-venv libgl1 libglib2.0-0 fontconfig fonts-noto-core fonts-noto-cjk ca-certificates`.
- Disk capacity: allow at least 20 GiB for the bundle, virtual environment and working files; large documents need more temporary space.

## Install and verify on the destination

Transfer the complete directory (or `.tar.gz` archive) without changing its internal files. Extract in a user-writable directory; do not run the installer as root.

```bash
cd mineru-vietocr-engine
./bin/verify.sh
./bin/install.sh
./bin/engine.sh doctor
./bin/smoke.sh /path/to/new-smoke-result
```

The installer creates `.venv` locally from the included wheels. A Python virtual environment is deliberately **not** copied from the build machine: copied venvs embed absolute paths and can break after transfer. `verify.sh` checks every bundled model, checkpoint, fixture, script and wheel against `SHA256SUMS`. The engine checks the VietOCR checkpoint against its independently pinned SHA-256.

If `install.sh` stops at the CUDA check, confirm `nvidia-smi`, driver compatibility and that the GPU is exposed to the process. Do not change the engine to `--device cpu` for production without a separate performance/accuracy acceptance run.

## Run one document

```bash
./bin/engine.sh run --input /data/incoming/document.pdf --output /data/results/document-001
./bin/engine.sh run --input /data/incoming/scan.jpg --output /data/results/scan-001
./bin/engine.sh run --input /data/incoming/scanned.pdf --output /data/results/scanned-001 --parse-method ocr
```

`--output` must be a new directory. Result files are `document.md`, `content_list.json`, optional `content_list_v2.json`, `images/`, and `manifest.json` with input/artifact SHA-256 checksums and engine versions. Add `--debug` to include `debug/middle.json` and `debug/model.json`. Outputs are UTF-8/NFC; invalid replacement glyphs fail the run. Temporary files are cleaned after completion or failure. A JSON completion line is printed only after the final output directory is in place.

PDF defaults to MinerU `auto`, and `--parse-method ocr` forces OCR. Images always use OCR. DOCX/PPTX/XLSX use MinerU's native Office processor; UTF-8/BOM TXT is normalized and passed through. Other extensions are rejected. Defaults: 250 MiB input, 200 PDF pages, 80 megapixels per image, processing window 16 and VietOCR batch 16. For the 24 GiB RTX 3090 these settings are conservative; benchmark larger windows only after baseline acceptance.

For an external scheduler, invoke one `engine.sh run` process per document, use a unique output path per attempt, inspect exit code and read `manifest.json` only on exit 0. This package does not create RabbitMQ jobs, PostgreSQL state or MinIO artifacts. Those are separate orchestration concerns.

## Build the transfer bundle on a compatible Linux machine

Run from a Python 3.12 environment with `pip`, `setuptools` and `wheel`, with network access for wheels. Supply the downloaded MinerU PDF-Extract-Kit snapshot root and the pinned VietOCR `vgg_transformer.pth` checkpoint. The builder copies model symlink targets as regular files, builds the repository wheel, downloads the Linux/Python 3.12 dependency wheelhouse and writes checksums. The checkpoint must hash to `380512193a8b6cbf6fad80deacdc9b6939d10d473d199892fc6408d13775ea59`.

```bash
python3.12 portable/build_bundle.py \
  --mineru-models /path/to/PDF-Extract-Kit-1.0/snapshot \
  --vietocr-checkpoint /path/to/vgg_transformer.pth \
  --output /path/to/mineru-vietocr-engine \
  --tar
```

Do not transfer a bundle built with `--skip-wheels`: that flag is only for builder tests. Regenerate and reverify the archive whenever source, weights or dependencies change. Store the archive and its SHA-256 in your release inventory. Keep destination inputs and outputs outside the bundle so future upgrades do not overwrite data.
