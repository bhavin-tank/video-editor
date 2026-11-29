"use client";
import { useEffect, useState } from "react";
import { getJSON } from "@/lib/client";

type Kind = "folder" | "image" | "audio" | "video" | "lut";
type Listing = {
  path: string; parent: string | null; places: { name: string; path: string }[];
  entries: { name: string; path: string; dir: boolean }[]; hidden: number;
};
const WHAT: Record<Kind, string> = { folder: "a folder", image: "a picture", audio: "a sound file", video: "a video", lut: "a LUT (.cube file)" };

/** A "Browse" button that opens the folders of this Mac and its drives, to pick a folder or a file instead of typing its path. */
export function Picker({ kind, onPick, multi = false, label = "Browse…" }: { kind: Kind; onPick: (path: string) => void; multi?: boolean; label?: string }) {
  const [open, setOpen] = useState(false);
  const [path, setPath] = useState("");
  const [list, setList] = useState<Listing | null>(null);
  const [problem, setProblem] = useState("");
  const [added, setAdded] = useState(0);

  useEffect(() => {
    if (!open) return;
    let live = true;
    getJSON<Listing>(`/api/vx?${new URLSearchParams({ call: "browse", path, kind })}`)
      .then((got) => { if (live) { setList(got); setProblem(""); } })
      .catch((e) => live && setProblem(e instanceof Error ? e.message : String(e)));
    return () => { live = false; };
  }, [open, path, kind]);

  function pick(p: string) {
    onPick(p);
    if (multi) setAdded((n) => n + 1);
    else setOpen(false);
  }

  return (
    <>
      <button type="button" className="btn shrink-0" onClick={() => { setAdded(0); setOpen(true); }}>{label}</button>
      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-6" onClick={() => setOpen(false)}>
          <div className="card flex max-h-[80vh] w-full max-w-2xl flex-col" onClick={(e) => e.stopPropagation()} role="dialog" aria-label={`Choose ${WHAT[kind]}`}>
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <h2 className="h2">Choose {WHAT[kind]}</h2>
              <button type="button" className="text-xs text-dim hover:text-text" onClick={() => setOpen(false)}>{multi && added ? `Done (${added} added)` : "Close"}</button>
            </div>
            <div className="flex flex-wrap gap-2 border-b border-line px-4 py-2">
              {list?.places.map((p) => <button type="button" key={p.path} className="btn" onClick={() => setPath(p.path)}>{p.name}</button>)}
            </div>
            <div className="flex items-center gap-2 border-b border-line px-4 py-2 text-xs">
              <button type="button" className="btn" disabled={!list?.parent} onClick={() => list?.parent && setPath(list.parent)}>↑ Up</button>
              <span className="min-w-0 flex-1 truncate font-mono text-dim" title={list?.path}>{list?.path || "…"}</span>
              {kind === "folder" && list && <button type="button" className="btn btn-primary" onClick={() => pick(list.path)}>Use this folder</button>}
            </div>
            <ul className="min-h-40 flex-1 overflow-y-auto p-2 text-[13px]">
              {problem && <li className="p-2 text-bad">{problem}</li>}
              {list && !list.entries.length && !problem && <li className="p-2 text-dim">Nothing to choose here{kind !== "folder" ? `: no ${kind} files in this folder` : ""}.</li>}
              {list?.entries.map((e) => (
                <li key={e.path}>
                  <button type="button" className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-raised" onClick={() => (e.dir ? setPath(e.path) : pick(e.path))}>
                    <span className={`w-12 shrink-0 text-xs ${e.dir ? "text-accent" : "text-dim"}`}>{e.dir ? "Folder" : "File"}</span>
                    <span className="min-w-0 truncate">{e.name}</span>
                  </button>
                </li>
              ))}
            </ul>
            {list && list.hidden > 0 && <p className="border-t border-line px-4 py-2 text-xs text-dim">{list.hidden} other file{list.hidden > 1 ? "s" : ""} here cannot be chosen for this.</p>}
          </div>
        </div>
      )}
    </>
  );
}
