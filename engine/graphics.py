"""Graphics from templates: titles and lower-thirds over a cut, and whole videos made from text and photos.

A template is a folder in `templates/` with `template.json` (what it is, which
renderer draws it, its fields) and the renderer's own source. Every renderer
takes the same input (field values, the client's preset, size, length) and
returns the same output: a video file, with a transparent background when it
is an overlay. FFmpeg then lays overlays over the cut.

Renderers: HyperFrames (HTML and GSAP, the default) and Remotion (React; its
source is in `overlays/remotion/src`, and it needs a paid licence above 3 people).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

import yaml

from .ff import FFError, probe
from .job import REPO, Job, media_root

GRAPHICS_VERSION = 1
TEMPLATES = REPO / "templates"
PRESETS = REPO / "presets"
OVERLAYS = REPO / "overlays"
HYPERFRAMES = OVERLAYS / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs"
REMOTION = OVERLAYS / "remotion"
REMOTION_CLI = REMOTION / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
GSAP = OVERLAYS / "node_modules" / "gsap" / "dist" / "gsap.min.js"
IMAGE_TYPES = (".jpg", ".jpeg", ".png", ".webp", ".svg")


# ---------------------------------------------------------------- templates and presets

def template(name: str) -> dict:
    folder = TEMPLATES / name
    meta_path = folder / "template.json"
    if not name or name.startswith(("_", ".")) or "/" in name or not meta_path.exists():
        raise ValueError(f"No template '{name}'. Known: {', '.join(t['name'] for t in templates())}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    return {"name": name, "folder": str(folder), "renderer": "hyperframes", "kind": "overlay", "duration": 5, "fields": [], **meta}


def templates() -> list[dict]:
    return [template(p.parent.name) for p in sorted(TEMPLATES.glob("*/template.json")) if not p.parent.name.startswith(("_", "."))]


def preset(name: str | None) -> dict:
    """A client's look: fonts, colours, logo. Falls back to `presets/default.yaml`, then to the templates' own defaults."""
    out: dict = {}
    for candidate in ("default", name):
        path = PRESETS / f"{candidate}.yaml" if candidate else None
        if path and path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if data.get("logo") and not Path(data["logo"]).expanduser().is_absolute():
                data["logo"] = str((PRESETS / data["logo"]).resolve())
            out.update(data)
    return out


PRESET_COLOURS = ("accent", "text", "background", "background2")
PRESET_KEYS = (*PRESET_COLOURS, "font", "font_body", "logo")


def _font_installed(name: str) -> bool | None:
    """Whether this Mac has the font; None when that cannot be checked."""
    if not shutil.which("fc-list"):
        return None
    try:
        out = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=20).stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return None
    return any(name.lower() == family.strip() for line in out.splitlines() for family in line.split(","))


def presets() -> list[dict]:
    """Every saved preset: its own values, and the full look after falling back to the default."""
    out = []
    for path in sorted(PRESETS.glob("*.yaml"), key=lambda p: (p.stem != "default", p.stem.lower())):
        own = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        out.append({"name": path.stem, "values": {k: own[k] for k in PRESET_KEYS if own.get(k)}, "look": preset(path.stem)})
    return out


def save_preset(name: str, new: dict) -> dict:
    """Write `presets/<name>.yaml`. An empty value is left out, so it falls back to the default preset."""
    import re

    name = (name or "").strip()
    if not re.fullmatch(r"[\w .-]+", name) or name.startswith("."):
        raise ValueError("Name the preset like the client's folder: letters, numbers, spaces, dots and dashes only.")
    unknown = sorted(set(new) - set(PRESET_KEYS))
    if unknown:
        raise ValueError(f"A preset has no setting {', '.join(unknown)}. Settings: {', '.join(PRESET_KEYS)}")
    out: dict = {}
    warnings: list[str] = []
    for key in PRESET_COLOURS:
        v = str(new.get(key) or "").strip()
        if v:
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
                raise ValueError(f"{key}: write the colour as # and six letters or digits, like #FFD400.")
            out[key] = v.upper()
    for key in ("font", "font_body"):
        v = str(new.get(key) or "").strip()
        if v:
            if len(v) > 60 or any(c in v for c in "\"'<>;{}\\"):
                raise ValueError(f"{key}: give the font's name as Font Book shows it, for example Avenir Next.")
            out[key] = v
            if _font_installed(v) is False:
                warnings.append(f"The font '{v}' was not found on this Mac, so the standard font is used until it is installed.")
    logo = str(new.get("logo") or "").strip()
    if logo:
        src = Path(logo).expanduser()
        if not src.is_absolute():
            src = PRESETS / logo
        if not src.is_file():
            raise ValueError(f"Logo not found: {logo}")
        if src.suffix.lower() not in IMAGE_TYPES:
            raise ValueError("The logo must be a picture: PNG (best, with a see-through background), SVG, JPG or WebP.")
        kept = PRESETS / "logos" / f"{name}{src.suffix.lower()}"
        if src.resolve() != kept.resolve():  # keep a copy here, so the preset works when the client's drive is not connected
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, kept)
        out["logo"] = f"logos/{kept.name}"
    PRESETS.mkdir(parents=True, exist_ok=True)
    head = ("# The look used when a client has no preset of their own.\n" if name == "default"
            else f"# Look for client '{name}'. Anything not set here comes from default.yaml.\n")
    (PRESETS / f"{name}.yaml").write_text(head + yaml.safe_dump(out, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return {"name": name, "values": out, "look": preset(name), "warnings": warnings}


def preset_name(job: Job) -> str:
    """The job's preset: `preset:` in job.yaml, otherwise the client folder's name."""
    if job.config.get("preset"):
        return str(job.config["preset"])
    try:
        return job.root.relative_to(media_root().resolve()).parts[0]
    except (ValueError, IndexError):
        return ""


def values(meta: dict, data: dict) -> dict:
    """Field values with defaults filled in. A field the template does not have is an error, not a silent drop."""
    known = {f["id"]: f for f in meta["fields"]}
    unknown = sorted(set(data) - set(known))
    if unknown:
        raise ValueError(f"template '{meta['name']}' has no field {', '.join(unknown)}. Fields: {', '.join(known)}")
    out = {}
    for fid, f in known.items():
        v = data.get(fid, f.get("default", ""))
        if f.get("options") and v not in f["options"]:
            raise ValueError(f"template '{meta['name']}': {fid} must be one of {', '.join(str(o) for o in f['options'])}")
        out[fid] = v
    return out


# ---------------------------------------------------------------- building the page

def _asset(ref: str, dest: Path, link: Callable[[Path], str] | None) -> str:
    path = Path(ref).expanduser()
    if not path.is_file():
        raise ValueError(f"Picture not found: {ref}")
    if path.suffix.lower() not in IMAGE_TYPES:
        raise ValueError(f"Not a picture a template can show: {path.name}")
    if link:
        return link(path.resolve())
    name = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:12] + path.suffix.lower()
    (dest / "assets").mkdir(exist_ok=True)
    shutil.copyfile(path, dest / "assets" / name)
    return f"assets/{name}"


def _with_pictures(meta: dict, data: dict, look: dict, dest: Path | None, link: Callable[[Path], str] | None) -> tuple[dict, dict]:
    """Field values and preset with every picture path replaced by one the renderer's browser can load."""
    data, look = dict(data), dict(look)
    for f in meta["fields"]:
        v = data.get(f["id"])
        if f.get("type") == "image" and v:
            data[f["id"]] = _asset(v, dest, link)  # type: ignore[arg-type]
        elif f.get("type") == "images":
            data[f["id"]] = [_asset(x, dest, link) for x in (v or [])]  # type: ignore[arg-type]
    if look.get("logo"):
        look["logo"] = _asset(look["logo"], dest, link)  # type: ignore[arg-type]
    return data, look


