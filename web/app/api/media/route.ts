import { sendFile } from "@/lib/files";
import { guard } from "@/lib/guard";

export async function GET(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  const q = new URL(req.url).searchParams;
  return sendFile(req, q.get("path") || "", q.get("job") || undefined, q.get("download") === "1");
}
