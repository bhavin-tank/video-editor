// Server only: runs Claude Code as the editor for one job and records the conversation in the job folder.
import { spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { REPO, api, jobRoot } from "./vx";

export type Entry = {
  role: "user" | "assistant" | "tool" | "error" | "done";
  text: string;
  at: number;
  detail?: string;
};

type Running = { proc: ChildProcess; started: number };
const g = globalThis as unknown as { __vxChats?: Map<string, Running> };
const running: Map<string, Running> = (g.__vxChats ??= new Map());

// What the editor may do without asking: run the engine, and read and write files in the repo and the job folder.
const ALLOWED_TOOLS = ["Bash(uv run vx:*)", "Read", "Write", "Edit", "Glob", "Grep", "Skill"];

const chatFile = (root: string) => path.join(root, "ui", "chat.jsonl");
const sessionFile = (root: string) => path.join(root, "ui", "session.json");

function append(root: string, entry: Omit<Entry, "at">) {
  fs.mkdirSync(path.join(root, "ui"), { recursive: true });
  fs.appendFileSync(chatFile(root), JSON.stringify({ ...entry, at: Date.now() }) + "\n");
}

function readSession(root: string): string | null {
  try {
    return JSON.parse(fs.readFileSync(sessionFile(root), "utf8")).session_id || null;
  } catch {
    return null;
  }
}

function toolLine(name: string, input: Record<string, unknown>): { text: string; detail?: string } {
  const file = (p: unknown) => path.basename(String(p || ""));
  if (name === "Bash") {
    const cmd = String(input.command || "").replace(/^uv run /, "");
    return { text: `Ran ${cmd.split(/\s+/).slice(0, 2).join(" ")}`, detail: cmd };
  }
  if (name === "Read") return { text: `Looked at ${file(input.file_path)}`, detail: String(input.file_path || "") };
  if (name === "Write" || name === "Edit") return { text: `Wrote ${file(input.file_path)}`, detail: String(input.file_path || "") };
  if (name === "Skill") return { text: `Using the ${input.skill} skill` };
  return { text: name };
}

/** Turns one line of Claude Code's stream into chat entries. Exported for the test page. */
export function parseLine(line: string): { entries: Omit<Entry, "at">[]; session?: string; spent?: { cost: number; seconds: number } } {
  let msg: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  try {
    msg = JSON.parse(line);
  } catch {
    return { entries: [] };
  }
  const entries: Omit<Entry, "at">[] = [];
  const session = typeof msg.session_id === "string" ? msg.session_id : undefined;
  if (msg.type === "assistant" && !msg.error) {
    for (const block of msg.message?.content || []) {
      if (block.type === "text" && block.text?.trim()) entries.push({ role: "assistant", text: block.text.trim() });
      if (block.type === "tool_use") entries.push({ role: "tool", ...toolLine(block.name, block.input || {}) });
    }
  }
  let spent: { cost: number; seconds: number } | undefined;
  if (msg.type === "result") {
    const denied = (msg.permission_denials || []).length;
    if (typeof msg.total_cost_usd === "number") spent = { cost: msg.total_cost_usd, seconds: (Number(msg.duration_ms) || 0) / 1000 };
    if (/budget/i.test(String(msg.subtype || ""))) {
      entries.push({
        role: "error",
        text: "The editor stopped: this job reached its spending cap.",
        detail: "What it finished is saved. Raise the cap at the top of this panel to continue.",
      });
    } else if (msg.is_error) {
      const text = String(msg.result || "Claude Code stopped with an error.");
      const login = /authenticat|log ?in|oauth|api key/i.test(text);
      entries.push({
        role: "error",
        text: login ? "Claude Code is not signed in on this Mac." : text,
        detail: login ? "Open Terminal, run `claude`, type /login and sign in once. Then send your message again." : undefined,
      });
    } else {
      const cost = typeof msg.total_cost_usd === "number" ? `$${msg.total_cost_usd.toFixed(2)}` : "";
      const secs = typeof msg.duration_ms === "number" ? `${Math.round(msg.duration_ms / 1000)}s` : "";
      entries.push({
        role: "done",
        text: [secs, cost, denied ? `${denied} action${denied > 1 ? "s" : ""} not allowed` : ""].filter(Boolean).join(" · "),
      });
    }
  }
  return { entries, session, spent };
}

type Usage = { spent: number; cap: number; left: number | null; turns: number; blocked: boolean };

export async function send(job: string, text: string) {
  if (running.has(job)) throw new Error("The editor is still working on the last message.");
  const root = await jobRoot(job);
  const usage = await api<Usage>("usage", { ref: job });
  if (usage.blocked) throw new Error("This job has reached its spending cap ($" + usage.spent.toFixed(2) + " of $" + usage.cap.toFixed(2) + "). Raise the cap at the top of this panel to continue.");
  append(root, { role: "user", text });
  const session = readSession(root);
  const system =
    `You are the video editor inside the vx web UI, working on job '${job}' (folder ${root}). ` +
    "The user is not a developer: they read your replies in a chat panel and cannot see tool output, so state results in plain language " +
    "and give the full path of any draft or file you make. You cannot ask questions with tools here; when a skill says to wait for approval, " +
    "end your turn with the question and the user will answer in the next message. If the message is feedback on an existing edit, follow the " +
    "revise-edit skill. Run engine commands as `uv run vx ...` from the repo root, one command per call, with no cd, pipes or &&.";
  const args = [
    "-p", text, "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits",
    "--allowedTools", ...ALLOWED_TOOLS, "--add-dir", root, "--append-system-prompt", system,
    ...(usage.cap && usage.left !== null ? ["--max-budget-usd", usage.left.toFixed(2)] : []), // one turn cannot pass what is left
    ...(session ? ["--resume", session] : []),
  ];
  // A clean environment: this server may itself have been started from inside a Claude session.
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(CLAUDE|ANTHROPIC_BASE_URL)/.test(k))) as NodeJS.ProcessEnv;
  const proc = spawn(/*turbopackIgnore: true*/ process.env.VX_CLAUDE_BIN || "claude", args, { cwd: REPO, env, stdio: ["ignore", "pipe", "pipe"] });
  running.set(job, { proc, started: Date.now() });

  let partial = "";
  let errors = "";
  let sawResult = false;
  proc.stdout.on("data", (chunk: Buffer) => {
    const lines = (partial + chunk.toString()).split("\n");
    partial = lines.pop() || "";
    for (const line of lines) {
      const { entries, session: id, spent } = parseLine(line);
      if (spent) api("record_usage", { ref: job, cost_usd: spent.cost, seconds: spent.seconds, session: id || "" }).catch(() => append(root, { role: "error", text: "Could not record what this turn cost." }));
      if (id && id !== readSession(root)) fs.writeFileSync(sessionFile(root), JSON.stringify({ session_id: id }));
      for (const e of entries) {
        if (e.role === "done" || e.role === "error") sawResult = true;
        append(root, e);
      }
    }
  });
  proc.stderr.on("data", (d: Buffer) => (errors += d.toString()));
  const finish = (note?: string) => {
    if (!running.has(job)) return;
    running.delete(job);
    if (note) append(root, { role: "error", text: note });
    else if (!sawResult) append(root, { role: "error", text: errors.trim().split("\n").pop() || "The editor stopped before finishing." });
  };
  proc.on("error", (e) => finish(`Could not start Claude Code (${e.message}). Install it and sign in, then try again.`));
  proc.on("close", () => finish());
}

export function stop(job: string) {
  running.get(job)?.proc.kill("SIGTERM");
}

/** Forget the conversation so the next message starts fresh. The catalog and edits are untouched. */
export async function reset(job: string) {
  const root = await jobRoot(job);
  stop(job);
  for (const f of [chatFile(root), sessionFile(root)]) fs.rmSync(f, { force: true });
}

export async function history(job: string, after = 0) {
  const root = await jobRoot(job);
  let entries: Entry[] = [];
  try {
    entries = fs.readFileSync(chatFile(root), "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
  } catch {}
  const run = running.get(job);
  return { total: entries.length, entries: entries.slice(after), running: !!run, since: run?.started ?? null };
}
