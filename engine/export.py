"""EDL to an editable timeline for Premiere Pro.

Writes .otio (Premiere 26+) and Final Cut 7 XML (older Premiere, most other
editors). Cuts, dissolves, speed, b-roll track, graphics, music track and markers are
carried; the clips point at the original files by absolute path. Graphics are
transparent ProRes files copied next to the timeline. Captions are not carried:
use the subtitle file (`vx srt`).
"""

from __future__ import annotations

from pathlib import Path

import opentimelineio as otio

from .edl import EDL, Segment
from .job import Job


def _rt(seconds: float, rate: float) -> otio.opentime.RationalTime:
    return otio.opentime.RationalTime(round(seconds * rate), rate)


def _range(start: float, duration: float, rate: float) -> otio.opentime.TimeRange:
    return otio.opentime.TimeRange(_rt(start, rate), _rt(duration, rate))


def overlay_files(job: Job, edl: EDL, out_dir: Path, log=print) -> dict[str, Path]:
    """Each graphic of the cut as its own transparent file next to the timeline, so the timeline does not depend on the cache.

    A graphic the render already drew is copied; one never rendered is drawn now.
    """
    import re
    import shutil

    from . import graphics

    if not edl.overlays:
        return {}
    look = graphics.preset(graphics.preset_name(job))
    folder = out_dir / "graphics"
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w.-]+", "_", edl.title).strip("_") or "edit"
    out: dict[str, Path] = {}
    for o in edl.overlays:
        drawn = graphics.render(o.template, o.data, look, edl.output.width, edl.output.height, o.duration, edl.output.fps,
                                job.path("cache", "overlays"), log=log)
        kept = folder / f"{stem}_{re.sub(r'[^A-Za-z0-9_-]+', '_', o.id)}_{drawn.stem.rsplit('_', 1)[-1][:8]}.mov"
        if not kept.exists() or kept.stat().st_size != drawn.stat().st_size:
            shutil.copyfile(drawn, kept)
        out[o.id] = kept
    return out