def page(meta: dict, data: dict, look: dict, width: int, height: int, duration: float, fps: float,
         dest: Path | None = None, link: Callable[[Path], str] | None = None, preview: bool = False) -> str:
    """The template's HTML with size, length, values, GSAP and the shared helper written in.

    Pictures are copied next to the page (`dest`), or turned into links by `link` for the UI's preview.
    """
    if meta["renderer"] != "hyperframes":
        raise ValueError(f"template '{meta['name']}' is drawn by {meta['renderer']} and has no page to show")
    data, look = _with_pictures(meta, data, look, dest, link)
    cfg = {"data": data, "preset": look, "width": width, "height": height, "duration": duration, "fps": fps, "preview": preview}
    safe = json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")
    lib = (f"<script>window.VX_DATA = {safe};</script>\n<script>{GSAP.read_text(encoding='utf-8')}</script>\n"
           f"<script>{(TEMPLATES / '_shared' / 'vx.js').read_text(encoding='utf-8')}</script>")
    html = (Path(meta["folder"]) / "index.html").read_text(encoding="utf-8")
    for key, value in (("{{W}}", str(width)), ("{{H}}", str(height)), ("{{DURATION}}", f"{duration:g}"), ("{{FPS}}", f"{fps:g}")):
        html = html.replace(key, value)
    return html.replace("<!--VX_LIB-->", lib)


