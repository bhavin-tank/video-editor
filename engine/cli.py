"""vx: command-line entry point for the engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer

from . import analyse as analyse_mod
from . import beats as beats_mod
from . import doctor as doctor_mod
from . import export as export_mod
from . import graphics as graphics_mod
from . import ingest as ingest_mod
from . import multicam as multicam_mod
from . import pack as pack_mod
from . import render as render_mod
from . import repurpose as repurpose_mod
from . import sheets as sheets_mod
from . import shorts as shorts_mod
from . import shots as shots_mod
from . import style as style_mod
from . import sync as sync_mod
from . import transcribe as transcribe_mod
from . import verify as verify_mod
from .edl import EDL, check
from .ff import probe
from .job import Job, media_root

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Local AI video editing engine.")


def _edl_path(job: Job, edl: Optional[Path]) -> Path:
    if edl is None:
        return job.path("edl", "edl.json")
    return edl if edl.is_absolute() or edl.exists() else job.path("edl", str(edl))


def _load(job: Job, edl: Optional[Path]) -> EDL:
    path = _edl_path(job, edl)
    if not path.exists():
        typer.echo(f"No EDL at {path}")
        raise typer.Exit(1)
    parsed = EDL.load(path)
    problems = check(parsed, job.resolve_media, lambda p: job.media(p).info)
    if problems:
        typer.echo("EDL problems:\n" + "\n".join(f"  - {p}" for p in problems))
        raise typer.Exit(1)
    return parsed


@app.command()
def doctor() -> None:
    """Check tools, models, fonts, disk and memory."""
    rows = doctor_mod.checks()
    mark = {"ok": "ok  ", "warn": "WARN", "fail": "FAIL"}
    for name, status, detail in rows:
        typer.echo(f"[{mark[status]}] {name}: {detail}")
    if any(s == "fail" for _, s, _ in rows):
        raise typer.Exit(1)


@app.command()
def new(job: str, footage: list[Path] = typer.Option(..., "--footage", "-f", help="Folder(s) of raw files, read in place.")) -> None:
    """Create a job folder under the media root."""
    for f in footage:
        if not f.exists():
            typer.echo(f"Footage folder not found: {f}")
            raise typer.Exit(1)
    j = Job.create(job, footage)
    typer.echo(f"Created {j.root}")


@app.command()
def ingest(job: str, no_proxies: bool = False, force: bool = typer.Option(False, help="Redo proxies even if cached.")) -> None:
    """Inventory footage and build proxies. Files already analysed are skipped."""
    j = Job.resolve(job)
    stats = ingest_mod.ingest(j, proxies=not no_proxies, force=force, log=typer.echo)
    typer.echo(json.dumps(stats))


@app.command()
def status(job: str) -> None:
    """Show what is already analysed for this job."""
    j = Job.resolve(job)
    typer.echo(f"job: {j.root}\nmedia root: {media_root()}")
    for step, n in j.catalog.summary().items():
        typer.echo(f"  {step}: {n}")
    total = sum(r.info.duration for r in j.catalog.files("video"))
    typer.echo(f"  video duration: {total / 60:.1f} min")


@app.command()
def files(job: str) -> None:
    """List cataloged files with their key facts, as JSON lines."""
    j = Job.resolve(job)
    for r in j.catalog.files():
        i = r.info
        typer.echo(json.dumps({
            "path": str(r.path), "kind": r.kind, "camera": r.camera, "roll": r.roll, "duration": round(i.duration, 2),
            "size": [i.width, i.height], "fps": round(i.fps, 2), "audio": i.has_audio, "hdr": i.hdr, "created": i.creation_time,
        }))


@app.command()
def validate(job: str, edl: Optional[Path] = typer.Argument(None)) -> None:
    """Check an EDL against the real files."""
    parsed = _load(Job.resolve(job), edl)
    typer.echo(f"OK: {len(parsed.segments)} segments, {parsed.total_duration:.2f}s")


@app.command()
def render(job: str, edl: Optional[Path] = typer.Argument(None), final: bool = typer.Option(False, help="Full quality from the original files."),
           check_result: bool = typer.Option(True, "--verify/--no-verify")) -> None:
    """Render an EDL. Draft by default; unchanged segments come from cache."""
    j = Job.resolve(job)
    parsed = _load(j, edl)
    try:
        out, stats = render_mod.render(j, parsed, "final" if final else "draft", log=typer.echo)
    except ValueError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1)
    typer.echo(f"wrote {out}\n{json.dumps(stats)}")
    if check_result:
        _report(verify_mod.verify(out, parsed))


def _report(report: dict) -> None:
    typer.echo(f"duration {report['duration']}s (expected {report['expected_duration']}s), "
               f"loudness {report['integrated_lufs']} LUFS, peak {report['true_peak_dbfs']} dBFS")
    if report["cut_sheet"]:
        typer.echo(f"cut sheet: {report['cut_sheet']}")
    if report["problems"]:
        typer.echo("PROBLEMS:\n" + "\n".join(f"  - {p}" for p in report["problems"]))
        raise typer.Exit(2)
    typer.echo("verify: ok")


@app.command()
def verify(job: str, video: Path, edl: Optional[Path] = typer.Argument(None)) -> None:
    """Measure a rendered video against its EDL."""
    _report(verify_mod.verify(video, _load(Job.resolve(job), edl)))


@app.command()
def export(job: str, edl: Optional[Path] = typer.Argument(None)) -> None:
    """Write a Premiere Pro timeline (.otio and Final Cut 7 XML)."""
    j = Job.resolve(job)
    path = _edl_path(j, edl)
    written = export_mod.export(j, _load(j, edl), j.path("renders"), path.stem)
    for kind, p in written.items():
        typer.echo(f"{kind}: {p}")


@app.command()
def batch(job: str, edls: Optional[list[Path]] = typer.Argument(None, help="EDL files. With --all: every EDL in the job."),
          every: bool = typer.Option(False, "--all", help="Every EDL in the job's edl folder."),
          final: bool = typer.Option(False, help="Full quality from the original files."),
          timeline: bool = typer.Option(False, "--export", help="Also write the Premiere timeline of each."),
          force: bool = typer.Option(False, help="Render again even when a render newer than the EDL exists.")) -> None:
    """Render several EDLs one after another. A failure does not stop the rest; the summary lists every result."""
    from .api import _edls

    j = Job.resolve(job)
    paths = [j.path("edl", e["file"]) for e in _edls(j)] if every else [_edl_path(j, e) for e in (edls or [])]
    if not paths:
        typer.echo("Name the EDLs to render, or use --all.")
        raise typer.Exit(1)
    mode = "final" if final else "draft"
    results: list[tuple[str, str]] = []
    for n, path in enumerate(paths, 1):
        typer.echo(f"[{n}/{len(paths)}] {path.name}")
        try:
            if not path.exists():
                results.append((path.name, "FAILED: no such EDL in the job"))
                continue
            parsed = _load(j, path)
            done = sorted(j.path("renders").glob(f"{parsed.title}_{mode}_v*.mp4"), key=lambda p: p.stat().st_mtime)
            if done and not force and done[-1].stat().st_mtime > path.stat().st_mtime:
                results.append((path.name, f"up to date: {done[-1].name}"))
            else:
                out, _ = render_mod.render(j, parsed, mode, log=typer.echo)
                report = verify_mod.verify(out, parsed)
                results.append((path.name, f"ok: {out.name}" if not report["problems"] else f"CHECK: {out.name}: " + "; ".join(report["problems"])))
            if timeline:
                export_mod.export(j, parsed, j.path("renders"), path.stem)
        except typer.Exit:
            results.append((path.name, "FAILED: the EDL has problems (vx validate shows them)"))
        except Exception as exc:  # one bad edit must not cost the rest of an overnight run
            results.append((path.name, f"FAILED: {str(exc).strip().splitlines()[-1] if str(exc).strip() else type(exc).__name__}"))
    typer.echo("\nsummary")
    for name, result in results:
        typer.echo(f"  {name}: {result}")
    bad = sum(not r.startswith(("ok", "up to date")) for _, r in results)
    typer.echo(f"{len(results) - bad} of {len(results)} fine" + (f", {bad} need attention" if bad else ""))
    if bad:
        raise typer.Exit(2)


def _rows(j: Job, only: Optional[list[Path]], roll: Optional[str] = None):
    if only:
        return [j.media(p) for p in only]
    rows = [r for r in j.catalog.files() if r.kind in ("video", "audio")]
    return [r for r in rows if not roll or r.roll == roll]


@app.command()
def transcribe(job: str, only: Optional[list[Path]] = typer.Argument(None, help="Specific files; default all footage."),
               language: Optional[str] = typer.Option(None, "--language", "-l", help="hi, gu, en or auto. Default: job.yaml."),
               force: bool = False) -> None:
    """Speech to word-timed text. Files already transcribed are skipped."""
    j = Job.resolve(job)
    if language and j.config.get("language") != language:
        # every later step (pack, captions, autocut) reads the job's language; a language given only here left them looking for another transcript
        j.update_config(language=language)
        typer.echo(f"The job's language is now '{language}' (saved in job.yaml).")
    done = cached = 0
    for row in _rows(j, only):
        if not row.info.has_audio:
            continue
        t, hit = transcribe_mod.transcribe(j, row, language, force)
        cached += hit
        done += not hit
        doubt = f"  CHECK: {t['weak_stretches']} stretch(es) may be wrong" if t.get("weak_stretches") else ""
        typer.echo(f"{'cached' if hit else 'done  '} {row.path.name}: {len(t['words'])} words ({t['language']}){doubt}")
    typer.echo(json.dumps({"transcribed": done, "cached": cached}))


@app.command()
def pack(job: str, only: Optional[list[Path]] = typer.Argument(None)) -> None:
    """Write the transcript pack the editor reads (edl/transcript_pack.md)."""
    j = Job.resolve(job)
    out = j.path("edl", "transcript_pack.md")
    out.write_text(pack_mod.transcript_pack(j, [r for r in _rows(j, only) if r.kind == "video"]), encoding="utf-8")
    typer.echo(str(out))


@app.command()
def words(job: str, file: Path, start: float = typer.Option(0, "--from"), end: float = typer.Option(1e9, "--to")) -> None:
    """Word-level timings for one file: index, start, end, text."""
    j = Job.resolve(job)
    t = transcribe_mod.get_transcript(j, j.media(file))
    if t is None:
        typer.echo("Not transcribed yet. Run: vx transcribe")
        raise typer.Exit(1)
    for w in t["words"]:
        if w["e"] >= start and w["s"] <= end:
            typer.echo(f"#{w['i']}\t{w['s']:.2f}\t{w['e']:.2f}\t{w['w']}")


@app.command()
def correct(job: str, file: Path, index: int, text: str = typer.Argument("", help="New text; empty removes the word.")) -> None:
    """Fix one transcribed word permanently (used by every later caption)."""
    j = Job.resolve(job)
    transcribe_mod.correct(j, j.media(file), index, text)
    typer.echo(f"word #{index} -> '{text}'")


@app.command()
def view(job: str, file: Path, start: float, end: float, frames: int = 8) -> None:
    """Filmstrip + waveform image of a time range, for close inspection."""
    j = Job.resolve(job)
    out = j.path("cache", f"view_{file.stem}_{start:.2f}_{end:.2f}.jpg")
    typer.echo(str(pack_mod.timeline_view(file, start, end, out, frames)))


@app.command()
def autocut(job: str, only: Optional[list[Path]] = typer.Argument(None), title: str = "edit", width: int = 1080, height: int = 1920,
            fps: float = 30, max_gap: float = typer.Option(0.45, help="Silences longer than this are removed."),
            out: str = "edl.json") -> None:
    """Starting EDL: all speech kept, silences removed, cuts on word edges."""
    j = Job.resolve(job)
    rows = [r for r in _rows(j, only) if r.kind == "video" and r.roll != "b-roll"]
    made = pack_mod.autocut(j, rows, title, width, height, fps, max_gap)
    path = j.path("edl", out)
    made.save(path)
    typer.echo(f"{path}: {len(made.segments)} segments, {made.total_duration:.1f}s")


@app.command()
def log(job: str, faces: bool = typer.Option(True, "--faces/--no-faces"), force: bool = False) -> None:
    """Measure every clip once: sharpness, shake, exposure, loudness, faces. Then write the footage log."""
    j = Job.resolve(job)
    typer.echo(json.dumps(ingest_mod.ingest(j, log=typer.echo)))
    rows = j.catalog.files("video")
    done = 0
    for n, row in enumerate(rows, 1):
        _, hit = analyse_mod.metrics(j, row, force)
        hit2 = True
        if faces:
            _, hit2 = analyse_mod.faces(j, row, force)
        if not (hit and hit2):
            done += 1
            typer.echo(f"[{n}/{len(rows)}] measured {row.path.name}")
    out = j.path("edl", "footage_log.md")
    out.write_text(shots_mod.footage_log(j), encoding="utf-8")
    found, rejects = shots_mod.all_shots(j)
    typer.echo(json.dumps({"clips": len(rows), "measured_now": done, "usable_shots": len(found),
                           "unlabelled": sum(not s.label for s in found), "clips_with_rejects": len(rejects)}))
    typer.echo(str(out))


@app.command()
def shots(job: str, as_json: bool = typer.Option(False, "--json")) -> None:
    """Rewrite and show the footage log (or JSON lines)."""
    j = Job.resolve(job)
    if as_json:
        for s in shots_mod.all_shots(j)[0]:
            typer.echo(json.dumps(shots_mod.as_dict(s), ensure_ascii=False))
        return
    out = j.path("edl", "footage_log.md")
    out.write_text(shots_mod.footage_log(j), encoding="utf-8")
    typer.echo(out.read_text())


@app.command()
def sheets(job: str, all_shots: bool = typer.Option(False, "--all", help="Include shots that already have a label.")) -> None:
    """Contact sheets of shots still to be labelled. Prints each image with the shot ids on it."""
    j = Job.resolve(job)
    todo = [s for s in shots_mod.all_shots(j)[0] if all_shots or not s.label]
    for path, ids in sheets_mod.contact_sheets(j, todo):
        typer.echo(f"{path}\t{' '.join(ids)}")
    if not todo:
        typer.echo("Every shot is already labelled.")


@app.command()
def label(job: str, labels_file: Path) -> None:
    """Save shot labels from a JSON file: {"<shot id>": {"moment": "...", "people": "...", "shot": "...", "emotion": "..."}}."""
    j = Job.resolve(job)
    n = shots_mod.set_labels(j, json.loads(labels_file.read_text()))
    j.path("edl", "footage_log.md").write_text(shots_mod.footage_log(j), encoding="utf-8")
    typer.echo(f"saved {n} labels")


@app.command()
def beats(job: str, song: Path) -> None:
    """Tempo, beat count and energy curve of a song. Cached."""
    j = Job.resolve(job)
    d, hit = beats_mod.song(j, j.resolve_media(str(song)))
    energy = "".join(" .:-=+*#%@"[min(9, int(e * 7))] for e in d["energy"])
    typer.echo(f"{'cached' if hit else 'analysed'}: {d['duration']}s, {d['tempo']} BPM, {len(d['beats'])} beats, first at {d['beats'][0] if d['beats'] else '-'}s")
    typer.echo(f"energy per second (quiet ' ' to loud '@'):\n{energy}")


@app.command()
def beatcut(job: str, picks_file: Path, out: str = "highlight.json") -> None:
    """Build an EDL that cuts the picked shots on the song's beats."""
    j = Job.resolve(job)
    spec = json.loads(picks_file.read_text())
    by_id = {s.id: s for s in shots_mod.all_shots(j)[0]}
    missing = [p["shot"] for p in spec["picks"] if p["shot"] not in by_id]
    if missing:
        typer.echo(f"Unknown shot ids: {', '.join(missing)}")
        raise typer.Exit(1)
    song = j.resolve_media(spec["song"])
    d = style_mod.defaults(spec["style"]) if spec.get("style") else {}
    pace = d.get("beats", {"loud": 2, "quiet": 4})
    made, notes = beats_mod.beatcut(
        j, spec.get("title", "highlight"), song, spec["picks"], by_id, spec.get("song_start", 0.0), spec.get("length"),
        spec.get("width", d.get("width", 1080)), spec.get("height", d.get("height", 1920)), spec.get("fps", d.get("fps", 30)),
        beats_loud=pace["loud"], beats_quiet=pace["quiet"])
    if d:
        typer.echo(f"style '{spec['style']}': {pace['loud']} beats per shot on loud parts, {pace['quiet']} on quiet parts")
    path = j.path("edl", out)
    made.save(path)
    grid = beats_mod.song(j, song)[0]["beats"]
    typer.echo(f"{path}: {len(made.segments)} shots, {made.total_duration:.1f}s, {beats_mod.on_beat_share(made, grid) * 100:.0f}% of cuts on a beat")
    for note in notes:
        typer.echo(f"note: {note}")


