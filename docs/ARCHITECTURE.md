# Architecture — YouTube Shorts Agent

Goal: given a YouTube URL, produce several short, vertical, captioned clips.

This doc is the just-in-time reference for the pipeline. CLAUDE.md points here so the
detail loads only when needed.

## Pipeline stages

```
URL ─▶ download ─▶ transcribe ─▶ select highlights ─▶ cut & reframe ─▶ caption ─▶ output/*.mp4
       (yt-dlp)    (whisper)      (LLM on transcript)  (ffmpeg, 9:16)   (burn-in)
```

| Stage      | Module             | Input                | Output                                  |
|------------|--------------------|----------------------|-----------------------------------------|
| Download   | `src/download.py`  | URL                  | source video file in `input/`           |
| Transcribe | `src/transcribe.py`| video file           | transcript w/ word-level timestamps     |
| Highlights | `src/highlights.py`| transcript           | list of `(start, end, title)` segments  |
| Clip       | `src/clip.py`      | video + segment      | trimmed, 9:16-reframed clip             |
| Caption    | `src/captions.py`  | clip + segment words | clip with burned-in captions            |
| Orchestrate| `src/pipeline.py`  | URL                  | all finished clips in `output/`         |
| CLI        | `src/cli.py`       | argv                 | runs the pipeline                       |

Shared data structures live in `src/models.py`.

## Design principles
- Each stage is independently runnable and idempotent (skip if output exists).
- Stages pass explicit file paths + small dataclasses, never hidden state.
- ffmpeg/yt-dlp run via subprocess with explicit arg lists (see `.claude/rules/video-processing.md`).

## Open decisions (need user input before implementing)
1. **Transcription**: local `faster-whisper` (free, offline, slower) vs YouTube's own captions
   (fast, free, lower quality) vs a paid API. → affects deps & accuracy.
2. **Highlight selection**: LLM (Claude) ranking transcript chunks for "viral-ness" vs a
   heuristic (keyword/energy/laughter) vs manual timestamps. → core quality lever.
3. **Reframe**: static center-crop vs speaker/face-tracking crop (heavier). 
4. **Captions**: style (word-by-word karaoke vs sentence blocks), font, position.
5. **Clip count & length**: how many shorts per video, target duration (e.g. 15–60s).
6. **Output**: just the mp4s, or also titles/descriptions/hashtags per clip?

## System prerequisites
- `ffmpeg` + `ffprobe` (`brew install ffmpeg`)
- `yt-dlp` (`pip install yt-dlp`)
- Python 3.11+
