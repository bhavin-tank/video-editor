"""Inventory a footage folder and build small proxies. Runs once per file."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .catalog import FileRow
from .ff import MEDIA_EXT, ffmpeg
from .job import Job
from .normalise import colour_filters

PROXY_VERSION = 1
PROXY_SHORT_SIDE = 540


def scan(dirs: list[Path]) -> list[Path]:
    found: list[Path] = []
    for d in dirs:
        if d.is_file():
            found.append(d)
            continue
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.suffix.lower() in MEDIA_EXT and not any(part.startswith(".") for part in p.parts):
                found.append(p)
    return found


def proxy_path(job: Job, row: FileRow) -> Path:
    return job.path("cache", "proxies", f"{row.fp}.mp4")


def _lut(job: Job, row: FileRow) -> str:
    camera = job.camera_for(row)
    return (camera.lut or "") if camera and not row.info.hdr else ""


def get_proxy(job: Job, row: FileRow) -> Path | None:
    """The small copy of a file, unless it was made with another LUT than the camera has now (the draft would not match the final)."""
    hit = job.catalog.get(row.fp, "proxy", PROXY_VERSION)
    if hit and Path(hit["path"]).exists() and hit.get("lut", "") == _lut(job, row):
        return Path(hit["path"])
    return None


def make_proxy(job: Job, row: FileRow) -> Path:
    out = proxy_path(job, row)
    info = row.info
    fps = min(info.fps or 30.0, 60.0)
    s = PROXY_SHORT_SIDE
    filters = colour_filters(info, job.camera_for(row)) + [
        f"fps={fps:.3f}",
        f"scale='if(gt(iw,ih),-2,{s})':'if(gt(iw,ih),{s},-2)'",
        "format=yuv420p",
    ]
    args = ["-i", row.path, "-vf", ",".join(filters), "-c:v", "h264_videotoolbox", "-b:v", "2M", "-allow_sw", "1"]
    args += ["-c:a", "aac", "-b:a", "128k", "-ac", "2"] if info.has_audio else ["-an"]
    ffmpeg(*args, "-movflags", "+faststart", out)
    job.catalog.put(row.fp, "proxy", {"path": str(out), "lut": _lut(job, row)}, PROXY_VERSION)
    return out


def ingest(job: Job, proxies: bool = True, force: bool = False, log: Callable[[str], None] = print) -> dict[str, int]:
    paths = scan(job.footage_dirs)
    stats = {"files": len(paths), "new": 0, "proxies_made": 0, "proxies_cached": 0}
    for i, path in enumerate(paths, 1):
        known = job.catalog.file_by_path(path.resolve()) is not None
        row = job.media(path)
        if not known:
            stats["new"] += 1
        if proxies and row.kind == "video":
            if not force and get_proxy(job, row):
                stats["proxies_cached"] += 1
            else:
                log(f"[{i}/{len(paths)}] proxy {path.name}")
                make_proxy(job, row)
                stats["proxies_made"] += 1
    return stats
