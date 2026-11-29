"""Ritual checklists: which expected moments of a wedding the footage holds, and which a cut uses.

A checklist is `rituals/<name>.yaml`. Moments are found by name in the shot labels
(written once by the editor while logging) and in the event names. Nothing is analysed here.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from . import shots as shots_mod
from .edl import EDL
from .job import REPO, Job

RITUALS = REPO / "rituals"


def names() -> list[str]:
    return sorted(p.stem for p in RITUALS.glob("*.yaml"))


def checklist(name: str) -> dict:
    path = RITUALS / f"{name}.yaml"
    if not re.fullmatch(r"[\w .-]+", name or "") or not path.exists():
        raise ValueError(f"No checklist '{name}'. Known: {', '.join(names())}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = [{"id": r["id"], "name": r.get("name", r["id"]), "must": bool(r.get("must")), "also": list(r.get("also") or [])} for r in data.get("rituals", [])]
    return {"name": data.get("name", name), "file": str(path), "rituals": items}


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() + " "


def _terms(ritual: dict) -> list[str]:
    first = re.split(r"[(/]", ritual["name"])[0]
    return [t for t in {_words(ritual["id"]), _words(first), *(_words(a) for a in ritual["also"])} if t.strip()]


def _matches(ritual: dict, text: str) -> bool:
    hay = _words(text)
    return any(term in hay for term in _terms(ritual))  # whole words only: "phera" must not match inside another word


def report(job: Job, name: str | None = None, edl: EDL | None = None) -> dict:
    """Per ritual: usable shots in the footage, seconds of them, and (with a cut) seconds the cut uses."""
    name = name or job.config.get("rituals")
    if not name:
        raise ValueError(f"Say which checklist: one of {', '.join(names())}. Or set `rituals: <name>` in the job's job.yaml.")
    listing = checklist(name)
    found, _ = shots_mod.all_shots(job)
    labelled = [s for s in found if s.label]
    events = [e.get("name") or "" for e in job.config.get("events", [])]
    used: list[tuple[Path, float, float]] = []
    if edl:
        for seg in [*edl.segments, *edl.broll]:
            used.append((job.resolve_media(edl.sources[seg.source].path).resolve(), seg.in_, seg.out))
    rows = []
    for r in listing["rituals"]:
        # the label's `moment` says what is happening; `people` or `emotion` mentioning "family" must not count as a ritual
        mine = [s for s in labelled if _matches(r, str(s.label.get("moment") or " ".join(str(v) for v in s.label.values())))]
        in_cut = 0.0
        for s in mine:
            for path, a, b in used:
                if Path(s.file).resolve() == path:
                    in_cut += max(0.0, min(b, s.end) - max(a, s.start))
        rows.append({**r, "shots": len(mine), "seconds": round(sum(s.duration for s in mine), 1), "best": [s.id for s in sorted(mine, key=lambda s: -s.score)[:3]],
                     "event": next((e for e in events if e and _matches(r, e)), None), "in_cut": round(in_cut, 1) if edl else None})
    missing = [r["name"] for r in rows if r["must"] and not r["shots"] and not r["event"]]
    unused = [r["name"] for r in rows if edl and r["must"] and r["shots"] and not r["in_cut"]]
    return {"checklist": listing["name"], "file": listing["file"], "rituals": rows, "labelled_shots": len(labelled), "unlabelled_shots": len(found) - len(labelled),
            "missing_in_footage": missing, "missing_in_cut": unused}
