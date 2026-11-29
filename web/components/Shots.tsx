"use client";
import { useMemo, useState } from "react";
import { clock, useApi, vx } from "@/lib/client";
import type { Shot } from "@/lib/types";

type Found = { shots: Shot[]; rejects: { file: string; reasons: Record<string, number> }[] };

/** The footage log as a searchable grid. Everything shown was measured or labelled once and is read from the catalog. */
export function Shots({ job }: { job: string }) {
  const { data, error, loading } = useApi<Found>(vx("shots", { ref: job }));
  const [query, setQuery] = useState("");
  const [camera, setCamera] = useState("");
  const [limit, setLimit] = useState(60);
  const cameras = useMemo(() => [...new Set((data?.shots || []).map((s) => s.camera).filter(Boolean))].sort(), [data]);
  const shown = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return (data?.shots || [])
      .filter((s) => !camera || s.camera === camera)
      .filter((s) => {
        const hay = [s.id, s.name, s.camera, s.event, ...Object.values(s.label || {})].join(" ").toLowerCase();
        return words.every((w) => hay.includes(w));
      })
      .sort((a, b) => b.score - a.score);
  }, [data, query, camera]);

  if (error) return <p className="card p-4 text-bad">{error}</p>;
  if (loading && !data) return <p className="text-dim">Loading…</p>;
  if (!data?.shots.length) return <div className="card p-8 text-center text-dim">No shots yet. Run “Measure every clip” on the Brief &amp; footage tab.</div>;
  const unlabelled = data.shots.filter((s) => !Object.values(s.label || {}).some(Boolean)).length;

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <input className="field max-w-sm" placeholder="Search: bride father smiling, drone, pheras…" value={query} onChange={(e) => { setQuery(e.target.value); setLimit(60); }} />
        {cameras.length > 1 && (
          <select className="field w-auto" value={camera} onChange={(e) => setCamera(e.target.value)}>
            <option value="">All cameras</option>
            {cameras.map((c) => <option key={c}>{c}</option>)}
          </select>
        )}
        <span className="text-xs text-dim">
          {shown.length} of {data.shots.length} usable shots, best first
          {unlabelled > 0 && ` · ${unlabelled} not described yet (ask the AI editor to “label the footage”)`}
        </span>
      </div>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {shown.slice(0, limit).map((s) => (
          <div key={s.id} className="card overflow-hidden">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img loading="lazy" src={`/api/thumb?${new URLSearchParams({ job, shot: s.id })}`} alt="" className="aspect-[3/1] w-full bg-ink object-cover" />
            <div className="space-y-1 p-3 text-xs">
              <div className="flex items-baseline justify-between gap-2">
                <span className="truncate text-[13px] font-medium text-text">{Object.values(s.label || {}).filter(Boolean).join(" · ") || "Not described yet"}</span>
                <span className={`shrink-0 font-mono ${s.score >= 0.7 ? "text-good" : "text-dim"}`}>{s.score.toFixed(2)}</span>
              </div>
              <p className="truncate text-dim">
                {s.camera && `${s.camera} · `}{s.name} · {clock(s.start)} to {clock(s.end)}{s.event && ` · ${s.event}`}
              </p>
              <p className="text-dim">
                sharp {s.sharp.toFixed(2)} · steady {s.steady.toFixed(2)}
                {s.faces > 0 && ` · ${s.faces} face${s.faces > 1 ? "s" : ""}`}{s.loud != null && ` · loud moment`} · <span className="font-mono">{s.id}</span>
              </p>
            </div>
          </div>
        ))}
      </div>
      {shown.length > limit && <button className="btn mt-4" onClick={() => setLimit(limit + 60)}>Show more</button>}
      {data.rejects.length > 0 && (
        <details className="mt-6 text-[13px] text-dim">
          <summary className="cursor-pointer">{data.rejects.length} clips had stretches rejected (blur, shake, too dark or bright)</summary>
          <ul className="mt-2 space-y-0.5 font-mono text-xs">
            {data.rejects.map((r) => <li key={r.file}>{r.file}: {Object.entries(r.reasons).map(([k, v]) => `${k} ${v}s`).join(", ")}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}
