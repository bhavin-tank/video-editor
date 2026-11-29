import { history, reset, send, stop } from "@/lib/claude";
import { fail, guard } from "@/lib/guard";

export async function GET(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  const q = new URL(req.url).searchParams;
  try {
    return Response.json(await history(q.get("job") || "", Number(q.get("after") || 0)));
  } catch (e) {
    return fail(e, 500);
  }
}

export async function POST(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  try {
    const body = await req.json();
    const text = String(body.text || "").trim();
    if (!text) return fail("Write a message first.");
    await send(String(body.job), text);
    return Response.json({ ok: true });
  } catch (e) {
    return fail(e);
  }
}

export async function DELETE(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  const q = new URL(req.url).searchParams;
  try {
    if (q.get("forget")) await reset(q.get("job") || "");
    else stop(q.get("job") || "");
    return Response.json({ ok: true });
  } catch (e) {
    return fail(e);
  }
}
