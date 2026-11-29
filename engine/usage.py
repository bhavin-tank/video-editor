"""What the AI editor has cost on a job, and the job's spending cap.

The web UI records each finished turn of the editor in `<job>/ui/usage.jsonl`.
The figure is Claude Code's own estimate at API prices; on a subscription
sign-in it is not what is billed, but it is still the measure of how much of
the plan a job has used. Sessions run by hand in a terminal are not recorded.
"""

from __future__ import annotations

import json
import time
import tomllib

from .job import REPO, Job

DEFAULT_CAP = 10.0  # US dollars per job, unless vx.toml or job.yaml says otherwise
MIN_TURN = 0.05  # with less than this left, a turn cannot do anything useful


def default_cap() -> float:
    cfg = REPO / "vx.toml"
    if cfg.exists():
        return float(tomllib.loads(cfg.read_text()).get("cost_cap_usd", DEFAULT_CAP))
    return DEFAULT_CAP


def cap(job: Job) -> float:
    """The job's cap in dollars; 0 means no cap."""
    value = job.config.get("cost_cap_usd")
    return max(0.0, float(value)) if value is not None else default_cap()


def entries(job: Job) -> list[dict]:
    path = job.path("ui", "usage.jsonl")
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue  # a half-written line must not hide the rest
    return out


def summary(job: Job) -> dict:
    rows = entries(job)
    spent = round(sum(float(r.get("cost_usd") or 0) for r in rows), 4)
    limit = cap(job)
    left = round(max(0.0, limit - spent), 4) if limit else None
    return {"spent": spent, "cap": limit, "left": left, "turns": len(rows), "blocked": bool(limit) and left < MIN_TURN,
            "from_job": job.config.get("cost_cap_usd") is not None, "last": rows[-1]["at"] if rows else None}


def record(job: Job, cost_usd: float, seconds: float = 0, session: str = "") -> dict:
    path = job.path("ui", "usage.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.time(), "cost_usd": round(max(0.0, float(cost_usd)), 4), "seconds": round(float(seconds), 1), "session": session}) + "\n")
    return summary(job)


def set_cap(job: Job, value: float | None) -> dict:
    """Set this job's cap; None goes back to the default from vx.toml."""
    if value is None:
        data = {k: v for k, v in job.config.items() if k != "cost_cap_usd"}
        import yaml

        job.config_path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
        job.__dict__["config"] = data
    else:
        if value < 0 or value > 10000:
            raise ValueError("The cap is in US dollars: 0 for no cap, otherwise a number up to 10000.")
        job.update_config(cost_cap_usd=round(float(value), 2))
    return summary(job)
