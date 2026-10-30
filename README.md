<div align="center">

# YouTube Shorts Agent

**A free, local AI studio for vertical Shorts and full-length videos.**
Paste a link, a topic, a script, or a track. Get a captioned, ready-to-post video. No cloud, no per-video fees.

[Quick start](#quick-start) · [What you can do](#what-you-can-do) · [Publishing](#publishing) · [Configuration](#configuration) · [Docs](#documentation)

![License](https://img.shields.io/badge/license-AGPL--3.0-blue)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Web UI](https://img.shields.io/badge/web%20UI-Next.js-black)
![Platform](https://img.shields.io/badge/tested%20on-macOS%20Apple%20Silicon-lightgrey)

![A generated Short: hook, subscribe cue, branded badge, colour-coded money words and a closing question](docs/media/out-short.jpg)

<sub>Real output from the <b>From script</b> mode: voiceover, stock B-roll, burned-in captions, branding badge and an early subscribe cue.</sub>

</div>

---

## What you can do

The web UI has six tabs. Each one is a different way in, and each runs a local pipeline and streams live progress.

| | Mode | You give it | You get |
|---|---|---|---|
| 1 | [Clip from URL](#1-clip-from-url) | a YouTube link | several 9:16 captioned clips cut from the best moments |
| 2 | [Create from topic](#2-create-from-topic) | a topic | an original faceless Short: AI script, voiceover, stock footage |
| 3 | [From script](#3-from-script) | your own script | the same Short, with your words read verbatim |
| 4 | [Animated video](#4-animated-video) | a story or transcript | a 9:16 animated video with drawn scenes, voice and music |
| 5 | [Full video](#5-full-video-169) | lyrics + an audio file | a 16:9 video built around your track |
| 6 | [Trending 🔥](#6-trending) | nothing (or a niche) | a Short on a topic picked from today's US trends |

### 1. Clip from URL
Turn a long video into Shorts. It downloads the video (`yt-dlp`), transcribes it with word timestamps
(`faster-whisper`), asks a local LLM to pick the best highlights, cuts and reframes each one to 9:16,
and burns captions in. Output is `1080×1920` `clip-N.mp4` files.

![Clip from URL tab](docs/media/ui-clip.jpg)

```bash
./venv/bin/python pipeline_web.py "https://www.youtube.com/watch?v=..." --max-clips 5
```
> Only clip videos you own or have the rights to reuse. (No sample output is shown here for that reason.)

### 2. Create from topic
A faceless, original Short from nothing but a topic. A local LLM writes a script, a local TTS engine
voices it, stock B-roll (Pexels) is matched to what is being said, and captions are burned in.
Optional **Ground in current news** pulls fresh headlines so the facts are current, and a
[fact gate](fact_gate.py) rejects any number or proper noun in the hook or title that the sources
don't support. Languages: English, Hindi, Arabic.

![Create from topic tab](docs/media/ui-create.jpg)

```bash
./venv/bin/python make_short.py --topic "Why is Costco's rotisserie chicken so cheap?" --lang en --research
```
Output: `short.mp4` (1080×1920), `caption.txt` (title, description, hashtags) and a branded `thumb.jpg`.

![Generated thumbnail](docs/media/out-thumbnail.jpg)

### 3. From script
You write the words, it does the rest. The script is read **verbatim**: no LLM rewrites it, so what
you wrote is what gets said. Add optional B-roll keywords to steer the footage.

![From script tab](docs/media/ui-script.jpg)

```bash
./venv/bin/python make_short.py --script-file script.txt --title "My title" \
  --broll "grocery store aisle, shopping cart, receipt closeup" --lang en
```

### 4. Animated video
A fully synthetic video, no source footage. A transcript becomes scenes with an emotion map; each
scene gets a still (local **ComfyUI** if running, else Pexels photos, else a generated gradient, so a
video always renders), slow camera motion, voiceover, captions and an emotion-matched music bed.
Output is `1080×1920`.

![Animated video tab](docs/media/ui-animated.jpg)

![Animated output: three scenes from one generated story](docs/media/out-animated.jpg)

<sub>Stills above were generated locally with Stable Diffusion 1.5 through ComfyUI.</sub>

```bash
./venv/bin/python make_animated.py input/transcript.txt
```

### 5. Full video (16:9)
The one long-form mode. Bring your own audio (a chant, a narration, a song) and its lyrics. The
audio is the master clock: it is muxed in untouched, so the video matches the track exactly. Lyrics
are timed by an even split and burned in over slow-panning backgrounds. Output is `1920×1080`.

![Full video tab](docs/media/ui-full.jpg)

![Full video output: Hindi lyrics over a generated background](docs/media/out-full.jpg)

```bash
./venv/bin/python make_fullvideo.py lyrics.txt --audio input/uploads/chant.mp3 --lang hi
```

### 6. Trending
One click, no topic. It reads Google Trends and Google News (RSS, no API keys), filters to your
channel's niche with a local LLM, picks one topic and runs the **Create from topic** pipeline.
It can also just suggest topics without rendering.

![Trending tab](docs/media/ui-trending.jpg)

```bash
./venv/bin/python make_short.py --trending
./venv/bin/python trending.py --suggest 5     # suggestions only
```

---

## Publishing

Upload straight from the web UI (an **Upload** button with a platform picker on every finished
video) or the CLI. You bring your own developer credentials; nothing is shared.

| Platform | How | Notes |
|---|---|---|
| **YouTube** | `publish_youtube.py` (OAuth, direct upload) | private / unlisted / public; custom thumbnail set when your channel is verified |
| **Instagram Reels** | `publish_instagram.py` (Graph API) | Instagram pulls the file from a **public URL**, so you need a tunnel to the web app |
| **X** | `publish_x.py` | OAuth 1.0a keys |

```bash
./venv/bin/python publish_youtube.py auth                                   # once
./venv/bin/python publish_youtube.py upload output/short-XXXXXXXX --privacy private
```
Step-by-step setup, quotas and Google's unaudited-project limits: **[PUBLISHING.md](PUBLISHING.md)**.

> **Credentials never go in git.** `client_secret*.json`, `*token*.json`, `.env` and keys are in
> `.gitignore`, and a pre-commit hook (`.githooks/pre-commit`) blocks them if someone forces them in.
> Turn it on once per clone: `git config core.hooksPath .githooks`.

## Brand kit

One file, [`brand.py`](brand.py), controls the look and pacing of every mode: fonts, accent colours,
cut length, scene length, speaking rate, the always-on corner badge, and the early **SUBSCRIBE** cue.
Everything is overridable from `.env`, so you restyle every video without touching code. Optional
royalty-free music (`music/<mood>/`) and an intro sting (`sfx/`) are ducked under the voice
automatically, and are skipped when you haven't supplied any.

## Platforms

| Platform | Status |
|---|---|
| macOS (Apple Silicon) | **Tested.** This is what the project is developed and run on. |
| Linux | Untested. Should work: everything is Python, Node and ffmpeg. `scripts/run.sh` is macOS-flavoured. |
| Windows | Untested. Use WSL. |

Everything runs on CPU. An 8 GB Apple Silicon Mac is enough for the Shorts modes; ComfyUI image
generation (Animated mode) is optional and slower.

## Quick start

You need **Python 3.11+**, **Node 18.18+** (Next.js 15; tested on Node 20), and [Homebrew](https://brew.sh) on macOS.

```bash
git clone https://github.com/OmTir/youtube-shorts-agent.git
cd youtube-shorts-agent

brew install ffmpeg ollama                 # video tools + local LLM runtime
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
bash scripts/download_models.sh            # local voices (~450 MB, one time)
ollama pull llama3.2:3b                    # the default script / highlight model

cp .env.example .env                       # add a free PEXELS_API_KEY for stock footage
(cd web && npm install)

bash scripts/run.sh                        # starts Ollama + the web UI -> http://localhost:3000
bash scripts/stop.sh                       # stops them
```

Get a free Pexels key at <https://www.pexels.com/api/>. Without one, videos still render, using
generated gradient backgrounds instead of stock footage.

> **Port 3000 busy?** The web UI is fixed to port 3000 in `web/package.json`. If another app owns
> it, change the `-p` flag there.

## Configuration

Copy `.env.example` to `.env`. Every variable is optional except the Pexels key if you want stock
footage.

| Variable | What it does |
|---|---|
| `PEXELS_API_KEY` | free stock B-roll and photos |
| `OLLAMA_MODEL` / `OLLAMA_HOST` | script and highlight model (default `llama3.2:3b`) |
| `OLLAMA_TRANSLATE_MODEL` | stronger model just for Hindi / Arabic translation |
| `WHISPER_MODEL` | transcription size for Clip mode (default `tiny`; `base` or `small` is more accurate) |
| `BRAND_NAME`, `BRAND_SERIES_TEXT`, `BRAND_NICHE` | your channel name, corner badge text (empty = off), and the one subject it covers |
| `BRAND_CUT_SECONDS`, `BRAND_SCENE_MIN/MAX`, `BRAND_WPS`, `BRAND_MOTION_ZOOM` | pacing |
| `COMFYUI_HOST`, `COMFYUI_MODEL`, … | optional local image generation for Animated mode |
| `MUSIC_DIR`, `SFX_DIR`, `MUSIC_VOLUME`, `SFX_VOLUME` | optional audio branding |
| `X_*`, `IG_*`, `PUBLIC_BASE_URL` | publishing credentials |
| `DATABASE_URL` | optional Postgres run tracking |

### Optional pieces
- **ComfyUI** for drawn scenes in Animated mode: setup in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), start with `bash scripts/comfyui.sh`.
- **Postgres** records jobs, clips and errors for analytics ([db/README.md](db/README.md)). Skipped quietly when it isn't running.
- **Music and sound effects** you supply yourself: [music/README.md](music/README.md).

## Honest limitations
- **Review before you publish.** A small local model can still get facts wrong. The fact gate and
  news grounding reduce that; they don't remove it. Check the numbers, especially for news topics.
- **Stock footage is matched by keywords**, so the visuals occasionally don't fit the line being
  spoken. Use **From script** with your own B-roll keywords when it matters.
- **Branded footage isn't available** from Pexels (no real McDonald's or Costco clips); you get
  generic equivalents.
- Output quality scales with the model. `llama3.2:3b` is light and fast; a bigger model writes better.

## Documentation

| Topic | Where |
|---|---|
| Pipeline design, every stage, ComfyUI setup | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| YouTube / Instagram / X setup and limits | [PUBLISHING.md](PUBLISHING.md) |
| Music and sound-effect folders | [music/README.md](music/README.md) |
| Web app | [web/README.md](web/README.md) |
| Database tracking | [db/README.md](db/README.md) |

## Project layout

| Path | What |
|---|---|
| `make_short.py`, `make_animated.py`, `make_fullvideo.py`, `pipeline_web.py` | the four video pipelines (CLI + web) |
| `trending.py`, `fact_gate.py`, `copy_style.py` | topic sourcing, fact checking, title / description style |
| `brand.py`, `captions_overlay.py`, `thumbnail.py`, `audio_branding.py` | look, captions, covers, music |
| `publish_youtube.py`, `publish_instagram.py`, `publish_x.py` | uploaders |
| `src/` | shared pipeline modules and the animated generator |
| `web/` | the Next.js web UI |
| `scripts/` | `run.sh`, `stop.sh`, `download_models.sh`, `comfyui.sh` |
| `tests/` | pytest suite: `./venv/bin/python -m pytest` |

## Contributing

Issues and PRs are welcome. Run `./venv/bin/python -m pytest` and `./venv/bin/ruff check .` before
you open one, and keep secrets out of commits (see the hook above).

## License and responsible use

Licensed under **[AGPL-3.0](LICENSE)**. If you run a modified version as a network service, you must
offer its source to its users.

Models, voices, stock footage and generated output each carry their own licenses (Kokoro, Piper,
Pexels, Stable Diffusion checkpoints). Check them before you monetise. Only clip videos you have the
rights to, only publish factual claims you have verified, and disclose AI-generated content where the
platform requires it.