@app.command()
def sync(job: str, force: bool = False) -> None:
    """Place every clip on one master clock by matching sound (recorder or main camera)."""
    j = Job.resolve(job)
    typer.echo(json.dumps(sync_mod.sync(j, force, log=typer.echo)))
    j.path("edl", "footage_log.md").write_text(shots_mod.footage_log(j), encoding="utf-8")


@app.command()
def events(job: str, name: Optional[list[str]] = typer.Option(None, "--name", help="ID=NAME, e.g. --name 2=pheras. Repeatable."),
           gap: float = typer.Option(sync_mod.EVENT_GAP / 60, help="Minutes without footage that separate two events.")) -> None:
    """Group synced clips into events by time, name them, and save the map in job.yaml."""
    j = Job.resolve(job)
    found = sync_mod.events(j, gap * 60)
    for item in name or []:
        key, _, value = item.partition("=")
        for e in found:
            if str(e["id"]) == key:
                e["name"] = value
    j.update_config(events=found)
    for e in found:
        typer.echo(f"{e['id']}. {e['name'] or '(unnamed)'}  clock {e['start']:.0f}-{e['end']:.0f}s ({(e['end'] - e['start']) / 60:.1f} min)  "
                   f"{e['clips']} clips  cameras: {', '.join(e['cameras'])}")