def build(job: Job, edl: EDL, graphics_files: dict[str, Path] | None = None) -> otio.schema.Timeline:
    fps = edl.output.fps
    tl = otio.schema.Timeline(name=edl.title)
    tl.global_start_time = _rt(0, fps)
    refs: dict[str, tuple[Path, float]] = {}

    def clip(seg: Segment, frames: int, audio: bool = False) -> otio.schema.Clip:
        if seg.source not in refs:
            row = job.media(job.resolve_media(edl.sources[seg.source].path))
            refs[seg.source] = (row.path, row.info.duration or (seg.out + 1))
        path, src_dur = refs[seg.source]
        ref = otio.schema.ExternalReference(target_url=path.as_uri(), available_range=_range(0, src_dur, fps))
        c = otio.schema.Clip(
            name=seg.id + (" (audio)" if audio else ""), media_reference=ref,
            source_range=otio.opentime.TimeRange(_rt(seg.in_, fps), otio.opentime.RationalTime(frames, fps)),
        )
        if seg.ramp:  # a timeline cannot carry the curve: the clip gets its average speed and a note of the points
            c.effects.append(otio.schema.LinearTimeWarp(name="speed (ramp, average)", time_scalar=seg.average_speed))
            c.metadata["vx_ramp"] = [list(p) for p in seg.ramp]
            c.metadata["vx_note"] = f"Speed ramp {seg.ramp}: redo with time remapping. " + (seg.note or "")
        elif abs(seg.speed - 1.0) > 1e-6:
            c.effects.append(otio.schema.LinearTimeWarp(name="speed", time_scalar=seg.speed))
        if seg.note and not seg.ramp:
            c.metadata["vx_note"] = seg.note
        if seg.stabilize:  # an editing program has its own stabiliser; the timeline only says where it was used
            c.metadata["vx_stabilize"] = True
        return c

    v1 = otio.schema.Track(name="V1 main", kind=otio.schema.TrackKind.Video)
    a1 = otio.schema.Track(name="A1 main", kind=otio.schema.TrackKind.Audio)
    for seg, _, _ in edl.timeline():
        n = edl.frames(seg)
        if seg.dissolve > 0 and len(v1):  # a cross-dissolve centred on the cut, as the render draws it
            half = max(1, round(seg.dissolve * fps / 2))
            v1.append(otio.schema.Transition(name="Cross Dissolve", transition_type=otio.schema.TransitionTypes.SMPTE_Dissolve,
                                             in_offset=otio.opentime.RationalTime(half, fps), out_offset=otio.opentime.RationalTime(half, fps)))
        v1.append(clip(seg, n))
        row = job.media(job.resolve_media(edl.sources[seg.source].path))
        if row.info.has_audio and not seg.mute:
            a1.append(clip(seg, n, audio=True))
        else:
            a1.append(otio.schema.Gap(source_range=_range(0, n / fps, fps)))
    tl.tracks.append(v1)

    if edl.broll:
        v2 = otio.schema.Track(name="V2 b-roll", kind=otio.schema.TrackKind.Video)
        cursor = 0
        for b in sorted(edl.broll, key=lambda x: x.at):
            start = round(b.at * fps)
            if start > cursor:
                v2.append(otio.schema.Gap(source_range=otio.opentime.TimeRange(_rt(0, fps), otio.opentime.RationalTime(start - cursor, fps))))
                cursor = start
            n = edl.frames(b)
            v2.append(clip(b, n))
            cursor += n
        tl.tracks.append(v2)
    placed = [o for o in edl.overlays if graphics_files and o.id in graphics_files]
    lanes: list[list] = []  # graphics that overlap in time go on separate tracks
    for o in sorted(placed, key=lambda x: x.at):
        start = round(o.at * fps)
        n = max(1, round(_overlay_seconds(o) * fps))
        lane = next((ln for ln in lanes if ln[-1][0] + ln[-1][1] <= start), None)
        if lane is None:
            lanes.append(lane := [])
        lane.append((start, n, o))
    for k, lane in enumerate(lanes, 1):
        track = otio.schema.Track(name="V graphics" if len(lanes) == 1 else f"V graphics {k}", kind=otio.schema.TrackKind.Video)
        cursor = 0
        for start, n, o in lane:
            if start > cursor:
                track.append(otio.schema.Gap(source_range=otio.opentime.TimeRange(_rt(0, fps), otio.opentime.RationalTime(start - cursor, fps))))
            path = graphics_files[o.id]
            c = otio.schema.Clip(name=f"{o.template}: {o.id}",
                                 media_reference=otio.schema.ExternalReference(target_url=path.as_uri(), available_range=_range(0, n / fps, fps)),
                                 source_range=otio.opentime.TimeRange(_rt(0, fps), otio.opentime.RationalTime(n, fps)))
            c.metadata["vx_template"] = o.template
            c.metadata["vx_data"] = dict(o.data)
            track.append(c)
            cursor = start + n
        tl.tracks.append(track)
    # other cameras covering the same moments, on their own tracks, switched off: the editor can swap angles
    alts: dict[str, list[tuple[int, int, object]]] = {}
    for seg, start, _ in edl.timeline():
        for alt in seg.alternates:
            alts.setdefault(alt.camera or "alt", []).append((round(start * fps), edl.frames(seg), alt))
    for cam, items in sorted(alts.items()):
        track = otio.schema.Track(name=f"V alt {cam}", kind=otio.schema.TrackKind.Video)
        cursor = 0
        for start, n, alt in items:
            if start > cursor:
                track.append(otio.schema.Gap(source_range=otio.opentime.TimeRange(_rt(0, fps), otio.opentime.RationalTime(start - cursor, fps))))
            if alt.source not in refs:
                row = job.media(job.resolve_media(edl.sources[alt.source].path))
                refs[alt.source] = (row.path, row.info.duration)
            path, src_dur = refs[alt.source]
            c = otio.schema.Clip(
                name=f"{cam} alt", media_reference=otio.schema.ExternalReference(target_url=path.as_uri(), available_range=_range(0, src_dur, fps)),
                source_range=otio.opentime.TimeRange(_rt(alt.in_, fps), otio.opentime.RationalTime(n, fps)))
            c.enabled = False
            track.append(c)
            cursor = start + n
        tl.tracks.append(track)
    tl.tracks.append(a1)

    for i, m in enumerate(edl.music):
        path = job.resolve_media(m.path)
        row = job.media(path)
        dur = min(m.duration or edl.total_duration, edl.total_duration - m.at)
        track = otio.schema.Track(name=f"A{i + 2} {'recorder' if m.role == 'main' else 'music'}", kind=otio.schema.TrackKind.Audio)
        if m.at > 0:
            track.append(otio.schema.Gap(source_range=_range(0, m.at, fps)))
        track.append(otio.schema.Clip(
            name=path.stem,
            media_reference=otio.schema.ExternalReference(target_url=path.as_uri(), available_range=_range(0, row.info.duration, fps)),
            source_range=_range(m.in_, dur, fps),
        ))
        tl.tracks.append(track)

    chapter = None
    for seg, start, _ in edl.timeline():
        if seg.chapter and seg.chapter != chapter:
            chapter = seg.chapter
            tl.tracks.markers.append(otio.schema.Marker(name=chapter, marked_range=_range(start, 0, fps), color=otio.schema.MarkerColor.GREEN))
    for mk in edl.markers:
        marker = otio.schema.Marker(name=mk.name, marked_range=_range(mk.at, 0, fps), color=otio.schema.MarkerColor.RED)
        if mk.note:
            marker.metadata["vx_note"] = mk.note
        tl.tracks.markers.append(marker)
    return tl


def _overlay_seconds(o) -> float:
    from . import graphics

    return float(o.duration or graphics.template(o.template)["duration"])


def export(job: Job, edl: EDL, out_dir: Path, stem: str | None = None, log=print) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or (edl.title.replace(" ", "_") or "edit")
    files = overlay_files(job, edl, out_dir, log)
    tl = build(job, edl, files)
    written: dict[str, Path] = {}
    if files:
        written["graphics"] = out_dir / "graphics"
    otio_path = out_dir / f"{stem}.otio"
    otio.adapters.write_to_file(tl, str(otio_path))
    written["otio"] = otio_path
    xml_path = out_dir / f"{stem}.xml"
    try:
        otio.adapters.write_to_file(tl, str(xml_path), adapter_name="fcp_xml")
        written["fcp7_xml"] = xml_path
    except Exception as exc:  # the XML adapter is optional; .otio is the primary format
        written["fcp7_xml_error"] = Path(str(exc)[:200])
    return written
