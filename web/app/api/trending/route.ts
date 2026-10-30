import { spawn } from "node:child_process";
import path from "node:path";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// GET ?niche=&count= → suggest trending U.S. topic options (no render). Runs trending.py,
// which sources Google Trends + Google News RSS and lets the local LLM propose distinct topics.
export async function GET(req: Request): Promise<Response> {
  const sp = new URL(req.url).searchParams;
  const niche = (sp.get("niche") ?? "").trim().slice(0, 80);
  const count = Math.min(6, Math.max(1, parseInt(sp.get("count") ?? "3", 10) || 3));

  const repoRoot = path.resolve(process.cwd(), "..");
  const python = path.join(repoRoot, "venv", "bin", "python");
  const script = path.join(repoRoot, "trending.py");
  const args = [script, "--suggest", String(count), ...(niche ? ["--niche", niche] : [])];

  const out: string = await new Promise((resolve) => {
    const child = spawn(python, args, { cwd: repoRoot });
    let stdout = "";
    child.stdout.on("data", (c: Buffer) => (stdout += c.toString()));
    child.stderr.on("data", (c: Buffer) => console.error("[trending]", c.toString().trimEnd()));
    child.on("error", () => resolve(""));
    child.on("close", () => resolve(stdout));
  });

  // trending.py prints one JSON line: {"topics": [...]}. Take the last parseable line.
  let topics: string[] = [];
  for (const line of out.split("\n").map((l) => l.trim()).filter(Boolean).reverse()) {
    try {
      const parsed = JSON.parse(line);
      if (Array.isArray(parsed?.topics)) {
        topics = parsed.topics.map(String);
        break;
      }
    } catch {
      /* keep scanning */
    }
  }
  return Response.json({ topics });
}