@app.command()
def multicam(job: str, spec_file: Path) -> None:
    """Build a chapter EDL that cuts between synced cameras over stretches of the master clock."""
    j = Job.resolve(job)
    spec = json.loads(spec_file.read_text())
    made, notes = multicam_mod.multicam(
        j, spec["title"], [tuple(r) for r in spec["ranges"]], spec.get("cameras"), spec.get("min_hold", 4.0), spec.get("max_hold", 10.0),
        spec.get("width", 1920), spec.get("height", 1080), spec.get("fps", 30), spec.get("chapter", spec["title"]))
    path = j.path("edl", spec.get("out", f"ch_{spec['title']}.json"))
    made.save(path)
    used: dict[str, float] = {}
    for seg in made.segments:
        cam = (seg.note or "?").split()[0]
        used[cam] = used.get(cam, 0) + seg.duration
    share = ", ".join(f"{c} {d:.0f}s" for c, d in sorted(used.items()))
    typer.echo(f"{path}: {len(made.segments)} cuts, {made.total_duration:.1f}s ({share})")
    for note in notes:
        typer.echo(f"note: {note}")


@app.command()
def film(job: str, title: str, chapters: list[Path] = typer.Argument(..., help="Chapter EDLs in order.")) -> None:
    """Join chapter EDLs into one film EDL. Render and export it like any other."""
    j = Job.resolve(job)
    parts = [_load(j, c) for c in chapters]
    made = multicam_mod.merge(title, parts)
    path = j.path("edl", f"{title}.json")
    made.save(path)
    typer.echo(f"{path}: {len(parts)} chapters, {len(made.segments)} cuts, {made.total_duration / 60:.1f} min")


