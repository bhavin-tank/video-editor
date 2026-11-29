import { listTasks, retryTask, startBatch, startTask, stopTask, stopWaiting } from "@/lib/vx";
import { fail, guard } from "@/lib/guard";

export async function GET(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  return Response.json({ tasks: listTasks(new URL(req.url).searchParams.get("job") || undefined) });
}

export async function POST(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  try {
    const body = await req.json();
    if (body.retry) return Response.json(retryTask(Number(body.retry)));
    if (body.batch) return Response.json({ tasks: startBatch(String(body.job), body.batch) });
    return Response.json(startTask(String(body.job), String(body.command), body.params || {}));
  } catch (e) {
    return fail(e);
  }
}

export async function DELETE(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  const q = new URL(req.url).searchParams;
  if (q.get("waiting")) return Response.json({ stopped: stopWaiting(q.get("job") || undefined) });
  stopTask(Number(q.get("id")));
  return Response.json({ ok: true });
}
