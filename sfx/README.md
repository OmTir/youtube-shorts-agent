# Sound effects

Drop **royalty-free** sound effects here to brand your videos' audio. Files are matched by name.

| File            | When it plays                                              |
|-----------------|------------------------------------------------------------|
| `intro.<ext>`   | Mixed in at **t=0** on every video — a consistent, branded "sting" on the hook (create/script + animated modes). |

- Supported formats: `.mp3 .wav .m4a .aac .ogg .flac .opus`
- Level is configurable via `SFX_VOLUME` (see `.env.example`); folder via `SFX_DIR`.
- Empty folder is fine — videos render with no sting.
- Audio files here are **gitignored** (never commit media); only this README + structure are tracked.

Why only an intro sting (and not a whoosh on every cut)? These Shorts are voiceover-driven, so a
sound effect on every 2–3s visual cut fights the narration and hurts watch-time. A single
recognizable open is the tasteful, on-brand choice. (Per-cut SFX can be added later if a video
style calls for it.)

Good free sources: YouTube Audio Library, Pixabay, Freesound (check the license permits monetized use).
