"""Check that this machine has what the engine needs."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .job import media_root

FILTERS = ["lut3d", "zscale", "tonemap", "loudnorm", "ebur128", "sidechaincompress", "blackdetect", "silencedetect",
           "blurdetect", "freezedetect", "signalstats", "vidstabdetect", "vidstabtransform", "ass", "gblur", "tile"]
ENCODERS = ["libx264", "h264_videotoolbox", "hevc_videotoolbox", "prores_ks", "aac"]
WHISPER_MODEL_DIRS = [Path.home() / ".cache/vx/models", Path("/opt/homebrew/share/whisper-cpp")]


def _out(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _free_gb(path: Path) -> float:
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free / 1e9


def checks() -> list[tuple[str, str, str]]:
    """(name, status, detail) where status is ok | warn | fail."""
    rows: list[tuple[str, str, str]] = []
    for tool, need in (("ffmpeg", "fail"), ("ffprobe", "fail"), ("whisper-cli", "warn"), ("node", "warn"), ("claude", "warn")):
        path = shutil.which(tool)
        rows.append((tool, "ok" if path else need, path or "not found"))
    if shutil.which("ffmpeg"):
        filters = _out(["ffmpeg", "-hide_banner", "-filters"])
        missing = [f for f in FILTERS if f" {f} " not in filters]
        rows.append(("ffmpeg filters", "fail" if missing else "ok", "missing: " + ", ".join(missing) if missing else f"all {len(FILTERS)} present"))
        encoders = _out(["ffmpeg", "-hide_banner", "-encoders"])
        missing = [e for e in ENCODERS if f" {e} " not in encoders]
        rows.append(("ffmpeg encoders", "fail" if missing else "ok", "missing: " + ", ".join(missing) if missing else f"all {len(ENCODERS)} present"))
    models = [m for d in WHISPER_MODEL_DIRS if d.exists() for m in d.glob("ggml-*.bin")]
    rows.append(("whisper model", "ok" if models else "warn", models[0].name if models else "none yet (needed for speech jobs)"))
    fonts = _out(["fc-list"]) if shutil.which("fc-list") else ""
    for script in ("Devanagari", "Gujarati"):
        system = any(Path("/System/Library/Fonts").rglob(f"*{script}*"))
        rows.append((f"{script} font", "ok" if system or script in fonts else "warn", "found" if system or script in fonts else "not found"))
    from .graphics import GSAP, HYPERFRAMES, REMOTION_CLI

    ready = HYPERFRAMES.exists() and GSAP.exists()
    rows.append(("graphics (HyperFrames)", "ok" if ready else "warn", "installed" if ready else "not installed: run `npm install` in overlays/ (needed for titles and templates)"))
    chrome = Path("/Applications/Google Chrome.app").exists()
    rows.append(("Chrome for graphics", "ok" if chrome else "warn", "found" if chrome else "not found (HyperFrames downloads its own on first render)"))
    rows.append(("graphics (Remotion, optional)", "ok" if REMOTION_CLI.exists() else "warn",
                 "installed (free only for companies of 3 people or fewer)" if REMOTION_CLI.exists()
                 else "not installed: run `npm install` in overlays/remotion (only the Remotion templates need it)"))
    root = media_root()
    rows.append(("media root", "ok" if root.exists() else "warn", str(root) + ("" if root.exists() else " (will be created)")))
    free = _free_gb(root)
    rows.append(("free space on media root", "ok" if free > 100 else "warn", f"{free:.0f} GB" + ("" if free > 100 else " (weddings need an external SSD)")))
    mem = _out(["sysctl", "-n", "hw.memsize"]).strip()
    if mem.isdigit():
        gb = int(mem) / 2**30
        rows.append(("memory", "ok" if gb >= 16 else "warn", f"{gb:.0f} GB"))
    return rows
