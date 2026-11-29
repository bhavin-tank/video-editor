"""From raw measurements to usable shots, and the footage log the editor reads.

A shot is a stretch of one clip that is sharp, steady and well exposed. Shaky,
blurred or dark stretches are left out and are never shown to the AI.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np

from .catalog import FileRow
from .job import Job

MIN_SHOT = 1.2  # seconds
MERGE_GAP = 0.4  # bad stretches shorter than this do not split a shot
DEFAULTS = {
    "blur_factor": 1.6,  # blurry = this many times the job's typical blur value
    "blur_floor": 4.0,  # never call a frame blurry below this raw value
    "dark": 32.0,  # mean brightness (16 = black, 235 = white)
    "bright": 222.0,
    "shake": 0.035,  # change in camera shift between samples, share of frame width
    "cut": 0.5,  # a jump this large between samples is treated as a scene change
}


@dataclass
class Shot:
    id: str
    file: str
    fp: str
    start: float
    end: float
    sharp: float  # 0..1, higher is sharper
    steady: float  # 0..1, higher is steadier
    motion: float  # average camera movement
    luma: float
    loud: float | None = None  # loudest half second, dB above the clip's usual level
    faces: int = 0
    face_x: float | None = None
    face_y: float | None = None
    face_size: float | None = None
    face_quality: float | None = None
    score: float = 0.0
    camera: str = ""
    clock: float | None = None  # start on the job's master clock, once synced
    label: dict = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.end - self.start


def thresholds(job: Job) -> dict:
    th = {**DEFAULTS, **(job.config.get("thresholds") or {})}
    blurs: list[float] = []
    for row in job.catalog.files("video"):
        m = job.catalog.get(row.fp, "metrics")
        if m and m.get("video"):
            blurs += m["video"]["blur"]
    typical = float(np.median(blurs)) if blurs else th["blur_floor"]
    th["blur_max"] = max(th["blur_floor"], typical * th["blur_factor"])
    th["blur_typical"] = typical
    return th


def _runs(ok: np.ndarray, t: np.ndarray, step: float) -> list[tuple[int, int]]:
    """Index ranges where ok is true, ignoring short bad gaps, dropping short runs."""
    runs: list[list[int]] = []
    for i, good in enumerate(ok):
        if not good:
            continue
        if runs and t[i] - t[runs[-1][1]] <= MERGE_GAP + step:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return [(a, b) for a, b in runs if t[b] - t[a] + step >= MIN_SHOT]


def file_shots(job: Job, row: FileRow, th: dict) -> tuple[list[Shot], dict[str, float]]:
    """Usable shots of one clip, plus how many seconds were rejected and why."""
    m = job.catalog.get(row.fp, "metrics")
    if not m or not m.get("video") or not m["video"]["t"]:
        return [], {}
    v = m["video"]
    t, blur, luma = np.array(v["t"]), np.array(v["blur"]), np.array(v["luma"])
    shift = np.stack([v["dx"], v["dy"]], axis=1)
    step = 1 / v["fps"]
    speed = np.linalg.norm(shift, axis=1)
    jerk = np.linalg.norm(np.vstack([np.zeros((1, 2)), np.diff(shift, axis=0)]), axis=1)
    cut = speed > th["cut"]
    jerk = np.where(cut | np.roll(cut, 1), 0, jerk)
    shaky = np.convolve(jerk, np.ones(5) / 5, mode="same") > th["shake"]
    blurry = blur > th["blur_max"]
    dark, bright = luma < th["dark"], luma > th["bright"]
    ok = ~(blurry | shaky | dark | bright | cut)
    rejected = {name: round(float(mask.sum() * step), 1)
                for name, mask in (("blurry", blurry), ("shaky", shaky), ("dark", dark), ("overexposed", bright)) if mask.any()}

    audio = m.get("audio") or {}
    db = np.array(audio.get("db") or [])
    face_data = job.catalog.get(row.fp, "faces") or {"samples": []}
    labels = job.catalog.get(row.fp, "labels") or {}
    placed = job.catalog.get(row.fp, "sync")

    shots: list[Shot] = []
    for n, (a, b) in enumerate(_runs(ok, t, step), 1):
        start, end = float(t[a]), min(float(t[b]) + step, row.info.duration)
        sl = slice(a, b + 1)
        sharp = float(np.clip(1 - (blur[sl].mean() - th["blur_typical"]) / (th["blur_max"] - th["blur_typical"] + 1e-6), 0, 1))
        steady = float(np.clip(1 - jerk[sl].mean() / th["shake"], 0, 1))
        shot = Shot(id=f"{row.fp[:6]}-{n}", file=str(row.path), fp=row.fp, start=round(start, 2), end=round(end, 2),
                    sharp=round(sharp, 2), steady=round(steady, 2), motion=round(float(speed[sl].mean()), 3),
                    luma=round(float(luma[sl].mean()), 1), camera=row.camera)
        if len(db):
            w = audio["window"]
            part = db[int(start / w): max(int(start / w) + 1, int(end / w))]
            if len(part):
                shot.loud = round(float(part.max() - np.median(db)), 1)
        seen = [s for s in face_data["samples"] if start <= s["t"] <= end]
        if seen:
            main = [s["faces"][0] for s in seen]
            shot.faces = max(len(s["faces"]) for s in seen)
            shot.face_x = round(float(np.median([f["x"] for f in main])), 2)
            shot.face_y = round(float(np.median([f["y"] for f in main])), 2)
            shot.face_size = round(float(np.median([f["size"] for f in main])), 2)
            quals = [f["quality"] for f in main if f["quality"] is not None]
            shot.face_quality = round(float(np.mean(quals)), 2) if quals else None
        face_bonus = 0.15 * (shot.face_quality or 0.5) if shot.faces else 0
        shot.score = round(min(1.0, 0.5 * sharp + 0.35 * steady + face_bonus + 0.15 * min(1, shot.duration / 4)), 2)
        shot.label = labels.get(shot.id, {})
        if placed and placed.get("clock") is not None:
            shot.clock = round(placed["clock"] + shot.start * (1 + placed.get("drift", 0.0)), 2)
        shots.append(shot)
    return shots, rejected


def all_shots(job: Job) -> tuple[list[Shot], dict[str, dict]]:
    th = thresholds(job)
    shots: list[Shot] = []
    rejects: dict[str, dict] = {}
    for row in job.catalog.files("video"):
        found, rejected = file_shots(job, row, th)
        shots += found
        if rejected:
            rejects[str(row.path)] = rejected
    return shots, rejects


def find(job: Job, shot_id: str) -> Shot:
    shots, _ = all_shots(job)
    for s in shots:
        if s.id == shot_id:
            return s
    raise KeyError(f"No shot '{shot_id}'. List them with: vx shots")


def set_labels(job: Job, labels: dict[str, dict]) -> int:
    """Save the editor's description of shots, so they are never looked at twice."""
    by_fp: dict[str, dict] = {}
    known = {s.id: s.fp for s in all_shots(job)[0]}
    for shot_id, label in labels.items():
        if shot_id in known:
            by_fp.setdefault(known[shot_id], {})[shot_id] = label
    for fp, new in by_fp.items():
        merged = {**(job.catalog.get(fp, "labels") or {}), **new}
        job.catalog.put(fp, "labels", merged)
    return sum(len(v) for v in by_fp.values())


