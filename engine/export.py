"""EDL to an editable timeline for Premiere Pro.

Writes .otio (Premiere 26+) and Final Cut 7 XML (older Premiere, most other
editors). Cuts, speed, b-roll track, music track and markers are carried; the
clips point at the original files by absolute path.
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


def build(job: Job, edl: EDL) -> otio.schema.Timeline:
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
        if abs(seg.speed - 1.0) > 1e-6:
            c.effects.append(otio.schema.LinearTimeWarp(name="speed", time_scalar=seg.speed))
        if seg.note:
            c.metadata["vx_note"] = seg.note
        return c

    v1 = otio.schema.Track(name="V1 main", kind=otio.schema.TrackKind.Video)
    a1 = otio.schema.Track(name="A1 main", kind=otio.schema.TrackKind.Audio)
    for seg, _, _ in edl.timeline():
        n = edl.frames(seg)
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


def export(job: Job, edl: EDL, out_dir: Path, stem: str | None = None) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or (edl.title.replace(" ", "_") or "edit")
    tl = build(job, edl)
    written: dict[str, Path] = {}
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
