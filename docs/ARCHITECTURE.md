# Architecture — YouTube Shorts Agent

Goal: given a YouTube URL, produce several short, vertical, captioned clips.

This doc is the just-in-time reference for the pipeline. CLAUDE.md points here so the
detail loads only when needed.

## Pipeline stages

```
URL ─▶ download ─▶ transcribe ─▶ select highlights ─▶ cut & reframe ─▶ caption ─▶ output/*.mp4
       (yt-dlp)    (faster-      (Ollama qwen3:8b     (ffmpeg, 9:16)   (burn-in
                    whisper,      on transcript)                        subtitles.srt)
                    base/cpu)
```

## Chosen stack (decided 2026-06-18)
- **Download**: `yt-dlp` → `video.mp4`
- **Transcribe**: `faster-whisper` `base` model on CPU (int8), word timestamps → `transcript.txt` + `subtitles.srt`
- **Highlights**: local LLM via **Ollama `qwen3:8b`**, prompted to return START/END/TITLE (free, offline)
- **Reframe**: ffmpeg center-crop to 9:16 (`crop=ih*9/16:ih`), blurred-pad fallback later
- **Captions**: burn `subtitles.srt` via ffmpeg `subtitles=` filter
- **Count/length**: up to 10 clips, 20–60s each
- Everything runs **locally** — no paid APIs.

## Build phases
1. **Now — step scripts (flat, testable):** `download.py`, `transcribe.py`, `find_clips.py` at repo root,
   run one at a time (plan steps 9–11) to validate each stage works end to end.
2. **Next — unified agent:** consolidate the validated logic into the `src/` package and expose a single
   `python -m src.cli <url>` (a.k.a. `shorts_agent.py`) that runs the whole pipeline. The `src/` stubs are
   the destination for that consolidation.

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

## Transcript-to-Animated-Video Generator (`src/animated/`)

A second, independent pipeline: a plain transcript → a fully synthetic animated Short
(no source footage). Entry: `python make_animated.py input/transcript.txt` (emits the same
NDJSON progress protocol). It reuses the proven local building blocks — the Ollama client,
Kokoro/Piper TTS, Pexels B-roll, Pillow caption overlays, and ffmpeg helpers — from
`make_short.py` / `captions_overlay.py`.

```
transcript ─▶ scenes ─▶ storyboard ─▶ image prompts ─▶ images ─▶ voiceover
             (LLM)      (emotion map)  (SDXL/FLUX text) (ComfyUI/  (Kokoro/Piper)
                                                         B-roll/gradient)
   ─▶ motion ─▶ captions ─▶ compose per scene ─▶ concat ─▶ music bed ─▶ final_video.mp4
     (ffmpeg    (SRT +      (grade+vignette+                (emotion→track,   (1080x1920,
      zoompan)   burn-in)     overlay)                       ducked)           H264/AAC)
```

| Stage        | Module                            | In → Out                                   |
|--------------|-----------------------------------|--------------------------------------------|
| Scenes       | `src/animated/scene_generator.py` | transcript → `Scene[]` (emotion, duration) |
| Storyboard   | `…/storyboard_generator.py`       | scenes → camera/animation/transition       |
| Prompts      | `…/prompt_generator.py`           | scenes → SDXL/FLUX prompts                 |
| Images       | `…/image_generator.py`            | prompts → PNG per scene (ComfyUI/fallback) |
| Motion       | `…/animation_engine.py`           | image → silent scene clip (ffmpeg zoompan) |
| Captions     | `…/caption_generator.py`          | scenes → timed lines + `final.srt`         |
| Music        | `…/music_engine.py`               | `music/<emotion>/` → ducked bed            |
| Compose      | `…/scene_composer.py`             | motion+voice+captions → `scene_final_*`    |
| Render       | `…/renderer.py`                   | scenes → `final_video.mp4`                 |
| Orchestrate  | `make_animated.py`                | transcript → finished Short in `output/`   |

Design notes: **AI images are optional** — ComfyUI (SDXL) at `COMFYUI_HOST` is used when
reachable, else Pexels stock photos, else generated gradients, so a video always renders.
Motion is ffmpeg-first (no moviepy/opencv). Music is user-supplied royalty-free tracks in
`music/<emotion>/`. Shared dataclasses live in `src/animated/models.py`; settings in
`src/animated/config.py`. Open for later phases: LLM-driven storyboard, richer motion
(parallax/particles), scene transitions (xfade), word-level karaoke captions, web mode + DB.

## Design principles
- Each stage is independently runnable and idempotent (skip if output exists).
- Stages pass explicit file paths + small dataclasses, never hidden state.
- ffmpeg/yt-dlp run via subprocess with explicit arg lists (see `.claude/rules/video-processing.md`).

## Refinements still open (revisit during phase 2)
- Reframe: add speaker/face-tracking crop (vs current static center-crop).
- Captions: word-by-word "karaoke" styling, font, and position polish.
- Output extras: auto-generate titles/descriptions/hashtags per clip.
- Highlight prompt tuning + parsing START/END/TITLE robustly into `Segment`s.

## System prerequisites
- `ffmpeg` + `ffprobe` (`brew install ffmpeg`)
- `yt-dlp` (`pip install yt-dlp`)
- Python 3.11+
