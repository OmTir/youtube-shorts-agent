import { readFile, stat } from "node:fs/promises";
import path from "node:path";

export const runtime = "nodejs";

// Serves rendered clip files from the repo's output/ directory for preview & download.
export async function GET(
  req: Request,
  ctx: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  const { path: parts } = await ctx.params;

  const repoRoot = path.resolve(process.cwd(), "..");
  const outputRoot = path.join(repoRoot, "output");
  const target = path.normalize(path.join(outputRoot, ...parts));

  // Block path traversal outside output/.
  if (target !== outputRoot && !target.startsWith(outputRoot + path.sep)) {
    return new Response("Forbidden", { status: 403 });
  }

  try {
    const info = await stat(target);
    if (!info.isFile()) return new Response("Not found", { status: 404 });
    const data = await readFile(target);
    const isDownload = new URL(req.url).searchParams.get("download") !== null;
    const ext = path.extname(target).toLowerCase();
    const contentType =
      ext === ".jpg" || ext === ".jpeg"
        ? "image/jpeg"
        : ext === ".png"
        ? "image/png"
        : "video/mp4";
    return new Response(data, {
      headers: {
        "Content-Type": contentType,
        "Content-Length": String(info.size),
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store",
        ...(isDownload
          ? { "Content-Disposition": `attachment; filename="${path.basename(target)}"` }
          : {}),
      },
    });
  } catch {
    return new Response("Not found", { status: 404 });
  }
}
