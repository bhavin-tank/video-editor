export type Verify = {
  ok: boolean; problems: string[]; duration: number; expected_duration: number; size: [number, number]; fps: number;
  cuts: number[]; integrated_lufs: number | null; true_peak_dbfs: number | null;
};
export type Render = {
  name: string; path: string; edl: string; mode: "draft" | "final" | ""; version: number; modified: number; bytes: number;
  verify: Verify | null; cut_sheet: string | null;
};
export type Progress = {
  files: number; video: number; audio: number; minutes: number; proxies: number; transcribed: number; with_sound: number;
  measured: number; synced: number; cameras: string[]; error?: string;
};
export type JobCard = { ref: string; client: string; name: string; brief: string; progress: Progress; edls: number; renders: number; latest: Render | null; modified: number };
export type EdlInfo = { name: string; file: string; title: string; duration: number; segments: number; size: [number, number]; fps: number; captions: boolean; modified: number };
export type EventRow = { id: number; name: string | null; start: number; end: number; clips: number; cameras: string[] };
export type JobDetail = {
  ref: string; root: string; brief: string; notes: string; footage: { path: string; exists: boolean }[]; language: string; events: EventRow[];
  camera_setup: Record<string, { match: string; lut: string | null; log: string | null }>;
  progress: Progress; shots: { usable: number; unlabelled: number; clips_with_rejects: number };
  edls: EdlInfo[]; renders: Render[]; exports: { name: string; path: string; kind: string }[]; extras: { name: string; path: string; kind: string }[];
  has: { transcript_pack: boolean; footage_log: boolean };
};
export type Clip = { id: string; start: number; duration: number; file: string; camera: string; chapter?: string | null; note?: string | null; alternates?: string[]; in?: number; out?: number; speed?: number; dissolve?: number; ramp?: boolean; source_duration?: number | null };
export type EdlDetail = {
  name: string; title: string; duration: number; output: { width: number; height: number; fps: number };
  captions: { enabled: boolean; style: string }; segments: Clip[]; broll: Clip[];
  music: { file: string; role: string; start: number; duration: number; gain_db: number }[]; markers: { at: number; name: string }[]; problems: string[]; undo: number;
};
export type Task = { id: number; job: string; label: string; status: "queued" | "running" | "done" | "failed" | "stopped"; lines: string[]; queued: number; started?: number; ended?: number };
export type Shot = {
  id: string; name: string; camera: string; start: number; end: number; duration: number; score: number; sharp: number; steady: number;
  faces: number; loud: number | null; clock: number | null; event: string; label: Record<string, string> | null;
};
export type Word = { i: number; w: string; s: number; e: number; fixed: boolean };
export type Transcript = { path: string; name: string; language: string; phrases: { start: number; end: number; words: Word[] }[] };
export type ChatEntry = { role: "user" | "assistant" | "tool" | "error" | "done"; text: string; at: number; detail?: string };
