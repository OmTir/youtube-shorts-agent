# Background music library

Drop **royalty-free** music tracks into the folder matching their mood.

- **Animated mode** (`make_animated.py`) picks a track by the video's dominant scene emotion.
- **Create / Script mode** (`make_short.py`) has no emotion, so it uses `music/default/` if
  present, otherwise the first track it finds anywhere under `music/`.

Both mix the track **under the narration with automatic ducking** (music dips while someone speaks).

```
music/
  default/        used by create/script mode (put a versatile bed here)
  motivational/   uplifting, aspirational
  serious/        somber, thoughtful
  suspense/       tense, mysterious
  happy/          cheerful, upbeat
  educational/    calm, clear, informative
```

- Supported formats: `.mp3 .wav .m4a .aac .ogg .flac .opus`
- The **first** file (alphabetical) in the matching folder is used.
- Empty folders are fine — the video just renders without a music bed.
- Level/folder are configurable: `MUSIC_VOLUME`, `MUSIC_DIR` (see `.env.example`).
- Audio files here are **gitignored** (never commit media); only this README and the folder
  structure are tracked.

Good free sources: YouTube Audio Library, Pixabay Music, Free Music Archive, Incompetech —
always check the license permits use in monetized Shorts.
