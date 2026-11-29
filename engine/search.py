"""Find footage across every job: by what a shot shows (its label), by what was said, or by file name.

Only saved findings are read (shot labels, transcripts, the file list). Nothing is analysed,
so a job that has not been logged or transcribed is found by file name only.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import pack as pack_mod
from . import shots as shots_mod
from . import transcribe as transcribe_mod
from .job import Job, drive_problem, media_root


def _terms(query: str) -> list[str]:
    return [t for t in re.split(r"[\s,;]+", query.lower().strip()) if t]


def _score(terms: list[str], text: str) -> float:
    """Share of the query's words found in the text; a whole-word match counts more than part of a word."""
    low = text.lower()
    words = set(re.split(r"[^\w]+", low))
    return sum(1.0 if t in words else 0.6 if t in low else 0.0 for t in terms) / len(terms)


def search(query: str, client: str | None = None, limit: int = 60, kinds: tuple[str, ...] = ("shot", "speech", "file")) -> dict:
    from .api import _job_dirs

    terms = _terms(query)
    if not terms:
        raise ValueError("Type what to look for: a moment, a person, a word that was said, or a file name.")
    if drive_problem():
        raise FileNotFoundError(drive_problem())
    root = media_root()
    hits: list[dict] = []
    searched, skipped = 0, []
    for folder in _job_dirs(root):
        ref = str(folder.relative_to(root))
        if client and ref.split("/")[0].lower() != client.lower():
            continue
        searched += 1
        try:
            job = Job(folder)
            rows = job.catalog.files()
            if "shot" in kinds and job.catalog.summary().get("metrics"):
                for s in shots_mod.all_shots(job)[0]:
                    if not s.label:
                        continue
                    text = "; ".join(f"{k}: {v}" for k, v in s.label.items())
                    score = _score(terms, text + " " + s.camera)
                    if all(t in (text + " " + s.camera).lower() for t in terms):  # every word of the query must be there
                        hits.append({"kind": "shot", "job": ref, "file": s.file, "name": Path(s.file).name, "start": round(s.start, 2), "end": round(s.end, 2),
                                     "text": text, "shot": s.id, "quality": round(s.score, 2), "score": score + s.score / 10})
            for r in rows:
                if "file" in kinds and all(t in (r.path.stem + " " + r.camera).lower() for t in terms):
                    hits.append({"kind": "file", "job": ref, "file": str(r.path), "name": r.path.name, "start": 0.0, "end": round(r.info.duration, 2),
                                 "text": f"{r.kind}, {r.camera or 'no camera name'}", "score": 0.9})
                if "speech" in kinds and r.kind in ("video", "audio"):
                    t = transcribe_mod.get_transcript(job, r)
                    for phrase in pack_mod.phrases(t["words"]) if t and t["words"] else []:
                        text = " ".join(w["w"] for w in phrase)
                        if all(term in text.lower() for term in terms):
                            hits.append({"kind": "speech", "job": ref, "file": str(r.path), "name": r.path.name, "start": round(phrase[0]["s"], 2),
                                         "end": round(phrase[-1]["e"], 2), "text": text, "words": [phrase[0]["i"], phrase[-1]["i"]],
                                         "score": _score(terms, text)})
        except Exception as exc:  # a damaged job must not hide the others
            skipped.append(f"{ref}: {exc}")
    hits.sort(key=lambda h: (-h["score"], h["job"], h["name"], h["start"]))
    return {"query": query, "jobs_searched": searched, "total": len(hits), "hits": hits[:limit], "skipped": skipped}