# ---------------------------------------------------------------- rendering

def _key(meta: dict, cfg: list) -> str:
    h = hashlib.sha1(json.dumps([GRAPHICS_VERSION, cfg], sort_keys=True, ensure_ascii=False).encode())
    source = sorted((REMOTION / "src").rglob("*")) + [REMOTION / "package.json"] if meta["renderer"] == "remotion" else [TEMPLATES / "_shared" / "vx.js"]
    for path in sorted(Path(meta["folder"]).rglob("*")) + source:
        if path.is_file():
            h.update(path.read_bytes())
    return h.hexdigest()[:20]


def _run(cmd: list[str], cwd: Path, what: str) -> None:
    env = {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1"}  # nothing about client work leaves this Mac
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-12:])
        raise FFError(f"{what} failed:\n{tail}")


def _hyperframes(meta: dict, data: dict, look: dict, width: int, height: int, duration: float, fps: float, out: Path, alpha: bool) -> None:
    if not HYPERFRAMES.exists() or not GSAP.exists():
        raise FFError("HyperFrames is not installed. Run `npm install` in the overlays folder (vx doctor shows this).")
    with tempfile.TemporaryDirectory(prefix="vx-graphic-") as tmp:
        work = Path(tmp)
        (work / "index.html").write_text(page(meta, data, look, width, height, duration, fps, dest=work), encoding="utf-8")
        result = work / ("out.mov" if alpha else "out.mp4")
        _run(["node", str(HYPERFRAMES), "render", str(work), "-o", str(result), "--format", "mov" if alpha else "mp4",
              "--fps", f"{fps:g}", "--quiet"], work, f"HyperFrames render of '{meta['name']}'")
        shutil.move(result, out)


def _remotion(meta: dict, data: dict, look: dict, width: int, height: int, duration: float, fps: float, out: Path, alpha: bool) -> None:
    """A Remotion template is the composition in `overlays/remotion/src` whose id is the template's name.

    No licence key is passed, so Remotion sends no usage reports. Free only for companies of 3 people or fewer.
    """
    if not REMOTION_CLI.exists():
        raise FFError("This template needs Remotion, which is not installed. Run `npm install` in overlays/remotion. "
                      "It is free only for companies of 3 people or fewer: see overlays/remotion/README.md.")
    with tempfile.TemporaryDirectory(prefix="vx-graphic-") as tmp:
        work = Path(tmp)
        public = work / "public"  # pictures go here; the template loads them with staticFile()
        public.mkdir()
        data, look = _with_pictures(meta, data, look, public, None)
        props = work / "props.json"
        props.write_text(json.dumps({"data": data, "preset": look, "width": width, "height": height, "duration": duration,
                                     "fps": fps, "alpha": alpha}, ensure_ascii=False), encoding="utf-8")
        result = work / ("out.mov" if alpha else "out.mp4")
        codec = (["--codec=prores", "--prores-profile=4444", "--pixel-format=yuva444p10le", "--image-format=png"] if alpha
                 else ["--codec=h264", "--pixel-format=yuv420p", "--crf=16", "--muted"])
        _run(["node", str(REMOTION_CLI), "render", meta.get("entry", "src/index.ts"), meta["name"], str(result), f"--props={props}",
              f"--public-dir={public}", "--log=error", *codec], REMOTION, f"Remotion render of '{meta['name']}'")
        shutil.move(result, out)


RENDERERS = {"hyperframes": _hyperframes, "remotion": _remotion}


