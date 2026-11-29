"use client";
import Link from "next/link";
import { useState } from "react";
import { clock, getJSON } from "@/lib/client";

type Hit = { kind: "shot" | "speech" | "file"; job: string; file: string; name: string; start: number; end: number; text: string; shot?: string; quality?: number };
type Result = { query: string; jobs_searched: number; total: number; hits: Hit[]; skipped: string[] };
const KIND = { shot: "Shot", speech: "Said", file: "File" };

/** Find footage in every job by what it shows, what was said or its file name. Reads saved findings only. */
export default function SearchPage() {
  const [text, setText] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [state, setState] = useState("");

  async function find(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setState("Searching…");
    try {
      setResult(await getJSON<Result>(`/api/vx?${new URLSearchParams({ call: "search", query: text.trim() })}`));
      setState("");
    } catch (err) {
      setResult(null);
      setState(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-8">
      <header>
        <h1 className="text-xl font-semibold">Find footage</h1>
        <p className="mt-1 text-[13px] text-dim">Searches every job: what a shot shows (its label), words that were said, and file names. Old footage can be reused in a new job.</p>
      </header>
      <form className="flex gap-2" onSubmit={find}>
        <input className="field" autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="varmala couple · drone sunset · a word from an interview · a file name" />
        <button className="btn btn-primary" disabled={!text.trim()}>Find</button>
      </form>
      {state && <p className={`text-[13px] ${state.endsWith("…") ? "text-dim" : "text-bad"}`}>{state}</p>}
      {result && (
        <>
          <p className="text-xs text-dim">
            {result.total} found in {result.jobs_searched} job{result.jobs_searched === 1 ? "" : "s"}{result.total > result.hits.length ? `, showing the best ${result.hits.length}` : ""}.
            {result.total === 0 && " Shots are found by their labels: label the footage first (Label the footage in a job's Edit tab). Every word you type must match."}
          </p>
          <ul className="space-y-2">
            {result.hits.map((h, i) => (
              <li key={i} className="card flex items-center gap-4 p-3 text-[13px]">
                {h.shot
                  ? <img loading="lazy" src={`/api/thumb?${new URLSearchParams({ job: h.job, shot: h.shot })}`} alt="" className="aspect-[3/1] w-48 shrink-0 rounded bg-ink object-cover" />
                  : <div className="flex aspect-[3/1] w-48 shrink-0 items-center justify-center rounded bg-ink text-xs text-dim">{KIND[h.kind]}</div>}
                <div className="min-w-0 flex-1">
                  <p className="leading-relaxed">{h.text}</p>
                  <p className="mt-1 truncate text-xs text-dim" title={h.file}>
                    {KIND[h.kind]} · {h.name} · {clock(h.start)} to {clock(h.end)}{h.quality != null ? ` · quality ${h.quality.toFixed(2)}` : ""}
                  </p>
                </div>
                <Link className="btn shrink-0" href={`/job?${new URLSearchParams({ ref: h.job })}`}>{h.job}</Link>
              </li>
            ))}
          </ul>
          {result.skipped.length > 0 && <p className="text-xs text-bad">Could not read: {result.skipped.join("; ")}</p>}
        </>
      )}
    </div>
  );
}
