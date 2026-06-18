"""Step 11 — ask a local LLM (Ollama / qwen3:8b) to find viral Shorts.

Reads transcript.txt, writes clips.txt.
The transcript is passed on STDIN (not as a CLI arg) so long transcripts work safely.
"""

import subprocess

MODEL = "qwen3:8b"

with open("transcript.txt") as f:
    transcript = f.read()

prompt = f"""You analyze a timestamped transcript and pick the best YouTube Shorts.

Find up to 10 viral Shorts. Each must be:
- 20-60 seconds long
- a strong hook
- a complete thought (don't cut mid-idea)
- educational or entertaining

Use ONLY timestamps that appear in the transcript. For each clip output exactly:

START: <seconds>
END: <seconds>
TITLE: <short catchy title>

Transcript:
{transcript}
"""

result = subprocess.run(
    [
        "ollama",
        "run",
        MODEL,
        "--hidethinking",  # qwen3 is a reasoning model; keep only the answer
    ],
    input=prompt,
    capture_output=True,
    text=True,
)

if result.returncode != 0:
    raise SystemExit(f"ollama failed:\n{result.stderr}")

print(result.stdout)
with open("clips.txt", "w") as f:
    f.write(result.stdout)
print("Saved -> clips.txt")
