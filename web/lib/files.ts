// Server only: sends a local file to the browser, with byte ranges so video can be scrubbed.
import fs from "node:fs";
import path from "node:path";
import { Readable } from "node:stream";
import { allowedRoots } from "./vx";

const TYPES: Record<string, string> = {
  ".mp4": "video/mp4", ".mov": "video/quicktime", ".m4v": "video/mp4", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
  ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".otio": "application/json", ".xml": "application/xml",
  ".json": "application/json", ".md": "text/markdown; charset=utf-8", ".srt": "application/x-subrip; charset=utf-8",
};

export async function sendFile(req: Request, file: string, job?: string, download = false): Promise<Response> {
  let real: string;
  try {
    real = fs.realpathSync(file);
  } catch {
    return new Response("Not found", { status: 404 });
  }
  const type = TYPES[path.extname(real).toLowerCase()];
  const roots = await allowedRoots(job);
  if (!type || !roots.some((r) => real === r || real.startsWith(r + path.sep))) return new Response("Not allowed", { status: 403 });
  const stat = fs.statSync(real);
  if (!stat.isFile()) return new Response("Not found", { status: 404 });

  const headers: Record<string, string> = { "content-type": type, "accept-ranges": "bytes", "cache-control": "no-store" };
  if (download) headers["content-disposition"] = `attachment; filename="${encodeURIComponent(path.basename(real))}"`;
  const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.get("range") || "");
  let start = 0;
  let end = stat.size - 1;
  let status = 200;
  if (range && stat.size > 0) {
    if (range[1] === "" && range[2] !== "") start = Math.max(0, stat.size - Number(range[2]));
    else {
      start = Number(range[1] || 0);
      if (range[2] !== "") end = Math.min(end, Number(range[2]));
    }
    if (start > end) return new Response(null, { status: 416, headers: { "content-range": `bytes */${stat.size}` } });
    status = 206;
    headers["content-range"] = `bytes ${start}-${end}/${stat.size}`;
  }
  headers["content-length"] = String(stat.size === 0 ? 0 : end - start + 1);
  if (req.method === "HEAD" || stat.size === 0) return new Response(null, { status, headers });
  const stream = Readable.toWeb(fs.createReadStream(real, { start, end })) as ReadableStream;
  return new Response(stream, { status, headers });
}
