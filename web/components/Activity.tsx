"use client";
import Link from "next/link";
import { useState } from "react";
import { ago, send } from "@/lib/client";
import type { Task } from "@/lib/types";

const TONE: Record<Task["status"], string> = { queued: "text-dim", running: "text-accent", done: "text-good", failed: "text-bad", stopped: "text-dim" };
const WORD: Record<Task["status"], string> = { queued: "Waiting", running: "Running", done: "Done", failed: "Failed", stopped: "Stopped" };

/** Commands started from the UI, in the order given, with their output. One runs at a time. */
export function Activity({ tasks, showJob = false, onChange }: { tasks: Task[]; showJob?: boolean; onChange?: () => void }) {
  const [open, setOpen] = useState<number | null>(null);
  const [problem, setProblem] = useState("");
  if (!tasks.length) return <p className="text-[13px] text-dim">Nothing has been run from here yet.</p>;
  const act = async (url: string, body?: unknown, method = "POST") => {
    try {
      await send(url, body, method);
      setProblem("");
      onChange?.();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <ul className="space-y-1.5">
      {tasks.map((t, i) => {
        const shown = open === t.id || (open === null && i === 0 && (t.status === "running" || t.status === "failed"));
        return (
          <li key={t.id} className="rounded-md border border-line bg-ink">
            <div className="flex items-center gap-3 px-3 py-2 text-[13px]">
              <span className={`w-16 shrink-0 text-xs font-medium ${TONE[t.status]} ${t.status === "running" ? "animate-pulse" : ""}`}>{WORD[t.status]}</span>
              <button className="min-w-0 flex-1 truncate text-left hover:text-accent" onClick={() => setOpen(shown ? -1 : t.id)}>{t.label}</button>
              {showJob && <Link className="max-w-40 shrink-0 truncate text-xs text-dim hover:text-text" href={`/job?${new URLSearchParams({ ref: t.job })}`}>{t.job}</Link>}
              <span className="shrink-0 text-xs text-dim">{ago(t.ended || t.started || t.queued)}</span>
              {!t.ended && <button className="text-xs text-dim hover:text-bad" onClick={() => act(`/api/run?id=${t.id}`, undefined, "DELETE")}>Stop</button>}
              {t.ended && t.status !== "done" && <button className="text-xs text-dim hover:text-accent" onClick={() => act("/api/run", { retry: t.id })}>Run again</button>}
            </div>
            {shown && (
              <pre className="max-h-56 overflow-auto border-t border-line px-3 py-2 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-dim">
                {t.lines.join("\n") || "No output yet."}
              </pre>
            )}
          </li>
        );
      })}
      {problem && <li className="text-[13px] text-bad">{problem}</li>}
    </ul>
  );
}
