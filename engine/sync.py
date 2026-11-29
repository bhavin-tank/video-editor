"""Put every clip on one master clock by matching its sound.

The master is the audio recorder if there is one, otherwise the camera with the
most footage. Every other clip is located inside the master's audio, first
roughly (loudness pattern) and then to the sample. Long clips are also measured
at both ends, which gives their clock drift. Clips whose sound cannot be matched
fall back to their camera's clock, corrected by what the matched clips showed.
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy.signal import correlate

from .catalog import FileRow
from .job import Job

SYNC_VERSION = 1
RATE = 8000
ENV_RATE = 100
MIN_CONFIDENCE = 6.0  # correlation peak, in standard deviations above the rest
FINE_WINDOW = 12.0  # seconds of audio used for the exact match
DRIFT_MIN_LENGTH = 120.0
EVENT_GAP = 20 * 60  # seconds without footage that separates two events


def load_audio(path: Path, start: float = 0.0, duration: float | None = None) -> np.ndarray:
    args = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"]
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    if duration:
        args += ["-t", f"{duration:.3f}"]
    args += ["-i", str(path), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    raw = subprocess.run(args, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768


def envelope(samples: np.ndarray) -> np.ndarray:
    """Rise in loudness, 100 times a second. Survives different microphones and gain."""
    hop = RATE // ENV_RATE
    n = len(samples) // hop
    if n < 4:
        return np.zeros(0, dtype=np.float32)
    energy = np.log(np.sqrt((samples[: n * hop].reshape(n, hop) ** 2).mean(axis=1)) + 1e-4)
    rise = np.maximum(0, np.diff(energy, prepend=energy[0]))
    return ((rise - rise.mean()) / (rise.std() + 1e-9)).astype(np.float32)


def locate(needle: np.ndarray, haystack: np.ndarray) -> tuple[int, float]:
    """Where needle starts inside haystack (in samples, may be negative) and how sure we are."""
    if len(needle) < 8 or len(haystack) < 8:
        return 0, 0.0
    corr = correlate(haystack, needle, mode="full", method="fft")
    peak = int(np.argmax(corr))
    confidence = float((corr[peak] - corr.mean()) / (corr.std() + 1e-9))
    return peak - (len(needle) - 1), confidence


def _fine(clip: Path, master: Path, clip_at: float, guess: float, clip_len: float, master_len: float) -> tuple[float, float] | None:
    """Exact offset of the clip in the master, from a short stretch starting at clip_at."""
    span = min(FINE_WINDOW, clip_len - clip_at)
    m_start = max(0.0, guess + clip_at - 1.0)
    if span < 2 or m_start + span > master_len + 1:
        return None
    a = load_audio(clip, clip_at, span)
    b = load_audio(master, m_start, span + 2.0)
    if len(a) < RATE or len(b) < len(a):
        return None
    lag, conf = locate(a - a.mean(), b - b.mean())
    return m_start + lag / RATE - clip_at, conf


def _created(row: FileRow) -> float | None:
    try:
        return datetime.fromisoformat(row.info.creation_time.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def pick_master(job: Job, rows: list[FileRow]) -> list[FileRow]:
    wanted = (job.config.get("sync") or {}).get("master")
    if wanted:
        chosen = [r for r in rows if r.camera == wanted]
        if chosen:
            return chosen
    recorder = [r for r in rows if r.kind == "audio" and r.info.duration >= 30]
    if recorder:
        return recorder
    totals: dict[str, float] = {}
    for r in rows:
        if r.kind == "video" and r.info.has_audio:
            totals[r.camera] = totals.get(r.camera, 0) + r.info.duration
    if not totals:
        return []
    best = max(totals, key=totals.get)  # type: ignore[arg-type]
    return [r for r in rows if r.camera == best and r.kind == "video"]


def sync(job: Job, force: bool = False, log=print) -> dict:
    rows = [r for r in job.catalog.files() if r.kind in ("video", "audio")]
    masters = pick_master(job, rows)
    if not masters:
        raise ValueError("Nothing to sync against: no audio recorder file and no camera with sound.")
    master_ids = sorted(r.fp for r in masters)
    stamp = {"masters": master_ids}

    # the master's own files, laid end to end by their recording time (or by name)
    times = [_created(r) for r in masters]
    if all(t is not None for t in times):
        zero = min(times)  # type: ignore[type-var]
        placed = sorted(((t - zero, r) for t, r in zip(times, masters)), key=lambda x: x[0])  # type: ignore[operator]
    else:
        placed, cursor = [], 0.0
        for r in sorted(masters, key=lambda r: str(r.path)):
            placed.append((cursor, r))
            cursor += r.info.duration + 1.0
    master_env: list[tuple[float, FileRow, np.ndarray]] = []
    for clock, r in placed:
        job.catalog.put(r.fp, "sync", {**stamp, "clock": round(clock, 3), "method": "master", "confidence": None, "drift": 0.0, "master": r.fp}, SYNC_VERSION)
        master_env.append((clock, r, envelope(load_audio(r.path))))

    stats = {"master_files": len(masters), "matched": 0, "by_clock": 0, "unplaced": 0, "cached": 0}
    master_set = set(master_ids)
    camera_shift: dict[str, list[float]] = {}
    pending: list[FileRow] = []
    for n, row in enumerate([r for r in rows if r.fp not in master_set], 1):
        old = job.catalog.get(row.fp, "sync", SYNC_VERSION)
        if old and not force and old.get("masters") == master_ids and old["method"] == "audio":
            stats["cached"] += 1
            created = _created(row)
            if created is not None:
                camera_shift.setdefault(row.camera, []).append(old["clock"] - created)
            continue
        if not row.info.has_audio:
            pending.append(row)
            continue
        env = envelope(load_audio(row.path))
        best: tuple[float, float, FileRow, float] | None = None  # confidence, offset in master file, master, master clock
        for clock, m, menv in master_env:
            lag, conf = locate(env, menv)
            if best is None or conf > best[0]:
                best = (conf, lag / ENV_RATE, m, clock)
        if best is None or best[0] < MIN_CONFIDENCE:
            pending.append(row)
            continue
        conf, offset, m, clock = best
        drift = 0.0
        first = _fine(row.path, m.path, min(2.0, row.info.duration / 4), offset, row.info.duration, m.info.duration)
        if first and first[1] >= MIN_CONFIDENCE:
            offset = first[0]
            if row.info.duration >= DRIFT_MIN_LENGTH:
                late_at = row.info.duration - FINE_WINDOW - 2.0
                last = _fine(row.path, m.path, late_at, offset, row.info.duration, m.info.duration)
                if last and last[1] >= MIN_CONFIDENCE:
                    drift = (last[0] - first[0]) / (late_at - min(2.0, row.info.duration / 4))
        log(f"[{n}] {row.path.name}: at {clock + offset:.2f}s on the master clock (confidence {conf:.0f})")
        job.catalog.put(row.fp, "sync", {**stamp, "clock": round(clock + offset, 4), "method": "audio", "confidence": round(conf, 1),
                                         "drift": round(drift, 7), "master": m.fp}, SYNC_VERSION)
        stats["matched"] += 1
        created = _created(row)
        if created is not None:
            camera_shift.setdefault(row.camera, []).append(clock + offset - created)

    for row in pending:  # no usable sound: trust the camera clock, corrected by its matched clips
        created = _created(row)
        shifts = camera_shift.get(row.camera)
        if created is None or not shifts:
            job.catalog.put(row.fp, "sync", {**stamp, "clock": None, "method": "none", "confidence": None, "drift": 0.0, "master": None}, SYNC_VERSION)
            stats["unplaced"] += 1
            continue
        job.catalog.put(row.fp, "sync", {**stamp, "clock": round(created + float(np.median(shifts)), 2), "method": "clock",
                                         "confidence": None, "drift": 0.0, "master": None}, SYNC_VERSION)
        stats["by_clock"] += 1
    return stats


def placement(job: Job, row: FileRow) -> dict | None:
    return job.catalog.get(row.fp, "sync", SYNC_VERSION)


def events(job: Job, gap: float = EVENT_GAP) -> list[dict]:
    """Clips grouped into events by gaps in time. Names set earlier are kept."""
    placed = []
    for row in job.catalog.files("video"):
        p = placement(job, row)
        if p and p["clock"] is not None:
            placed.append((p["clock"], p["clock"] + row.info.duration, row))
    placed.sort(key=lambda x: x[0])
    groups: list[dict] = []
    for start, end, row in placed:
        if groups and start - groups[-1]["end"] <= gap:
            g = groups[-1]
            g["end"] = max(g["end"], end)
        else:
            g = {"start": start, "end": end, "clips": [], "cameras": set()}
            groups.append(g)
        g["clips"].append(str(row.path))
        g["cameras"].add(row.camera or "?")
    saved = job.config.get("events") or []
    out = []
    for n, g in enumerate(groups, 1):
        name = next((e["name"] for e in saved if e.get("name") and e["start"] < g["end"] and g["start"] < e["end"]), "")
        out.append({"id": n, "name": name, "start": round(g["start"], 1), "end": round(g["end"], 1),
                    "clips": len(g["clips"]), "cameras": sorted(g["cameras"])})
    return out
