#!/usr/bin/env bash
# Start the YouTube Shorts Agent locally: Ollama + the web app.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$ROOT"

# Homebrew bin (ffmpeg, ffprobe, yt-dlp) isn't on a minimal non-interactive PATH. The web app
# spawns the Python pipeline, which shells out to these — so put brew on PATH for the whole tree.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

up() { curl -s -o /dev/null "$1" 2>/dev/null; }

# --- Postgres (just warn; it's a shared service we don't manage) ---
if ! psql -d youtube_shorts_agent -tAc "select 1" >/dev/null 2>&1; then
  echo "⚠️  Postgres not reachable — run tracking will be skipped (shorts still work)."
fi

# --- Ollama ---
if up http://localhost:11434; then
  echo "✓ Ollama already running"
else
  echo "▶ Starting Ollama…"
  # Prefer an `ollama` on PATH (Homebrew / official installer); fall back to a standalone binary.
  OLLAMA_BIN="$(command -v ollama || echo "$HOME/.local/bin/ollama")"
  nohup "$OLLAMA_BIN" serve >/tmp/ollama.log 2>&1 &
  for _ in $(seq 1 20); do up http://localhost:11434 && break; sleep 0.5; done
  up http://localhost:11434 && echo "✓ Ollama up" || echo "✗ Ollama failed (see /tmp/ollama.log)"
fi

# --- Node/npm (nvm installs aren't on a non-interactive shell's PATH) ---
if ! command -v npm >/dev/null 2>&1; then
  export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
  # shellcheck disable=SC1090
  [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
fi

# --- Web app ---
if up http://localhost:3000; then
  echo "✓ Web app already running"
elif ! command -v npm >/dev/null 2>&1; then
  echo "✗ npm/node not found (install Node or 'nvm install --lts') — web app not started."
else
  echo "▶ Starting web app…"
  ( cd "$ROOT/web" && nohup npm run dev >/tmp/shortsforge-web.log 2>&1 & )
  for _ in $(seq 1 60); do up http://localhost:3000 && break; sleep 1; done
  up http://localhost:3000 && echo "✓ Web app up" || echo "✗ Web app failed (see /tmp/shortsforge-web.log)"
fi

echo ""
echo "🎬  Ready →  http://localhost:3000"
command -v open >/dev/null && open http://localhost:3000 2>/dev/null || true
