"use client";
import { useEffect, useRef, useState } from "react";
import { send, useApi, vx } from "@/lib/client";
import type { ChatEntry } from "@/lib/types";

type History = { total: number; entries: ChatEntry[]; running: boolean; since: number | null };
type Usage = { spent: number; cap: number; left: number | null; turns: number; blocked: boolean };
const usd = (n: number) => "$" + n.toFixed(2);

const STARTERS = [
  { label: "Reel from speech", skill: "edit-reel" },
  { label: "Highlight to music", skill: "edit-highlight" },
  { label: "Long wedding film", skill: "edit-wedding-film" },
  { label: "Shorts from a long video", skill: "clip-shorts" },
  { label: "Other sizes and languages", skill: "repurpose" },
  { label: "Graphic from a template", skill: "make-graphic" },
  { label: "Explainer from a script", skill: "make-explainer" },
  { label: "Label the footage", skill: "log-footage" },
];

function Line({ entry }: { entry: ChatEntry }) {
  if (entry.role === "user") return <div className="ml-8 self-end rounded-lg bg-raised px-3 py-2 whitespace-pre-wrap">{entry.text}</div>;
  if (entry.role === "assistant") return <div className="leading-relaxed whitespace-pre-wrap">{entry.text}</div>;
  if (entry.role === "tool") return <div className="truncate font-mono text-[11px] text-dim" title={entry.detail}>· {entry.text}</div>;
  if (entry.role === "error")
    return (
      <div className="rounded-md border border-bad/40 bg-bad/10 px-3 py-2 text-bad">
        {entry.text}
        {entry.detail && <p className="mt-1 text-text">{entry.detail}</p>}
      </div>
    );
  return <div className="border-t border-line pt-1 text-[11px] text-dim">Finished{entry.text && ` · ${entry.text}`}</div>;
}

/** The conversation with the AI editor for one job. Plans, approvals and revisions all happen here. */
export function Chat({ job, onTurnEnd }: { job: string; onTurnEnd: () => void }) {
  const url = `/api/chat?${new URLSearchParams({ job })}`;
  const { data, error, reload } = useApi<History>(url, 1500);
  const { data: usage, reload: reloadUsage } = useApi<Usage>(vx("usage", { ref: job }));
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const wasRunning = useRef(false);
  const count = data?.total ?? 0;
  const running = data?.running ?? false;

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [count, running]);
  useEffect(() => {
    if (wasRunning.current && !running) {
      onTurnEnd();
      setTimeout(reloadUsage, 800); // the cost is written just after the turn ends
    }
    wasRunning.current = running;
  }, [running, onTurnEnd, reloadUsage]);

  async function changeCap() {
    if (!usage) return;
    const answer = prompt("Most the AI editor may spend on this job, in US dollars (0 = no cap). Leave empty for the default.", usage.cap ? String(usage.cap) : "0");
    if (answer === null) return;
    try {
      await send("/api/vx", { action: "set-cap", ref: job, cap: answer.trim() === "" ? null : Number(answer) });
      reloadUsage();
      setProblem("");
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  }

  async function say(message: string) {
    if (!message.trim() || running) return;
    setProblem("");
    try {
      await send("/api/chat", { job, text: message.trim() });
      setText("");
      reload();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="card flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <h2 className="h2">AI editor</h2>
        {usage && (
          <button className={"ml-3 mr-auto text-xs hover:text-text " + (usage.blocked ? "text-bad" : "text-dim")} onClick={changeCap}
            title="Claude Code's own estimate at API prices for this job's turns in this panel. Click to change the cap.">
            {usd(usage.spent)} {usage.cap ? "of " + usd(usage.cap) : "· no cap"}{usage.blocked ? " · cap reached" : ""}
          </button>
        )}
        {count > 0 && (
          <button className="text-xs text-dim hover:text-text" disabled={running}
            onClick={async () => { if (confirm("Start a new conversation? The edits and footage findings are kept.")) { await send(`${url}&forget=1`, undefined, "DELETE"); reload(); } }}>
            New conversation
          </button>
        )}
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-y-auto p-4 text-[13px]">
        {count === 0 && (
          <div className="text-dim">
            <p className="mb-3">Tell the editor what you want, or start from a job type. It reads the brief and the saved footage findings, proposes a plan, and waits for your approval before cutting.</p>
            <div className="flex flex-wrap gap-2">
              {STARTERS.map((s) => (
                <button key={s.skill} className="btn" onClick={() => say(`Use the ${s.skill} skill for job ${job}. Read brief.md and tell me your plan before cutting.`)}>{s.label}</button>
              ))}
            </div>
          </div>
        )}
        {data?.entries.map((entry, i) => <Line key={i} entry={entry} />)}
        {running && <div className="animate-pulse text-dim">Working…</div>}
        {(problem || error) && <div className="text-bad">{problem || error}</div>}
        <div ref={bottom} />
      </div>
      <form className="flex gap-2 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); say(text); }}>
        <textarea className="field resize-none" rows={2} value={text} onChange={(e) => setText(e.target.value)}
          placeholder={count ? "Approve, answer, or ask for a change: “open on the second line”, “make it 20 seconds”" : "Describe the edit you want…"}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); say(text); } }} />
        {running
          ? <button type="button" className="btn self-end" onClick={() => send(url, undefined, "DELETE")}>Stop</button>
          : <button className="btn btn-primary self-end" disabled={!text.trim()}>Send</button>}
      </form>
    </div>
  );
}
