"""Check a rendered video against its EDL. Measure; do not assume."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .edl import EDL
from .ff import ffmpeg, probe

MAX_CUTS_ON_SHEET = 40


def loudness(video: Path) -> dict:
    proc = ffmpeg("-i", video, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-", loglevel="info")
    tail = proc.stderr[proc.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s*(-?[\d.]+|-inf)\s*LUFS", tail)
    peak = re.search(r"Peak:\s*(-?[\d.]+|-inf)\s*dBFS", tail)
    num = lambda m: None if not m or m.group(1) == "-inf" else float(m.group(1))  # noqa: E731
    return {"integrated_lufs": num(i), "true_peak_dbfs": num(peak)}


def gaps(video: Path) -> dict:
    proc = ffmpeg(
        "-i", video, "-vf", "blackdetect=d=0.4:pix_th=0.10", "-af", "silencedetect=noise=-50dB:d=2",
        "-f", "null", "-", loglevel="info",
    )
    black = [{"start": float(a), "end": float(b)} for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", proc.stderr)]
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", proc.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", proc.stderr)]
    silent = [{"start": s, "end": ends[i] if i < len(ends) else None} for i, s in enumerate(starts)]
    return {"black": black, "silent": silent}


def cut_sheet(video: Path, cuts: list[float], fps: float, out: Path) -> Path | None:
    """Contact sheet: the last frame before and first frame after each cut, side by side."""
    cuts = cuts[:MAX_CUTS_ON_SHEET]
    if not cuts:
        return None
    frames: list[int] = []
    for c in cuts:
        n = round(c * fps)
        frames += [max(0, n - 1), n]
    expr = "+".join(f"eq(n\\,{n})" for n in frames)
    rows = math.ceil(len(frames) / 4)
    ffmpeg("-i", video, "-vf", f"select='{expr}',scale=-2:240,tile=4x{rows}:padding=4:margin=4", "-frames:v", "1", "-fps_mode", "vfr", out)
    return out


def verify(video: Path, edl: EDL, tolerance: float = 0.1) -> dict:
    info = probe(video)
    expected = edl.total_duration
    cuts = [start for _, start, _ in edl.timeline()][1:]
    sheet = cut_sheet(video, cuts, info.fps or edl.output.fps, video.with_suffix(".cuts.jpg"))
    loud = loudness(video)
    gap = gaps(video)
    problems: list[str] = []
    if abs(info.duration - expected) > tolerance:
        problems.append(f"duration {info.duration:.2f}s differs from the EDL ({expected:.2f}s)")
    has_sound = any(not s.mute for s in edl.segments) or bool(edl.music)
    lufs = loud["integrated_lufs"]
    if has_sound and lufs is not None and abs(lufs - edl.output.loudness) > 2.0:
        problems.append(f"loudness {lufs} LUFS is off target ({edl.output.loudness})")
    if loud["true_peak_dbfs"] is not None and loud["true_peak_dbfs"] > -0.5:
        problems.append(f"audio peak {loud['true_peak_dbfs']} dBFS is too hot")
    for b in gap["black"]:
        problems.append(f"black frames {b['start']:.2f}-{b['end']:.2f}s")
    report = {
        "video": str(video), "ok": not problems, "problems": problems,
        "duration": round(info.duration, 3), "expected_duration": round(expected, 3),
        "size": [info.width, info.height], "fps": round(info.fps, 3),
        "cuts": [round(c, 3) for c in cuts], "cut_sheet": str(sheet) if sheet else None,
        **loud, **gap,
    }
    video.with_suffix(".verify.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
