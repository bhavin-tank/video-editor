"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Activity } from "@/components/Activity";
import { Captions } from "@/components/Captions";
import { Picker } from "@/components/Picker";
import { Chat } from "@/components/Chat";
import { Shots } from "@/components/Shots";
import { Timeline } from "@/components/Timeline";
import { ago, clock, media, megabytes, send, useApi, vx } from "@/lib/client";
import type { EdlDetail, JobDetail, Render, Task } from "@/lib/types";

const TABS = ["Brief & footage", "Edit", "Shots", "Captions", "Deliver"] as const;
type Tab = (typeof TABS)[number];
type Run = (command: string, params?: Record<string, string | boolean>) => Promise<void>;

// ------------------------------------------------------------ brief & footage

function Brief({ job }: { job: JobDetail }) {
  const [text, setText] = useState(job.brief);
  const [state, setState] = useState<"" | "saving" | "saved" | string>("");
  const dirty = text !== job.brief;
  async function save() {
    setState("saving");
    try {
      await send("/api/vx", { action: "brief", ref: job.ref, text });
      setState("saved");
    } catch (e) {
      setState(e instanceof Error ? e.message : String(e));
    }
  }
  return (
    <section className="card p-5">
      <h2 className="h2 mb-3">Brief</h2>
      <textarea className="field min-h-44 leading-relaxed" value={text} onChange={(e) => { setText(e.target.value); setState(""); }}
        placeholder="Say in plain language what you want: length, platform, mood, language, must-have moments, the song." />
      <div className="mt-3 flex items-center gap-3">
        <button className="btn btn-primary" disabled={!dirty || state === "saving"} onClick={save}>Save brief</button>
        <span className={`text-xs ${state && state !== "saving" && state !== "saved" ? "text-bad" : "text-dim"}`}>
          {state === "saving" ? "Saving…" : state === "saved" && !dirty ? "Saved" : state !== "saved" ? state : ""}
        </span>
      </div>
    </section>
  );
}

