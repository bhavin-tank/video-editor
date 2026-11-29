// Server only: runs the vx engine and keeps the queue of long commands.
import { spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

export const REPO = process.env.VX_REPO || path.resolve(process.cwd(), "..");

/** The engine command: the project's own virtualenv when it exists, otherwise through uv. */
export function vxCommand(args: string[]): [string, string[]] {
  const local = path.join(REPO, ".venv", "bin", "vx");
  return fs.existsSync(local) ? [local, args] : ["uv", ["run", "vx", ...args]];
}

/** One JSON answer from `vx api`. Throws with the engine's own message on failure. */
export function api<T = unknown>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  return new Promise((resolve, reject) => {
    const [cmd, argv] = vxCommand(["api", name, "-"]);
    const child = spawn(cmd, argv, { cwd: REPO });
    let out = "";
    let err = "";
    child.stdout.on("data", (d) => (out += d));
    child.stderr.on("data", (d) => (err += d));
    child.on("error", (e) => reject(new Error(`Could not start the engine: ${e.message}`)));
    child.on("close", () => {
      try {
        const data = JSON.parse(out.trim().split("\n").pop() || "");
        if (data && typeof data === "object" && !Array.isArray(data) && "error" in data) reject(new Error(String(data.error)));
        else resolve(data as T);
      } catch {
        reject(new Error(err.trim().split("\n").pop() || "The engine gave no answer."));
      }
    });
    child.stdin.end(JSON.stringify(args));
  });
}

// ---------------------------------------------------------------- task queue

export type Task = {
  id: number;
  job: string;
  label: string;
  args: string[];
  status: "queued" | "running" | "done" | "failed" | "stopped";
  lines: string[];
  queued: number;
  started?: number;
  ended?: number;
  pid?: number;
};

type Queue = { next: number; tasks: Task[]; procs: Map<number, ChildProcess> };
const g = globalThis as unknown as { __vxQueue?: Queue };

const MAX_LINES = 1500;
const KEEP_TASKS = 60;
const SAVED_LINES = 200;
const QUEUE_FILE = process.env.VX_QUEUE_FILE || path.join(REPO, ".vx", "queue.json");

/** The queue is written to disk on every change of state, so closing the UI loses no waiting work. */
function save() {
  try {
    fs.mkdirSync(path.dirname(QUEUE_FILE), { recursive: true });
    const data = { next: queue.next, tasks: queue.tasks.map((t) => ({ ...t, lines: t.lines.slice(-SAVED_LINES) })) };
    fs.writeFileSync(QUEUE_FILE + ".tmp", JSON.stringify(data));
    fs.renameSync(QUEUE_FILE + ".tmp", QUEUE_FILE); // never leaves a half-written file
  } catch {
    // a queue that cannot be saved still runs
  }
}

function load(): Queue {
  const fresh: Queue = { next: 1, tasks: [], procs: new Map() };
  try {
    const data = JSON.parse(fs.readFileSync(QUEUE_FILE, "utf8"));
    fresh.next = Number(data.next) || 1;
    for (const t of (data.tasks || []) as Task[]) {
      if (t.status === "running") {
        // The UI stopped while this ran. Engine commands keep what they finished, so running it again continues the work.
        if (t.pid) {
          try {
            process.kill(t.pid, "SIGTERM"); // a leftover from the old server must not run beside the new one
          } catch {}
        }
        t.status = "queued";
        t.lines.push("The UI was restarted while this ran. Starting it again; finished parts are reused.");
        delete t.started;
        delete t.pid;
      }
      fresh.tasks.push(t);
    }
  } catch {
    // no saved queue yet
  }
  return fresh;
}

const firstLoad = !g.__vxQueue;
const queue: Queue = (g.__vxQueue ??= load());

type Params = Record<string, string | boolean | undefined>;
const name = (v: unknown) => (typeof v === "string" && /^[\w .-]+$/.test(v) ? v : null);

