"""Raw measurements of a clip, taken once and cached.

Only numbers are stored here (sharpness, brightness, camera movement, audio
level, faces). Deciding what counts as "too blurry" happens later in shots.py,
so thresholds can change without measuring the footage again.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .catalog import FileRow
from .ff import FFError, ffmpeg
from .ingest import get_proxy
from .job import Job

METRICS_VERSION = 1
FACES_VERSION = 1
SAMPLE_FPS = 10
SMALL_W, SMALL_H = 96, 54
AUDIO_RATE = 8000
AUDIO_WINDOW = 0.5


def _source(job: Job, row: FileRow) -> Path:
    return get_proxy(job, row) or row.path


def _motion(frames: np.ndarray) -> np.ndarray:
    """Global shift between consecutive frames by phase correlation, as a share of frame width."""
    if len(frames) < 2:
        return np.zeros((len(frames), 2))
    f = frames.astype(np.float32)
    f -= f.mean(axis=(1, 2), keepdims=True)
    window = np.outer(np.hanning(SMALL_H), np.hanning(SMALL_W)).astype(np.float32)
    spec = np.fft.rfft2(f * window)
    cross = spec[1:] * np.conj(spec[:-1])
    cross /= np.abs(cross) + 1e-6
    corr = np.fft.irfft2(cross, s=(SMALL_H, SMALL_W))
    flat = corr.reshape(len(corr), -1).argmax(axis=1)
    dy, dx = np.divmod(flat, SMALL_W)
    dy = np.where(dy > SMALL_H // 2, dy - SMALL_H, dy)
    dx = np.where(dx > SMALL_W // 2, dx - SMALL_W, dx)
    shift = np.stack([dx / SMALL_W, dy / SMALL_W], axis=1)
    return np.vstack([np.zeros((1, 2)), shift])


def video_metrics(path: Path) -> dict:
    """Per-sample time, blur, brightness and camera shift at SAMPLE_FPS."""
    with tempfile.TemporaryDirectory() as tmp:
        stats = Path(tmp) / "stats.txt"
        vf = (f"fps={SAMPLE_FPS},blurdetect=block_pct=80,signalstats,"
              f"metadata=print:file='{stats}',scale={SMALL_W}:{SMALL_H},format=gray")
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(path), "-an", "-vf", vf, "-f", "rawvideo", "-"],
            capture_output=True,
        )
        if proc.returncode != 0:
            raise FFError(proc.stderr.decode(errors="replace")[-1500:])
        text = stats.read_text()
    n = len(proc.stdout) // (SMALL_W * SMALL_H)
    frames = np.frombuffer(proc.stdout[: n * SMALL_W * SMALL_H], dtype=np.uint8).reshape(n, SMALL_H, SMALL_W)
    times = [float(x) for x in re.findall(r"pts_time:([\d.]+)", text)][:n]
    blur = [float(x) for x in re.findall(r"lavfi\.blur=([\d.]+)", text)][:n]
    yavg = [float(x) for x in re.findall(r"lavfi\.signalstats\.YAVG=([\d.]+)", text)][:n]
    n = min(n, len(times), len(blur), len(yavg))
    shift = _motion(frames[:n])
    return {
        "fps": SAMPLE_FPS,
        "t": [round(x, 3) for x in times[:n]],
        "blur": [round(x, 3) for x in blur[:n]],
        "luma": [round(x, 1) for x in yavg[:n]],
        "dx": [round(float(x), 4) for x in shift[:, 0]],
        "dy": [round(float(x), 4) for x in shift[:, 1]],
    }


def audio_metrics(path: Path) -> dict:
    """Loudness in dB for every half second."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(AUDIO_RATE), "-f", "s16le", "-"],
        capture_output=True,
    )
    pcm = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768
    step = int(AUDIO_RATE * AUDIO_WINDOW)
    n = len(pcm) // step
    if n == 0:
        return {"window": AUDIO_WINDOW, "db": []}
    rms = np.sqrt((pcm[: n * step].reshape(n, step) ** 2).mean(axis=1))
    return {"window": AUDIO_WINDOW, "db": [round(float(x), 1) for x in 20 * np.log10(np.maximum(rms, 1e-5))]}


def metrics(job: Job, row: FileRow, force: bool = False) -> tuple[dict, bool]:
    def compute() -> dict:
        src = _source(job, row)
        out = {"video": video_metrics(src) if row.kind == "video" else None}
        out["audio"] = audio_metrics(src) if row.info.has_audio else None
        return out

    return job.catalog.cached(row.fp, "metrics", METRICS_VERSION, compute, force)


# faces ---------------------------------------------------------------------
def detect_faces(image: Path) -> list[dict]:
    """Faces in one image via Apple Vision: centre, size (share of frame) and capture quality."""
    import Vision
    from Foundation import NSURL

    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(str(image)), None)
    request = Vision.VNDetectFaceCaptureQualityRequest.alloc().init()
    ok, _ = handler.performRequests_error_([request], None)
    if not ok:
        return []
    faces = []
    for obs in request.results() or []:
        box = obs.boundingBox()
        quality = obs.faceCaptureQuality()
        faces.append({
            "x": round(box.origin.x + box.size.width / 2, 3),
            "y": round(1 - (box.origin.y + box.size.height / 2), 3),  # Vision counts from the bottom
            "size": round(box.size.height, 3),
            "quality": round(float(quality), 3) if quality is not None else None,
        })
    return sorted(faces, key=lambda f: -f["size"])


def faces(job: Job, row: FileRow, force: bool = False, every: float = 1.0) -> tuple[dict, bool]:
    """Faces once per second of the clip."""
    def compute() -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            ffmpeg("-i", _source(job, row), "-an", "-vf", f"fps={1 / every:.4f},scale=640:-2", "-q:v", "4", f"{tmp}/%06d.jpg")
            samples = []
            for i, img in enumerate(sorted(Path(tmp).glob("*.jpg"))):
                found = detect_faces(img)
                if found:
                    samples.append({"t": round(i * every, 2), "faces": found[:6]})
        return {"every": every, "samples": samples}

    return job.catalog.cached(row.fp, "faces", FACES_VERSION, compute, force)
