"""Step 10 — transcribe video.mp4 with faster-whisper.

Writes two files:
  - transcript.txt : human-readable, used by find_clips.py
  - subtitles.srt  : proper SRT for burning captions later (step 14)
"""

from faster_whisper import WhisperModel


def fmt_srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


model = WhisperModel("base", device="cpu", compute_type="int8")

segments, info = model.transcribe("video.mp4", word_timestamps=True)
print(f"Detected language: {info.language} (p={info.language_probability:.2f})")

with open("transcript.txt", "w") as txt, open("subtitles.srt", "w") as srt:
    for i, segment in enumerate(segments, start=1):
        text = segment.text.strip()
        txt.write(f"{segment.start:.2f} - {segment.end:.2f}: {text}\n")
        srt.write(f"{i}\n")
        srt.write(f"{fmt_srt_time(segment.start)} --> {fmt_srt_time(segment.end)}\n")
        srt.write(f"{text}\n\n")
        print(f"[{segment.start:6.2f}-{segment.end:6.2f}] {text}")

print("Saved -> transcript.txt, subtitles.srt")
