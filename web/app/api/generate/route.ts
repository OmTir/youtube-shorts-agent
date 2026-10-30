import { spawn } from "node:child_process";
import path from "node:path";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Streams the Python pipeline's JSON progress lines to the browser as Server-Sent Events.
export async function GET(req: Request): Promise<Response> {
  const { searchParams } = new URL(req.url);
  const modeParam = searchParams.get("mode");
  const mode =
    modeParam === "create"
      ? "create"
      : modeParam === "script"
      ? "script"
      : modeParam === "animated"
      ? "animated"
      : modeParam === "trending"
      ? "trending"
      : modeParam === "full"
      ? "full"
      : "clip";
  const url = searchParams.get("url");
  const topic = searchParams.get("topic")?.trim() ?? "";
  const niche = searchParams.get("niche")?.trim() ?? "";
  const preset = searchParams.get("preset") === "trending" ? "trending" : "";
  const hook = (searchParams.get("hook") ?? "").trim().slice(0, 200);
  const research = searchParams.get("research") === "1";
  const scriptText = searchParams.get("script")?.trim() ?? "";
  const transcriptText = searchParams.get("transcriptText")?.trim() ?? "";
  const title = searchParams.get("title")?.trim() ?? "";
  const broll = searchParams.get("broll")?.trim() ?? "";
  const langParam = searchParams.get("lang") ?? "en";
  const lang = ["en", "hi", "ar"].includes(langParam) ? langParam : "en";
  const maxClips = parseInt(searchParams.get("maxClips") ?? "5", 10) || 5;
  const wantTranscript = searchParams.get("transcript") !== "0";

  // --- Full video (16:9 long-form built around an uploaded audio track) ---
  const lyrics = searchParams.get("lyrics")?.trim() ?? "";
  const audioPath = searchParams.get("audioPath")?.trim() ?? "";
  const theme = searchParams.get("theme")?.trim() ?? "";
  const hashtags = searchParams.get("hashtags")?.trim() ?? "";
  const lead = Math.max(0, parseFloat(searchParams.get("lead") ?? "0") || 0);
  const linesPerCard = Math.min(4, Math.max(1, parseInt(searchParams.get("linesPerCard") ?? "2", 10) || 2));

  if (mode === "clip" && !url) {
    return new Response("Missing 'url' query parameter", { status: 400 });
  }
  if (mode === "create" && topic.length < 3) {
    return new Response("Missing or too-short 'topic' query parameter", { status: 400 });
  }
  if (mode === "script" && scriptText.length < 10) {
    return new Response("Missing or too-short 'script' query parameter", { status: 400 });
  }
  if (mode === "animated" && transcriptText.length < 10) {
    return new Response("Missing or too-short 'transcriptText' query parameter", { status: 400 });
  }

  const repoRoot = path.resolve(process.cwd(), "..");

  if (mode === "full") {
    if (lyrics.length < 10) {
      return new Response("Missing or too-short 'lyrics' query parameter", { status: 400 });
    }
    // Only ever run against a file this app put in input/uploads/ — the path arrives from the
    // client, so it must not be able to point the pipeline at an arbitrary file on disk.
    const uploads = path.join(repoRoot, "input", "uploads");
    const resolved = path.resolve(audioPath);
    if (!audioPath || !resolved.startsWith(uploads + path.sep)) {
      return new Response("Invalid 'audioPath' — upload the track via /api/audio first", {
        status: 400,
      });
    }
  }
  const python = path.join(repoRoot, "venv", "bin", "python");
  const pyFile =
    mode === "clip"
      ? "pipeline_web.py"
      : mode === "animated"
      ? "make_animated.py"
      : mode === "full"
      ? "make_fullvideo.py"
      : "make_short.py";
  const script = path.join(repoRoot, pyFile);
  const scriptArgs =
    mode === "full"
      ? [
          script,
          "--lyrics-text",
          lyrics,
          "--audio",
          path.resolve(audioPath),
          "--lang",
          lang,
          ...(title ? ["--title", title] : []),
          ...(theme ? ["--theme", theme] : []),
          ...(hashtags ? ["--hashtags", hashtags] : []),
          "--lead",
          String(lead),
          "--lines-per-card",
          String(linesPerCard),
          "--out",
          "output",
          "--source",
          "web",
        ]
      : mode === "animated"
      ? [script, "--text", transcriptText, "--lang", lang, "--out", "output", "--source", "web"]
      : mode === "trending"
      ? [
          script,
          "--trending",
          "--lang",
          lang,
          ...(niche ? ["--niche", niche] : []),
          "--out",
          "output",
          "--source",
          "web",
        ]
      : mode === "create"
      ? [
          script,
          "--topic",
          topic,
          "--lang",
          lang,
          ...(preset ? ["--preset", preset] : []),
          ...(hook ? ["--hook", hook] : []),
          ...(research ? ["--research"] : []),
          "--out",
          "output",
          "--source",
          "web",
        ]
      : mode === "script"
      ? [
          script,
          "--script",
          scriptText,
          "--lang",
          lang,
          ...(title ? ["--title", title] : []),
          ...(broll ? ["--broll", broll] : []),
          "--out",
          "output",
          "--source",
          "web",
        ]
      : [
          script,
          url as string,
          "--max-clips",
          String(maxClips),
          "--out",
          "output",
          "--source",
          "web",
          wantTranscript ? "--transcript" : "--no-transcript",
          "--no-headline",
        ];

  const encoder = new TextEncoder();

  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      let closed = false;
      const close = () => {
        if (!closed) {
          closed = true;
          try {
            controller.close();
          } catch {
            /* already closed */
          }
        }
      };
      const send = (line: string) => {
        if (!closed) controller.enqueue(encoder.encode(`data: ${line}\n\n`));
      };

      const child = spawn(python, scriptArgs, { cwd: repoRoot });

      let buf = "";
      child.stdout.on("data", (chunk: Buffer) => {
        buf += chunk.toString();
        let nl: number;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim();
          buf = buf.slice(nl + 1);
          if (line) send(line);
        }
      });

      // Library chatter (faster-whisper / yt-dlp) goes to stderr — log server-side, don't surface.
      child.stderr.on("data", (chunk: Buffer) => {
        console.error("[pipeline]", chunk.toString().trimEnd());
      });

      child.on("error", (err) => {
        send(JSON.stringify({ type: "error", message: `Failed to start pipeline: ${err.message}` }));
        close();
      });

      child.on("close", () => {
        if (buf.trim()) send(buf.trim());
        close();
      });

      req.signal.addEventListener("abort", () => {
        child.kill("SIGTERM");
        close();
      });
    },
  });

  return new Response(stream, {
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
}