/** The only commands the UI may start, each built from checked parameters. */
const COMMANDS: Record<string, (job: string, p: Params) => { label: string; args: string[] } | null> = {
  ingest: (job) => ({ label: "Read footage and make proxies", args: ["ingest", job] }),
  transcribe: (job, p) => {
    const lang = ["hi", "gu", "en", "auto"].includes(String(p.language)) ? String(p.language) : null;
    return { label: `Transcribe speech${lang ? ` (${lang})` : ""}`, args: ["transcribe", job, ...(lang ? ["-l", lang] : [])] };
  },
  pack: (job) => ({ label: "Write transcript pack", args: ["pack", job] }),
  log: (job) => ({ label: "Measure every clip", args: ["log", job] }),
  sync: (job) => ({ label: "Sync cameras by sound", args: ["sync", job] }),
  events: (job) => ({ label: "Group clips into events", args: ["events", job] }),
  autocut: (job) => ({ label: "Automatic first cut", args: ["autocut", job] }),
  validate: (job, p) => (name(p.edl) ? { label: `Check ${p.edl}`, args: ["validate", job, `${p.edl}.json`] } : null),
  render: (job, p) =>
    name(p.edl)
      ? { label: `Render ${p.final ? "final" : "draft"}: ${p.edl}`, args: ["render", job, `${p.edl}.json`, ...(p.final ? ["--final"] : [])] }
      : null,
  "style-learn": (_job, p) => {
    const video = typeof p.video === "string" ? p.video.trim() : "";
    return name(p.name) && path.isAbsolute(video) && fs.existsSync(video)
      ? { label: `Measure reference: ${p.name}`, args: ["style", "learn", video, "--name", String(p.name)] }
      : null;
  },
  reshape: (job, p) =>
    name(p.edl) && ["9:16", "4:5", "1:1", "16:9"].includes(String(p.shape)) && ["", "fill", "fit", "blur"].includes(String(p.mode ?? ""))
      ? { label: `Make ${p.shape} version: ${p.edl}`, args: ["reshape", job, `${p.edl}.json`, "--to", String(p.shape), ...(p.mode ? ["--mode", String(p.mode)] : [])] }
      : null,
  srt: (job, p) => (name(p.edl) ? { label: `Subtitle file: ${p.edl}`, args: ["srt", job, `${p.edl}.json`] } : null),
  cover: (job, p) => {
    const at = Number(p.at);
    return name(p.edl) && Number.isFinite(at) && at >= 0 ? { label: `Cover frame at ${at.toFixed(2)}s: ${p.edl}`, args: ["cover", job, `${p.edl}.json`, "--at", at.toFixed(2)] } : null;
  },
  graphic: (job, p) => (name(p.spec) ? { label: `Make graphic: ${String(p.spec).replace(/^graphic_/, "")}`, args: ["graphic", job, `${p.spec}.json`] } : null),
  export: (job, p) => (name(p.edl) ? { label: `Premiere timeline: ${p.edl}`, args: ["export", job, `${p.edl}.json`] } : null),
};

function pump() {
  if (queue.tasks.some((t) => t.status === "running")) return; // one heavy command at a time: 16 GB of memory
  const task = queue.tasks.find((t) => t.status === "queued");
  if (!task) return;
  task.status = "running";
  task.started = Date.now();
  const [cmd, argv] = vxCommand(task.args);
  const child = spawn(cmd, argv, { cwd: REPO, env: { ...process.env, PYTHONUNBUFFERED: "1" } });
  queue.procs.set(task.id, child);
  task.pid = child.pid;
  if (process.platform === "darwin" && child.pid) {
    // keep the Mac from sleeping for as long as this command runs (an overnight batch)
    spawn("caffeinate", ["-i", "-w", String(child.pid)], { stdio: "ignore" }).on("error", () => {});
  }
  save();
  let partial = "";
  const take = (chunk: Buffer) => {
    const parts = (partial + chunk.toString()).split(/\r?\n|\r/);
    partial = parts.pop() || "";
    task.lines.push(...parts.filter(Boolean));
    if (task.lines.length > MAX_LINES) task.lines.splice(0, task.lines.length - MAX_LINES);
  };
  child.stdout.on("data", take);
  child.stderr.on("data", take);
  const finish = (ok: boolean, note?: string) => {
    if (task.ended) return;
    if (partial) task.lines.push(partial);
    if (note) task.lines.push(note);
    task.ended = Date.now();
    if (task.status === "running") task.status = ok ? "done" : "failed";
    queue.procs.delete(task.id);
    delete task.pid;
    save();
    pump();
  };
  child.on("error", (e) => finish(false, `Could not start: ${e.message}`));
  child.on("close", (code) => finish(code === 0));
}