function Step({ title, done, of, note, action, busy, onRun, children }: {
  title: string; done: number; of: number; note: string; action: string; busy: boolean; onRun: () => void; children?: React.ReactNode;
}) {
  const complete = of > 0 && done >= of;
  return (
    <li className="flex items-center gap-4 py-3">
      <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${complete ? "bg-good" : done > 0 ? "bg-accent" : "bg-line"}`} />
      <div className="min-w-0 flex-1">
        <p className="text-[13px] font-medium">{title} <span className="ml-1 font-normal text-dim">{of > 0 ? `${done} of ${of}` : ""}</span></p>
        <p className="text-xs text-dim">{note}</p>
      </div>
      {children}
      <button className="btn" disabled={busy} onClick={onRun}>{busy ? "Running…" : complete ? "Check for new files" : action}</button>
    </li>
  );
}

function Prepare({ job, tasks, run }: { job: JobDetail; tasks: Task[]; run: Run }) {
  const p = job.progress;
  const [language, setLanguage] = useState(job.language || "auto");
  const active = (cmd: string) => tasks.some((t) => !t.ended && t.label.toLowerCase().startsWith(cmd));
  const multi = p.cameras.length > 1 || p.audio > 0;
  return (
    <section className="card p-5">
      <h2 className="h2 mb-1">Prepare footage</h2>
      <p className="mb-2 text-xs text-dim">Each file is analysed once and the findings are saved with the job. Running a step again only handles new files.</p>
      <ul className="divide-y divide-line">
        <Step title="Read footage" done={p.proxies} of={Math.max(p.video, p.proxies)} action="Run" busy={active("read footage")} onRun={() => run("ingest")}
          note={p.files ? `${p.video} video and ${p.audio} sound files, ${p.minutes} minutes${p.cameras.length ? ` · cameras: ${p.cameras.join(", ")}` : ""}` : "Lists the files and makes small copies for fast drafts."} />
        <Step title="Transcribe speech" done={p.transcribed} of={p.with_sound} action="Run" busy={active("transcribe")} onRun={() => run("transcribe", { language })}
          note="Needed for speech-led edits and captions. Skip for music-only edits.">
          <select className="field w-auto" value={language} onChange={(e) => setLanguage(e.target.value)} aria-label="Language">
            <option value="auto">Detect</option><option value="hi">Hindi / Hinglish</option><option value="gu">Gujarati</option><option value="en">English</option>
          </select>
        </Step>
        <Step title="Measure every clip" done={p.measured} of={p.video} action="Run" busy={active("measure")} onRun={() => run("log")}
          note={p.measured ? `${job.shots.usable} usable shots, ${job.shots.unlabelled} not described yet` : "Sharpness, shake, exposure, loud moments and faces. Needed for highlights and wedding films."} />
        {multi && (
          <Step title="Sync cameras by sound" done={p.synced} of={p.files} action="Run" busy={active("sync")} onRun={() => run("sync")}
            note="Places every clip on one clock, using the recorder or the main camera. Needed for multi-camera films." />
        )}
      </ul>
    </section>
  );
}

function Events({ job, run, reload }: { job: JobDetail; run: Run; reload: () => void }) {
  const [names, setNames] = useState<Record<number, string>>({});
  if (!job.progress.synced) return null;
  const changed = Object.keys(names).length > 0;
  return (
    <section className="card p-5">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="h2">Events</h2>
        <button className="btn" onClick={() => run("events")}>Group clips into events</button>
      </div>
      {job.events.length === 0 ? <p className="text-[13px] text-dim">Not grouped yet.</p> : (
        <ul className="space-y-2">
          {job.events.map((e) => (
            <li key={e.id} className="flex items-center gap-3 text-[13px]">
              <span className="w-5 text-dim">{e.id}</span>
              <input className="field max-w-52" placeholder="haldi, baraat, pheras…" value={names[e.id] ?? e.name ?? ""} onChange={(ev) => setNames({ ...names, [e.id]: ev.target.value })} />
              <span className="text-xs text-dim">{clock(e.end - e.start)} · {e.clips} clips · {e.cameras.join(", ")}</span>
            </li>
          ))}
        </ul>
      )}
      {changed && (
        <button className="btn btn-primary mt-3" onClick={async () => { await send("/api/vx", { action: "name-event", ref: job.ref, names }); setNames({}); reload(); }}>
          Save event names
        </button>
      )}
    </section>
  );
}

type FileRow = { path: string; name: string; kind: string; camera: string; duration: number; size: [number, number]; fps: number; audio: boolean; exists: boolean; sync: string | null };

function Files({ job }: { job: JobDetail }) {
  const { data } = useApi<FileRow[]>(vx("files", { ref: job.ref }) + `&n=${job.progress.files}-${job.progress.synced}`); // reload when files are added or synced
  return (
    <section className="card p-5">
      <h2 className="h2 mb-3">Footage</h2>
      {job.footage.map((f) => (
        <p key={f.path} className="mb-1 font-mono text-xs text-dim">
          {f.path} {!f.exists && <span className="text-bad">· not found (is the drive connected?)</span>}
        </p>
      ))}
      {data && data.length > 0 && (
        <div className="mt-3 max-h-80 overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-panel text-dim"><tr><th className="py-1.5 font-medium">File</th><th className="font-medium">Camera</th><th className="font-medium">Length</th><th className="font-medium">Format</th><th className="font-medium">Sync</th></tr></thead>
            <tbody className="divide-y divide-line">
              {data.map((f) => (
                <tr key={f.path} className={f.exists ? "" : "text-bad"}>
                  <td className="py-1.5 pr-3">{f.name}</td><td className="pr-3 text-dim">{f.camera || f.kind}</td><td className="pr-3">{clock(f.duration)}</td>
                  <td className="pr-3 text-dim">{f.kind === "video" ? `${f.size[0]}×${f.size[1]} · ${f.fps} fps` : "sound"}</td>
                  <td className="text-dim">{f.sync === "audio" ? "by sound" : f.sync || ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

type Cam = { name: string; match: string; lut: string; log: string };

/** Which files belong to which camera, and the LUT that turns each camera's log picture into normal colour. */
function Cameras({ job, run, reload }: { job: JobDetail; run: Run; reload: () => void }) {
  const saved: Cam[] = Object.entries(job.camera_setup).map(([name, c]) => ({ name, match: c.match, lut: c.lut || "", log: c.log || "" }));
  const [rows, setRows] = useState<Cam[] | null>(null);
  const [state, setState] = useState<{ tone: "ok" | "bad"; text: string; remake?: boolean } | null>(null);
  const shown = rows ?? saved;
  const set = (i: number, key: keyof Cam, v: string) => { setRows(shown.map((r, k) => (k === i ? { ...r, [key]: v } : r))); setState(null); };
  const unnamed = job.progress.cameras.filter((c) => !shown.some((r) => r.name === c));

  async function save() {
    try {
      const cameras = Object.fromEntries(shown.filter((r) => r.name.trim()).map((r) => [r.name.trim(), { match: r.match, lut: r.lut, log: r.log }]));
      const got = await send<{ files: Record<string, number>; proxies_to_remake: number; unmatched: string[] }>("/api/vx", { action: "save-cameras", ref: job.ref, cameras });
      const parts = Object.entries(got.files).map(([name, n]) => `${name || "no camera"}: ${n} file${n === 1 ? "" : "s"}`);
      setState({
        tone: got.unmatched.length ? "bad" : "ok", remake: got.proxies_to_remake > 0,
        text: `Saved. ${parts.join(", ")}.` + (got.unmatched.length ? ` No file matches ${got.unmatched.join(", ")}: check the pattern.` : "")
          + (got.proxies_to_remake ? ` ${got.proxies_to_remake} small cop${got.proxies_to_remake === 1 ? "y was" : "ies were"} made with another LUT.` : ""),
      });
      setRows(null);
      reload();
    } catch (e) {
      setState({ tone: "bad", text: e instanceof Error ? e.message : String(e) });
    }
  }

  return (
    <section className="card p-5">
      <h2 className="h2 mb-1">Cameras and LUTs</h2>
      <p className="mb-3 text-xs text-dim">Only needed for cameras that record a flat log picture, or to name cameras for a multi-camera edit. Files in a sub-folder are already named after that folder.</p>
      {shown.length > 0 && (
        <div className="space-y-2">
          {shown.map((r, i) => (
            <div key={i} className="grid grid-cols-[8rem_9rem_1fr_auto_auto] items-center gap-2">
              <input className="field" placeholder="Name (A7S3)" value={r.name} onChange={(e) => set(i, "name", e.target.value)} aria-label="Camera name" />
              <input className="field font-mono text-xs" placeholder="A7S3/*" value={r.match} onChange={(e) => set(i, "match", e.target.value)} aria-label="Which files" title="A pattern on the file's path inside the footage folder: A7S3/* for a folder, *_DJI_* for part of a name" />
              <input className="field font-mono text-xs" placeholder="LUT (.cube), optional" value={r.lut} onChange={(e) => set(i, "lut", e.target.value)} aria-label="LUT file" />
              <Picker kind="lut" onPick={(p) => set(i, "lut", p)} />
              <button type="button" className="text-xs text-dim hover:text-bad" onClick={() => { setRows(shown.filter((_, k) => k !== i)); setState(null); }}>Remove</button>
            </div>
          ))}
        </div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button className="btn" onClick={() => setRows([...shown, { name: "", match: "", lut: "", log: "" }])}>Add camera</button>
        {unnamed.map((c) => <button key={c} className="btn" onClick={() => setRows([...shown, { name: c, match: `${c}/*`, lut: "", log: "" }])}>Add “{c}”</button>)}
        {rows && <button className="btn btn-primary" onClick={save}>Save cameras</button>}
        {rows && <button className="btn" onClick={() => { setRows(null); setState(null); }}>Undo changes</button>}
      </div>
      {state && (
        <p className={`mt-3 text-[13px] ${state.tone === "ok" ? "text-good" : "text-bad"}`}>
          {state.text} {state.remake && <button className="underline" onClick={() => run("ingest")}>Read footage again</button>}
        </p>
      )}
    </section>
  );
}

// ------------------------------------------------------------ edit

function Report({ render }: { render: Render }) {
  const v = render.verify;
  if (!v) return <p className="text-xs text-dim">This render has not been checked.</p>;
  const off = Math.abs(v.duration - v.expected_duration) > 0.1;
  return (
    <div className="text-xs">
      <p className={v.ok ? "text-good" : "text-bad"}>{v.ok ? "Checks passed" : `${v.problems.length} problem${v.problems.length > 1 ? "s" : ""} found`}</p>
      <p className="mt-1 text-dim">
        {clock(v.duration)}{off && <span className="text-bad"> (expected {clock(v.expected_duration)})</span>} · {v.size[0]}×{v.size[1]} · loudness {v.integrated_lufs ?? "?"} LUFS · peak {v.true_peak_dbfs ?? "?"} dB · {v.cuts.length} {v.cuts.length === 1 ? "cut" : "cuts"}
      </p>
      {v.problems.length > 0 && <ul className="mt-1 list-disc pl-4 text-bad">{v.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
    </div>
  );
}

/** Change the clip picked on the timeline: trim its ends, move it, set a dissolve, remove it. Every step is saved and can be undone. */
function ClipEditor({ job, name, edl, id, onClose, onChanged }: { job: string; name: string; edl: EdlDetail; id: string; onClose: () => void; onChanged: () => void }) {
  const [state, setState] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const index = edl.segments.findIndex((s) => s.id === id);
  const clip = edl.segments[index];

  async function change(op: Record<string, unknown>) {
    setBusy(true);
    try {
      const got = await send<{ duration: number; change?: number; notes?: string[] }>("/api/vx", { action: "edit-edl", ref: job, name, op });
      const moved = got.change ? `The edit is now ${clock(got.duration)} (${got.change > 0 ? "+" : ""}${got.change.toFixed(2)}s). ` : "";
      setState({ tone: "ok", text: (op.do === "undo" ? "Undone. " : "Saved. ") + moved + (got.notes || []).join(". ") });
      onChanged();
    } catch (e) {
      setState({ tone: "bad", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }
  const undo = (
    <button className="btn" disabled={busy || !edl.undo} onClick={() => change({ do: "undo" })} title="Put the edit back as it was before the last change made here">
      Undo{edl.undo ? ` (${edl.undo})` : ""}
    </button>
  );
  if (!clip) return <div className="card flex items-center justify-between gap-3 p-4 text-[13px] text-dim"><span>{state?.text || "Click a clip on the timeline to trim, move or remove it."}</span>{undo}</div>;

  const nudges = [-1, -0.1, 0.1, 1];
  const edge = (which: "in" | "out") => (
    <div className="flex items-center gap-1.5">
      <span className="w-24 text-xs text-dim">{which === "in" ? "Starts at" : "Ends at"} {(clip[which] ?? 0).toFixed(2)}s</span>
      {nudges.map((n) => (
        <button key={n} className="btn px-2" disabled={busy} title={`${which === "in" ? "Start" : "End"} ${Math.abs(n)}s ${n < 0 ? "earlier" : "later"} in the source file`}
          onClick={() => change({ do: "trim", id, [which]: Math.max(0, (clip[which] ?? 0) + n) })}>{n > 0 ? "+" : "−"}{Math.abs(n)}s</button>
      ))}
    </div>
  );
  return (
    <div className="card space-y-3 p-4 text-[13px]">
      <div className="flex items-center justify-between gap-3">
        <p className="min-w-0 truncate"><span className="font-medium">{clip.id}</span> <span className="text-dim">· {clip.file} · {clip.duration.toFixed(2)}s on the timeline{clip.source_duration ? ` · source is ${clock(clip.source_duration)} long` : ""}</span></p>
        <button className="shrink-0 text-xs text-dim hover:text-text" onClick={onClose}>Close</button>
      </div>
      <div className="flex flex-wrap gap-x-8 gap-y-2">{edge("in")}{edge("out")}</div>
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn" disabled={busy || index === 0} onClick={() => change({ do: "move", id, by: -1 })}>← Earlier</button>
        <button className="btn" disabled={busy || index === edl.segments.length - 1} onClick={() => change({ do: "move", id, by: 1 })}>Later →</button>
        <label className="ml-2 flex items-center gap-2 text-xs text-dim">Dissolve in
          <select className="field w-auto" disabled={busy || index === 0} value={String(clip.dissolve || 0)} onChange={(e) => change({ do: "set", id, dissolve: Number(e.target.value) })}>
            {[0, 0.3, 0.5, 0.8, 1, 1.5, 2].filter((d, i, all) => all.indexOf(d) === i).concat(clip.dissolve && ![0, 0.3, 0.5, 0.8, 1, 1.5, 2].includes(clip.dissolve) ? [clip.dissolve] : []).map((d) => <option key={d} value={d}>{d ? `${d}s` : "none (hard cut)"}</option>)}
          </select>
        </label>
        <button className="btn ml-auto hover:border-bad hover:text-bad" disabled={busy || edl.segments.length === 1} onClick={() => confirm(`Remove ${clip.id} from the edit? Later clips move earlier.`) && change({ do: "remove", id })}>Remove clip</button>
        {undo}
      </div>
      {state && <p className={state.tone === "ok" ? "text-good" : "text-bad"}>{state.text}</p>}
      <p className="text-xs text-dim">Times are in the source file. A trim never cuts inside a spoken word; it moves to the word&apos;s edge. Render a draft to see the change.</p>
    </div>
  );
}

const shapeOf = ([w, h]: [number, number]) => ({ "0.56": "9:16", "0.80": "4:5", "1.00": "1:1", "1.78": "16:9" })[(w / h).toFixed(2)] || "";

function Edit({ job, tasks, run, reload }: { job: JobDetail; tasks: Task[]; run: Run; reload: () => void }) {
  const [chosen, setChosen] = useState("");
  const edlName = job.edls.some((e) => e.name === chosen) ? chosen : job.edls[0]?.name || "";
  const info = job.edls.find((e) => e.name === edlName);
  const { data: edl, error, reload: reloadEdl } = useApi<EdlDetail>(edlName ? vx("edl", { ref: job.ref, name: edlName }) + `&v=${info?.modified}` : null);
  const [clipId, setClipId] = useState("");
  const stem = (info?.title || "").replace(/[^\w.-]+/g, "_").replace(/^_+|_+$/g, "") || "edit"; // how the engine names render files
  const renders = job.renders.filter((r) => r.edl === stem);
  const [picked, setPicked] = useState("");
  const render = renders.find((r) => r.name === picked) || renders[0];
  const video = useRef<HTMLVideoElement>(null);
  const [time, setTime] = useState(0);
  const seek = useCallback((t: number) => {
    if (!video.current) return;
    video.current.currentTime = t + 0.01;
    setTime(t);
  }, []);
  const busy = tasks.some((t) => !t.ended);
  const stale = render && info && render.modified < info.modified;
  const rendering = tasks.find((t) => !t.ended && t.label.startsWith("Render"));

  return (
    <div className="grid h-[calc(100vh-9.5rem)] min-h-[34rem] gap-4 lg:grid-cols-[minmax(20rem,26rem)_1fr]">
      <Chat job={job.ref} onTurnEnd={reload} />
      <div className="min-w-0 space-y-4 overflow-y-auto pr-1">
        {job.edls.length === 0 ? (
          <div className="card p-8 text-center text-dim">
            No edit yet. Ask the AI editor on the left, or make a quick first cut that keeps all speech and removes silences.
            <div className="mt-4"><button className="btn" disabled={busy || !job.progress.transcribed} onClick={() => run("autocut")}>Automatic first cut</button></div>
            {!job.progress.transcribed && <p className="mt-2 text-xs">The automatic cut needs speech transcribed first.</p>}
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <select className="field w-auto" value={edlName} onChange={(e) => { setChosen(e.target.value); setPicked(""); }} aria-label="Edit">
                {job.edls.map((e) => <option key={e.name} value={e.name}>{e.title} · {clock(e.duration)} · {e.file}</option>)}
              </select>
              <button className="btn btn-primary" disabled={busy} onClick={() => run("render", { edl: edlName })}>{rendering ? "Rendering…" : "Render draft"}</button>
              <button className="btn" disabled={busy} onClick={() => confirm("Render the final from the original files? This can take a while.") && run("render", { edl: edlName, final: true })}>Render final</button>
              <button className="btn" disabled={busy} onClick={() => run("export", { edl: edlName })}>Premiere timeline</button>
              <select className="field w-auto" value="" disabled={busy} aria-label="More" onChange={(e) => {
                const v = e.target.value;
                if (v === "srt") run("srt", { edl: edlName });
                else if (v === "cover") run("cover", { edl: edlName, at: String(time) });
                else if (v) run("reshape", { edl: edlName, shape: v });
              }}>
                <option value="">More…</option>
                {["9:16", "4:5", "1:1", "16:9"].filter((s) => info && s !== shapeOf(info.size)).map((s) => <option key={s} value={s}>Make a {s} version</option>)}
                {info?.captions && <option value="srt">Subtitle file (.srt)</option>}
                {render && <option value="cover">Cover from the frame at {clock(time)}</option>}
              </select>
              {renders.length > 1 && (
                <select className="field ml-auto w-auto" value={render?.name} onChange={(e) => setPicked(e.target.value)} aria-label="Render">
                  {renders.map((r) => <option key={r.name} value={r.name}>{r.mode} v{r.version} · {ago(r.modified * 1000)}</option>)}
                </select>
              )}
            </div>
            {error && <p className="card p-4 text-bad">{error}</p>}
            {edl && edl.problems.length > 0 && (
              <div className="card border-bad/50 p-4 text-[13px] text-bad">
                This edit cannot be rendered yet:
                <ul className="mt-1 list-disc pl-5">{edl.problems.map((p) => <li key={p}>{p}</li>)}</ul>
              </div>
            )}
            <div className="card overflow-hidden">
              {render ? (
                <div className="flex justify-center bg-black">
                  <video key={render.path} ref={video} controls preload="metadata" className="max-h-[52vh] w-auto max-w-full"
                    src={media(render.path, job.ref) + `&m=${render.modified}`} onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)} />
                </div>
              ) : <div className="p-8 text-center text-dim">Not rendered yet. Press “Render draft”.</div>}
              {render && (
                <div className="flex flex-wrap items-start justify-between gap-3 border-t border-line p-3">
                  <Report render={render} />
                  <div className="text-right text-xs text-dim">
                    {render.name}
                    {stale && <p className="text-accent">The edit changed after this render. Render again to see it.</p>}
                  </div>
                </div>
              )}
            </div>
            {edl && <div className="card p-4"><Timeline edl={edl} time={time} onSeek={seek} selected={clipId} onSelect={setClipId} /></div>}
            {edl && <ClipEditor job={job.ref} name={edlName} edl={edl} id={clipId} onClose={() => setClipId("")} onChanged={() => { reloadEdl(); reload(); }} />}
            {render?.cut_sheet && (
              <details className="card p-4">
                <summary className="h2 cursor-pointer">Cut sheet: the frame before and after each cut</summary>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={media(render.cut_sheet, job.ref) + `&m=${render.modified}`} alt="Frames on each side of every cut" className="mt-3 w-full rounded" />
              </details>
            )}
          </>
        )}
        {tasks.length > 0 && <div className="card p-4"><h2 className="h2 mb-3">Activity</h2><Activity tasks={tasks.slice(0, 4)} /></div>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------ deliver

/** Final renders and Premiere timelines for several edits in one go; they wait in the queue and run one after another. */
function FinishAll({ job }: { job: JobDetail }) {
  const finals = new Set(job.renders.filter((r) => r.mode === "final").map((r) => r.edl));
  const drafted = new Set(job.renders.filter((r) => r.mode === "draft").map((r) => r.edl));
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [timeline, setTimeline] = useState(true);
  const [state, setState] = useState("");
  // ticked to begin with: edits that have a draft someone could have approved, and no final yet
  const on = (e: { name: string; title: string }) => picked[e.name] ?? (drafted.has(e.title) && !finals.has(e.title));
  const chosen = job.edls.filter(on);
  if (!job.edls.length) return null;

  async function start() {
    if (!confirm(`Render ${chosen.length} final video${chosen.length > 1 ? "s" : ""} from the original files? They run one after another and can take a while.`)) return;
    try {
      const batch = chosen.flatMap((e) => [{ command: "render", params: { edl: e.name, final: true } }, ...(timeline ? [{ command: "export", params: { edl: e.name } }] : [])]);
      const { tasks } = await send<{ tasks: Task[] }>("/api/run", { job: job.ref, batch });
      setState(`${tasks.length} commands are in the queue.`);
    } catch (e) {
      setState(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <section className="card p-5">
      <h2 className="h2 mb-1">Finish several edits</h2>
      <p className="mb-3 text-xs text-dim">Tick the approved edits. Each gets a final render from the original files; unchanged parts are reused.</p>
      <ul className="grid gap-x-6 gap-y-1.5 text-[13px] sm:grid-cols-2">
        {job.edls.map((e) => (
          <li key={e.name}>
            <label className="flex cursor-pointer items-center gap-2">
              <input type="checkbox" checked={on(e)} onChange={(ev) => setPicked((p) => ({ ...p, [e.name]: ev.target.checked }))} />
              <span className="min-w-0 truncate">{e.name}</span>
              <span className="shrink-0 text-xs text-dim">{clock(e.duration)} · {finals.has(e.title) ? "has a final" : drafted.has(e.title) ? "draft only" : "not rendered"}</span>
            </label>
          </li>
        ))}
      </ul>
      <div className="mt-4 flex flex-wrap items-center gap-4 text-[13px]">
        <button className="btn btn-primary" disabled={!chosen.length} onClick={start}>Render {chosen.length || ""} final{chosen.length === 1 ? "" : "s"}</button>
        <label className="flex cursor-pointer items-center gap-2 text-dim"><input type="checkbox" checked={timeline} onChange={(e) => setTimeline(e.target.checked)} /> and Premiere timelines</label>
        {state && <span className="text-xs text-dim">{state} <Link className="text-accent" href="/queue">Open the queue</Link></span>}
      </div>
    </section>
  );
}

function Deliver({ job }: { job: JobDetail }) {
  return (
    <div className="space-y-4">
      <FinishAll job={job} />
      <section className="card p-5">
        <h2 className="h2 mb-3">Videos</h2>
        {job.renders.length === 0 ? <p className="text-[13px] text-dim">Nothing rendered yet.</p> : (
          <table className="w-full text-left text-[13px]">
            <thead className="text-xs text-dim"><tr><th className="py-1.5 font-medium">File</th><th className="font-medium">Kind</th><th className="font-medium">Length</th><th className="font-medium">Loudness</th><th className="font-medium">Checks</th><th className="font-medium">Size</th><th /></tr></thead>
            <tbody className="divide-y divide-line">
              {job.renders.map((r) => (
                <tr key={r.name}>
                  <td className="py-2 pr-3">{r.name}<span className="ml-2 text-xs text-dim">{ago(r.modified * 1000)}</span></td>
                  <td className={r.mode === "final" ? "text-good" : "text-dim"}>{r.mode === "final" ? "Final" : "Draft (small)"}</td>
                  <td>{r.verify ? clock(r.verify.duration) : ""}</td>
                  <td className="text-dim">{r.verify?.integrated_lufs != null ? `${r.verify.integrated_lufs} LUFS` : ""}</td>
                  <td className={r.verify?.ok ? "text-good" : "text-bad"}>{r.verify ? (r.verify.ok ? "Passed" : r.verify.problems.join("; ")) : ""}</td>
                  <td className="text-dim">{megabytes(r.bytes)}</td>
                  <td className="text-right"><a className="btn" href={media(r.path, job.ref, true)}>Download</a></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section className="card p-5">
        <h2 className="h2 mb-3">Premiere Pro timelines</h2>
        {job.exports.length === 0 ? <p className="text-[13px] text-dim">None yet. Press “Premiere timeline” on the Edit tab.</p> : (
          <ul className="space-y-2 text-[13px]">
            {job.exports.map((x) => (
              <li key={x.name} className="flex items-center gap-3"><span className="flex-1">{x.name} <span className="text-dim">· {x.kind}</span></span><a className="btn" href={media(x.path, job.ref, true)}>Download</a></li>
            ))}
          </ul>
        )}
        <p className="mt-3 text-xs text-dim">Timelines link to the original footage by its path on this Mac. Open them on a Mac that sees the same drive, or relink in Premiere.</p>
      </section>
      {job.extras.length > 0 && (
        <section className="card p-5">
          <h2 className="h2 mb-3">Covers, subtitles and post text</h2>
          <ul className="space-y-2 text-[13px]">
            {job.extras.map((x) => (
              <li key={x.name} className="flex items-center gap-3"><span className="flex-1">{x.name} <span className="text-dim">· {x.kind}</span></span><a className="btn" href={media(x.path, job.ref, true)}>Download</a></li>
            ))}
          </ul>
        </section>
      )}
      <section className="card p-5 text-[13px]">
        <h2 className="h2 mb-2">Job folder</h2>
        <p className="font-mono text-xs text-dim">{job.root}</p>
        {job.notes && <pre className="mt-3 font-sans whitespace-pre-wrap text-dim">{job.notes}</pre>}
      </section>
    </div>
  );
}

// ------------------------------------------------------------ page

function Job() {
  const ref = useSearchParams().get("ref") || "";
  const { data: tasksData, reload: reloadTasks } = useApi<{ tasks: Task[] }>(ref ? `/api/run?${new URLSearchParams({ job: ref })}` : null, 1500);
  const tasks = tasksData?.tasks || [];
  const working = tasks.some((t) => !t.ended);
  const { data: job, error, reload } = useApi<JobDetail>(ref ? vx("job", { ref }) : null, working ? 3000 : 15000);
  const [tab, setTab] = useState<Tab>("Brief & footage");
  const [problem, setProblem] = useState("");
  const chose = useRef(false);

  useEffect(() => { // open on the Edit tab once there is something to look at
    if (job && !chose.current) {
      chose.current = true;
      if (job.edls.length) setTab("Edit");
    }
  }, [job]);
  const wasWorking = useRef(false);
  useEffect(() => { // refresh as soon as a command finishes
    if (wasWorking.current && !working) reload();
    wasWorking.current = working;
  }, [working, reload]);

  const run: Run = useCallback(async (command, params = {}) => {
    setProblem("");
    try {
      await send("/api/run", { job: ref, command, params });
      reloadTasks();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  }, [ref, reloadTasks]);

  if (!ref) return <p className="p-8 text-dim">No job chosen. <Link className="text-accent" href="/">Back to projects</Link></p>;
  if (error && !job) return <div className="p-8"><p className="card p-4 text-bad">{error}</p></div>;
  if (!job) return <p className="p-8 text-dim">Loading…</p>;
  const [client, name] = ref.includes("/") ? [ref.slice(0, ref.lastIndexOf("/")), ref.slice(ref.lastIndexOf("/") + 1)] : ["", ref];

  return (
    <div className="p-6">
      <header className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs text-dim"><Link href="/" className="hover:text-text">Projects</Link>{client && ` / ${client}`}</p>
          <h1 className="text-xl font-semibold">{name}</h1>
        </div>
        <div className="flex gap-1 rounded-lg border border-line bg-panel p-1" role="tablist">
          {TABS.map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => { chose.current = true; setTab(t); }}
              className={`rounded-md px-3 py-1.5 text-[13px] ${tab === t ? "bg-raised font-medium text-text" : "text-dim hover:text-text"}`}>{t}</button>
          ))}
        </div>
      </header>
      {problem && <p className="card mb-4 p-3 text-bad">{problem}</p>}
      {tab === "Brief & footage" && (
        <div className="grid gap-4 xl:grid-cols-2">
          <div className="space-y-4"><Brief key={job.ref} job={job} /><Files job={job} /><Cameras key={`cam-${job.ref}`} job={job} run={run} reload={reload} /></div>
          <div className="space-y-4">
            <Prepare job={job} tasks={tasks} run={run} />
            <Events job={job} run={run} reload={reload} />
            <section className="card p-5"><h2 className="h2 mb-3">Activity</h2><Activity tasks={tasks} /></section>
          </div>
        </div>
      )}
      {tab === "Edit" && <Edit job={job} tasks={tasks} run={run} reload={reload} />}
      {tab === "Shots" && <Shots job={job.ref} />}
      {tab === "Captions" && <Captions job={job.ref} />}
      {tab === "Deliver" && <Deliver job={job} />}
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="p-8 text-dim">Loading…</p>}><Job /></Suspense>;
}
