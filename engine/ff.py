"""Thin wrappers around ffmpeg / ffprobe."""

from __future__ import annotations

import json
import subprocess
from fractions import Fraction
from pathlib import Path

from pydantic import BaseModel

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".mxf", ".avi", ".mts", ".m2ts", ".webm"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".aif", ".aiff", ".ogg"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".webp", ".tif", ".tiff"}
MEDIA_EXT = VIDEO_EXT | AUDIO_EXT | IMAGE_EXT

HDR_TRANSFERS = {"arib-std-b67", "smpte2084"}


class FFError(RuntimeError):
    pass


def run(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([str(a) for a in args], capture_output=True, text=True, errors="replace")
    if check and proc.returncode != 0:
        raise FFError(f"{args[0]} failed ({proc.returncode}):\n{proc.stderr[-2000:]}\ncmd: {' '.join(map(str, args))}")
    return proc


def ffmpeg(*args: str | Path, loglevel: str = "error") -> subprocess.CompletedProcess:
    return run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", loglevel, *args])


class MediaInfo(BaseModel):
    kind: str  # video | audio | image
    duration: float = 0.0
    width: int = 0  # display size, after rotation
    height: int = 0
    fps: float = 0.0
    vfr: bool = False
    codec: str = ""
    pix_fmt: str = ""
    bit_depth: int = 8
    color_transfer: str = ""
    color_primaries: str = ""
    hdr: bool = False
    rotation: int = 0
    has_audio: bool = False
    audio_rate: int = 0
    audio_channels: int = 0
    creation_time: str = ""
    device: str = ""


def _rate(text: str | None) -> float:
    try:
        return float(Fraction(text)) if text and text != "0/0" else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def kind_of(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in IMAGE_EXT:
        return "image"
    return None


def probe(path: Path) -> MediaInfo:
    proc = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    kind = kind_of(path) or "video"
    video = next((s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if kind == "video" and video is None:
        kind = "audio"
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    info = MediaInfo(kind=kind, creation_time=tags.get("creation_time", ""))
    info.device = " ".join(x for x in (tags.get("com.apple.quicktime.make") or tags.get("make"), tags.get("com.apple.quicktime.model") or tags.get("model")) if x)
    if kind != "image":
        info.duration = float(fmt.get("duration") or (video or audio or {}).get("duration") or 0)
    if video and kind != "audio":
        rotation = 0
        for side in video.get("side_data_list") or []:
            if "rotation" in side:
                rotation = int(round(float(side["rotation"])))
        if not rotation and (video.get("tags") or {}).get("rotate"):
            rotation = int(video["tags"]["rotate"])
        w, h = int(video.get("width") or 0), int(video.get("height") or 0)
        if abs(rotation) % 180 == 90:
            w, h = h, w
        avg, real = _rate(video.get("avg_frame_rate")), _rate(video.get("r_frame_rate"))
        info.width, info.height, info.rotation = w, h, rotation
        info.fps = avg or real
        info.vfr = bool(avg and real and abs(avg - real) / real > 0.02)
        info.codec = video.get("codec_name", "")
        info.pix_fmt = video.get("pix_fmt", "")
        info.bit_depth = 10 if "10" in info.pix_fmt else 12 if "12" in info.pix_fmt else 8
        info.color_transfer = video.get("color_transfer", "") or ""
        info.color_primaries = video.get("color_primaries", "") or ""
        info.hdr = info.color_transfer in HDR_TRANSFERS
    if audio:
        info.has_audio = True
        info.audio_rate = int(audio.get("sample_rate") or 0)
        info.audio_channels = int(audio.get("channels") or 0)
    return info


def esc(path: str | Path) -> str:
    """Escape a file path for use as a filter option value."""
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace(",", "\\,")
