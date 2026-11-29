"""Chapters of a long film: multicam ceremony cuts, and joining chapters into one EDL."""

from __future__ import annotations

from dataclasses import dataclass

from .catalog import FileRow
from .edl import EDL
from .job import Job
from .shots import Shot, all_shots
from .sync import placement

STEP = 0.5  # seconds; angle decisions are made on this grid


@dataclass
class Coverage:
    """A usable shot, expressed on the master clock."""

    shot: Shot
    row: FileRow
    camera: str
    start: float
    end: float
    clock: float
    drift: float

    def source_time(self, t: float) -> float:
        return (t - self.clock) / (1 + self.drift)


def coverage(job: Job, cameras: list[str] | None = None) -> list[Coverage]:
    out = []
    rows = {r.fp: r for r in job.catalog.files("video")}
    for shot in all_shots(job)[0]:
        row = rows[shot.fp]
        p = placement(job, row)
        if not p or p["clock"] is None or (cameras and row.camera not in cameras):
            continue
        k = 1 + p["drift"]
        out.append(Coverage(shot, row, row.camera or "?", p["clock"] + shot.start * k, p["clock"] + shot.end * k, p["clock"], p["drift"]))
    return sorted(out, key=lambda c: c.start)


def _master_audio(job: Job, t0: float, t1: float) -> list[tuple[FileRow, float, float, float]]:
    """(master file, position in it, clock start, clock end) for the part of [t0, t1] the recorder covers."""
    out = []
    for row in job.catalog.files():
        p = placement(job, row)
        if not p or p["method"] != "master":
            continue
        a, b = max(t0, p["clock"]), min(t1, p["clock"] + row.info.duration)
        if b - a > 0.2:
            out.append((row, a - p["clock"], a, b))
    return sorted(out, key=lambda x: x[2])


def multicam(job: Job, title: str, ranges: list[tuple[float, float]], cameras: list[str] | None = None,
             min_hold: float = 4.0, max_hold: float = 10.0, width: int = 1920, height: int = 1080, fps: float = 30,
             chapter: str | None = None) -> tuple[EDL, list[str]]:
    """Cut between cameras over stretches of the master clock.

    A camera is only used while its footage is sharp and steady. Angles are held
    between min_hold and max_hold seconds, preferring the better shot and a change
    of camera. Sound comes from the recorder; where it did not record, from the camera.
    """
    cov = coverage(job, cameras)
    notes: list[str] = []
    sources: dict[str, dict] = {}
    segments: list[dict] = []
    audio: list[dict] = []
    timeline = 0  # frames written so far

    def src_id(row: FileRow) -> str:
        sid = f"f_{row.fp[:8]}"
        sources[sid] = {"path": str(row.path), "fingerprint": row.fp}
        return sid

    def usable(t: float) -> list[Coverage]:
        return [c for c in cov if c.start <= t + 1e-6 and c.end - t >= min(min_hold, 1.5)]

    last_cam = None
    for t0, t1 in ranges:
        t = t0
        range_start_frames = timeline
        kept: list[tuple[float, float]] = []  # clock stretches actually shown
        while t < t1 - 0.3:
            options = usable(t)
            if not options:
                nxt = min((c.start for c in cov if c.start > t), default=None)
                if nxt is None or nxt >= t1:
                    notes.append(f"no usable camera from {t:.1f}s to {t1:.1f}s on the clock: left out")
                    break
                notes.append(f"no usable camera from {t:.1f}s to {nxt:.1f}s on the clock: left out")
                t = nxt
                continue
            # best shot, with a push toward changing camera
            options.sort(key=lambda c: c.shot.score - (0.25 if c.camera == last_cam else 0), reverse=True)
            pick = options[0]
            others_later = any(c.camera != pick.camera and c.start < min(pick.end, t + max_hold) and c.end > t + min_hold for c in cov)
            hold = min(pick.end - t, t1 - t, max_hold if others_later else pick.end - t)
            if len({c.camera for c in options}) > 1:
                hold = min(hold, min_hold + (len(segments) * 2.3) % max(0.5, max_hold - min_hold))  # vary the rhythm
            frames = max(1, round((t + hold) * fps) - round(t * fps))
            hold = frames / fps
            src_in = pick.source_time(t)
            seg = {"id": f"m{len(segments) + 1:04d}", "source": src_id(pick.row), "in": round(src_in, 4),
                   "out": round(src_in + hold / (1 + pick.drift), 4), "mute": True,
                   "note": f"{pick.camera} {pick.shot.id} clock {t:.1f}s"}
            seg["alternates"] = [{"source": src_id(c.row), "in": round(c.source_time(t), 4), "camera": c.camera}
                                 for c in options[1:] if c.camera != pick.camera and c.end >= t + hold - 0.05]
            if chapter and not segments:
                seg["chapter"] = chapter
            segments.append(seg)
            if kept and abs(kept[-1][1] - t) < 1e-3:
                kept[-1] = (kept[-1][0], t + hold)
            else:
                kept.append((t, t + hold))
            timeline += frames
            last_cam = pick.camera
            t += hold
        # sound for the stretches shown: recorder where it ran, otherwise the camera's own
        at = range_start_frames / fps
        for a, b in kept:
            covered = _master_audio(job, a, b)
            for row, pos, ca, cb in covered:
                audio.append({"path": str(row.path), "role": "main", "in": round(pos, 4), "at": round(at + (ca - a), 4),
                              "duration": round(cb - ca, 4), "gain_db": 0, "duck": False, "fade_in": 0.03, "fade_out": 0.03})
            if sum(cb - ca for _, _, ca, cb in covered) < (b - a) - 0.5:
                notes.append(f"recorder did not cover all of {a:.1f}-{b:.1f}s: camera sound used there")
                for seg in segments:
                    clock_t = float(seg["note"].rsplit("clock ", 1)[1].rstrip("s"))
                    if a - 1e-3 <= clock_t < b and not any(ca - 1e-3 <= clock_t < cb for _, _, ca, cb in covered):
                        seg["mute"] = False
            at += b - a
    if not segments:
        raise ValueError("No usable footage in the requested range.")
    edl = EDL.model_validate({"title": title, "output": {"width": width, "height": height, "fps": fps},
                              "sources": sources, "segments": segments, "music": audio})
    return edl, notes


