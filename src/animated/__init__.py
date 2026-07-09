"""Transcript-to-Animated-Video Generator.

Turn a plain ``transcript.txt`` into a fully rendered 1080x1920 vertical video with
AI-generated (or B-roll fallback) visuals, motion, a local voiceover, burned captions
and an emotion-matched, auto-ducked music bed.

Pipeline (all local; ComfyUI is optional and degrades gracefully):

    transcript -> scenes -> storyboard -> image prompts -> images (ComfyUI/B-roll/gradient)
    -> per-scene voiceover -> motion (ffmpeg) -> captions -> compose per scene
    -> concat -> music bed -> final_video.mp4

Entry point: ``make_animated.py`` at the repo root (``python make_animated.py input/transcript.txt``).
Each stage is one module here with a single clear entry function, reusing the proven
TTS / caption / ffmpeg helpers already living in ``make_short.py`` and ``captions_overlay.py``.
"""