function build(job: string, command: string, params: Params) {
  const built = COMMANDS[command]?.(job, params);
  if (!built) throw new Error(command in COMMANDS ? "That name or file path is not valid. A file must exist on this Mac." : `'${command}' is not a command the UI can run.`);
  return built;
}

function add(job: string, built: { label: string; args: string[] }): Task {
  const same = queue.tasks.find((t) => t.job === job && t.args.join(" ") === built.args.join(" ") && (t.status === "queued" || t.status === "running"));
  if (same) return same;
  const task: Task = { id: queue.next++, job, ...built, status: "queued", lines: [], queued: Date.now() };
  queue.tasks.push(task);
  // forget the oldest finished tasks first; never drop one that is waiting or running
  while (queue.tasks.length > KEEP_TASKS) {
    const old = queue.tasks.findIndex((t) => t.ended);
    if (old < 0) break;
    queue.tasks.splice(old, 1);
  }
  return task;
}

export function startTask(job: string, command: string, params: Params = {}): Task {
  const task = add(job, build(job, command, params));
  save();
  pump();
  return task;
}

/** Several commands at once, run in the order given. Every one is checked before any is queued. */
export function startBatch(job: string, items: { command: string; params?: Params }[]): Task[] {
  if (!Array.isArray(items) || !items.length) throw new Error("Nothing to run.");
  if (items.length > 100) throw new Error("At most 100 commands in one batch.");
  const built = items.map((i) => build(job, String(i.command), i.params || {}));
  const tasks = built.map((b) => add(job, b));
  save();
  pump();
  return tasks;
}

/** Run a failed or stopped command again, at the end of the queue. */
export function retryTask(id: number): Task {
  const old = queue.tasks.find((t) => t.id === id);
  if (!old || !old.ended || old.status === "done") throw new Error("Only a failed or stopped command can be run again.");
  const task = add(old.job, { label: old.label, args: old.args });
  save();
  pump();
  return task;
}

/** Take every waiting command out of the queue (of one job, or all). The running one is left alone. */
export function stopWaiting(job?: string): number {
  let n = 0;
  for (const t of queue.tasks) {
    if (t.status === "queued" && (!job || t.job === job)) {
      t.status = "stopped";
      t.ended = Date.now();
      n++;
    }
  }
  save();
  return n;
}

export function stopTask(id: number) {
  const task = queue.tasks.find((t) => t.id === id);
  if (!task || task.ended) return;
  task.status = "stopped";
  const child = queue.procs.get(id);
  if (child) child.kill("SIGTERM");
  else {
    task.ended = Date.now();
    save();
    pump();
  }
}

/** Newest first. One job's last 12, or with no job the whole queue. */
export function listTasks(job?: string, tail = 200) {
  const rows = queue.tasks.filter((t) => !job || t.job === job);
  return (job ? rows.slice(-12) : rows)
    .reverse()
    .map((t) => ({ ...t, lines: t.lines.slice(-tail) }));
}

if (firstLoad && queue.tasks.some((t) => t.status === "queued")) setTimeout(pump, 0); // carry on with what was waiting

/** Quick engine commands that answer at once (no queue). */
export function runNow(args: string[]): Promise<string> {
  return new Promise((resolve, reject) => {
    const [cmd, argv] = vxCommand(args);
    const child = spawn(cmd, argv, { cwd: REPO });
    let out = "";
    child.stdout.on("data", (d) => (out += d));
    child.stderr.on("data", (d) => (out += d));
    child.on("error", (e) => reject(e));
    child.on("close", (code) => (code === 0 ? resolve(out.trim()) : reject(new Error(out.trim().split("\n").pop() || "Command failed."))));
  });
}

// ---------------------------------------------------------------- file access

const rootCache = new Map<string, { at: number; roots: string[] }>();

/** Folders files may be served from: the media root, saved styles, and this job's footage folders. */
export async function allowedRoots(job?: string): Promise<string[]> {
  const key = job || "";
  const hit = rootCache.get(key);
  if (hit && Date.now() - hit.at < 30_000) return hit.roots;
  const { roots } = await api<{ roots: string[] }>("roots", job ? { ref: job } : {});
  const real = roots.map((r) => {
    try {
      return fs.realpathSync(r);
    } catch {
      return path.resolve(r);
    }
  });
  rootCache.set(key, { at: Date.now(), roots: real });
  return real;
}

export async function jobRoot(job: string): Promise<string> {
  return (await allowedRoots(job))[2];
}
