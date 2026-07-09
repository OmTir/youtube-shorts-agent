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
      : "clip";
  const url = searchParams.get("url");
  const topic = searchParams.get("topic")?.trim() ?? "";
  const scriptText = searchParams.get("script")?.trim() ?? "";
  const transcriptText = searchParams.get("transcriptText")?.trim() ?? "";
  const title = searchParams.get("title")?.trim() ?? "";
  const broll = searchParams.get("broll")?.trim() ?? "";
  const langParam = searchParams.get("lang") ?? "en";
  const lang = ["en", "hi", "ar"].includes(langParam) ? langParam : "en";
  const maxClips = parseInt(searchParams.get("maxClips") ?? "5", 10) || 5;
  const wantTranscript = searchParams.get("transcript") !== "0";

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
  const python = path.join(repoRoot, "venv", "bin", "python");
  const pyFile =
    mode === "clip"
      ? "pipeline_web.py"
      : mode === "animated"
      ? "make_animated.py"
      : "make_short.py";
  const script = path.join(repoRoot, pyFile);
  const scriptArgs =
    mode === "animated"
      ? [script, "--text", transcriptText, "--lang", lang, "--out", "output", "--source", "web"]
      : mode === "create"
      ? [script, "--topic", topic, "--lang", lang, "--out", "output", "--source", "web"]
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
