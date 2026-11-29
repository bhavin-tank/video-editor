"""One finished cut, many deliverables: other shapes, translated captions, subtitle files, cover frames."""

from __future__ import annotations

import math
from pathlib import Path

from . import captions as captions_mod
from .catalog import FileRow
from .edl import EDL
from .ff import ffmpeg
from .job import Job
from .pack import phrases
from .transcribe import get_transcript

SHAPES = {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080), "16:9": (1920, 1080)}


# ---------------------------------------------------------------- shapes

def shape_name(shape: str) -> str:
    return shape.replace(":", "x")


def reshape(edl: EDL, shape: str, mode: str | None = None) -> EDL:
    """The same cut in another shape. Cuts, sound and caption words do not change."""
    if shape not in SHAPES:
        raise ValueError(f"Unknown shape '{shape}'. Use one of: {', '.join(SHAPES)}")
    w, h = SHAPES[shape]
    data = edl.model_dump(by_alias=True, exclude_none=True)
    old_w, old_h = edl.output.width, edl.output.height
    import re

    # drop an earlier shape wherever it sits in the name: hindi_reel_1x1_en becomes hindi_reel_en_4x5, not ..._1x1_en_4x5
    base = re.sub(r"_(?:%s)(?=_|$)" % "|".join(re.escape(shape_name(o)) for o in SHAPES), "", edl.title) or edl.title
    data["title"] = f"{base}_{shape_name(shape)}"
    data["output"].update(width=w, height=h)
    if mode:
        for seg in data["segments"] + data.get("broll", []):
            seg.setdefault("reframe", {})["mode"] = mode
    # keep caption text the same size relative to the picture's area, not its height
    px = edl.captions.size * old_h * math.sqrt(w * h) / math.sqrt(old_w * old_h)
    data["captions"]["size"] = round(min(0.2, max(0.011, px / h)), 4)
    return EDL.model_validate(data)


def kept_share(src_w: int, src_h: int, w: int, h: int) -> float:
    """Share of the source picture that survives a fill crop to w x h."""
    a, b = src_w / src_h, w / h
    return min(a, b) / max(a, b)


def crop_report(job: Job, edl: EDL) -> list[str]:
    lines = []
    for sid, src in edl.sources.items():
        used = [s for s in edl.segments + edl.broll if s.source == sid]
        if not used:
            continue
        info = job.media(job.resolve_media(src.path)).info
        if info.kind == "audio" or not info.width:
            continue
        share = kept_share(info.width, info.height, edl.output.width, edl.output.height)
        modes = sorted({s.reframe.mode for s in used})
        lines.append(f"{sid}: {info.width}x{info.height}, fill keeps {share * 100:.0f}% of the picture (now: {', '.join(modes)})")
    return lines


# ---------------------------------------------------------------- translation

def _step(language: str) -> str:
    return f"translation:{language}"


def translation(job: Job, row: FileRow, language: str) -> list[dict]:
    return job.catalog.get(row.fp, _step(language)) or []


def save_translation(job: Job, row: FileRow, language: str, lines: list[dict]) -> int:
    """Store translated lines for a file. A new line replaces any saved line it overlaps."""
    new = [{"first": int(l["first"]), "last": int(l["last"]), "text": str(l["text"]).strip()} for l in lines if str(l.get("text", "")).strip()]
    for l in new:
        if l["last"] < l["first"]:
            raise ValueError(f"line {l['first']}-{l['last']} runs backwards")
    kept = [o for o in translation(job, row, language) if not any(o["first"] <= n["last"] and n["first"] <= o["last"] for n in new)]
    job.catalog.put(row.fp, _step(language), sorted(kept + new, key=lambda l: l["first"]))
    return len(new)


def translation_sheet(job: Job, language: str, edl: EDL | None, rows: list[FileRow]) -> dict:
    """Phrases to translate: those the cut keeps (or every phrase of the given files), with any saved text filled in."""
    wanted: dict[str, set[int]] | None = None
    if edl is not None:
        wanted = {}
        for w in captions_mod.timeline_words(job, edl):
            wanted.setdefault(w["fp"], set()).add(w["i"])
        rows = [job.media(job.resolve_media(s.path)) for s in edl.sources.values()]
    lines, seen = [], set()
    source_language = ""
    for row in rows:
        if row.fp in seen:
            continue
        seen.add(row.fp)
        t = get_transcript(job, row, edl.captions.language if edl else None)
        if not t or not t["words"]:
            continue
        source_language = source_language or t["language"]
        saved = translation(job, row, language)
        for ph in phrases(t["words"]):
            first, last = ph[0]["i"], ph[-1]["i"]
            if wanted is not None and not any(w["i"] in wanted.get(row.fp, ()) for w in ph):
                continue
            # a saved line counts only when it covers this phrase exactly; otherwise it is retranslated
            done = next((s["text"] for s in saved if s["first"] == first and s["last"] == last), "")
            lines.append({"file": str(row.path), "first": first, "last": last, "source": " ".join(w["w"] for w in ph), "text": done})
    return {"language": language, "from": source_language, "lines": lines}


