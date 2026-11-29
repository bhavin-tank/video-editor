import { api, runNow } from "@/lib/vx";
import { fail, guard } from "@/lib/guard";

const READS = new Set(["jobs", "job", "files", "edl", "words", "shots", "styles", "settings", "templates", "usage", "presets", "search", "browse"]);

export async function GET(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  const q = new URL(req.url).searchParams;
  const call = q.get("call") || "";
  if (!READS.has(call)) return fail(`Unknown call '${call}'.`);
  const args: Record<string, string> = {};
  for (const key of ["ref", "name", "query", "client", "path", "kind"]) if (q.get(key)) args[key] = q.get(key)!;
  try {
    return Response.json(await api(call, args));
  } catch (e) {
    return fail(e, 500);
  }
}

export async function POST(req: Request) {
  const blocked = guard(req);
  if (blocked) return blocked;
  try {
    const body = await req.json();
    switch (body.action) {
      case "create":
        return Response.json(await api("create", { ref: body.ref, footage: body.footage, brief: body.brief || "", language: body.language || "" }));
      case "brief":
        return Response.json(await api("save_brief", { ref: body.ref, text: String(body.text ?? "") }));
      case "correct": // fixes one caption word for good
        await runNow(["correct", String(body.ref), String(body.file), String(Number(body.index)), String(body.text ?? "")]);
        return Response.json({ ok: true });
      case "name-event": {
        const names = Object.entries(body.names || {}).flatMap(([id, name]) => ["--name", `${Number(id)}=${String(name)}`]);
        return Response.json({ out: await runNow(["events", String(body.ref), ...names]) });
      }
      case "template-preview":
        return Response.json(await api("template_preview", { name: String(body.name), data: body.data || {}, shape: String(body.shape || "9:16"), ref: String(body.ref || ""), preset: String(body.preset || ""), look: body.look || null }));
      case "edit-edl":
        return Response.json(await api("edit_edl", { ref: String(body.ref), name: String(body.name), op: body.op || {} }));
      case "save-cameras":
        return Response.json(await api("save_cameras", { ref: String(body.ref), cameras: body.cameras || {} }));
      case "save-preset":
        return Response.json(await api("save_preset", { name: String(body.name || ""), values: body.values || {} }));
      case "set-cap":
        return Response.json(await api("set_cap", { ref: String(body.ref), cap: body.cap === null || body.cap === "" ? null : Number(body.cap) }));
      case "save-graphic":
        return Response.json(await api("save_graphic", { ref: String(body.ref), spec: body.spec || {} }));
      default:
        return fail("Unknown action.");
    }
  } catch (e) {
    return fail(e);
  }
}
