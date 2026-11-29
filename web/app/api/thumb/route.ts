import { sendFile } from "@/lib/files";
import { fail, guard } from "@/lib/guard";
import { api } from "@/lib/vx";

// The three-frame strip for one shot. Made once by the engine, then read from the job's cache.
export async function GET(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  const q = new URL(req.url).searchParams;
  const job = q.get("job") || "";
  try {
    const { path } = await api<{ path: string }>("shot_image", { ref: job, shot_id: q.get("shot") || "" });
    return sendFile(req, path, job);
  } catch (e) {
    return fail(e, 404);
  }
}
