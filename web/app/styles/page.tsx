"use client";
import { Picker } from "@/components/Picker";
import { useState } from "react";
import { Activity } from "@/components/Activity";
import { media, send, useApi, vx } from "@/lib/client";
import type { Task } from "@/lib/types";

type Style = {
  name: string; reference: string; folder: string; frames: Record<string, string>;
  measured: {
    width: number; height: number; fps: number; duration: number; cuts: number; cuts_per_minute: number;
    shot_length: { median: number; short: number; long: number }; transition_types: Record<string, number>;
    music?: { tempo: number; cuts_on_beat: number; beats_per_shot: number } | null;
  };
  look: { summary?: string; framing?: string; colour?: string; transitions?: string; caption_notes?: string; text_on_screen?: string;
    structure?: { segment: string; seconds: number; guidance: string }[]; not_reproducible?: string[] };
};

function Fact({ label, value }: { label: string; value: React.ReactNode }) {
  return <div><dt className="text-[11px] text-dim">{label}</dt><dd className="text-[13px]">{value}</dd></div>;
}

function StyleCard({ style }: { style: Style }) {
  const m = style.measured;
  const look = style.look || {};
  const written = Object.keys(look).length > 0;
  return (
    <article className="card overflow-hidden">
      {style.frames.shots && (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={media(style.frames.shots)} alt="One frame from each shot of the reference" className="max-h-44 w-full bg-ink object-cover" />
      )}
      <div className="space-y-4 p-5">
        <div>
          <h2 className="text-[15px] font-semibold">{style.name}</h2>
          <p className="text-xs text-dim">learned from {style.reference}</p>
        </div>
        {look.summary && <p className="text-[13px] leading-relaxed">{look.summary}</p>}
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Fact label="Format" value={`${m.width}×${m.height} · ${m.fps} fps`} />
          <Fact label="Pace" value={`${m.cuts_per_minute} cuts a minute`} />
          <Fact label="Typical shot" value={`${m.shot_length.median}s`} />
          <Fact label="Transitions" value={Object.entries(m.transition_types).map(([k, v]) => `${v} ${k}`).join(", ") || "none"} />
          {m.music && <Fact label="Music" value={`${m.music.tempo} BPM`} />}
          {m.music && <Fact label="Cuts on the beat" value={`${Math.round(m.music.cuts_on_beat * 100)}%`} />}
          {m.music && <Fact label="Beats per shot" value={m.music.beats_per_shot} />}
        </dl>
        {written ? (
          <div className="space-y-2 text-[13px] text-dim">
            {look.framing && <p><span className="text-text">Framing:</span> {look.framing}</p>}
            {look.colour && <p><span className="text-text">Colour:</span> {look.colour}</p>}
            {look.caption_notes && <p><span className="text-text">Captions:</span> {look.caption_notes}</p>}
            {look.text_on_screen && <p><span className="text-text">Text on screen:</span> {look.text_on_screen}</p>}
            {look.structure && look.structure.length > 0 && (
              <ol className="mt-2 space-y-1">
                {look.structure.map((s) => <li key={s.segment}><span className="text-text">{s.segment}</span> · {s.seconds}s · {s.guidance}</li>)}
              </ol>
            )}
            {look.not_reproducible && look.not_reproducible.length > 0 && (
              <p className="text-accent">Seen in the reference but not reproduced by renders yet: {look.not_reproducible.join(", ")}.</p>
            )}
          </div>
        ) : (
          <p className="text-[13px] text-accent">Only the numbers are saved so far. In any job, ask the AI editor: “describe the look of the style {style.name}”.</p>
        )}
        <p className="text-xs text-dim">Use it by writing “in the style {style.name}” in a brief.</p>
      </div>
    </article>
  );
}

export default function Styles() {
  const { data, error, reload } = useApi<Style[]>(vx("styles"), 8000);
  const { data: tasks, reload: reloadTasks } = useApi<{ tasks: Task[] }>("/api/run?job=styles", 2000);
  const [form, setForm] = useState({ video: "", name: "" });
  const [problem, setProblem] = useState("");

  async function learn(e: React.FormEvent) {
    e.preventDefault();
    setProblem("");
    try {
      await send("/api/run", { job: "styles", command: "style-learn", params: form });
      setForm({ video: "", name: "" });
      reloadTasks();
      reload();
    } catch (err) {
      setProblem(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <div className="mx-auto max-w-6xl p-8">
      <h1 className="mb-1 text-xl font-semibold">Styles</h1>
      <p className="mb-6 max-w-3xl text-[13px] text-dim">
        A style is how a reference video is cut: pacing, rhythm against the music, transitions, format and caption design. It never copies the reference’s footage or music. Each reference is studied once.
      </p>
      <form onSubmit={learn} className="card mb-6 grid gap-3 p-5 md:grid-cols-[1fr_16rem_auto] md:items-end">
        <div><label className="label" htmlFor="video">Reference video (full path on this Mac)</label>
          <div className="flex gap-2"><input id="video" className="field font-mono" placeholder="/Users/you/Downloads/reference.mp4" value={form.video} onChange={(e) => setForm({ ...form, video: e.target.value })} required />
            <Picker kind="video" onPick={(p) => setForm((f) => ({ ...f, video: p }))} /></div></div>
        <div><label className="label" htmlFor="name">Style name</label>
          <input id="name" className="field" placeholder="cinematic-wedding" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></div>
        <button className="btn btn-primary">Measure</button>
        {problem && <p className="text-[13px] text-bad md:col-span-3">{problem}</p>}
      </form>
      {tasks && tasks.tasks.length > 0 && <div className="mb-6"><Activity tasks={tasks.tasks.slice(0, 3)} /></div>}
      {error && <p className="card p-4 text-bad">{error}</p>}
      {data && data.length === 0 && <div className="card p-8 text-center text-dim">No styles saved yet.</div>}
      <div className="grid gap-4 lg:grid-cols-2">{data?.map((s) => <StyleCard key={s.name} style={s} />)}</div>
    </div>
  );
}