@app.command()
def shorts(job: str, picks_file: Path) -> None:
    """Build one EDL per picked moment of a long recording, best score first."""
    j = Job.resolve(job)
    try:
        made = shorts_mod.build_all(j, json.loads(picks_file.read_text()))
    except (ValueError, FileNotFoundError) as exc:
        typer.echo(f"Picks problem: {exc}")
        raise typer.Exit(1)
    for c in made:
        typer.echo(f"{c['rank']}. {c['edl']}: {c['duration']}s, {c['segments']} segments, score {c['score']}  opens: {c['opens_with'][:60]}")
        for note in c["notes"]:
            typer.echo(f"   note: {note}")
    typer.echo(str(j.path("edl", "shorts.json")))


@app.command()
def reshape(job: str, edl: Optional[Path] = typer.Argument(None),
            to: list[str] = typer.Option(..., "--to", help="9:16, 4:5, 1:1 or 16:9. Repeatable."),
            mode: Optional[str] = typer.Option(None, help="fill, fit or blur for every clip. Default: keep each clip's own.")) -> None:
    """Write the same cut in other shapes (new EDL files next to the original)."""
    j = Job.resolve(job)
    parsed = _load(j, edl)
    if mode not in (None, "fill", "fit", "blur"):
        typer.echo("mode must be fill, fit or blur")
        raise typer.Exit(1)
    for shape in to:
        try:
            made = repurpose_mod.reshape(parsed, shape, mode)
        except ValueError as exc:
            typer.echo(str(exc))
            raise typer.Exit(1)
        path = j.path("edl", f"{made.title}.json")
        made.save(path)
        typer.echo(f"{path}: {made.output.width}x{made.output.height}")
        for line in repurpose_mod.crop_report(j, made):
            typer.echo(f"   {line}")


