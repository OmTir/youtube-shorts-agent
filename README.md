# YouTube Shorts Agent

Turn a long-form YouTube video into short, vertical (9:16), captioned clips ready to publish.

```
download → transcribe → select highlights → cut & reframe → caption → export
```

## Status
🚧 **Scaffolded, not yet implemented.** Structure, conventions, and Claude Code config are in place;
pipeline stages are stubs awaiting design decisions (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

## Setup
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
brew install ffmpeg          # system dependency (ffmpeg + ffprobe)
```

## Usage

**Web UI (recommended):** a local Next.js app — paste a URL, watch live progress, download clips.
```bash
~/.local/bin/ollama serve          # start the local LLM server (separate terminal)
cd web && npm install && npm run dev    # -> http://localhost:3000
```
See [web/README.md](web/README.md). The app streams progress from `pipeline_web.py` via Server-Sent Events.

**CLI (target interface, being consolidated):**
```bash
python pipeline_web.py "https://www.youtube.com/watch?v=..." --max-clips 5   # emits JSON progress
# or the planned unified entrypoint:
python -m src.cli "https://www.youtube.com/watch?v=..." --max-clips 5
# finished clips land in output/<job-id>/
```

## Project layout
| Path                        | What                                                          |
|-----------------------------|--------------------------------------------------------------|
| `src/`                      | pipeline stages (one module each) + `cli.py` entrypoint       |
| `docs/ARCHITECTURE.md`      | pipeline design + open decisions                              |
| `CLAUDE.md`                 | instructions for the Claude Code agent (lean, on purpose)     |
| `.claude/rules/`            | path-scoped rules, loaded only when relevant files are edited |
| `.claude/agents/`           | subagents (e.g. fresh-context code reviewer)                  |
| `.claude/settings.json`     | permissions + auto-format hook                                |
| `input/` · `output/`        | source videos · finished clips (both gitignored)             |

## Working with Claude Code on this repo
This project is tuned for context-efficient agentic development. Highlights:
- **Lean CLAUDE.md** with detail pushed into path-scoped rules → smaller baseline context.
- **Explore → Plan → Code → Commit**; verification evidence required before "done".
- `/clear` between unrelated tasks, `/compact` when one runs long; delegate file-heavy search to subagents.
- Auto-format on save; safe frequent commands allowlisted to cut permission prompts.
