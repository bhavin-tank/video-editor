"use client";
import { clock } from "@/lib/client";

const PALETTE = ["#3f6fb5", "#b5653f", "#4f9a6a", "#8a5bb0", "#b59a3f", "#3f9aa8", "#b04f78", "#6b7280"];
import type { Clip, EdlDetail } from "@/lib/types";

function Row({ label, children, height = "h-9" }: { label: string; children: React.ReactNode; height?: string }) {
  return (
    <div className="flex items-stretch gap-2">
      <div className="w-14 shrink-0 self-center text-right text-[11px] text-dim">{label}</div>
      <div className={`relative flex-1 overflow-hidden rounded bg-ink ${height}`}>{children}</div>
    </div>
  );
}

function Block({ clip, total, onSeek, color, selected = false }: { clip: Clip; total: number; onSeek: (t: number) => void; color: string; selected?: boolean }) {
  const name = clip.camera || clip.file;
  const title = [`${clip.id} · ${clip.file}`, clip.camera && `camera ${clip.camera}`, `at ${clock(clip.start)} for ${clip.duration.toFixed(2)}s`,
    clip.speed && clip.speed !== 1 && `speed ${clip.speed}x`, clip.ramp && "speed ramp", !!clip.dissolve && `dissolve in ${clip.dissolve}s`, clip.alternates?.length && `other angles: ${clip.alternates.join(", ")}`, clip.note]
    .filter(Boolean).join("\n");
  return (
    <button
      type="button" title={title} onClick={() => onSeek(clip.start)}
      className={`absolute inset-y-0 overflow-hidden border-r border-ink px-1 text-left text-[10px] leading-9 whitespace-nowrap text-white/90 hover:brightness-125 ${selected ? "z-10 outline-2 -outline-offset-2 outline-accent" : ""}`}
      style={{ left: `${(clip.start / total) * 100}%`, width: `${(clip.duration / total) * 100}%`, background: color }}
    >
      {clip.dissolve ? "◢ " : ""}{name}
    </button>
  );
}

/** The edit as tracks: chapters, main picture, b-roll and sound. Click anywhere to jump the player there. */
export function Timeline({ edl, time, onSeek, selected, onSelect }: { edl: EdlDetail; time: number; onSeek: (t: number) => void; selected?: string; onSelect?: (id: string) => void }) {
  const total = Math.max(edl.duration, 0.001);
  const chapters = edl.segments.filter((s) => s.chapter).map((s) => ({ at: s.start, name: s.chapter as string }));
  const marks = [...chapters, ...edl.markers.filter((m) => !chapters.some((c) => Math.abs(c.at - m.at) < 0.05))].sort((a, b) => a.at - b.at);
  const step = [1, 2, 5, 10, 30, 60, 120, 300, 600, 1800].find((s) => total / s <= 12) || 3600;
  const ticks = Array.from({ length: Math.floor(total / step) + 1 }, (_, i) => i * step);
  const cameras = [...new Set(edl.segments.map((s) => s.camera || s.file))];
  const colour = (c: Clip) => PALETTE[cameras.indexOf(c.camera || c.file) % PALETTE.length];

  return (
    <div className="space-y-1">
      <Row label="" height="h-5">
        {ticks.map((t) => (
          <span key={t} className="absolute top-0 border-l border-line pl-1 text-[10px] text-dim" style={{ left: `${(t / total) * 100}%` }}>{clock(t)}</span>
        ))}
      </Row>
      {marks.length > 0 && (
        <Row label="Chapters" height="h-6">
          {marks.map((m, i) => (
            <button key={`${m.at}-${i}`} type="button" onClick={() => onSeek(m.at)}
              className="absolute inset-y-0 truncate border-l-2 border-accent pl-1.5 text-left text-[11px] leading-6 text-accent hover:bg-raised"
              style={{ left: `${(m.at / total) * 100}%`, width: `${(((marks[i + 1]?.at ?? total) - m.at) / total) * 100}%` }}>
              {m.name}
            </button>
          ))}
        </Row>
      )}
      <div className="relative space-y-1">
        <Row label="Picture">{edl.segments.map((s) => <Block key={s.id} clip={s} total={total} onSeek={(t) => { onSeek(t); onSelect?.(s.id); }} color={colour(s)} selected={s.id === selected} />)}</Row>
        {edl.broll.length > 0 && <Row label="B-roll">{edl.broll.map((s) => <Block key={s.id} clip={s} total={total} onSeek={onSeek} color="#59606c" />)}</Row>}
        {edl.music.map((m, i) => (
          <Row key={i} label={m.role === "main" ? "Recorder" : "Music"} height="h-6">
            <div title={`${m.file} at ${m.gain_db} dB`} className="absolute inset-y-0 truncate rounded px-1.5 text-[10px] leading-6 text-white/80"
              style={{ left: `${(m.start / total) * 100}%`, width: `${(Math.min(m.duration, total - m.start) / total) * 100}%`, background: m.role === "main" ? "#2f6f73" : "#5b4a8a" }}>
              {m.file}
            </div>
          </Row>
        ))}
        <div className="pointer-events-none absolute inset-y-0 right-0 left-16">
          <div className="absolute inset-y-0 w-px bg-accent" style={{ left: `${Math.min(1, time / total) * 100}%` }} />
        </div>
      </div>
      <p className="pl-16 text-[11px] text-dim">
        {edl.segments.length} {edl.segments.length === 1 ? "clip" : "clips"} · {clock(edl.duration)} · {edl.output.width}×{edl.output.height} at {edl.output.fps} fps
        {edl.captions.enabled && " · captions on"}{cameras.length > 1 && ` · ${cameras.length} sources`}
      </p>
    </div>
  );
}
