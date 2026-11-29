"""The edit decision list: the single source of truth for a cut.

Times are seconds. `in` / `out` are positions in the source file; `at` is a
position on the output timeline.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .ff import MediaInfo


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Output(Strict):
    width: int = Field(1080, ge=16)
    height: int = Field(1920, ge=16)
    fps: float = Field(30, gt=0, le=120)
    loudness: float = Field(-14.0, ge=-30, le=-5)  # integrated LUFS


class Reframe(Strict):
    mode: Literal["fill", "fit", "blur"] = "fill"  # crop to fill / letterbox / blurred background
    x: float = Field(0.5, ge=0, le=1)  # crop centre, 0 = left, 1 = right
    y: float = Field(0.5, ge=0, le=1)
    zoom: float = Field(1.0, ge=1, le=4)


class Source(Strict):
    path: str
    fingerprint: str | None = None


class Alternate(Strict):
    """Another camera covering the same moment, offered to the human editor in the exported timeline."""

    source: str
    in_: float = Field(alias="in", ge=0)
    camera: str = ""


class Segment(Strict):
    """One clip on the main track. Segments play in list order."""

    id: str
    source: str
    in_: float = Field(alias="in", ge=0)
    out: float = Field(gt=0)
    speed: float = Field(1.0, ge=0.1, le=8)
    reframe: Reframe = Reframe()
    volume: float = Field(1.0, ge=0, le=4)
    mute: bool = False
    fade_in: float = Field(0, ge=0)
    fade_out: float = Field(0, ge=0)
    dissolve: float = Field(0, ge=0, le=5)  # seconds of cross-dissolve from the clip before, centred on the cut; adds no length
    stabilize: bool = False  # steady a hand-held clip (it is measured first, then smoothed; the picture is zoomed in slightly)
    # A speed ramp: [[position, speed], ...] with position 0 (the clip's in) to 1 (its out). Speed changes smoothly
    # between points, e.g. [[0, 1], [0.4, 0.3], [0.6, 0.3], [1, 1]] slows into the middle and back. The clip plays without its sound.
    ramp: list[tuple[float, float]] | None = None
    chapter: str | None = None
    note: str | None = None
    alternates: list[Alternate] = []

    @model_validator(mode="after")
    def _check_ramp(self) -> "Segment":
        if self.ramp is None:
            return self
        if not 2 <= len(self.ramp) <= 8:
            raise ValueError("ramp needs 2 to 8 points")
        if self.ramp[0][0] != 0 or self.ramp[-1][0] != 1:
            raise ValueError("ramp must start at position 0 and end at position 1")
        if any(b[0] <= a[0] for a, b in zip(self.ramp, self.ramp[1:])):
            raise ValueError("ramp positions must increase")
        if any(not 0.1 <= v <= 8 for _, v in self.ramp):
            raise ValueError("ramp speeds must be between 0.1 and 8")
        if self.speed != 1:
            raise ValueError("give either speed or ramp, not both")
        return self

    def ramp_pieces(self) -> list[tuple[float, float, float, float, float]]:
        """(source start, source end, speed at start, speed at end, output time at start) for each stretch of the ramp."""
        span = self.out - self.in_
        out, at = [], 0.0
        for (p0, v0), (p1, v1) in zip(self.ramp or [], (self.ramp or [])[1:]):
            t0, t1 = p0 * span, p1 * span
            out.append((t0, t1, v0, v1, at))
            # output time is the sum of source time divided by speed; for a straight-line change of speed that sum is a logarithm
            at += (t1 - t0) / v0 if abs(v1 - v0) < 1e-9 else (t1 - t0) * math.log(v1 / v0) / (v1 - v0)
        return out

    @property
    def duration(self) -> float:
        if self.ramp:
            t0, t1, v0, v1, at = self.ramp_pieces()[-1]
            return at + ((t1 - t0) / v0 if abs(v1 - v0) < 1e-9 else (t1 - t0) * math.log(v1 / v0) / (v1 - v0))
        return (self.out - self.in_) / self.speed

    @property
    def average_speed(self) -> float:
        return (self.out - self.in_) / self.duration


class Broll(Segment):
    """Video-only clip laid over the main track. Never adds to the length."""

    at: float = Field(ge=0)


class Music(Strict):
    """A sound file under the cut. role 'main' is primary sound (an audio recorder); 'music' ducks under it."""

    path: str
    role: Literal["music", "main"] = "music"
    at: float = Field(0, ge=0)
    in_: float = Field(0, alias="in", ge=0)
    duration: float | None = Field(None, gt=0)  # default: to the end of the video
    gain_db: float = Field(-12, ge=-60, le=12)
    duck: bool = True  # lower under speech
    fade_in: float = Field(0.5, ge=0)
    fade_out: float = Field(1.5, ge=0)


class Captions(Strict):
    """Burned-in captions built from the transcript of whatever the cut keeps."""

    enabled: bool = False
    language: str | None = None  # default: the job's language
    translation: str | None = None  # show a saved translation (e.g. "en") instead of the spoken words
    # highlight = the word being said is coloured; pop = each word pops in as it is said (drawn by HyperFrames, slower, short videos only)
    style: Literal["highlight", "plain", "pop"] = "highlight"
    font: str | None = None  # default: chosen by script (Devanagari, Gujarati, Latin)
    size: float = Field(0.042, gt=0.01, le=0.2)  # text height as a share of video height
    position: float = Field(0.74, ge=0.05, le=0.95)  # baseline, 0 = top, 1 = bottom
    max_words: int = Field(4, ge=1, le=12)
    color: str = Field("#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    highlight: str = Field("#FFD400", pattern=r"^#[0-9A-Fa-f]{6}$")
    outline: str = Field("#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    uppercase: bool = False
    # Words to make stand out (bigger, in their own colour): names, prices, offers. Chosen with the user, never automatically.
    emphasis: list[str] = []
    emphasis_color: str = Field("#FF3300", pattern=r"^#[0-9A-Fa-f]{6}$")
    emphasis_scale: float = Field(1.35, ge=1, le=2)


class Overlay(Strict):
    """A graphic from a template (title, lower-third, end card) drawn over the cut. Never adds length."""

    id: str
    template: str
    at: float = Field(ge=0)
    duration: float | None = Field(None, gt=0)  # default: the template's own length
    data: dict[str, Any] = {}


class Marker(Strict):
    at: float = Field(ge=0)
    name: str
    note: str | None = None


class EDL(Strict):
    version: Literal[1] = 1
    title: str
    output: Output = Output()
    sources: dict[str, Source]
    segments: list[Segment] = Field(min_length=1)
    broll: list[Broll] = []
    music: list[Music] = []
    overlays: list[Overlay] = []
    markers: list[Marker] = []
    captions: Captions = Captions()

    @classmethod
    def load(cls, path: Path) -> "EDL":
        return cls.model_validate_json(Path(path).read_text())

    def save(self, path: Path) -> None:
        Path(path).write_text(json.dumps(self.model_dump(by_alias=True, exclude_none=True), indent=2, ensure_ascii=False) + "\n")

    def frames(self, seg: Segment) -> int:
        return max(1, round(seg.duration * self.output.fps))

    def timeline(self) -> list[tuple[Segment, float, float]]:
        """(segment, start, duration) with durations snapped to whole frames."""
        out, t = [], 0.0
        for seg in self.segments:
            d = self.frames(seg) / self.output.fps
            out.append((seg, t, d))
            t += d
        return out

    @property
    def total_duration(self) -> float:
        return sum(self.frames(s) for s in self.segments) / self.output.fps


def check(edl: EDL, resolve: Callable[[str], Path], probe: Callable[[Path], MediaInfo]) -> list[str]:
    """Problems that would make the render wrong. Empty list means the EDL is sound."""
    problems: list[str] = []
    infos: dict[str, MediaInfo] = {}
    for sid, src in edl.sources.items():
        path = resolve(src.path)
        if not path.exists():
            problems.append(f"source '{sid}': file not found: {path}")
        else:
            infos[sid] = probe(path)
    seen: set[str] = set()
    total = edl.total_duration
    for kind, items in (("segment", edl.segments), ("broll", edl.broll)):
        for seg in items:
            label = f"{kind} '{seg.id}'"
            if seg.id in seen:
                problems.append(f"{label}: duplicate id")
            seen.add(seg.id)
            if seg.source not in edl.sources:
                problems.append(f"{label}: unknown source '{seg.source}'")
                continue
            if seg.out <= seg.in_:
                problems.append(f"{label}: out ({seg.out}) must be after in ({seg.in_})")
                continue
            info = infos.get(seg.source)
            if info is None:
                continue
            if info.kind == "audio":
                problems.append(f"{label}: source '{seg.source}' is audio only")
            elif info.kind == "video" and seg.out > info.duration + 0.05:
                problems.append(f"{label}: out {seg.out:.2f}s is past the end of the source ({info.duration:.2f}s)")
            if seg.fade_in + seg.fade_out > seg.duration + 1e-6:
                problems.append(f"{label}: fades are longer than the clip")
            if isinstance(seg, Broll) and seg.dissolve:
                problems.append(f"{label}: b-roll cannot dissolve; use fade_in and fade_out")
            if isinstance(seg, Broll) and seg.at + seg.duration > total + 0.05:
                problems.append(f"{label}: runs past the end of the video ({seg.at + seg.duration:.2f}s > {total:.2f}s)")
    for prev, seg in zip([None, *edl.segments], edl.segments):
        if not seg.dissolve:
            continue
        if prev is None:
            problems.append(f"segment '{seg.id}': the first clip has nothing to dissolve from; use fade_in")
        elif seg.dissolve > min(prev.duration, seg.duration) + 1e-6:
            problems.append(f"segment '{seg.id}': a {seg.dissolve:g}s dissolve is longer than the clips it joins "
                            f"({prev.duration:.2f}s and {seg.duration:.2f}s)")
    for i, m in enumerate(edl.music):
        path = resolve(m.path)
        if not path.exists():
            problems.append(f"music {i}: file not found: {path}")
        elif m.at >= total:
            problems.append(f"music {i}: starts after the video ends")
    if edl.overlays:
        from . import graphics  # only cuts with graphics need the template library

        for o in edl.overlays:
            label = f"overlay '{o.id}'"
            if o.id in seen:
                problems.append(f"{label}: duplicate id")
            seen.add(o.id)
            try:
                meta = graphics.template(o.template)
                graphics.values(meta, o.data)
            except ValueError as exc:
                problems.append(f"{label}: {exc}")
                continue
            if meta["kind"] != "overlay":
                problems.append(f"{label}: template '{o.template}' makes a whole video, not an overlay. Use `vx graphic`.")
            end = o.at + (o.duration or meta["duration"])
            if end > total + 0.05:
                problems.append(f"{label}: runs past the end of the video ({end:.2f}s > {total:.2f}s)")
    for mk in edl.markers:
        if mk.at > total + 0.05:
            problems.append(f"marker '{mk.name}': at {mk.at:.2f}s is past the end ({total:.2f}s)")
    return problems
