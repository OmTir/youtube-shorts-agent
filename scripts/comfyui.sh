#!/usr/bin/env bash
# Start the local ComfyUI server used by make_animated.py for AI image generation.
#
# Opt-in (not started by scripts/run.sh) because the model eats ~2-4GB RAM — on an 8GB
# machine you only want it running while generating an animated video. make_animated.py
# falls back to stock photos / gradients when this isn't running, so it's always optional.
#
#   bash scripts/comfyui.sh          # start (idempotent)
#   COMFYUI_PORT=8188 bash scripts/comfyui.sh
set -uo pipefail

COMFY="${COMFYUI_DIR:-$HOME/ComfyUI}"
PORT="${COMFYUI_PORT:-8188}"

up() { curl -s -o /dev/null "http://127.0.0.1:$PORT/system_stats" 2>/dev/null; }

if up; then
  echo "✓ ComfyUI already running on :$PORT"
  exit 0
fi
if [ ! -x "$COMFY/venv/bin/python" ]; then
  echo "✗ ComfyUI not found at $COMFY (set COMFYUI_DIR). See docs/ARCHITECTURE.md."
  exit 1
fi

echo "▶ Starting ComfyUI on :$PORT (low-vram, suits 8GB Apple Silicon)…"
( cd "$COMFY" && nohup ./venv/bin/python main.py --port "$PORT" --lowvram \
    >/tmp/comfyui.log 2>&1 & )
for _ in $(seq 1 90); do up && break; sleep 1; done
if up; then
  echo "✓ ComfyUI up →  http://127.0.0.1:$PORT"
else
  echo "✗ ComfyUI failed to start (see /tmp/comfyui.log)"
  exit 1
fi
