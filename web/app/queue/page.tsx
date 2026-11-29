"use client";
import { Activity } from "@/components/Activity";
import { send, useApi } from "@/lib/client";
import type { Task } from "@/lib/types";

/** Every command started from the UI, across all jobs. One runs at a time; the rest wait in order. */
export default function QueuePage() {
  const { data, error, reload } = useApi<{ tasks: Task[] }>("/api/run", 1500);
  const tasks = data?.tasks || [];
  const waiting = tasks.filter((t) => t.status === "queued");
  const running = tasks.filter((t) => t.status === "running");
  const finished = tasks.filter((t) => t.ended);
  const failed = finished.filter((t) => t.status === "failed").length;

  async function stopWaiting() {
    if (!confirm(`Take ${waiting.length} waiting command${waiting.length > 1 ? "s" : ""} out of the queue? The one running now carries on.`)) return;
    await send("/api/run?waiting=1", undefined, "DELETE");
    reload();
  }

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-8">
      <div className="flex items-end justify-between">
        <div>
          <h1 className="text-xl font-semibold">Queue</h1>
          <p className="mt-1 text-[13px] text-dim">
            {running.length ? "1 running" : "Nothing running"} · {waiting.length} waiting{failed ? ` · ${failed} failed` : ""}
          </p>
        </div>
        {waiting.length > 0 && <button className="btn" onClick={stopWaiting}>Stop everything waiting</button>}
      </div>
      {error && <p className="card p-4 text-bad">{error}</p>}
      <section className="card p-5">
        <h2 className="h2 mb-3">Running and waiting</h2>
        {running.length + waiting.length === 0
          ? <p className="text-[13px] text-dim">The queue is empty.</p>
          : <Activity tasks={[...running, ...waiting.slice().reverse()]} showJob onChange={reload} />}
      </section>
      <section className="card p-5">
        <h2 className="h2 mb-3">Finished</h2>
        <Activity tasks={finished} showJob onChange={reload} />
      </section>
      <p className="text-xs leading-relaxed text-dim">
        Commands run one at a time because analysis and rendering each need most of this Mac&apos;s memory. The queue is saved: if the UI is closed or restarted,
        waiting commands start again when it comes back, and a command that was cut off runs again and reuses what it had finished. The Mac is kept awake while a command runs.
      </p>
    </div>
  );
}