@app.command()
def translate(job: str, language: str = typer.Argument(..., help="Language of the translation: en, hi or gu."),
              edl: Optional[Path] = typer.Option(None, "--edl", help="Only the lines this cut keeps."),
              save: Optional[Path] = typer.Option(None, "--save", help="A filled-in sheet to store."),
              only: Optional[list[Path]] = typer.Option(None, "--file", help="Without --edl: these files. Default all.")) -> None:
    """Write the sheet of lines to translate, or store a filled-in sheet permanently."""
    j = Job.resolve(job)
    if save:
        sheet = json.loads(save.read_text())
        sheet["language"] = language
        for name, n in repurpose_mod.save_sheet(j, sheet).items():
            typer.echo(f"{name}: {n} lines saved ({language})")
        return
    parsed = _load(j, edl) if edl else None
    rows = [] if parsed else [r for r in _rows(j, only) if r.kind in ("video", "audio")]
    sheet = repurpose_mod.translation_sheet(j, language, parsed, rows)
    out = j.path("edl", f"translate_{language}.json")
    out.write_text(json.dumps(sheet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    todo = sum(1 for l in sheet["lines"] if not l["text"])
    typer.echo(f"{out}: {len(sheet['lines'])} lines, {todo} to translate (from {sheet['from'] or 'unknown'} to {language})")


@app.command()
def srt(job: str, edl: Optional[Path] = typer.Argument(None), max_words: int = 8) -> None:
    """Write a subtitle file (.srt) for a cut, translated if the EDL asks for a translation."""
    j = Job.resolve(job)
    parsed = _load(j, edl)
    try:
        text = repurpose_mod.srt(j, parsed, max_words)
    except ValueError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1)
    if not text:
        typer.echo("No transcript for this cut.")
        raise typer.Exit(1)
    lang = parsed.captions.translation or parsed.captions.language or j.config.get("language", "auto")
    out = j.path("renders", f"{_edl_path(j, edl).stem}_{lang}.srt")
    out.write_text(text, encoding="utf-8")
    typer.echo(f"{out}: {text.count(' --> ')} subtitles")


@app.command()
def cover(job: str, edl: Optional[Path] = typer.Argument(None),
          at: Optional[float] = typer.Option(None, "--at", help="Timeline time of the frame to export. Without it: a sheet to choose from."),
          count: int = 12) -> None:
    """Cover frame: a sheet of candidates, or one full-size still from the original file."""
    j = Job.resolve(job)
    parsed = _load(j, edl)
    stem = _edl_path(j, edl).stem
    if at is None:
        out, times = repurpose_mod.cover_sheet(j, parsed, j.path("cache", f"covers_{stem}.jpg"), count)
        typer.echo(f"{out}\ntimes: {' '.join(f'{t:.2f}' for t in times)}")
        return
    try:
        out = repurpose_mod.cover(j, parsed, at, j.path("renders", f"{stem}_cover.jpg"))
    except ValueError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1)
    typer.echo(str(out))


