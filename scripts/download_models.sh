#!/usr/bin/env bash
# Download the local text-to-speech models into models/ (gitignored; ~450 MB total).
# Existing files are skipped, so it is safe to re-run.
#   Kokoro  - natural English/Hindi voices (default engine)
#   Piper   - English fallback + Arabic
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"

KOKORO_BASE="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
PIPER_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main"

fetch() { # fetch <url> <dest>
  local url="$1" dest="$ROOT/$2"
  if [ -s "$dest" ]; then echo "✓ have $2"; return; fi
  mkdir -p "$(dirname "$dest")"
  echo "▶ downloading $2"
  curl -fL --retry 3 --progress-bar -o "$dest.part" "$url"
  mv "$dest.part" "$dest"
}

fetch "$KOKORO_BASE/kokoro-v1.0.onnx"  models/kokoro/kokoro-v1.0.onnx
fetch "$KOKORO_BASE/voices-v1.0.bin"   models/kokoro/voices-v1.0.bin

fetch "$PIPER_BASE/en/en_US/lessac/medium/en_US-lessac-medium.onnx"       models/piper/en_US-lessac-medium.onnx
fetch "$PIPER_BASE/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json"  models/piper/en_US-lessac-medium.onnx.json
fetch "$PIPER_BASE/ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx"       models/piper/ar_JO-kareem-medium.onnx
fetch "$PIPER_BASE/ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx.json"  models/piper/ar_JO-kareem-medium.onnx.json

echo "✓ voice models ready in models/"
