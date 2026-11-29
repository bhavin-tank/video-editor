"use client";
import { useState } from "react";
import { clock, send, useApi, vx } from "@/lib/client";
import type { Transcript, Word } from "@/lib/types";

function WordChip({ word, onSave }: { word: Word; onSave: (text: string) => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(word.w);
  if (!editing)
    return (
      <button className={`rounded px-1 py-0.5 hover:bg-raised ${word.fixed ? "text-accent" : ""}`} title={`word ${word.i} · ${word.s.toFixed(2)}s`}
        onClick={() => { setText(word.w); setEditing(true); }}>
        {word.w}
      </button>
    );
  const done = async (save: boolean) => {
    if (save && text !== word.w) await onSave(text.trim());
    setEditing(false);
  };
  return (
    <input autoFocus onFocus={(e) => e.target.select()} className="rounded border border-accent bg-ink px-1 py-0.5 outline-none" style={{ width: `${Math.max(3, text.length + 2)}ch` }}
      value={text} onChange={(e) => setText(e.target.value)} onBlur={() => done(true)}
      onKeyDown={(e) => { if (e.key === "Enter") done(true); if (e.key === "Escape") done(false); }} />
  );
}

/** Proofreading: click a word, type the right one, press Enter. The fix is saved for every later caption. */
export function Captions({ job }: { job: string }) {
  const { data, error, loading, reload } = useApi<Transcript[]>(vx("words", { ref: job }));
  const [problem, setProblem] = useState("");
  if (error) return <p className="card p-4 text-bad">{error}</p>;
  if (loading && !data) return <p className="text-dim">Loading…</p>;
  if (!data?.length) return <div className="card p-8 text-center text-dim">No speech transcribed yet. Run “Transcribe speech” on the Brief &amp; footage tab.</div>;

  const save = (file: string) => async (index: number, text: string) => {
    setProblem("");
    try {
      await send("/api/vx", { action: "correct", ref: job, file, index, text });
      await reload();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="space-y-4">
      <p className="text-[13px] text-dim">
        Click a word to fix it; clear it to remove it from captions. Fixed words are shown in <span className="text-accent">yellow</span>. Render again to see them in the video.
      </p>
      {problem && <p className="text-bad">{problem}</p>}
      {data.map((t) => (
        <section key={t.path} className="card p-4">
          <h3 className="mb-3 text-[13px] font-medium">{t.name} <span className="text-dim">· {t.language}</span></h3>
          <div className="space-y-1.5">
            {t.phrases.map((p) => (
              <div key={p.start} className="flex gap-3 text-[15px] leading-relaxed">
                <span className="w-12 shrink-0 pt-1 text-right font-mono text-[11px] text-dim">{clock(p.start)}</span>
                <div className="flex flex-wrap gap-x-0.5">
                  {p.words.map((w) => <WordChip key={`${w.i}-${w.w}`} word={w} onSave={(text) => save(t.path)(w.i, text)} />)}
                </div>
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