@app.command()
def templates(name: Optional[str] = typer.Argument(None)) -> None:
    """List graphic templates, or show one template's fields."""
    if name:
        try:
            typer.echo(json.dumps(graphics_mod.template(name), indent=2, ensure_ascii=False))
        except ValueError as exc:
            typer.echo(str(exc))
            raise typer.Exit(1)
        return
    for t in graphics_mod.templates():
        kind = "over a cut" if t["kind"] == "overlay" else "whole video"
        typer.echo(f"{t['name']:<20} {kind:<12} {t['duration']:g}s  {t['about']}")
        typer.echo(f"{'':<20} fields: {', '.join(f['id'] for f in t['fields'])}")


@app.command()
def graphic(job: str, spec_file: Path) -> None:
    """Make a whole video from a template (invitation, greeting, quote, slideshow). Spec: template, title, data, shape, duration, music."""
    j = Job.resolve(job)
    try:
        if not spec_file.exists():
            spec_file = j.path("edl", str(spec_file))
        out, report = graphics_mod.make(j, json.loads(spec_file.read_text(encoding="utf-8")), log=typer.echo)
    except (ValueError, FileNotFoundError, graphics_mod.FFError) as exc:
        typer.echo(f"Graphic problem: {exc}")
        raise typer.Exit(1)
    typer.echo(f"wrote {out}")
    loud = f"loudness {report['integrated_lufs']} LUFS" if report["integrated_lufs"] is not None else "no music (silent track)"
    typer.echo(f"duration {report['duration']}s, {report['size'][0]}x{report['size'][1]}, {loud}")
    typer.echo(f"frames: {report['sheet']}")


style_app = typer.Typer(no_args_is_help=True, help="Learn, inspect and check editing styles from reference videos.")
app.add_typer(style_app, name="style")


@app.command()
def explainer(job: str, spec_file: Path, plan: bool = typer.Option(False, "--plan", help="Only check the settings and show each scene's timing.")) -> None:
    """An explainer video: template scenes in order, each with its own voice recording, music kept under the voice."""
    from . import graphics as graphics_mod

    j = Job.resolve(job)
    path = spec_file if spec_file.exists() else j.path("edl", str(spec_file))
    if not path.exists():
        typer.echo(f"No file at {path}")
        raise typer.Exit(1)
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
        shown = graphics_mod.story_plan(j, spec)
        for s in shown["scenes"]:
            voice = f", voice {s['spoken']:.1f}s" if s["voice"] else ""
            typer.echo(f"scene {s['n']}: {s['template']} at {s['at']:.1f}s for {s['duration']:.1f}s{voice}")
            for note in s["notes"]:
                typer.echo(f"  note: {note}")
        typer.echo(f"total {shown['duration']:.1f}s, {shown['shape']}" + (", with music" if shown["music"] else ""))
        if plan:
            return
        out, report = graphics_mod.story(j, spec, log=typer.echo)
    except (ValueError, FileNotFoundError) as exc:
        typer.echo(str(exc))
        raise typer.Exit(1)
    loud = f", loudness {report['integrated_lufs']} LUFS" if report["integrated_lufs"] is not None else ", silent"
    typer.echo(f"wrote {out}\nduration {report['duration']}s (expected {report['expected_duration']}s), {report['size'][0]}x{report['size'][1]}{loud}")
    typer.echo(f"frames (one per scene): {report['sheet']}")
    if abs(report["duration"] - report["expected_duration"]) > 0.2:
        typer.echo("PROBLEM: the video is not the planned length")
        raise typer.Exit(2)


