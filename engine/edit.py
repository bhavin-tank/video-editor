"""Small changes to a saved cut, made by hand in the UI: trim a clip, move it, remove it, set its dissolve.

Every change is checked against the real files before it is saved, and the cut as it
was is kept in `edl/history/<name>/`, so each step can be undone. Things placed on the
timeline after the changed clip (b-roll, graphics, markers, music that starts later)
move with it, the way they would in an editing program with ripple editing on.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from .edl import EDL, check
from .job import Job
from .transcribe import get_transcript

WORD_EDGE = 0.03  # seconds kept outside a word when a trim is moved off it
KEEP_HISTORY = 30


def _path(job: Job, name: str) -> Path:
    path = job.path("edl", f"{Path(name).stem}.json")
    if not path.exists():
        raise ValueError(f"No edit named '{name}' in this job.")
    return path


def _history(job: Job, name: str) -> Path:
    return job.path("edl", "history", Path(name).stem)


def history_count(job: Job, name: str) -> int:
    folder = _history(job, name)
    return len(list(folder.glob("*.json"))) if folder.is_dir() else 0


def _off_words(job: Job, edl: EDL, source: str, at: float, notes: list[str], what: str) -> float:
    """Move a cut point that falls inside a spoken word to that word's nearer edge."""
    try:
        row = job.media(job.resolve_media(edl.sources[source].path))
        t = get_transcript(job, row, edl.captions.language)
    except Exception:
        return at
    for w in (t or {}).get("words", []):
        if w["s"] + 0.02 < at < w["e"] - 0.02:
            moved = max(0.0, w["s"] - WORD_EDGE) if at - w["s"] <= w["e"] - at else w["e"] + WORD_EDGE
            notes.append(f"{what} moved from {at:.2f}s to {moved:.2f}s so it does not cut inside the word '{w['w']}'")
            return round(moved, 3)
    return at


def apply(job: Job, name: str, op: dict) -> dict:
    """One change: {"do": "trim" | "move" | "remove" | "set", "id": clip id, ...}. Returns what was done; raises if the result would not render."""
    path = _path(job, name)
    edl = EDL.load(path)
    data = edl.model_dump(by_alias=True, exclude_none=True)
    segs = data["segments"]
    index = next((i for i, s in enumerate(segs) if s["id"] == op.get("id")), None)
    if index is None:
        raise ValueError(f"No clip '{op.get('id')}' on the main track of this edit.")
    seg = segs[index]
    timeline = edl.timeline()
    start, old_length = timeline[index][1], timeline[index][2]
    notes: list[str] = []
    do = op.get("do")
    ripple_from: float | None = None  # things at or after this timeline time move by the change in length

    if do == "trim":
        new_in = float(op["in"]) if op.get("in") is not None else seg["in"]
        new_out = float(op["out"]) if op.get("out") is not None else seg["out"]
        if op.get("in") is not None:
            new_in = _off_words(job, edl, seg["source"], max(0.0, new_in), notes, "the start")
        if op.get("out") is not None:
            new_out = _off_words(job, edl, seg["source"], new_out, notes, "the end")
        if new_out - new_in < 0.1:
            raise ValueError("A clip must stay at least a tenth of a second long. Remove it instead.")
        seg["in"], seg["out"] = round(new_in, 3), round(new_out, 3)
        ripple_from = start + old_length
    elif do == "remove":
        if len(segs) == 1:
            raise ValueError("This is the only clip of the edit; it cannot be removed.")
        segs.pop(index)
        if index < len(segs) and index == 0:
            segs[0].pop("dissolve", None)  # the new first clip has nothing to dissolve from
        for key in ("broll", "overlays"):  # things that sat over the removed clip go with it
            kept = []
            for item in data.get(key, []):
                if start - 1e-6 <= item["at"] < start + old_length - 1e-6:
                    notes.append(f"removed {'b-roll' if key == 'broll' else 'graphic'} '{item['id']}' that sat over this clip")
                else:
                    kept.append(item)
            data[key] = kept
        ripple_from = start + old_length
    elif do == "move":
        to = index + int(op.get("by", 0))
        if not 0 <= to < len(segs) or to == index:
            raise ValueError("The clip is already at that end of the edit.")
        segs.insert(to, segs.pop(index))
        segs[0].pop("dissolve", None)
        if data.get("broll") or data.get("overlays"):
            notes.append("b-roll and graphics kept their times; check they still sit over the right clips")
    elif do == "set":
        allowed = {"dissolve", "mute", "volume", "fade_in", "fade_out", "note", "chapter"}
        changes = {k: v for k, v in op.items() if k not in ("do", "id")}
        extra = sorted(set(changes) - allowed)
        if extra or not changes:
            raise ValueError(f"Only these can be set here: {', '.join(sorted(allowed))}.")
        for k, v in changes.items():
            if v in (None, "", 0, False) and k in ("dissolve", "note", "chapter", "fade_in", "fade_out", "mute"):
                seg.pop(k, None)
            else:
                seg[k] = v
    else:
        raise ValueError("Unknown change. Use trim, move, remove or set.")

    new = EDL.model_validate({**data, "segments": segs})
    delta = new.total_duration - edl.total_duration
    if ripple_from is not None and abs(delta) > 1e-6:
        moved = new.model_dump(by_alias=True, exclude_none=True)
        count = 0
        for key in ("broll", "overlays", "markers", "music"):
            for item in moved.get(key, []):
                if item.get("at", 0) >= ripple_from - 1e-6 and (key != "music" or item.get("at", 0) > 0):
                    item["at"] = round(max(0.0, item["at"] + delta), 3)
                    count += 1
        if count:
            notes.append(f"{count} later item{'s' if count > 1 else ''} (b-roll, graphics, markers or music) moved {abs(delta):.2f}s {'earlier' if delta < 0 else 'later'}")
        new = EDL.model_validate(moved)
    problems = check(new, job.resolve_media, lambda p: job.media(p).info)
    if problems:
        raise ValueError("That change would break the edit: " + "; ".join(problems[:3]))

    folder = _history(job, name)
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, folder / f"{time.time_ns()}.json")
    for old in sorted(folder.glob("*.json"))[:-KEEP_HISTORY]:
        old.unlink()
    new.save(path)
    return {"duration": round(new.total_duration, 3), "change": round(delta, 3), "notes": notes, "undo": history_count(job, name)}


def undo(job: Job, name: str) -> dict:
    """Put back the cut as it was before the last change made here."""
    path = _path(job, name)
    folder = _history(job, name)
    saved = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if not saved:
        raise ValueError("Nothing to undo: no change has been made to this edit by hand.")
    last = saved[-1]
    EDL.load(last)  # never restore a file that does not parse
    shutil.copyfile(last, path)
    last.unlink()
    return {"duration": round(EDL.load(path).total_duration, 3), "undo": len(saved) - 1}
