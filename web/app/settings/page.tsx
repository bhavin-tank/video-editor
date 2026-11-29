"use client";
import { useApi, vx } from "@/lib/client";

type Settings = { repo: string; media_root: string; media_root_exists: boolean; media_root_from: string; styles_root: string; doctor: { name: string; status: "ok" | "warn" | "fail"; detail: string }[] };
const TONE = { ok: "bg-good", warn: "bg-accent", fail: "bg-bad" };

export default function SettingsPage() {
  const { data, error, loading, reload } = useApi<Settings>(vx("settings"));
  return (
    <div className="mx-auto max-w-4xl space-y-4 p-8">
      <h1 className="text-xl font-semibold">Settings</h1>
      {error && <p className="card p-4 text-bad">{error}</p>}
      {loading && !data && <p className="text-dim">Checking this Mac…</p>}
      {data && (
        <>
          <section className="card p-5">
            <h2 className="h2 mb-3">Where jobs live</h2>
            <p className="font-mono text-[13px]">{data.media_root} {!data.media_root_exists && <span className="text-bad">· not found (is the drive connected?)</span>}</p>
            <p className="mt-2 text-xs leading-relaxed text-dim">
              Set by {data.media_root_from === "vx.toml" ? <>the <span className="font-mono">media_root</span> line in <span className="font-mono">{data.repo}/vx.toml</span></> : <>the <span className="font-mono">VX_MEDIA_ROOT</span> setting</>}.
              Point it at the external SSD so footage, proxies and the saved findings travel together. Styles are kept in <span className="font-mono">{data.styles_root}</span>.
            </p>
          </section>
          <section className="card p-5">
            <div className="mb-3 flex items-center justify-between"><h2 className="h2">This Mac</h2><button className="btn" onClick={reload}>Check again</button></div>
            <ul className="divide-y divide-line text-[13px]">
              {data.doctor.map((c) => (
                <li key={c.name} className="flex items-center gap-3 py-2">
                  <span className={`h-2 w-2 shrink-0 rounded-full ${TONE[c.status]}`} />
                  <span className="w-52 shrink-0">{c.name}</span>
                  <span className="min-w-0 truncate text-dim" title={c.detail}>{c.detail}</span>
                </li>
              ))}
            </ul>
          </section>
          <section className="card p-5 text-[13px] leading-relaxed text-dim">
            <h2 className="h2 mb-2">The AI editor</h2>
            The Edit tab runs Claude Code on this Mac with your own sign-in. If it reports that it is not signed in, open Terminal, run <span className="font-mono text-text">claude</span>, type <span className="font-mono text-text">/login</span> once, and send the message again.
            It may only run <span className="font-mono text-text">vx</span> commands and read and write files in this project and the job folder.
          </section>
        </>
      )}
    </div>
  );
}