def _style_summary(data: dict) -> str:
    m = data["measured"]
    lines = [f"style: {data['name']}  (from {data['reference']})",
             f"format: {m['width']}x{m['height']} at {m['fps']} fps, {m['duration']}s",
             f"pacing: {m['cuts']} cuts, {m['cuts_per_minute']} per minute; shot length median {m['shot_length']['median']}s "
             f"(short {m['shot_length']['short']}s, long {m['shot_length']['long']}s)",
             f"pacing over time (average shot, start / middle / end): {m.get('pacing')}",
             f"opening shots: {m.get('hook_shots')}",
             f"transitions: {m['transition_types']}",
             f"colour: {m['colour']}"]
    if m.get("music"):
        mu = m["music"]
        lines.append(f"music: {mu['tempo']} BPM, {mu['cuts_on_beat'] * 100:.0f}% of cuts on a beat, {mu['beats_per_shot']} beats per shot")
        lines.append(f"speech: {m.get('speech_share', 0) * 100:.0f}% of the time; loudness {m.get('loudness_lufs')} LUFS")
    lines.append("look (read from frames): " + (json.dumps(data["look"], ensure_ascii=False) if data.get("look") else "NOT WRITTEN YET"))
    return "\n".join(lines)


@style_app.command("learn")
def style_learn(video: Path, name: str = typer.Option(..., "--name", "-n")) -> None:
    """Measure a reference video and save it as a named style, with frames for reading its look."""
    path, data = style_mod.learn(video, name)
    typer.echo(_style_summary(data))
    typer.echo(f"saved: {path}")
    for key, rel in data["frames"].items():
        typer.echo(f"frames/{key}: {path.parent / rel}")


@style_app.command("show")
def style_show(name: Optional[str] = typer.Argument(None)) -> None:
    """Show one saved style, or list all."""
    if name:
        typer.echo(_style_summary(style_mod.load(name)))
        typer.echo("defaults for a new edit: " + json.dumps(style_mod.defaults(name), ensure_ascii=False))
        return
    for p in sorted(style_mod.styles_root().glob("*/style.json")):
        typer.echo(p.parent.name)


@style_app.command("look")
def style_look(name: str, look_file: Path) -> None:
    """Save what was read from the frames (captions, framing, structure) into the style."""
    typer.echo(f"saved: {style_mod.set_look(name, json.loads(look_file.read_text()))}")


@style_app.command("match")
def style_match(video: Path, name: str) -> None:
    """Compare a rendered video's measured numbers with a style."""
    report = style_mod.match(video, name)
    for r in report["rows"]:
        typer.echo(f"[{'ok  ' if r['ok'] else 'OFF '}] {r['what']}: style {r['style']}, render {r['render']}")
    typer.echo(f"{report['matches']} of {report['of']} measures match")


@app.command()
def rituals(job: str, edl: Optional[Path] = typer.Argument(None, help="A cut to check as well as the footage."),
            checklist: Optional[str] = typer.Option(None, "--list", "-l", help="gujarati, north-indian or your own. Default: `rituals:` in job.yaml.")) -> None:
    """Wedding checklist: which expected moments the labelled footage holds, and which a cut uses."""
    from . import rituals as rituals_mod

    j = Job.resolve(job)
    try:
        r = rituals_mod.report(j, checklist, _load(j, edl) if edl else None)
    except ValueError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1)
    typer.echo(f"{r['checklist']} ({r['file']})")
    if r["unlabelled_shots"]:
        typer.echo(f"note: {r['unlabelled_shots']} usable shots have no label yet, so this list may be incomplete (vx sheets, then vx label)")
    for row in r["rituals"]:
        mark = "ok  " if row["shots"] or row["event"] else ("MISS" if row["must"] else "-   ")
        cut = "" if row["in_cut"] is None else f", {row['in_cut']:.1f}s in the cut"
        where = f"{row['shots']} shots, {row['seconds']:.0f}s{cut}" if row["shots"] else (f"event '{row['event']}' only, no labelled shots" if row["event"] else "not found")
        best = f"  best: {' '.join(row['best'])}" if row["best"] else ""
        typer.echo(f"{mark} {row['name']}{' *' if row['must'] else ''}: {where}{best}")
    typer.echo("* = should not be missed")
    if r["missing_in_footage"]:
        typer.echo("NOT IN THE FOOTAGE: " + "; ".join(r["missing_in_footage"]))
    if r["missing_in_cut"]:
        typer.echo("FILMED BUT NOT IN THIS CUT: " + "; ".join(r["missing_in_cut"]))


