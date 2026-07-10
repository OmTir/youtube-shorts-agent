#!/usr/bin/env bash
# Stop the YouTube Shorts Agent: the web app and Ollama. (Leaves Postgres running.)
echo "■ Stopping web app…"
pkill -f "next dev" 2>/dev/null
pkill -f "next-server" 2>/dev/null
echo "■ Stopping Ollama…"
pkill -f "ollama serve" 2>/dev/null
pkill -f "ollama runner" 2>/dev/null
echo "■ Stopping ComfyUI (if running)…"
pkill -f "ComfyUI/main.py" 2>/dev/null
pkill -f "ComfyUI/venv/bin/python main.py" 2>/dev/null
sleep 1
echo "✓ Stopped."
