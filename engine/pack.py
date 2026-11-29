"""Turn footage into things the AI editor can read: text packs and timeline images."""

from __future__ import annotations

from pathlib import Path

from .catalog import FileRow
from .edl import EDL
from .ff import ffmpeg
from .job import Job
from .transcribe import get_transcript

PHRASE_GAP = 0.5  # seconds of silence that starts a new phrase
PHRASE_MAX_WORDS = 14
_END = ".?!।"


def phrases(words: list[dict]) -> list[list[dict]]:
    out: list[list[dict]] = []
    for w in words:
        new = (
            not out
            or w["s"] - out[-1][-1]["e"] >= PHRASE_GAP
            or len(out[-1]) >= PHRASE_MAX_WORDS
            or out[-1][-1]["w"][-1:] in _END
        )
        if new:
            out.append([])
        out[-1].append(w)
    return out


def source_id(row: FileRow, taken: set[str]) -> str:
    base = "".join(c if c.isalnum() else "_" for c in row.path.stem).strip("_").lower() or "clip"
    sid, n = base, 2
    while sid in taken:
        sid, n = f"{base}_{n}", n + 1
    taken.add(sid)
    return sid


def transcript_pack(job: Job, rows: list[FileRow]) -> str:
    """Phrase-level transcript of every clip, with times and word index ranges."""
    lines = ["# Transcript pack", "", "Each line: `[start-end] #firstWord-lastWord  text`. Times are seconds in the source file.", ""]
    taken: set[str] = set()
    for row in rows:
        sid = source_id(row, taken)
        i = row.info
        head = f"## {sid}  ({row.path}; {i.duration:.1f}s; {i.width}x{i.height}; {i.fps:.0f} fps"
        head += f"; camera {row.camera}" if row.camera else ""
        head += f"; {row.roll}" if row.roll else ""
        t = get_transcript(job, row)
        if t is None:
            lines += [head + "; not transcribed)", ""]
            continue
        lines.append(head + f"; language {t['language']})")
        if not t["words"]:
            lines += ["(no speech)", ""]
            continue
        prev_end = 0.0
        for ph in phrases(t["words"]):
            gap = ph[0]["s"] - prev_end
            if gap >= 1.0:
                lines.append(f"    (silence {gap:.1f}s)")
            text = " ".join(w["w"] for w in ph)
            lines.append(f"[{ph[0]['s']:.2f}-{ph[-1]['e']:.2f}] #{ph[0]['i']}-{ph[-1]['i']}  {text}")
            prev_end = ph[-1]["e"]
        tail = i.duration - prev_end
        if tail >= 1.0:
            lines.append(f"    (silence {tail:.1f}s to end)")
        lines.append("")
    return "\n".join(lines)


def timeline_view(video: Path, start: float, end: float, out: Path, frames: int = 8) -> Path:
    """Filmstrip with time stamps above a waveform, for looking closely at a moment."""
    span = max(0.1, end - start)
    rate = frames / span
    strip = (
        f"[0:v]fps={rate:.5f},scale=-2:270,"
        f"drawtext=text='%{{pts\\:flt\\:{start:.3f}}}':x=6:y=6:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6,"
        f"tile={frames}x1:padding=2[strip]"
    )
    graph = strip + ";[0:a]aformat=channel_layouts=mono,showwavespic=s=1600x160:colors=white[wave];[strip]scale=1600:-2[s2];[s2][wave]vstack[out]"
    try:
        ffmpeg("-ss", f"{start:.3f}", "-t", f"{span:.3f}", "-i", video, "-filter_complex", graph, "-map", "[out]", "-frames:v", "1", out)
    except Exception:  # no audio track: filmstrip only
        ffmpeg("-ss", f"{start:.3f}", "-t", f"{span:.3f}", "-i", video, "-filter_complex", strip + ";[strip]scale=1600:-2[out]", "-map", "[out]", "-frames:v", "1", out)
    return out


def autocut(job: Job, rows: list[FileRow], title: str, width: int, height: int, fps: float,
            max_gap: float = 0.45, pad: float = 0.08) -> EDL:
    """A starting EDL: every spoken stretch kept, silences removed, cuts on word edges.

    The editor then removes retakes, reorders and trims. It never cuts inside a word.
    """
    sources, segments, taken = {}, [], set()
    for row in rows:
        t = get_transcript(job, row)
        if not t or not t["words"]:
            continue
        sid = source_id(row, taken)
        sources[sid] = {"path": str(row.path), "fingerprint": row.fp}
        run: list[dict] = []
        runs: list[list[dict]] = []
        for w in t["words"]:
            if run and w["s"] - run[-1]["e"] > max_gap:
                runs.append(run)
                run = []
            run.append(w)
        if run:
            runs.append(run)
        for n, r in enumerate(runs, 1):
            start = max(0.0, r[0]["s"] - pad)
            end = min(row.info.duration, r[-1]["e"] + pad)
            text = " ".join(w["w"] for w in r)
            segments.append({"id": f"{sid}_{n}", "source": sid, "in": round(start, 3), "out": round(end, 3),
                             "note": text[:120]})
    if not segments:
        raise ValueError("No speech found. Transcribe first, or this footage has no speech.")
    return EDL.model_validate({
        "title": title, "output": {"width": width, "height": height, "fps": fps},
        "sources": sources, "segments": segments, "captions": {"enabled": True},
    })
