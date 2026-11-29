"""Read-only views of jobs, EDLs, footage and styles as JSON, for the web UI (`vx api <name>`).

Nothing here analyses footage: it only reports what the catalog and job folder already hold.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import doctor as doctor_mod
from . import pack as pack_mod
from . import sheets as sheets_mod
from . import shots as shots_mod
from . import style as style_mod
from . import sync as sync_mod
from . import transcribe as transcribe_mod
from .edl import EDL, check
from .job import REPO, Job, media_root

JOB_DEPTH = 3  # <media_root>/<client>/<job>, with one spare level
_REF = re.compile(r"^[\w .-]+(/[\w .-]+){0,2}$")


def _job_dirs(root: Path, depth: int = JOB_DEPTH) -> list[Path]:
    if not root.is_dir() or depth < 0:
        return []
    if (root / "job.yaml").exists():
        return [root]
    out: list[Path] = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and not child.name.startswith("."):
            out += _job_dirs(child, depth - 1)
    return out


def _brief_title(job: Job) -> str:
    path = job.path("brief.md")
    if not path.exists():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().lstrip("#").strip()
        if line and line.lower() != "brief" and not line.startswith("Describe in plain language"):
            return line[:160]
    return ""


def _renders(job: Job) -> list[dict]:
    out = []
    for video in job.path("renders").glob("*.mp4"):
        m = re.match(r"(.+)_(draft|final)_v(\d+)$", video.stem)
        report_path = video.with_suffix(".verify.json")
        report = json.loads(report_path.read_text()) if report_path.exists() else None
        cuts = video.with_suffix(".cuts.jpg")
        out.append({
            "name": video.name, "path": str(video), "edl": m.group(1) if m else video.stem, "mode": m.group(2) if m else "",
            "version": int(m.group(3)) if m else 0, "modified": video.stat().st_mtime, "bytes": video.stat().st_size,
            "verify": report, "cut_sheet": str(cuts) if cuts.exists() else None,
        })
    return sorted(out, key=lambda r: -r["modified"])


def _edls(job: Job) -> list[dict]:
    out = []
    for path in sorted(job.path("edl").glob("*.json")):
        try:
            parsed = EDL.load(path)
        except Exception:
            continue  # picks, specs and labels also live here
        out.append({"name": path.stem, "file": path.name, "title": parsed.title, "duration": round(parsed.total_duration, 2),
                    "segments": len(parsed.segments), "size": [parsed.output.width, parsed.output.height], "fps": parsed.output.fps,
                    "captions": parsed.captions.enabled, "modified": path.stat().st_mtime})
    return sorted(out, key=lambda e: -e["modified"])


def _progress(job: Job) -> dict:
    """What has been analysed, from the catalog only."""
    s = job.catalog.summary()
    rows = job.catalog.files()
    video = [r for r in rows if r.kind == "video"]
    with_sound = [r for r in rows if r.kind in ("video", "audio") and r.info.has_audio]
    return {
        "files": len(rows), "video": len(video), "audio": sum(r.kind == "audio" for r in rows),
        "minutes": round(sum(r.info.duration for r in video) / 60, 1),
        "proxies": s.get("proxy", 0),
        "transcribed": sum(n for step, n in s.items() if step.startswith("transcript")), "with_sound": len(with_sound),
        "measured": s.get("metrics", 0), "synced": s.get("sync", 0), "cameras": sorted({r.camera for r in rows if r.camera}),
    }


def jobs() -> list[dict]:
    from .job import drive_problem

    if drive_problem():  # say so, rather than show an empty list that looks like lost work
        raise FileNotFoundError(drive_problem())
    root = media_root()
    out = []
    for folder in _job_dirs(root):
        job = Job(folder)
        renders = _renders(job)
        try:
            progress = _progress(job)
        except Exception as exc:  # a damaged job must not hide the others
            progress = {"error": str(exc)}
        ref = str(folder.relative_to(root))
        out.append({"ref": ref, "client": ref.rsplit("/", 1)[0] if "/" in ref else "", "name": folder.name, "brief": _brief_title(job),
                    "progress": progress, "edls": len(_edls(job)), "renders": len(renders),
                    "latest": renders[0] if renders else None,
                    "modified": max([folder.stat().st_mtime] + [r["modified"] for r in renders])})
    return sorted(out, key=lambda j: -j["modified"])


def job(ref: str) -> dict:
    j = Job.resolve(ref)
    text = lambda name: j.path(*name.split("/")).read_text(encoding="utf-8") if j.path(*name.split("/")).exists() else ""  # noqa: E731
    exports = [{"name": p.name, "path": str(p), "kind": "Premiere (OTIO)" if p.suffix == ".otio" else "Premiere (Final Cut 7 XML)"}
               for p in sorted(j.path("renders").glob("*")) if p.suffix in (".otio", ".xml")]
    kinds = {"_cover.jpg": "Cover frame", ".srt": "Subtitle file", "_post.md": "Post caption"}
    extras = [{"name": p.name, "path": str(p), "kind": kind}
              for p in sorted(j.path("renders").glob("*")) for end, kind in kinds.items() if p.name.endswith(end)]
    found, rejects = shots_mod.all_shots(j) if j.catalog.summary().get("metrics") else ([], {})
    return {
        "ref": ref, "root": str(j.root), "brief": text("brief.md"), "notes": text("project.md"),
        "footage": [{"path": str(d), "exists": d.exists()} for d in j.footage_dirs],
        "language": j.config.get("language", "auto"), "events": j.config.get("events", []),
        "camera_setup": {name: cam.model_dump() for name, cam in j.cameras.items()},
        "progress": _progress(j), "shots": {"usable": len(found), "unlabelled": sum(not s.label for s in found), "clips_with_rejects": len(rejects)},
        "edls": _edls(j), "renders": _renders(j), "exports": exports, "extras": extras,
        "has": {"transcript_pack": j.path("edl", "transcript_pack.md").exists(), "footage_log": j.path("edl", "footage_log.md").exists()},
    }


def files(ref: str) -> list[dict]:
    j = Job.resolve(ref)
    out = []
    for r in j.catalog.files():
        i = r.info
        place = sync_mod.placement(j, r)
        out.append({"path": str(r.path), "name": r.path.name, "kind": r.kind, "camera": r.camera, "roll": r.roll, "duration": round(i.duration, 2),
                    "size": [i.width, i.height], "fps": round(i.fps, 2), "audio": i.has_audio, "hdr": i.hdr, "created": i.creation_time,
                    "exists": r.path.exists(), "sync": place.get("method") if place else None})
    return out


def edl(ref: str, name: str = "edl") -> dict:
    j = Job.resolve(ref)
    path = j.path("edl", f"{Path(name).stem}.json")
    parsed = EDL.load(path)

    def source(key: str) -> dict:
        p = j.resolve_media(parsed.sources[key].path) if key in parsed.sources else Path(key)
        row = j.catalog.file_by_path(p)
        return {"file": p.name, "path": str(p), "camera": row.camera if row else ""}

    from . import edit as edit_mod

    segments = [{"id": s.id, "start": round(t, 3), "duration": round(d, 3), "in": s.in_, "out": s.out, "speed": s.speed, "mute": s.mute,
                 "dissolve": s.dissolve, "ramp": bool(s.ramp), "source_duration": round(j.media(j.resolve_media(parsed.sources[s.source].path)).info.duration, 2) if s.source in parsed.sources and j.resolve_media(parsed.sources[s.source].path).exists() else None,
                 "chapter": s.chapter, "note": s.note, "alternates": [a.camera or Path(a.source).name for a in s.alternates], **source(s.source)}
                for s, t, d in parsed.timeline()]
    broll = [{"id": b.id, "start": b.at, "duration": round(b.duration, 3), "note": b.note, **source(b.source)} for b in parsed.broll]
    total = parsed.total_duration
    music = [{"file": Path(m.path).name, "role": m.role, "start": m.at, "duration": m.duration or max(0.0, total - m.at), "gain_db": m.gain_db}
             for m in parsed.music]
    try:
        problems = check(parsed, j.resolve_media, lambda p: j.media(p).info)
    except Exception as exc:
        problems = [str(exc)]
    return {"name": path.stem, "title": parsed.title, "output": parsed.output.model_dump(), "duration": round(total, 3),
            "captions": parsed.captions.model_dump(), "segments": segments, "broll": broll, "music": music,
            "markers": [m.model_dump() for m in parsed.markers], "problems": problems, "undo": edit_mod.history_count(j, path.stem),
            "overlays": [{"id": o.id, "template": o.template, "start": o.at, "duration": o.duration or 0} for o in parsed.overlays]}


def words(ref: str) -> list[dict]:
    """Every transcribed file as phrases of words, for proofreading."""
    j = Job.resolve(ref)
    out = []
    for r in j.catalog.files():
        if r.kind not in ("video", "audio"):
            continue
        t = transcribe_mod.get_transcript(j, r)
        if not t or not t["words"]:
            continue
        fixed = set((j.catalog.get(r.fp, "corrections") or {}).keys())
        phrases = [{"start": p[0]["s"], "end": p[-1]["e"], "words": [{**w, "fixed": str(w["i"]) in fixed} for w in p]}
                   for p in pack_mod.phrases(t["words"])]
        out.append({"path": str(r.path), "name": r.path.name, "language": t["language"], "phrases": phrases})
    return out


def shots(ref: str) -> dict:
    j = Job.resolve(ref)
    found, rejects = shots_mod.all_shots(j)
    names = {e["id"]: e.get("name") or f"event {e['id']}" for e in j.config.get("events", [])}

    def event(clock: float | None) -> str:
        for e in j.config.get("events", []):
            if clock is not None and e["start"] <= clock <= e["end"]:
                return names[e["id"]]
        return ""

    rows = [{**shots_mod.as_dict(s), "name": Path(s.file).name, "duration": round(s.duration, 2), "event": event(s.clock)} for s in found]
    return {"shots": rows, "rejects": [{"file": Path(f).name, "reasons": why} for f, why in rejects.items()]}


def shot_image(ref: str, shot_id: str) -> dict:
    j = Job.resolve(ref)
    return {"path": str(sheets_mod.row_image(j, shots_mod.find(j, shot_id)))}


def styles() -> list[dict]:
    out = []
    for path in sorted(style_mod.styles_root().glob("*/style.json")):
        data = json.loads(path.read_text())
        data["folder"] = str(path.parent)
        data["frames"] = {k: str(path.parent / v) for k, v in data.get("frames", {}).items()}
        try:
            data["defaults"] = style_mod.defaults(data["name"])
        except Exception:
            data["defaults"] = {}
        out.append(data)
    return out


def settings() -> dict:
    root = media_root()
    from . import usage as usage_mod

    return {"repo": str(REPO), "media_root": str(root), "media_root_exists": root.exists(), "cost_cap_usd": usage_mod.default_cap(),
            "media_root_from": "VX_MEDIA_ROOT" if os.environ.get("VX_MEDIA_ROOT") else "vx.toml",
            "styles_root": str(style_mod.styles_root()),
            "doctor": [{"name": n, "status": s, "detail": d} for n, s, d in doctor_mod.checks()]}


def roots(ref: str | None = None) -> dict:
    """Folders the UI may serve files from."""
    from . import graphics

    out = [str(media_root()), str(style_mod.styles_root())]
    if ref:
        j = Job.resolve(ref)
        out += [str(j.root)] + [str(d) for d in j.footage_dirs]
    return {"roots": out + [str(graphics.PRESETS / "logos")]}  # last, so the job folder keeps its place in the list


def save_brief(ref: str, text: str) -> dict:
    j = Job.resolve(ref)
    j.path("brief.md").write_text(text, encoding="utf-8")
    return {"saved": str(j.path("brief.md"))}


def create(ref: str, footage: list[str], brief: str = "", language: str = "") -> dict:
    ref = ref.strip().strip("/")
    if not _REF.match(ref) or any(part.startswith(".") for part in ref.split("/")):
        raise ValueError("Use a name like client/job: letters, numbers, spaces, dots and dashes only.")
    if (media_root() / ref / "job.yaml").exists():
        raise ValueError(f"A job named '{ref}' already exists.")
    folders = [Path(f).expanduser() for f in footage if f.strip()]
    missing = [str(f) for f in folders if not f.is_dir()]
    if not folders or missing:
        raise ValueError("Footage folder not found: " + ", ".join(missing) if missing else "Give at least one footage folder.")
    j = Job.create(ref, folders)
    if language:
        j.update_config(language=language)
    if brief.strip():
        j.path("brief.md").write_text(brief.strip() + "\n", encoding="utf-8")
    return {"ref": ref, "root": str(j.root)}


def templates() -> dict:
    from . import graphics

    return {"templates": [t for t in graphics.templates() if not t.get("internal")], "shapes": list(graphics.SHAPES),
            "presets": sorted(p.stem for p in graphics.PRESETS.glob("*.yaml"))}


def presets() -> dict:
    """Saved looks, and which client folders have none of their own."""
    from . import graphics

    saved = graphics.presets()
    root = media_root()
    clients = sorted({str(f.relative_to(root)).split("/")[0] for f in _job_dirs(root) if len(f.relative_to(root).parts) > 1})
    return {"presets": saved, "keys": list(graphics.PRESET_KEYS), "clients": clients, "folder": str(graphics.PRESETS)}


def save_preset(name: str, values: dict | None = None) -> dict:
    from . import graphics

    return graphics.save_preset(name, values or {})


def template_preview(name: str, data: dict | None = None, shape: str = "9:16", duration: float | None = None, ref: str = "",
                     preset: str = "", look: dict | None = None) -> dict:
    """The template as a page the UI can show and play. Draws nothing to disk."""
    from urllib.parse import quote

    from . import graphics

    meta = graphics.template(name)
    width, height = graphics.SHAPES.get(shape, graphics.SHAPES["9:16"])
    saved = graphics.preset(preset or (graphics.preset_name(Job.resolve(ref)) if ref else None))
    if look is not None:  # a whole look being tried in the UI, not saved yet: only the default preset lies under it
        saved = graphics.preset(None)
        tried = {k: v for k, v in look.items() if k in graphics.PRESET_KEYS and str(v or "").strip()}
        if tried.get("logo") and not Path(tried["logo"]).expanduser().is_absolute():
            tried["logo"] = str((graphics.PRESETS / tried["logo"]).resolve())
        if tried.get("logo") and not Path(tried["logo"]).expanduser().is_file():
            tried.pop("logo")  # a path still being typed
        saved = {**saved, **tried}
    look = saved
    if meta["renderer"] == "remotion":  # no page to play: show one drawn frame
        import base64

        picture = graphics.still(meta, graphics.values(meta, data or {}), look, width, height, float(duration or meta["duration"]), 30)
        kind = "png" if meta["kind"] == "overlay" else "jpeg"
        html = ('<!doctype html><body style="margin:0;background:#000 repeating-conic-gradient(#2a2a2a 0% 25%, #1c1c1c 0% 50%) 0 0/24px 24px">'
                f'<img style="display:block;width:100vw;height:100vh;object-fit:contain" src="data:image/{kind};base64,{base64.b64encode(picture).decode()}">')
        return {"html": html, "width": width, "height": height, "still": True}
    link = lambda p: f"/api/media?path={quote(str(p))}" + (f"&job={quote(ref)}" if ref else "")  # noqa: E731
    html = graphics.page(meta, graphics.values(meta, data or {}), look, width, height, float(duration or meta["duration"]), 30, link=link, preview=True)
    return {"html": html, "width": width, "height": height}


def save_graphic(ref: str, spec: dict) -> dict:
    """Store a graphic's settings in the job so `vx graphic` can make it."""
    from . import graphics
    from .shorts import slug

    j = Job.resolve(ref)
    meta = graphics.template(spec.get("template", ""))
    graphics.values(meta, spec.get("data", {}))
    if meta["kind"] != "video":
        raise ValueError(f"'{meta['name']}' is drawn over a cut. Ask the editor to add it to an edit.")
    name = f"graphic_{slug(spec.get('title') or meta['name'])}"
    j.path("edl", f"{name}.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"spec": name}


def edit_edl(ref: str, name: str, op: dict | None = None) -> dict:
    """One hand-made change to a cut (trim, move, remove, set), or {"do": "undo"}."""
    from . import edit as edit_mod

    j = Job.resolve(ref)
    if (op or {}).get("do") == "undo":
        return edit_mod.undo(j, name)
    return edit_mod.apply(j, name, op or {})


def save_cameras(ref: str, cameras: dict | None = None) -> dict:
    """Store the job's cameras (name, which files, LUT). Proxies made with another LUT are remade by the next `vx ingest`."""
    from .ingest import get_proxy

    j = Job.resolve(ref)
    clean: dict[str, dict] = {}
    for name, cfg in (cameras or {}).items():
        name = str(name).strip()
        if not re.fullmatch(r"[\w .-]+", name):
            raise ValueError(f"Camera name '{name}': use letters, numbers, spaces, dots and dashes only.")
        extra = sorted(set(cfg) - {"match", "lut", "log"})
        if extra:
            raise ValueError(f"camera '{name}': unknown setting {', '.join(extra)}")
        match = str(cfg.get("match") or "").strip()
        if not match:
            raise ValueError(f"camera '{name}': say which files are this camera's, for example {name}/* for a folder of that name.")
        lut = str(cfg.get("lut") or "").strip()
        if lut:
            path = Path(lut).expanduser()
            if not path.is_file() or path.suffix.lower() != ".cube":
                raise ValueError(f"camera '{name}': the LUT must be a .cube file that exists: {lut}")
            lut = str(path.resolve())
        clean[name] = {"match": match, "lut": lut or None, "log": str(cfg.get("log") or "").strip()[:30] or None}
    counts = j.save_cameras(clean)
    stale = sum(1 for r in j.catalog.files("video") if j.catalog.get(r.fp, "proxy") and not get_proxy(j, r))
    return {"cameras": {name: cam.model_dump() for name, cam in j.cameras.items()}, "files": counts, "proxies_to_remake": stale,
            "unmatched": [name for name in clean if not counts.get(name)]}


BROWSE_TYPES = {
    "lut": (".cube",),
    "image": (".jpg", ".jpeg", ".png", ".webp", ".svg"),
    "audio": (".wav", ".mp3", ".m4a", ".aac", ".aif", ".aiff", ".flac"),
    "video": (".mp4", ".mov", ".m4v", ".mxf", ".mts", ".avi", ".mkv"),
}


def browse(path: str = "", kind: str = "folder") -> dict:
    """One folder's contents for the UI's file chooser: sub-folders, and the files of the wanted kind. Names only.

    Only the home folder, connected drives and the media root can be looked into.
    """
    if kind != "folder" and kind not in BROWSE_TYPES:
        raise ValueError(f"Unknown kind '{kind}'.")
    home = Path.home()
    places = [{"name": "Home", "path": str(home)}]
    for name in ("Desktop", "Downloads", "Movies", "Pictures", "Music"):
        if (home / name).is_dir():
            places.append({"name": name, "path": str(home / name)})
    volumes = Path("/Volumes")
    if volumes.is_dir():
        places += [{"name": f"Drive: {v.name}", "path": str(v)} for v in sorted(volumes.iterdir()) if v.is_dir() and not v.name.startswith(".") and v.resolve().parent == volumes]  # not the startup disk's own link
    root = media_root()
    if root.is_dir():
        places.append({"name": "Jobs", "path": str(root)})
    allowed = [home.resolve(), volumes, root.resolve()]
    here = Path(path).expanduser().resolve() if path else home.resolve()
    if not any(here == a or a in here.parents for a in allowed):
        raise ValueError("That folder cannot be opened from here. Choose one under your home folder or a connected drive.")
    if not here.is_dir():
        raise ValueError(f"Not a folder: {here}")
    entries, hidden = [], 0
    try:
        children = sorted(here.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except PermissionError:
        raise ValueError(f"macOS does not let this app read {here}. Allow it in System Settings, Privacy & Security, Files and Folders.") from None
    for child in children:
        if child.name.startswith(".") or child.name.endswith((".app", ".photoslibrary")):
            continue
        if child.is_dir():
            entries.append({"name": child.name, "path": str(child), "dir": True})
        elif kind != "folder" and child.suffix.lower() in BROWSE_TYPES[kind]:
            entries.append({"name": child.name, "path": str(child), "dir": False})
        elif kind != "folder":
            hidden += 1
    parent = here.parent if any(here.parent == a or a in here.parent.parents for a in allowed) else None
    return {"path": str(here), "parent": str(parent) if parent else None, "places": places, "entries": entries[:2000], "hidden": hidden}


def search(query: str, client: str = "") -> dict:
    from . import search as search_mod

    return search_mod.search(query, client or None)


def usage(ref: str) -> dict:
    from . import usage as usage_mod

    return usage_mod.summary(Job.resolve(ref))


def record_usage(ref: str, cost_usd: float, seconds: float = 0, session: str = "") -> dict:
    from . import usage as usage_mod

    return usage_mod.record(Job.resolve(ref), cost_usd, seconds, session)


def set_cap(ref: str, cap: float | None = None) -> dict:
    from . import usage as usage_mod

    return usage_mod.set_cap(Job.resolve(ref), None if cap is None else float(cap))


CALLS = {f.__name__: f for f in (jobs, job, files, edl, words, shots, shot_image, styles, settings, roots, save_brief, create,
                                 templates, template_preview, save_graphic, usage, record_usage, set_cap, presets, save_preset, search, browse, save_cameras, edit_edl)}
