import { spawn } from "node:child_process";
import { stat } from "node:fs/promises";
import path from "node:path";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Extensible publisher registry. Add a platform = add one entry here + a publish_<x>.py
// script exposing the same `status` / `upload-file` JSON contract as publish_youtube.py.
type Publisher = {
  script: string;
  // Instagram's Graph API fetches the video from a PUBLIC url instead of a file upload.
  needsPublicUrl?: boolean;
};
const PUBLISHERS: Record<string, Publisher> = {
  youtube: { script: "publish_youtube.py" },
  instagram: { script: "publish_instagram.py", needsPublicUrl: true },
};

function paths() {
  const repoRoot = path.resolve(process.cwd(), "..");
  return { repoRoot, python: path.join(repoRoot, "venv", "bin", "python") };
}

function platformOf(value: unknown): keyof typeof PUBLISHERS | null {
  return typeof value === "string" && value in PUBLISHERS
    ? (value as keyof typeof PUBLISHERS)
    : null;
}

// Run a publisher script and collect its output. Uploads can take a while (resumable /
// async transcode), so no artificial timeout — the client shows progress.
function runPython(
  args: string[],
  cwd: string,
): Promise<{ code: number; stdout: string; stderr: string }> {
  const { python } = paths();
  return new Promise((resolve) => {
    const child = spawn(python, args, { cwd });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (c: Buffer) => (stdout += c.toString()));
    child.stderr.on("data", (c: Buffer) => (stderr += c.toString()));
    child.on("error", (e) => resolve({ code: -1, stdout, stderr: stderr + e.message }));
    child.on("close", (code) => resolve({ code: code ?? -1, stdout, stderr }));
  });
}

// Each publisher prints one JSON line; return the last parseable line (ignore any chatter).
function lastJson(stdout: string): Record<string, unknown> | null {
  const lines = stdout.split("\n").map((l) => l.trim()).filter(Boolean);
  for (let i = lines.length - 1; i >= 0; i--) {
    try {
      return JSON.parse(lines[i]);
    } catch {
      /* not JSON — keep scanning */
    }
  }
  return null;
}

// GET ?platform=youtube|instagram → is that platform authorized/configured on this machine?
export async function GET(req: Request): Promise<Response> {
  const platform = platformOf(new URL(req.url).searchParams.get("platform")) ?? "youtube";
  const { repoRoot } = paths();
  const script = path.join(repoRoot, PUBLISHERS[platform].script);
  const { stdout } = await runPython([script, "status"], repoRoot);
  const parsed = lastJson(stdout);
  return Response.json({
    platform,
    authorized: Boolean(parsed?.authorized),
    reason: parsed?.reason,
  });
}

// POST { platform, jobDir, file, title, description, hashtags[], privacy } → upload one clip.
export async function POST(req: Request): Promise<Response> {
  const { repoRoot } = paths();

  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "bad request" }, { status: 400 });
  }

  const platform = platformOf(body.platform) ?? "youtube";
  const publisher = PUBLISHERS[platform];
  const script = path.join(repoRoot, publisher.script);

  const jobDir = typeof body.jobDir === "string" ? body.jobDir : "";
  const file = typeof body.file === "string" ? body.file : "";
  const thumbFile = typeof body.thumbFile === "string" ? body.thumbFile : "";
  const title = typeof body.title === "string" ? body.title : "";
  const description = typeof body.description === "string" ? body.description : "";
  const hashtags = Array.isArray(body.hashtags) ? body.hashtags.map(String) : [];
  const privacyRaw = typeof body.privacy === "string" ? body.privacy : "private";
  const privacy = ["private", "unlisted", "public"].includes(privacyRaw) ? privacyRaw : "private";

  if (!jobDir || !file) {
    return Response.json({ ok: false, error: "missing jobDir/file" }, { status: 400 });
  }

  // Resolve the target under output/ and block path traversal (mirrors api/clips).
  const outputRoot = path.join(repoRoot, "output");
  const target = path.normalize(path.join(outputRoot, jobDir, file));
  if (!target.startsWith(outputRoot + path.sep)) {
    return Response.json({ ok: false, error: "forbidden" }, { status: 403 });
  }
  try {
    const info = await stat(target);
    if (!info.isFile()) return Response.json({ ok: false, error: "not found" }, { status: 404 });
  } catch {
    return Response.json({ ok: false, error: "not found" }, { status: 404 });
  }

  let args: string[];
  if (publisher.needsPublicUrl) {
    // Instagram needs the mp4 at a PUBLIC url. PUBLIC_BASE_URL should point at this web app
    // as reachable from the internet (e.g. a Cloudflare/ngrok tunnel).
    const base = (process.env.PUBLIC_BASE_URL || "").replace(/\/+$/, "");
    if (!base) {
      return Response.json({ ok: false, error: "instagram_not_configured" }, { status: 400 });
    }
    const videoUrl = `${base}/api/clips/${encodeURIComponent(jobDir)}/${encodeURIComponent(file)}`;
    args = [
      script, "upload-file",
      "--video-url", videoUrl,
      "--title", title,
      "--description", description,
      "--hashtags", hashtags.join(","),
    ];
  } else {
    // Optional thumbnail — resolve under the same job dir, traversal-guarded, must exist.
    let thumbPath = "";
    if (thumbFile) {
      const t = path.normalize(path.join(outputRoot, jobDir, thumbFile));
      if (t.startsWith(outputRoot + path.sep)) {
        try {
          if ((await stat(t)).isFile()) thumbPath = t;
        } catch {
          /* no thumbnail on disk — upload without one */
        }
      }
    }
    args = [
      script, "upload-file",
      "--video", target,
      "--title", title,
      "--description", description,
      "--hashtags", hashtags.join(","),
      "--privacy", privacy,
      ...(thumbPath ? ["--thumbnail", thumbPath] : []),
    ];
  }

  const { stdout, stderr, code } = await runPython(args, repoRoot);
  const parsed = lastJson(stdout);
  if (!parsed) {
    return Response.json(
      { ok: false, error: stderr.trim().slice(-400) || `uploader exited ${code}` },
      { status: 500 },
    );
  }
  return Response.json({ platform, ...parsed }, { status: parsed.ok ? 200 : 400 });
}
