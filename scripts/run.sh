#!/usr/bin/env bash
# Start the YouTube Shorts Agent locally: Ollama + the web app.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$ROOT"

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
  nohup "$HOME/.local/bin/ollama" serve >/tmp/ollama.log 2>&1 &
  for _ in $(seq 1 20); do up http://localhost:11434 && break; sleep 0.5; done
  up http://localhost:11434 && echo "✓ Ollama up" || echo "✗ Ollama failed (see /tmp/ollama.log)"
fi

# --- Web app ---
if up http://localhost:3000; then
  echo "✓ Web app already running"
else
  echo "▶ Starting web app…"
  ( cd "$ROOT/web" && nohup npm run dev >/tmp/shortsforge-web.log 2>&1 & )
  for _ in $(seq 1 60); do up http://localhost:3000 && break; sleep 1; done
  up http://localhost:3000 && echo "✓ Web app up" || echo "✗ Web app failed (see /tmp/shortsforge-web.log)"
fi

echo ""
echo "🎬  Ready →  http://localhost:3000"
command -v open >/dev/null && open http://localhost:3000 2>/dev/null || true