def still(meta: dict, data: dict, look: dict, width: int, height: int, duration: float, fps: float, at: float = 0.7) -> bytes:
    """One frame of a Remotion template as a picture, for the UI's preview (about 3 seconds). `at` is a share of the length."""
    if not REMOTION_CLI.exists():
        raise FFError("This template needs Remotion, which is not installed. Run `npm install` in overlays/remotion.")
    alpha = meta["kind"] == "overlay"
    with tempfile.TemporaryDirectory(prefix="vx-graphic-") as tmp:
        work = Path(tmp)
        public = work / "public"
        public.mkdir()
        data, look = _with_pictures(meta, data, look, public, None)
        props = work / "props.json"
        props.write_text(json.dumps({"data": data, "preset": look, "width": width, "height": height, "duration": duration,
                                     "fps": fps, "alpha": alpha}, ensure_ascii=False), encoding="utf-8")
        result = work / ("still.png" if alpha else "still.jpg")
        frame = min(int(duration * fps) - 1, max(0, int(duration * fps * at)))
        _run(["node", str(REMOTION_CLI), "still", meta.get("entry", "src/index.ts"), meta["name"], str(result), f"--props={props}",
              f"--public-dir={public}", f"--frame={frame}", f"--image-format={'png' if alpha else 'jpeg'}", "--scale=0.5", "--log=error"],
             REMOTION, f"Remotion preview of '{meta['name']}'")
        return result.read_bytes()


def render(name: str, data: dict, look: dict, width: int, height: int, duration: float | None, fps: float,
           cache: Path, alpha: bool | None = None, log: Callable[[str], None] = print) -> Path:
    """Render a template once per distinct input; the same graphic is never drawn twice."""
    meta = template(name)
    if meta["renderer"] not in RENDERERS:
        raise ValueError(f"template '{name}': unknown renderer '{meta['renderer']}'")
    data = values(meta, data)
    duration = float(duration or meta["duration"])
    alpha = meta["kind"] == "overlay" if alpha is None else alpha
    cache.mkdir(parents=True, exist_ok=True)
    out = cache / f"{name}_{_key(meta, [data, look, width, height, duration, fps, alpha])}.{'mov' if alpha else 'mp4'}"
    if out.exists() and out.stat().st_size > 0:
        return out
    log(f"graphic {name} ({duration:g}s, {meta['renderer']})")
    RENDERERS[meta["renderer"]](meta, data, look, width, height, duration, fps, out, alpha)
    got = probe(out)
    if abs(got.duration - duration) > 0.2 or (got.width, got.height) != (width, height):
        out.unlink(missing_ok=True)
        raise FFError(f"graphic '{name}' came out {got.width}x{got.height}, {got.duration:.2f}s; expected {width}x{height}, {duration:g}s")
    return out


# ---------------------------------------------------------------- whole videos

SHAPES = {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080), "16:9": (1920, 1080)}


def make(job: Job, spec: dict, log: Callable[[str], None] = print) -> tuple[Path, dict]:
    """A finished video from a template, with optional music, in the job's renders folder. Returns (file, measured facts)."""
    import re

    from .ff import ffmpeg
    from .verify import loudness

    known = {"template", "title", "data", "shape", "duration", "fps", "music", "music_gain_db", "music_start"}
    extra = sorted(set(spec) - known)
    if extra:
        raise ValueError(f"unknown setting {', '.join(extra)}. Known: {', '.join(sorted(known))}")
    meta = template(spec.get("template", ""))
    shape = spec.get("shape", "9:16")
    if shape not in SHAPES:
        raise ValueError(f"Unknown shape '{shape}'. Use one of: {', '.join(SHAPES)}")
    width, height = SHAPES[shape]
    fps = float(spec.get("fps", 30))
    duration = float(spec.get("duration") or meta["duration"])
    picture = render(meta["name"], spec.get("data", {}), preset(preset_name(job)), width, height, duration, fps,
                     job.path("cache", "overlays"), alpha=False, log=log)
    out = _next_final(job, spec.get("title") or "", meta["name"])
    if spec.get("music"):
        song = job.resolve_media(spec["music"])
        if not song.exists():
            raise FileNotFoundError(f"Music not found: {song}")
        fade = min(1.5, duration / 4)
        chain = (f"[1:a]atrim=start={float(spec.get('music_start', 0)):.3f}:duration={duration:.3f},asetpts=PTS-STARTPTS,aresample=48000,"
                 f"aformat=channel_layouts=stereo,afade=t=in:st=0:d=0.3,afade=t=out:st={duration - fade:.3f}:d={fade:.3f},"
                 f"loudnorm=I=-14:TP=-1.5:LRA=11,volume={float(spec.get('music_gain_db', 0))}dB,aresample=48000,apad[a]")
        ffmpeg("-i", picture, "-i", song, "-filter_complex", chain, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
               "-c:a", "aac", "-b:a", "192k", "-t", f"{duration:.5f}", "-movflags", "+faststart", out)
    else:  # a silent track, so every player and app accepts the file
        ffmpeg("-i", picture, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
               "-c:a", "aac", "-t", f"{duration:.5f}", "-movflags", "+faststart", out)
    got = probe(out)
    sheet = job.path("cache", f"graphic_{out.stem}.jpg")
    ffmpeg("-i", out, "-vf", f"fps=6/{got.duration:.3f},scale=-2:480,tile=6x1:padding=4", "-frames:v", "1", "-q:v", "3", sheet)
    report = {"duration": round(got.duration, 2), "size": [got.width, got.height], "sheet": str(sheet),
              "integrated_lufs": loudness(out)["integrated_lufs"] if spec.get("music") else None}
    return out, report