@app.command()
def search(query: str, client: Optional[str] = typer.Option(None, help="Only this client's jobs."), limit: int = 30) -> None:
    """Find footage in every job by shot label, spoken words or file name. Reads saved findings only."""
    from . import search as search_mod

    try:
        r = search_mod.search(query, client, limit)
    except (ValueError, FileNotFoundError) as exc:
        typer.echo(str(exc))
        raise typer.Exit(1)
    for h in r["hits"]:
        what = {"shot": f"shot {h.get('shot')}", "speech": f"said, words #{h['words'][0]}-{h['words'][1]}" if h.get("words") else "said", "file": "file"}[h["kind"]]
        typer.echo(f"{h['job']}  {h['name']} [{h['start']:.1f}-{h['end']:.1f}]  {what}  | {h['text']}\n    {h['file']}")
    typer.echo(f"{r['total']} found in {r['jobs_searched']} job(s)" + (f", showing {len(r['hits'])}" if r["total"] > len(r["hits"]) else ""))
    for line in r["skipped"]:
        typer.echo(f"could not read {line}")


@app.command()
def cost(job: str, cap: Optional[float] = typer.Option(None, "--cap", help="Set this job's cap in US dollars; 0 for no cap."),
         default: bool = typer.Option(False, "--default", help="Go back to the default cap from vx.toml.")) -> None:
    """What the AI editor has spent on this job in the web UI, and the job's cap."""
    from . import usage

    j = Job.resolve(job)
    s = usage.set_cap(j, None) if default else usage.set_cap(j, cap) if cap is not None else usage.summary(j)
    limit = f"${s['cap']:.2f}" + ("" if s["from_job"] else " (default)") if s["cap"] else "no cap"
    print(f"spent ${s['spent']:.2f} in {s['turns']} turn(s); cap {limit}" + (f"; ${s['left']:.2f} left" if s["cap"] else ""))
    if s["blocked"]:
        print("The cap is reached: the editor will not start in the UI until the cap is raised (vx cost <job> --cap N).")


@app.command()
def ui(port: int = 3210) -> None:
    """Start the web UI on this Mac and print its address."""
    import shutil
    import subprocess

    from .job import REPO

    web = REPO / "web"
    if not shutil.which("npm"):
        typer.echo("Node.js is needed for the UI (npm not found).")
        raise typer.Exit(1)
    if not (web / "node_modules").exists():
        typer.echo("First run: installing the UI's packages...")
        subprocess.run(["npm", "install"], cwd=web, check=True)
    typer.echo(f"Open http://localhost:{port}  (Ctrl+C to stop)")
    raise typer.Exit(subprocess.run(["npx", "next", "dev", "-H", "127.0.0.1", "-p", str(port)], cwd=web).returncode)


@app.command(name="api")
def api_cmd(name: str, args: Optional[str] = typer.Argument(None, help="JSON object of arguments, or '-' to read it from stdin.")) -> None:
    """One JSON answer for the web UI. Reads the catalog and job folder; analyses nothing."""
    import sys

    from . import api as api_mod

    try:
        kwargs = json.loads(sys.stdin.read() if args == "-" else args or "{}")
        result = api_mod.CALLS[name](**kwargs)
    except KeyError:
        typer.echo(json.dumps({"error": f"Unknown call '{name}'. Known: {', '.join(api_mod.CALLS)}"}))
        raise typer.Exit(1)
    except Exception as exc:
        typer.echo(json.dumps({"error": str(exc) or type(exc).__name__}, ensure_ascii=False))
        raise typer.Exit(1)
    typer.echo(json.dumps(result, ensure_ascii=False))


@app.command(name="probe")
def probe_cmd(path: Path) -> None:
    """Show what ffprobe knows about one file."""
    typer.echo(probe(path).model_dump_json(indent=2))


if __name__ == "__main__":
    app()
