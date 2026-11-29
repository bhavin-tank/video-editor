"use client";
import { Picker } from "@/components/Picker";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Activity } from "@/components/Activity";
import { send, useApi, vx } from "@/lib/client";
import type { JobCard, Task } from "@/lib/types";

type Field = { id: string; label: string; default: string | string[]; options?: string[]; type?: "image" | "images" | "lines" };
type Template = { name: string; title: string; about: string; kind: "overlay" | "video"; renderer: string; duration: number; fields: Field[] };
type Library = { templates: Template[]; shapes: string[]; presets: string[] };
type Values = Record<string, string | string[]>;

const RATIO: Record<string, string> = { "9:16": "9 / 16", "4:5": "4 / 5", "1:1": "1 / 1", "16:9": "16 / 9" };

export default function Page() {
  const { data: lib, error } = useApi<Library>(vx("templates"));
  const { data: jobs } = useApi<JobCard[]>(vx("jobs"));
  const [picked, setPicked] = useState("");
  const template = lib?.templates.find((t) => t.name === picked) || lib?.templates[0];
  const [edits, setEdits] = useState<Record<string, Values>>({});
  const [shape, setShape] = useState("9:16");
  const [job, setJob] = useState("");
  const [title, setTitle] = useState("");
  const [music, setMusic] = useState("");
  const [seconds, setSeconds] = useState("");
  const [preview, setPreview] = useState<{ html: string; still?: boolean } | null>(null);
  const [problem, setProblem] = useState("");
  const ref = job || jobs?.[0]?.ref || "";
  const { data: tasks } = useApi<{ tasks: Task[] }>(ref ? `/api/run?${new URLSearchParams({ job: ref })}` : null, 2000);

  const values = useMemo(() => {
    const out: Values = {};
    for (const f of template?.fields || []) out[f.id] = edits[template!.name]?.[f.id] ?? f.default;
    return out;
  }, [template, edits]);
  const change = (id: string, v: string | string[]) => template && setEdits((e) => ({ ...e, [template.name]: { ...e[template.name], [id]: v } }));
  const key = JSON.stringify([template?.name, values, shape, ref]);

  useEffect(() => {
    if (!template) return;
    const timer = setTimeout(async () => { // wait for typing to pause before drawing again
      try {
        setPreview(await send("/api/vx", { action: "template-preview", name: template.name, data: values, shape, ref }));
        setProblem("");
      } catch (e) {
        setProblem(e instanceof Error ? e.message : String(e));
      }
    }, template.renderer === "remotion" ? 900 : 350); // a Remotion frame takes about 3 seconds to draw
    return () => clearTimeout(timer);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  async function make() {
    if (!template || !ref) return;
    try {
      const spec = { template: template.name, title: title.trim() || template.title, shape, data: values,
        ...(Number(seconds) > 0 ? { duration: Number(seconds) } : {}), ...(music.trim() ? { music: music.trim() } : {}) };
      const saved = await send<{ spec: string }>("/api/vx", { action: "save-graphic", ref, spec });
      await send("/api/run", { job: ref, command: "graphic", params: { spec: saved.spec } });
      setProblem("");
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  }

  if (error) return <p className="card p-5 text-bad">{error}</p>;
  if (!lib || !template) return <p className="text-dim">Loading…</p>;
  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-xl font-semibold">Templates</h1>
        <p className="mt-1 max-w-2xl text-[13px] text-dim">Graphics made from text and photos. Colours, fonts and logo come from the client&apos;s preset. Titles and lower thirds are added to an edit by the AI editor; the others make a whole video here.</p>
      </header>
      <div className="flex flex-wrap gap-2">
        {lib.templates.map((t) => (
          <button key={t.name} className={`btn ${t.name === template.name ? "btn-primary" : ""}`} onClick={() => setPicked(t.name)}>{t.title}</button>
        ))}
      </div>
      <div className="grid gap-5 lg:grid-cols-[minmax(20rem,26rem)_1fr]">
        <section className="card space-y-4 p-5">
          <div>
            <h2 className="h2">{template.title}</h2>
            <p className="mt-1 text-[13px] text-dim">{template.about}</p>
          </div>
          {template.fields.map((f) => (
            <label key={f.id} className="block">
              <span className="label">{f.label}</span>
              {f.options ? (
                <select className="field" value={String(values[f.id])} onChange={(e) => change(f.id, e.target.value)}>{f.options.map((o) => <option key={o}>{o}</option>)}</select>
              ) : f.type === "lines" ? (
                <textarea className="field h-28" placeholder="One point per line"
                  value={(values[f.id] as string[]).join("\n")} onChange={(e) => change(f.id, e.target.value.split("\n"))} />
              ) : f.type === "images" ? (
                <span className="flex items-start gap-2">
                  <textarea className="field h-28 font-mono text-xs" placeholder={"One photo per line\n/Volumes/SSD/client/photos/01.jpg"}
                    value={(values[f.id] as string[]).join("\n")} onChange={(e) => change(f.id, e.target.value.split("\n").map((s) => s.trim()).filter(Boolean))} />
                  <Picker kind="image" multi label="Add…" onPick={(p) => setEdits((e) => {
                    const now = (e[template.name]?.[f.id] ?? f.default) as string[];
                    return { ...e, [template.name]: { ...e[template.name], [f.id]: now.includes(p) ? now : [...now, p] } };
                  })} />
                </span>
              ) : (
                <span className="flex gap-2">
                  <input className={`field ${f.type === "image" ? "font-mono text-xs" : ""}`} placeholder={f.type === "image" ? "A photo" : ""}
                    value={String(values[f.id])} onChange={(e) => change(f.id, e.target.value)} />
                  {f.type === "image" && <Picker kind="image" onPick={(p) => change(f.id, p)} />}
                </span>
              )}
            </label>
          ))}
          <label className="block"><span className="label">Shape</span>
            <select className="field" value={shape} onChange={(e) => setShape(e.target.value)}>{lib.shapes.map((s) => <option key={s}>{s}</option>)}</select>
          </label>
          {template.kind === "video" ? (
            <div className="space-y-4 border-t border-line pt-4">
              <label className="block"><span className="label">Save in job</span>
                <select className="field" value={ref} onChange={(e) => setJob(e.target.value)}>{(jobs || []).map((j) => <option key={j.ref}>{j.ref}</option>)}</select>
              </label>
              <div className="grid grid-cols-[1fr_6rem] gap-3">
                <label className="block"><span className="label">File name</span><input className="field" value={title} placeholder={template.title} onChange={(e) => setTitle(e.target.value)} /></label>
                <label className="block"><span className="label">Seconds</span><input className="field" inputMode="decimal" value={seconds} placeholder={String(template.duration)} onChange={(e) => setSeconds(e.target.value)} /></label>
              </div>
              <label className="block"><span className="label">Music file (optional)</span><span className="flex gap-2"><input className="field font-mono text-xs" value={music} placeholder="A licensed track" onChange={(e) => setMusic(e.target.value)} /><Picker kind="audio" onPick={setMusic} /></span></label>
              <button className="btn btn-primary" disabled={!ref} onClick={make}>Make video</button>
              {!ref && <p className="text-xs text-dim">Create a job first; the video is saved in its folder.</p>}
              {ref && <p className="text-xs text-dim">The finished file appears under Deliver in <Link className="underline" href={`/job?ref=${encodeURIComponent(ref)}`}>{ref}</Link>.</p>}
            </div>
          ) : (
            <p className="border-t border-line pt-4 text-xs text-dim">This graphic is drawn over a cut. In a job&apos;s Edit tab, ask the editor, for example: “add a lower third with her name when she starts speaking”.</p>
          )}
          {problem && <p className="text-[13px] text-bad">{problem}</p>}
        </section>
        <section className="space-y-4">
          <div className="card flex justify-center bg-black p-3">
            {preview && (
              <iframe key={key} title="Preview" sandbox="allow-scripts" srcDoc={preview.html} className="max-h-[70vh] w-auto max-w-full border-0"
                style={{ aspectRatio: RATIO[shape], height: "70vh" }} />
            )}
          </div>
          <p className="text-xs text-dim">
            {preview?.still
              ? "This template is drawn by Remotion: the preview is one frame near the end, not the motion. It updates a few seconds after you stop typing."
              : "The preview plays on a loop. Checkered areas are see-through: the video shows there."}
          </p>
          {tasks && tasks.tasks.length > 0 && <div className="card p-4"><h2 className="h2 mb-3">Activity</h2><Activity tasks={tasks.tasks.slice(0, 3)} /></div>}
        </section>
      </div>
    </div>
  );
}
