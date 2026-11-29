"""Learn an editing style from a reference video, save it, reuse it, and check a render against it.

The numbers (pacing, cuts on the beat, transitions, format, colour, loudness) are
measured here. What needs eyes (caption design, framing, structure) is read by the
AI from the frames this module saves, and written into the same style file.
A style copies how a video is cut, never its footage or music.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .ff import ffmpeg, probe
from .job import REPO

STYLE_VERSION = 1
STYLES_DIR = REPO / "styles"
W, H = 64, 36
BEAT_TOLERANCE = 0.08


def _frames(video: Path, fps: float) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(video), "-an",
         "-vf", f"fps={fps:.4f},scale={W}:{H},format=rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout
    n = len(raw) // (W * H * 3)  # colour, not grey: a cut between two shots of equal brightness must still show
    return np.frombuffer(raw[: n * W * H * 3], dtype=np.uint8).reshape(n, H, W * 3).astype(np.float32)


def find_transitions(frames: np.ndarray, fps: float) -> list[dict]:
    """Hard cuts (one-frame jump) and gradual transitions (a change spread over several frames)."""
    if len(frames) < 3:
        return []
    d = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))  # d[i]: change from frame i to i+1
    pad = int(fps // 2)
    padded = np.pad(d, pad, mode="edge")
    local = np.array([np.median(padded[i: i + 2 * pad + 1]) for i in range(len(d))])
    out: list[dict] = []
    hard = np.zeros(len(d), dtype=bool)
    for i in np.where(d > np.maximum(10.0, 6 * local + 4))[0]:
        left = d[i - 1] if i > 0 else 0
        right = d[i + 1] if i + 1 < len(d) else 0
        if d[i] >= 2 * max(left, right) and not hard[max(0, i - int(fps * 0.2)): i].any():
            hard[i] = True
            out.append({"t": round((i + 1) / fps, 3), "type": "cut"})
    # gradual: several frames of raised change, between two calm stretches, ending on a different picture
    smooth = np.convolve(d, np.ones(3) / 3, mode="same")
    raised = smooth > max(2.0, 4 * float(np.median(d)) + 1.0)
    i = 0
    while i < len(raised):
        if not raised[i]:
            i += 1
            continue
        j = i
        while j < len(raised) and raised[j]:
            j += 1
        length = j - i
        if length >= max(4, int(fps * 0.15)) and not hard[max(0, i - 2): j + 2].any():
            a, b = max(0, i - 1), min(len(frames) - 1, j + 1)
            if np.abs(frames[b] - frames[a]).mean() > 18:
                kind = "fade" if min(frames[a].mean(), frames[b].mean(), frames[(a + b) // 2].mean()) < 22 else "dissolve"
                out.append({"t": round((i + j) / 2 / fps, 3), "type": kind, "duration": round(length / fps, 2)})
        i = j
    return sorted(out, key=lambda x: x["t"])


def _colour(video: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        stats = Path(tmp) / "s.txt"
        ffmpeg("-i", video, "-an", "-vf", f"fps=2,scale=320:-2,signalstats,metadata=print:file='{stats}'", "-f", "null", "-")
        text = stats.read_text()
    get = lambda key: [float(x) for x in re.findall(rf"signalstats\.{key}=([\d.]+)", text)] or [0.0]  # noqa: E731
    return {
        "brightness": round(float(np.mean(get("YAVG"))), 1),  # 16 black to 235 white
        "contrast": round(float(np.mean(np.array(get("YHIGH")) - np.array(get("YLOW")))), 1),
        "saturation": round(float(np.mean(get("SATAVG"))), 1),
        "warmth": round(float(np.mean(get("VAVG")) - np.mean(get("UAVG"))), 1),  # above 0 leans warm
    }


def _loudness(video: Path) -> float | None:
    proc = ffmpeg("-i", video, "-vn", "-af", "ebur128", "-f", "null", "-", loglevel="info")
    m = re.search(r"I:\s*(-?[\d.]+)\s*LUFS", proc.stderr[proc.stderr.rfind("Summary:"):])
    return float(m.group(1)) if m else None


def measure(video: Path) -> dict:
    info = probe(video)
    fps = min(info.fps or 30.0, 30.0)
    frames = _frames(video, fps)
    transitions = find_transitions(frames, fps)
    times = [0.0] + [t["t"] for t in transitions] + [info.duration]
    shots = np.diff(times)
    shots = shots[shots > 0.08]
    out: dict = {
        "duration": round(info.duration, 2), "width": info.width, "height": info.height,
        "aspect": f"{info.width}:{info.height}", "fps": round(info.fps, 2),
        "cuts": len(transitions), "cuts_per_minute": round(len(transitions) / max(info.duration, 1) * 60, 1),
        "shot_length": {"median": round(float(np.median(shots)), 2), "mean": round(float(shots.mean()), 2),
                        "short": round(float(np.percentile(shots, 10)), 2), "long": round(float(np.percentile(shots, 90)), 2)},
        "transition_types": {k: sum(t["type"] == k for t in transitions) for k in ("cut", "dissolve", "fade")},
        "transitions": transitions,
        "colour": _colour(video),
    }
    thirds = np.array_split(np.arange(len(shots)), 3) if len(shots) >= 3 else []
    out["pacing"] = [round(float(shots[i].mean()), 2) for i in thirds if len(i)]  # average shot length: start, middle, end
    out["hook_shots"] = [round(float(s), 2) for s in shots[: min(4, len(shots))]]
    if info.has_audio:
        from .beats import analyse_song
        from .transcribe import speech_regions

        out["loudness_lufs"] = _loudness(video)
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "a.wav"
            ffmpeg("-i", video, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav)
            song = analyse_song(wav)
            speech = sum(e - s for s, e in speech_regions(wav, info.duration))
        beats = np.array(song["beats"])
        cut_times = [t["t"] for t in transitions if t["type"] == "cut"]
        on_beat = float(np.mean([np.abs(beats - c).min() <= BEAT_TOLERANCE for c in cut_times])) if len(beats) and cut_times else 0.0
        interval = float(np.median(np.diff(beats))) if len(beats) > 1 else 0.0
        out["music"] = {"tempo": song["tempo"], "cuts_on_beat": round(on_beat, 2),
                        "beats_per_shot": round(out["shot_length"]["median"] / interval, 1) if interval else None,
                        "energy": song["energy"]}
        out["speech_share"] = round(min(1.0, speech / max(info.duration, 0.1)), 2)
    return out


def save_frames(video: Path, measured: dict, out_dir: Path) -> dict[str, str]:
    """Images for the AI to read the look: the opening, one frame per shot, and transitions frame by frame."""
    out_dir.mkdir(parents=True, exist_ok=True)
    made: dict[str, str] = {}
    hook = out_dir / "hook.jpg"
    ffmpeg("-i", video, "-t", "3", "-vf", "fps=4,scale=-2:480,tile=6x2:padding=4", "-frames:v", "1", "-q:v", "3", hook)
    made["hook"] = str(hook)
    times = [0.0] + [t["t"] for t in measured["transitions"]] + [measured["duration"]]
    mids = [(a + b) / 2 for a, b in zip(times, times[1:]) if b - a > 0.1][:24]
    fps = measured["fps"] or 30
    expr = "+".join(f"eq(n\\,{round(m * fps)})" for m in mids)
    shots = out_dir / "shots.jpg"
    cols = min(6, len(mids))
    ffmpeg("-i", video, "-vf", f"select='{expr}',scale=-2:400,tile={cols}x{-(-len(mids) // cols)}:padding=4",
           "-frames:v", "1", "-fps_mode", "vfr", "-q:v", "3", shots)
    made["shots"] = str(shots)
    picks = [t for t in measured["transitions"] if t["type"] != "cut"][:2] + [t for t in measured["transitions"] if t["type"] == "cut"][:2]
    for n, t in enumerate(picks, 1):
        strip = out_dir / f"transition_{n}_{t['type']}.jpg"
        start = max(0.0, t["t"] - 4 / fps - t.get("duration", 0) / 2)
        ffmpeg("-ss", f"{start:.3f}", "-i", video, "-vf", "scale=-2:300,tile=10x1:padding=2", "-frames:v", "1", "-q:v", "3", strip)
        made[f"transition_{n}"] = str(strip)
    return made


def styles_root() -> Path:
    return Path(os.environ.get("VX_STYLES_DIR") or STYLES_DIR)


def style_dir(name: str) -> Path:
    return styles_root() / re.sub(r"[^\w-]+", "-", name.strip().lower()).strip("-")


def learn(video: Path, name: str) -> tuple[Path, dict]:
    """Measure a reference and save the style. An existing style keeps its hand-written 'look' section."""
    folder = style_dir(name)
    folder.mkdir(parents=True, exist_ok=True)
    measured = measure(video)
    frames = save_frames(video, measured, folder / "frames")
    path = folder / "style.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    data = {"version": STYLE_VERSION, "name": folder.name, "reference": video.name, "measured": measured,
            "frames": {k: str(Path(v).relative_to(folder)) for k, v in frames.items()},
            "look": old.get("look", {})}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return path, data


def load(name: str) -> dict:
    path = style_dir(name) / "style.json"
    if not path.exists():
        known = ", ".join(sorted(p.name for p in styles_root().glob("*") if (p / "style.json").exists())) or "none yet"
        raise FileNotFoundError(f"No style '{name}'. Saved styles: {known}")
    return json.loads(path.read_text())


def set_look(name: str, look: dict) -> Path:
    path = style_dir(name) / "style.json"
    data = load(name)
    data["look"] = {**data.get("look", {}), **look}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return path


def defaults(name: str) -> dict:
    """What a new edit in this style should start from."""
    s = load(name)
    m, look = s["measured"], s.get("look", {})
    out = {"width": m["width"], "height": m["height"], "fps": min(60, round(m["fps"])) or 30,
           "shot_length": m["shot_length"]["median"], "loudness": m.get("loudness_lufs")}
    music = m.get("music") or {}
    if music.get("beats_per_shot"):
        pace = m.get("pacing") or []
        base = max(1, round(music["beats_per_shot"]))
        slow = max(base, round(base * (max(pace) / m["shot_length"]["median"]))) if pace else base * 2
        out["beats"] = {"loud": base, "quiet": min(slow, base * 4)}
    if look.get("captions"):
        out["captions"] = look["captions"]
    if look.get("structure"):
        out["structure"] = look["structure"]
    return out


def match(video: Path, name: str) -> dict:
    """Compare a rendered video's numbers with the style it was meant to follow."""
    want, got = load(name)["measured"], measure(video)
    rows = []

    def row(label: str, a, b, tolerance: float, relative: bool = True) -> None:
        if a is None or b is None:
            return
        gap = abs(b - a) / max(abs(a), 1e-6) if relative else abs(b - a)
        rows.append({"what": label, "style": a, "render": b, "ok": bool(gap <= tolerance)})

    row("cuts per minute", want["cuts_per_minute"], got["cuts_per_minute"], 0.25)
    row("median shot length (s)", want["shot_length"]["median"], got["shot_length"]["median"], 0.25)
    row("aspect (width / height)", round(want["width"] / want["height"], 3), round(got["width"] / got["height"], 3), 0.02)
    if want.get("music") and got.get("music"):
        row("cuts on the beat (share)", want["music"]["cuts_on_beat"], got["music"]["cuts_on_beat"], 0.2, relative=False)
    row("loudness (LUFS)", want.get("loudness_lufs"), got.get("loudness_lufs"), 2.0, relative=False)
    row("brightness", want["colour"]["brightness"], got["colour"]["brightness"], 0.2)
    row("saturation", want["colour"]["saturation"], got["colour"]["saturation"], 0.35)
    soft_want = want["transition_types"]["dissolve"] + want["transition_types"]["fade"]
    soft_got = got["transition_types"]["dissolve"] + got["transition_types"]["fade"]
    row("soft transitions (share of all)", round(soft_want / max(1, want["cuts"]), 2), round(soft_got / max(1, got["cuts"]), 2), 0.2, relative=False)
    return {"style": name, "video": str(video), "matches": sum(r["ok"] for r in rows), "of": len(rows), "rows": rows}
