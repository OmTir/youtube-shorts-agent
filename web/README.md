# ShortsForge — web UI

A local Next.js app to drive the YouTube Shorts pipeline from the browser: paste a URL,
watch live progress, preview and download the generated 9:16 clips. Nothing leaves your machine.

## Run it
```bash
# 1) make sure the Python side is ready (from the repo root):
#    - venv installed (see ../README.md), ffmpeg on PATH
#    - ollama server running + model present:
~/.local/bin/ollama serve          # in its own terminal (if not already running)
~/.local/bin/ollama pull qwen3:8b   # one time

# 2) start the web app (from this web/ folder):
npm install        # first time only
npm run dev        # -> http://localhost:3000
```

Open http://localhost:3000, paste a YouTube URL, pick how many clips, and hit **Generate Shorts**.

## How it fits together
```
Browser (app/page.tsx)
   │  EventSource GET /api/generate?url=...&maxClips=...
   ▼
app/api/generate/route.ts   ── spawns ──▶  ../venv/bin/python ../pipeline_web.py <url> --max-clips N
   │  (streams the script's JSON progress lines back as Server-Sent Events)
   ▼
Browser renders stepper + progress bar + clip cards
   │  each clip: <video src> and Download via
   ▼
app/api/clips/[...path]/route.ts  ── serves files from ../output/<job>/clip-N.mp4
```

- `pipeline_web.py` (repo root) runs download → transcribe → highlights (qwen3) → cut/reframe/caption,
  emitting one JSON object per line. The API route forwards those lines verbatim as SSE `data:` events.
- Clips are written to `../output/<job-id>/` and served read-only (path-traversal is blocked).

## Notes
- Requires the Ollama server to be running and `qwen3:8b` pulled, plus `ffmpeg` on PATH.
- First run downloads the faster-whisper `base` model (~150 MB) on the Python side.
- This is a local dev tool (`next dev`); it is not hardened for public hosting.
