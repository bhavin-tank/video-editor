"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ago, clock, media, send, useApi, vx } from "@/lib/client";
import { Picker } from "@/components/Picker";
import type { JobCard } from "@/lib/types";

const jobHref = (ref: string) => `/job?${new URLSearchParams({ ref })}`;

function NewJob({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const [form, setForm] = useState({ ref: "", footage: "", language: "", brief: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm({ ...form, [key]: e.target.value });

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const made = await send<{ ref: string }>("/api/vx", { action: "create", ...form, footage: form.footage.split("\n").map((s) => s.trim()).filter(Boolean) });
      await send("/api/run", { job: made.ref, command: "ingest" });
      router.push(jobHref(made.ref));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={create} className="card mb-6 grid gap-4 p-5 md:grid-cols-2">
      <div>
        <label className="label" htmlFor="ref">Client and job name</label>
        <input id="ref" className="field" placeholder="sharma-family/riya-arjun-wedding" value={form.ref} onChange={set("ref")} required />
      </div>
      <div>
        <label className="label" htmlFor="language">Spoken language</label>
        <select id="language" className="field" value={form.language} onChange={set("language")}>
          <option value="">Detect automatically</option>
          <option value="hi">Hindi / Hinglish</option>
          <option value="gu">Gujarati</option>
          <option value="en">English</option>
        </select>
      </div>
      <div className="md:col-span-2">
        <label className="label" htmlFor="footage">Footage folder (full path; one per line)</label>
        <div className="flex items-start gap-2">
          <textarea id="footage" className="field font-mono" rows={2} placeholder="/Volumes/SSD/riya-arjun/footage" value={form.footage} onChange={set("footage")} required />
          <Picker kind="folder" multi onPick={(p) => setForm((f) => ({ ...f, footage: [...f.footage.split("\n").map((s) => s.trim()).filter(Boolean).filter((s) => s !== p), p].join("\n") }))} />
        </div>
        <p className="mt-1 text-xs text-dim">In Finder, right-click the folder, hold Option and choose “Copy as Pathname”. Footage is read in place and never changed.</p>
      </div>
      <div className="md:col-span-2">
        <label className="label" htmlFor="brief">Brief, in plain language</label>
        <textarea id="brief" className="field" rows={4} value={form.brief} onChange={set("brief")}
          placeholder="A 30-second reel for Instagram. Open on the strongest line, Hindi captions, upbeat pace." />
      </div>
      {error && <p className="text-[13px] text-bad md:col-span-2">{error}</p>}
      <div className="flex gap-2 md:col-span-2">
        <button className="btn btn-primary" disabled={busy}>{busy ? "Creating…" : "Create job and read footage"}</button>
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
      </div>
    </form>
  );
}

function Card({ job }: { job: JobCard }) {
  const p = job.progress;
  const latest = job.latest;
  const sheet = latest?.cut_sheet;
  return (
    <Link href={jobHref(job.ref)} className="card group flex flex-col overflow-hidden transition-colors hover:border-dim">
      <div className="flex h-28 items-center justify-center overflow-hidden bg-ink">
        {sheet ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={media(sheet)} alt="" className="h-full w-full object-cover opacity-80 group-hover:opacity-100" />
        ) : (
          <span className="text-xs text-dim">No draft yet</span>
        )}
      </div>
      <div className="flex flex-1 flex-col gap-1.5 p-4">
        <div className="flex items-baseline justify-between gap-2">
          <h3 className="truncate text-[15px] font-semibold">{job.name}</h3>
          <span className="shrink-0 text-xs text-dim">{ago(job.modified * 1000)}</span>
        </div>
        <p className="line-clamp-2 min-h-9 text-[13px] text-dim">{job.brief || "No brief written yet."}</p>
        <p className="mt-auto pt-2 text-xs text-dim">
          {p.error ? <span className="text-bad">{p.error}</span> : <>{p.video} clips · {p.minutes} min · {job.edls} {job.edls === 1 ? "edit" : "edits"}</>}
          {latest && <> · latest {latest.mode} {clock(latest.verify?.duration ?? 0)}</>}
        </p>
      </div>
    </Link>
  );
}

export default function Projects() {
  const { data, error, loading } = useApi<JobCard[]>(vx("jobs"), 10000);
  const [adding, setAdding] = useState(false);
  const clients = new Map<string, JobCard[]>();
  for (const job of data || []) clients.set(job.client, [...(clients.get(job.client) || []), job]);

  return (
    <div className="mx-auto max-w-6xl p-8">
      <header className="mb-6 flex items-center justify-between">
        <h1 className="text-xl font-semibold">Projects</h1>
        {!adding && <button className="btn btn-primary" onClick={() => setAdding(true)}>New job</button>}
      </header>
      {adding && <NewJob onClose={() => setAdding(false)} />}
      {error && <p className="card p-4 text-bad">{error}</p>}
      {loading && !data && <p className="text-dim">Loading…</p>}
      {data && data.length === 0 && !adding && (
        <div className="card p-8 text-center text-dim">No jobs yet. Create one with a footage folder and a brief.</div>
      )}
      {[...clients.entries()].map(([client, jobs]) => (
        <section key={client} className="mb-8">
          <h2 className="h2 mb-3">{client || "No client"}</h2>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {jobs.map((job) => <Card key={job.ref} job={job} />)}
          </div>
        </section>
      ))}
    </div>
  );
}