def merge(title: str, chapters: list[EDL]) -> EDL:
    """Join chapter EDLs into one film. Sources are shared; everything else is shifted in time."""
    first = chapters[0]
    sources: dict[str, dict] = {}
    by_path: dict[str, str] = {}
    segments, broll, music, markers = [], [], [], []
    offset = 0.0
    for n, ch in enumerate(chapters, 1):
        if (ch.output.width, ch.output.height, ch.output.fps) != (first.output.width, first.output.height, first.output.fps):
            raise ValueError(f"Chapter '{ch.title}' has a different size or frame rate from the first chapter.")
        rename: dict[str, str] = {}
        for sid, src in ch.sources.items():
            if src.path not in by_path:
                new = sid if sid not in sources else f"c{n}_{sid}"
                by_path[src.path] = new
                sources[new] = src.model_dump(exclude_none=True)
            rename[sid] = by_path[src.path]

        def fix(item: dict, prefix: str = f"c{n}_") -> dict:
            item["id"] = prefix + item["id"]
            item["source"] = rename[item["source"]]
            for alt in item.get("alternates", []):
                alt["source"] = rename[alt["source"]]
            return item

        segs = [fix(s.model_dump(by_alias=True, exclude_none=True)) for s in ch.segments]
        if not any(s.get("chapter") for s in segs):
            segs[0]["chapter"] = ch.title
        segments += segs
        for b in ch.broll:
            d = fix(b.model_dump(by_alias=True, exclude_none=True))
            d["at"] = round(d["at"] + offset, 4)
            broll.append(d)
        for m in ch.music:
            d = m.model_dump(by_alias=True, exclude_none=True)
            d["at"] = round(d["at"] + offset, 4)
            d["duration"] = round(min(d.get("duration") or ch.total_duration, ch.total_duration - m.at), 4)
            music.append(d)
        for mk in ch.markers:
            d = mk.model_dump(exclude_none=True)
            d["at"] = round(d["at"] + offset, 4)
            markers.append(d)
        offset += ch.total_duration
    return EDL.model_validate({"title": title, "output": first.output.model_dump(), "sources": sources, "segments": segments,
                               "broll": broll, "music": music, "markers": markers,
                               "captions": first.captions.model_dump()})
