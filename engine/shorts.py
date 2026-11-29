"""Long recording to short clips.

The editor reads the transcript pack and picks moments as word-index ranges.
This module turns each pick into its own EDL: cut on word edges, pauses
removed, captions on. It also reports what it measured about each clip, so
the editor can fix a pick that starts or ends in the middle of a sentence.
"""

from __future__ import annotations

import re

from .catalog import FileRow
from .edl import EDL
from .job import Job
from .transcribe import get_transcript

PAD = 0.08  # seconds kept around a spoken stretch
SENTENCE_GAP = 0.7  # a pause this long also ends a sentence
_END = ".?!।"


def slug(text: str) -> str:
    """File-safe name in plain Latin letters; Indic vowel signs are not word characters and would break a name apart."""
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()[:40] or "clip"


def _starts_sentence(words: list[dict], k: int) -> bool:
    return k == 0 or words[k - 1]["w"][-1:] in _END or words[k]["s"] - words[k - 1]["e"] >= SENTENCE_GAP


def _ends_sentence(words: list[dict], k: int) -> bool:
    return k == len(words) - 1 or words[k]["w"][-1:] in _END or words[k + 1]["s"] - words[k]["e"] >= SENTENCE_GAP


def span_segments(words: list[dict], first: int, last: int, duration: float, max_gap: float) -> list[tuple[float, float, str]]:
    """(in, out, text) for the words numbered first..last, split wherever a pause is longer than max_gap.

    Edges never reach into a neighbouring word that the pick left out.
    """
    pos = [k for k, w in enumerate(words) if first <= w["i"] <= last]
    if not pos:
        return []
    runs: list[list[int]] = [[pos[0]]]
    for k in pos[1:]:
        if words[k]["s"] - words[runs[-1][-1]]["e"] > max_gap:
            runs.append([])
        runs[-1].append(k)
    out = []
    for run in runs:
        a, b = run[0], run[-1]
        start = max(0.0, words[a]["s"] - PAD)
        end = min(duration, words[b]["e"] + PAD)
        if a > 0:
            start = max(start, min(words[a - 1]["e"], words[a]["s"]))
        if b < len(words) - 1:
            end = min(end, max(words[b + 1]["s"], words[b]["e"]))
        out.append((round(start, 3), round(end, 3), " ".join(words[k]["w"] for k in run)))
    return out


def build(job: Job, row: FileRow, clip: dict, title: str, width: int, height: int, fps: float,
          captions: dict | None = None, max_gap: float = 0.45, shortest: float = 15, longest: float = 60) -> tuple[EDL, list[str]]:
    """One clip's EDL and notes about anything the editor should look at again."""
    t = get_transcript(job, row)
    if not t or not t["words"]:
        raise ValueError(f"{row.path.name} has no transcript. Run: vx transcribe")
    words = t["words"]
    index = {w["i"]: k for k, w in enumerate(words)}
    segments, notes = [], []
    spans = clip.get("spans") or []
    if not spans:
        raise ValueError(f"clip '{title}': no spans")
    for n, (first, last) in enumerate(spans, 1):
        if last < first:
            raise ValueError(f"clip '{title}': span {first}-{last} runs backwards")
        parts = span_segments(words, first, last, row.info.duration, max_gap)
        if not parts:
            raise ValueError(f"clip '{title}': no words numbered {first} to {last} in {row.path.name}")
        for m, (start, end, text) in enumerate(parts, 1):
            seg = {"id": f"s{n}_{m}", "source": "src", "in": start, "out": end, "note": text[:120]}
            if clip.get("reframe"):
                seg["reframe"] = clip["reframe"]
            segments.append(seg)
        kept = [k for k, w in enumerate(words) if first <= w["i"] <= last]
        if not _starts_sentence(words, kept[0]):
            notes.append(f"span {n} starts mid-sentence at #{words[kept[0]]['i']} ('{words[kept[0]]['w']}')")
        if not _ends_sentence(words, kept[-1]):
            notes.append(f"span {n} ends mid-sentence at #{words[kept[-1]]['i']} ('{words[kept[-1]]['w']}')")
    segments[0]["chapter"] = clip.get("title") or title
    edl = EDL.model_validate({
        "title": title, "output": {"width": width, "height": height, "fps": fps},
        "sources": {"src": {"path": str(row.path), "fingerprint": row.fp}},
        "segments": segments, "captions": {"enabled": True, **(captions or {})},
    })
    total = edl.total_duration
    if total < shortest:
        notes.append(f"{total:.1f}s is shorter than {shortest:.0f}s")
    if total > longest:
        notes.append(f"{total:.1f}s is longer than {longest:.0f}s")
    return edl, notes


def build_all(job: Job, spec: dict) -> list[dict]:
    """Write one EDL per picked clip, best score first, and the index `edl/shorts.json`."""
    clips = sorted(spec.get("clips") or [], key=lambda c: -float(c.get("score", 0)))
    if not clips:
        raise ValueError("The picks file has no clips.")
    out = []
    for rank, clip in enumerate(clips, 1):
        file = clip.get("file") or spec.get("source")
        if not file:
            raise ValueError("Each clip needs a 'file', or the picks file a 'source'.")
        row = job.media(job.resolve_media(file))
        title = f"short_{rank:02d}_{slug(clip.get('title') or 'clip')}"
        edl, notes = build(
            job, row, clip, title, spec.get("width", 1080), spec.get("height", 1920), spec.get("fps", 30),
            spec.get("captions"), spec.get("max_gap", 0.45), spec.get("min", 15), spec.get("max", 60))
        path = job.path("edl", f"{title}.json")
        edl.save(path)
        out.append({"rank": rank, "title": clip.get("title") or title, "edl": path.name, "duration": round(edl.total_duration, 2),
                    "segments": len(edl.segments), "score": clip.get("score"), "why": clip.get("why", ""),
                    "opens_with": edl.segments[0].note or "", "notes": notes})
    import json

    job.path("edl", "shorts.json").write_text(json.dumps({"clips": out}, indent=2, ensure_ascii=False) + "\n")
    return out