# ---------------------------------------------------------------- explainers: several scenes, one video

VOICE_LEAD = 0.35  # seconds of picture before a scene's voice starts
VOICE_TAIL = 0.6  # and after it ends
AUDIO_TYPES = (".wav", ".mp3", ".m4a", ".aac", ".aif", ".aiff", ".flac")


def _next_final(job: Job, title: str, fallback: str) -> Path:
    import re

    stem = re.sub(r"[^A-Za-z0-9.-]+", "_", title or fallback).strip("_") or fallback
    n = 1
    while job.path("renders", f"{stem}_final_v{n}.mp4").exists():
        n += 1
    out = job.path("renders", f"{stem}_final_v{n}.mp4")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def story_plan(job: Job, spec: dict) -> dict:
    """Check an explainer's settings and work out each scene's length. Draws nothing."""
    known = {"title", "shape", "fps", "scenes", "music", "music_gain_db", "music_start"}
    extra = sorted(set(spec) - known)
    if extra:
        raise ValueError(f"unknown setting {', '.join(extra)}. Known: {', '.join(sorted(known))}")
    shape = spec.get("shape", "9:16")
    if shape not in SHAPES:
        raise ValueError(f"Unknown shape '{shape}'. Use one of: {', '.join(SHAPES)}")
    scenes = spec.get("scenes") or []
    if not scenes:
        raise ValueError("An explainer needs at least one scene.")
    if len(scenes) > 40:
        raise ValueError("At most 40 scenes in one explainer.")
    out, at = [], 0.0
    for n, scene in enumerate(scenes, 1):
        extra = sorted(set(scene) - {"template", "data", "duration", "voice", "note"})
        if extra:
            raise ValueError(f"scene {n}: unknown setting {', '.join(extra)}. Known: template, data, duration, voice, note")
        try:
            meta = template(scene.get("template", ""))
            data = values(meta, scene.get("data", {}))
        except ValueError as exc:
            raise ValueError(f"scene {n}: {exc}") from None
        voice, spoken = None, 0.0
        if scene.get("voice"):
            voice = job.resolve_media(scene["voice"])
            if not voice.is_file() or voice.suffix.lower() not in AUDIO_TYPES:
                raise ValueError(f"scene {n}: voice recording not found or not a sound file: {scene['voice']}")
            spoken = probe(voice).duration
        duration = float(scene.get("duration") or (spoken + VOICE_LEAD + VOICE_TAIL if voice else meta["duration"]))
        notes = []
        if voice and duration < spoken + VOICE_LEAD:
            notes.append(f"the voice ({spoken:.1f}s) is longer than the scene ({duration:g}s) and would run into the next one")
        if duration < 1.5:
            notes.append("under 1.5 seconds is too short to read")
        out.append({"n": n, "template": meta["name"], "kind": meta["kind"], "data": data, "at": round(at, 3), "duration": round(duration, 3),
                    "voice": str(voice) if voice else None, "spoken": round(spoken, 2), "notes": notes})
        at += duration
    music = None
    if spec.get("music"):
        music = job.resolve_media(spec["music"])
        if not music.is_file():
            raise FileNotFoundError(f"Music not found: {music}")
    return {"title": spec.get("title") or "explainer", "shape": shape, "size": SHAPES[shape], "fps": float(spec.get("fps", 30)),
            "scenes": out, "duration": round(at, 3), "music": str(music) if music else None,
            "music_gain_db": float(spec.get("music_gain_db", -4 if any(s["voice"] for s in out) else 0)), "music_start": float(spec.get("music_start", 0))}


