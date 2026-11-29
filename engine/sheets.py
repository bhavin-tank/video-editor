"""Contact sheets: three frames per shot with its id, for the editor to label."""

from __future__ import annotations

from pathlib import Path

from .ff import ffmpeg
from .ingest import get_proxy
from .job import Job
from .shots import Shot

CELL_W, CELL_H = 320, 180
ROWS_PER_SHEET = 8


def row_image(job: Job, shot: Shot) -> Path:
    """One strip for a shot: frames at 15 %, 50 % and 85 % of it. Cached."""
    out = job.path("cache", "rows", f"{shot.id}_{shot.start:.2f}_{shot.end:.2f}.jpg")
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    row = job.catalog.file(shot.fp)
    src = (get_proxy(job, row) if row else None) or Path(shot.file)
    args: list[str] = []
    for share in (0.15, 0.5, 0.85):
        args += ["-ss", f"{shot.start + shot.duration * share:.3f}", "-i", str(src)]
    cell = f"scale={CELL_W}:{CELL_H}:force_original_aspect_ratio=decrease,pad={CELL_W}:{CELL_H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1"
    label = f"{shot.id}  {shot.duration:.1f}s"
    graph = (f"[0:v]{cell},drawtext=text='{label}':x=6:y=6:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.7[a];"
             f"[1:v]{cell}[b];[2:v]{cell}[c];[a][b][c]hstack=inputs=3")
    ffmpeg(*args, "-filter_complex", graph, "-frames:v", "1", "-q:v", "4", out)
    return out


def contact_sheets(job: Job, shots: list[Shot], name: str = "sheet") -> list[tuple[Path, list[str]]]:
    """Sheets of eight shots each. Returns (image, shot ids on it)."""
    out_dir = job.path("cache", "sheets")
    out_dir.mkdir(parents=True, exist_ok=True)
    sheets = []
    for n in range(0, len(shots), ROWS_PER_SHEET):
        group = shots[n: n + ROWS_PER_SHEET]
        rows = [row_image(job, s) for s in group]
        out = out_dir / f"{name}_{n // ROWS_PER_SHEET + 1:03d}.jpg"
        if len(rows) == 1:
            out.write_bytes(rows[0].read_bytes())
        else:
            args = [x for r in rows for x in ("-i", str(r))]
            ffmpeg(*args, "-filter_complex", f"vstack=inputs={len(rows)}", "-frames:v", "1", "-q:v", "4", out)
        sheets.append((out, [s.id for s in group]))
    return sheets