def footage_log(job: Job) -> str:
    """One line per usable shot: what the editor reads instead of watching footage."""
    shots, rejects = all_shots(job)
    lines = ["# Footage log", "",
             "Each line: `id  [start-end] dur  score  sharp/steady  faces  loud  | label`. Times are seconds in the source file.",
             f"{len(shots)} usable shots, {sum(s.duration for s in shots) / 60:.1f} min.", ""]
    current = None
    for s in shots:
        if s.file != current:
            current = s.file
            lines += ["", f"## {s.file}" + (f"  (camera {s.camera})" if s.camera else "")]
            if s.file in rejects:
                lines.append("rejected: " + ", ".join(f"{k} {v}s" for k, v in rejects[s.file].items()))
        face = f"faces {s.faces} at x={s.face_x} size={s.face_size}" if s.faces else "no faces"
        loud = f"loud +{s.loud}dB" if s.loud is not None and s.loud >= 8 else ""
        label = "; ".join(f"{k}: {v}" for k, v in s.label.items()) if s.label else "UNLABELLED"
        clock = f"clock {s.clock:.1f}  " if s.clock is not None else ""
        lines.append(f"{s.id}  {clock}[{s.start:.1f}-{s.end:.1f}] {s.duration:.1f}s  {s.score:.2f}  {s.sharp:.2f}/{s.steady:.2f}  {face}  {loud} | {label}")
    unusable = [f for f in rejects if not any(s.file == f for s in shots)]
    if unusable:
        lines += ["", "## Clips with no usable shot"] + [f"- {f}: " + ", ".join(f"{k} {v}s" for k, v in rejects[f].items()) for f in unusable]
    return "\n".join(lines) + "\n"


def as_dict(shot: Shot) -> dict:
    return asdict(shot)
