import { spawn } from "node:child_process";
import path from "node:path";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Streams the Python pipeline's JSON progress lines to the browser as Server-Sent Events.
export async function GET(req: Request): Promise<Response> {
  const { searchParams } = new URL(req.url);
  const url = searchParams.get("url");
  const maxClips = parseInt(searchParams.get("maxClips") ?? "5", 10) || 5;
  const wantTranscript = searchParams.get("transcript") !== "0";
  const wantHeadline = searchParams.get("headline") !== "0";

  if (!url) {
    return new Response("Missing 'url' query parameter", { status: 400 });
  }

  const repoRoot = path.resolve(process.cwd(), "..");
  const python = path.join(repoRoot, "venv", "bin", "python");
  const script = path.join(repoRoot, "pipeline_web.py");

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

      const child = spawn(
        python,
        [
          script,
          url,
          "--max-clips",
          String(maxClips),
          "--out",
          "output",
          "--source",
          "web",
          wantTranscript ? "--transcript" : "--no-transcript",
          wantHeadline ? "--headline" : "--no-headline",
        ],
        { cwd: repoRoot },
      );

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