def save_sheet(job: Job, sheet: dict) -> dict[str, int]:
    by_file: dict[str, list[dict]] = {}
    for line in sheet.get("lines", []):
        by_file.setdefault(line["file"], []).append(line)
    return {Path(f).name: save_translation(job, job.media(job.resolve_media(f)), sheet["language"], ls) for f, ls in by_file.items()}


# ---------------------------------------------------------------- subtitle file

def _srt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(job: Job, edl: EDL, max_words: int = 8) -> str:
    """Subtitles for the cut (translated when the EDL asks for a translation), for YouTube or a player."""
    words, _ = captions_mod.caption_words(job, edl)
    blocks = []
    for n, g in enumerate(captions_mod.groups(words, max_words), 1):
        blocks.append(f"{n}\n{_srt_time(g[0]['s'])} --> {_srt_time(g[-1]['e'])}\n{' '.join(w['w'] for w in g)}\n")
    return "\n".join(blocks)


# ---------------------------------------------------------------- cover frames

def _frame(job: Job, edl: EDL, at: float, out: Path, width: int, height: int) -> Path:
    from .render import Renderer, reframe_filter

    line = edl.timeline()
    seg, start, _ = next(((s, a, d) for s, a, d in line if a <= at < a + d), line[-1])
    for b in edl.broll:  # b-roll covers the main track where it plays
        if b.at <= at < b.at + b.duration:
            seg, start = b, b.at
    src, colour, _, kind, _ = Renderer(job, edl, "final", log=lambda _: None)._input(seg)
    pos = min(seg.out - 0.02, seg.in_ + max(0.0, at - start) * seg.speed)
    vf = ",".join([*colour, reframe_filter(seg.reframe, width, height), "setsar=1"])
    seek = [] if kind == "image" else ["-ss", f"{max(0.0, pos):.3f}"]
    ffmpeg(*seek, "-i", src, "-vf", vf, "-frames:v", "1", "-q:v", "2", out)
    return out


def cover(job: Job, edl: EDL, at: float, out: Path) -> Path:
    """A full-size still of the cut at a timeline time, from the original file, without captions."""
    if not 0 <= at < edl.total_duration:
        raise ValueError(f"{at}s is outside the video (0 to {edl.total_duration:.2f}s)")
    return _frame(job, edl, at, out, edl.output.width, edl.output.height)


def cover_sheet(job: Job, edl: EDL, out: Path, count: int = 12) -> tuple[Path, list[float]]:
    """A contact sheet of evenly spaced frames with their times, for choosing a cover."""
    count = max(2, count)
    total = edl.total_duration
    times = [round(total * (k + 0.5) / count, 2) for k in range(count)]
    h = 480
    w = int(h * edl.output.width / edl.output.height / 2) * 2
    work = job.path("cache", "covers")
    work.mkdir(parents=True, exist_ok=True)
    inputs, labels = [], []
    for k, t in enumerate(times):
        inputs += ["-i", str(_frame(job, edl, t, work / f"{out.stem}_{k:02d}.jpg", w, h))]
        labels.append(f"[{k}:v]drawtext=text='{t:.2f}s':x=8:y=8:fontsize=28:fontcolor=white:box=1:boxcolor=black@0.6[f{k}]")
    cols = min(count, 6 if w <= h else 4)
    layout = "|".join(f"{(k % cols) * (w + 4)}_{(k // cols) * (h + 4)}" for k in range(count))
    graph = ";".join(labels) + ";" + "".join(f"[f{k}]" for k in range(count)) + f"xstack=inputs={count}:layout={layout}:fill=black[out]"
    ffmpeg(*inputs, "-filter_complex", graph, "-map", "[out]", "-frames:v", "1", "-q:v", "3", out)
    for k in range(count):
        (work / f"{out.stem}_{k:02d}.jpg").unlink(missing_ok=True)
    return out, times
