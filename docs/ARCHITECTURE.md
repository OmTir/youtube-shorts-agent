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

Design notes: **AI images are optional** — ComfyUI at `COMFYUI_HOST` is used when
reachable, else Pexels stock photos, else generated gradients, so a video always renders.
Motion is ffmpeg-first (no moviepy/opencv). Music is user-supplied royalty-free tracks in
`music/<emotion>/`. Shared dataclasses live in `src/animated/models.py`; settings in
`src/animated/config.py`. Open for later phases: LLM-driven storyboard, richer motion
(parallax/particles), scene transitions (xfade), word-level karaoke captions, web mode + DB.

### Local AI image generation (ComfyUI)

Stock photos can't draw a fictional character (e.g. a cartoon cloud), so for
character-driven or stylised videos you want real image generation. On 8GB Apple Silicon
that means **SD 1.5** (SDXL needs ~12–16GB) via a local ComfyUI server:

```
git clone https://github.com/comfyanonymous/ComfyUI ~/ComfyUI
python3 -m venv ~/ComfyUI/venv && ~/ComfyUI/venv/bin/pip install torch torchvision torchaudio -r ~/ComfyUI/requirements.txt
# a cartoon SD1.5 checkpoint into ~/ComfyUI/models/checkpoints/ (e.g. dreamlike-anime-1.0.safetensors)
bash scripts/comfyui.sh          # start it (opt-in; ~2–4GB RAM, --lowvram)
```

`make_animated.py` auto-detects the server and generates one drawn still per scene
(`COMFYUI_MODEL`, `COMFYUI_W/H`, `COMFYUI_STYLE`, `COMFYUI_NEGATIVE` in `config.py` /
`.env`). Generation is ~30–90s per image on an M1 — fine for a handful of scenes. When
ComfyUI is off, the stock/gradient fallback still produces a video.

## Full-length video from lyrics + audio (`make_fullvideo.py`)

The one **16:9 long-form** pipeline. You supply the audio (a chant, a bhajan, a narration, a
Suno export) and its lyrics; it builds a 1920x1080 video around the track. Entry:
`python make_fullvideo.py lyrics.txt --audio input/uploads/chant.mp3 --lang hi`, or the
**Full video** tab in the web UI. Same NDJSON progress protocol as the other entries.

```
lyrics ─▶ verse cards ─▶ even-split timings ─▶ burn-in overlays ─┐
                          (lead offset)                          │
audio ──▶ ffprobe duration ──────────────────────────────────────┼─▶ final_video.mp4
                                                                 │   (1920x1080, H264/AAC)
theme ─▶ N stills ─▶ slow Ken Burns segments ─▶ concat ──────────┘
        (ComfyUI/Pexels/gradient)   (ffmpeg zoompan)
```

| Stage      | Function in `make_fullvideo.py` | In → Out                                |
|------------|--------------------------------|------------------------------------------|
| Cards      | `parse_verses`                 | lyrics → on-screen blocks (tags dropped) |
| Timing     | `plan_timings`                 | cards + duration → `(text, start, end)`  |
| Backgrounds| `build_images`                 | theme → N landscape stills               |
| Motion     | `build_background`             | stills → one silent full-length bg       |
| Compose    | `compose`                      | bg + audio + cards → `final_video.mp4`   |

Design notes:
- **The audio is the master clock** — it is muxed in untouched and never re-encoded in length,
  so the video always matches the track exactly. `ffprobe` on the upload drives everything.
- **Lyrics are timed by an even split**, not forced alignment: deterministic, dependency-free,
  and close enough for a steady-tempo chant. `--lead` skips an instrumental intro, `--tail` an
  outro. Word-level alignment is a later refinement if pacing turns out uneven.
- Structure tags (`[Chorus]`, `(Verse 1)`) are stripped — they are directions for a music
  generator, not lyrics. Blank lines are hard card boundaries so couplets never merge.
- Captions go through the same Pillow overlay path as the Shorts (this ffmpeg build has **no
  libass**, so `subtitles=` is unavailable); `captions_overlay` takes a `frame` size and honours
  embedded newlines so a couplet renders as two rows.
- Backgrounds dedupe stock photos across the video, so a 10-minute track doesn't show the same
  Pexels image a dozen times.
- Hashtags use `clean_hashtags`, **not** `finalize_hashtags` — a long-form upload must not be
  tagged `#Shorts`.

Uploads land in `input/uploads/` via `POST /api/audio`; `/api/generate?mode=full` refuses any
`audioPath` outside that directory.

## Branding & publishing (shared across all four modes)
One brand kit keeps every video looking and sounding the same:
- **`brand.py`** — single source of truth for fonts, accent colours (yellow/cyan), pacing
  (`CUT_SECONDS`, `SCENE_MIN/MAX`, `WORDS_PER_SEC`, `MOTION_ZOOM`), the intro-hook style, and the
  audio-asset folders. `captions_overlay.py`, `thumbnail.py`, and `src/animated/config.py` all read
  from it, so a change here restyles/re-paces everything.
- **`copy_style.py`** — shared LLM guidance for U.S.-creator titles, keyword-rich descriptions, and a
  few searchable hashtags; injected into every mode's prompts. Also derives the 2-4 word thumbnail hook.
- **`thumbnail.py`** — a vertical 1080×1920 branded cover (subject frame + bold hook), generated as a
  **downloadable** `thumb.jpg` for the web UI (set it manually on YouTube). It is no longer baked into
  the video's opening frame — that poster intro was removed.
- **`audio_branding.py`** — optional ducked music bed (`music/<mood>/`, `music/default/` for create
  mode) + intro sting (`sfx/intro.*`). No-op when no assets exist, so output never depends on audio.
- **`trending.py`** — front-end topic sourcer for Create mode (the "Trending 🔥" web tab / `make_short.py
  --trending`): Google Trends RSS + Google News RSS → a local-LLM U.S.-relevance filter → one clean
  topic → the existing script→voice→b-roll→edit pipeline. Stdlib only (urllib + xml), no API keys;
  degrades to an LLM niche pick, then a static topic, so it never blocks.
- **Publishing** — per-clip upload from the web UI via an extensible platform picker (`/api/upload`
  dispatches by platform): **`publish_youtube.py`** (direct file upload after OAuth) and
  **`publish_instagram.py`** (Reels via the Instagram Graph API — fetches the clip from a public URL).
  See `PUBLISHING.md`.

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
