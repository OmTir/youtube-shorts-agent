import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { randomUUID } from "node:crypto";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Accepts the audio track the "Full video" mode builds a video around (a chant, a bhajan, a
// Suno export) and parks it in input/uploads/. Returns the absolute path, which the client
// hands straight to /api/generate?mode=full&audioPath=... — nothing leaves the machine.

const ALLOWED = new Set([".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"]);
const MAX_BYTES = 300 * 1024 * 1024; // 300MB — a 1-hour lossless chant fits

export async function POST(req: Request): Promise<Response> {
  let form: FormData;
  try {
    form = await req.formData();
  } catch {
    return Response.json({ error: "Expected multipart/form-data." }, { status: 400 });
  }

  const file = form.get("file");
  if (!(file instanceof File) || file.size === 0) {
    return Response.json({ error: "No audio file received." }, { status: 400 });
  }
  if (file.size > MAX_BYTES) {
    return Response.json(
      { error: `That file is ${(file.size / 1e6).toFixed(0)}MB — the limit is 300MB.` },
      { status: 413 },
    );
  }

  const ext = path.extname(file.name).toLowerCase();
  if (!ALLOWED.has(ext)) {
    return Response.json(
      { error: `Unsupported audio type "${ext || "unknown"}". Use ${[...ALLOWED].join(", ")}.` },
      { status: 415 },
    );
  }

  // Never trust the client's filename for the path — generate our own and keep only the
  // extension, so a crafted name can't escape input/uploads/.
  const repoRoot = path.resolve(process.cwd(), "..");
  const dir = path.join(repoRoot, "input", "uploads");
  const dest = path.join(dir, `${randomUUID()}${ext}`);

  try {
    await mkdir(dir, { recursive: true });
    await writeFile(dest, Buffer.from(await file.arrayBuffer()));
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return Response.json({ error: `Could not save the upload: ${message}` }, { status: 500 });
  }

  return Response.json({ path: dest, name: file.name, size: file.size });
}