def story(job: Job, spec: dict, log: Callable[[str], None] = print) -> tuple[Path, dict]:
    """An explainer: template scenes in order, each with its own voice recording if given, music kept under the voice."""
    from .ff import ffmpeg
    from .verify import loudness

    plan = story_plan(job, spec)
    width, height = plan["size"]
    fps, total = plan["fps"], plan["duration"]
    look = preset(preset_name(job))
    cache = job.path("cache", "overlays")
    inputs: list[str] = []
    lines: list[str] = []
    for k, s in enumerate(plan["scenes"]):
        alpha = s["kind"] == "overlay"  # a title or name strap used as a scene sits on the client's background colour
        clip = render(s["template"], s["data"], look, width, height, s["duration"], fps, cache, alpha=alpha, log=log)
        inputs += ["-i", str(clip)]
        tidy = f"fps={fps:g},scale={width}:{height},setsar=1,format=yuv420p,trim=duration={s['duration']:.4f},setpts=PTS-STARTPTS"
        if alpha:
            lines.append(f"color=c={look.get('background', '#111418')}:s={width}x{height}:r={fps:g}:d={s['duration']:.4f}[bg{k}]")
            lines.append(f"[bg{k}][{k}:v]overlay=eof_action=pass,{tidy}[v{k}]")
        else:
            lines.append(f"[{k}:v]{tidy}[v{k}]")
    count = len(plan["scenes"])
    lines.append("".join(f"[v{k}]" for k in range(count)) + f"concat=n={count}:v=1:a=0[v]")

    voices = [s for s in plan["scenes"] if s["voice"]]
    n = count
    for j, s in enumerate(voices):
        inputs += ["-i", s["voice"]]
        ms = int(round((s["at"] + VOICE_LEAD) * 1000))
        lines.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,afade=t=in:st=0:d=0.02,adelay={ms}:all=1[s{j}]")
        n += 1
    if voices:
        lines.append("".join(f"[s{j}]" for j in range(len(voices))) + f"amix=inputs={len(voices)}:normalize=0:duration=longest,apad,atrim=duration={total:.4f}[voice]")
    if plan["music"]:
        inputs += ["-i", plan["music"]]
        fade = min(1.5, total / 4)
        lines.append(f"[{n}:a]atrim=start={plan['music_start']:.3f}:duration={total:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                     f"afade=t=in:st=0:d=0.3,afade=t=out:st={total - fade:.3f}:d={fade:.3f},volume={plan['music_gain_db']}dB[mus]")
    if voices and plan["music"]:  # the music drops whenever the voice speaks
        lines.append("[voice]asplit=2[vmain][key]")
        lines.append("[mus][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[duck]")
        lines.append("[vmain][duck]amix=inputs=2:normalize=0:duration=first[mix]")
        sound = "[mix]"
    else:
        sound = "[voice]" if voices else "[mus]" if plan["music"] else ""
    out = _next_final(job, plan["title"], "explainer")
    if sound:
        lines.append(f"{sound}loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,apad[a]")
    else:
        inputs += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]  # a silent track, so every player and app accepts the file
    ffmpeg(*inputs, "-filter_complex", ";".join(lines), "-map", "[v]", "-map", "[a]" if sound else f"{n}:a",
           "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-r", f"{fps:g}",
           "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.5f}", "-movflags", "+faststart", out)
    got = probe(out)
    sheet = job.path("cache", f"graphic_{out.stem}.jpg")
    picks = "+".join(f"eq(n\\,{int((s['at'] + s['duration'] * 0.75) * fps)})" for s in plan["scenes"][:12])
    ffmpeg("-i", out, "-vf", f"select='{picks}',scale=-2:480,tile={min(count, 12)}x1:padding=4", "-frames:v", "1", "-fps_mode", "vfr", "-q:v", "3", sheet)
    report = {"duration": round(got.duration, 2), "expected_duration": total, "size": [got.width, got.height], "sheet": str(sheet),
              "integrated_lufs": loudness(out)["integrated_lufs"] if sound else None,
              "scenes": [{k: s[k] for k in ("n", "template", "at", "duration", "spoken", "notes")} for s in plan["scenes"]]}
    return out, report
