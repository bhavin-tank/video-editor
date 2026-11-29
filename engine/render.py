"""EDL to video with FFmpeg.

Each segment is cut and encoded on its own, cached by its settings, then all
segments are joined without re-encoding. A revision therefore re-renders only
the segments that changed, and a crashed long render resumes where it stopped.

Draft mode cuts from proxies at reduced size with the hardware encoder.
Final mode cuts from the original files at full quality.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import captions, graphics
from .edl import EDL, Reframe, Segment
from .ff import FFError, esc, ffmpeg
from .ingest import get_proxy
from .job import Job
from .normalise import colour_filters

RENDER_VERSION = 1
AUDIO_FADE = 0.03  # seconds, at every cut, to prevent pops
DRAFT_SHORT_SIDE = 540


@dataclass
class Target:
    mode: str  # draft | final
    width: int
    height: int
    fps: float

    @property
    def encoder(self) -> list[str]:
        if self.mode == "final" or os.environ.get("VX_SOFTWARE_ENCODE"):
            preset = "medium" if self.mode == "final" else "veryfast"
            return ["-c:v", "libx264", "-crf", "18" if self.mode == "final" else "23", "-preset", preset]
        kbps = max(1500, int(self.width * self.height * self.fps * 0.00012))
        return ["-c:v", "h264_videotoolbox", "-b:v", f"{kbps}k", "-allow_sw", "1"]


def target_for(edl: EDL, mode: str) -> Target:
    w, h = edl.output.width, edl.output.height
    if mode == "draft" and min(w, h) > DRAFT_SHORT_SIDE:
        k = DRAFT_SHORT_SIDE / min(w, h)
        w, h = int(w * k / 2) * 2, int(h * k / 2) * 2
    return Target(mode, w, h, edl.output.fps)


def reframe_filter(r: Reframe, w: int, h: int) -> str:
    if r.mode == "fit":
        return f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"
    zw, zh = int(w * r.zoom / 2) * 2, int(h * r.zoom / 2) * 2
    fill = f"scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={w}:{h}:(iw-{w})*{r.x:.4f}:(ih-{h})*{r.y:.4f}"
    if r.mode == "fill":
        return fill
    return (
        f"split[bgsrc][fgsrc];[bgsrc]{fill},gblur=sigma=24[bg];"
        f"[fgsrc]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2"
    )


def atempo_chain(speed: float) -> list[str]:
    out, s = [], speed
    while s > 2.0:
        out.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        out.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 1e-6:
        out.append(f"atempo={s:.6f}")
    return out


def ramp_expression(seg: Segment) -> str:
    """Output time for each source time T of a ramped clip, as an FFmpeg expression (commas escaped for a filter chain)."""
    pieces = seg.ramp_pieces()
    t_end, v_end = pieces[-1][1], pieces[-1][3]
    expr = f"{seg.duration:.6f}+(T-{t_end:.6f})/{v_end:.6f}"  # held frames past the out point carry on at the last speed
    for t0, t1, v0, v1, at in reversed(pieces):
        k = (v1 - v0) / (t1 - t0)
        here = f"{at:.6f}+(T-{t0:.6f})/{v0:.6f}" if abs(k) < 1e-9 else f"{at:.6f}+log(({v0:.6f}+{k:.6f}*(T-{t0:.6f}))/{v0:.6f})/{k:.6f}"
        expr = f"if(lt(T\\,{t1:.6f})\\,{here}\\,{expr})"
    return f"({expr})/TB"


STAB_PREP = ["format=yuv420p"]  # plain 8-bit before the stabiliser: on 10-bit HDR phone footage it crashed FFmpeg when a colour filter followed it


def video_filters(seg: Segment, colour: list[str], t: Target, duration: float, motion: Path | None = None) -> str:
    f = list(colour)
    if motion:  # on the original frames, before any change of speed, size or framing
        f += STAB_PREP + [f"vidstabtransform=input='{esc(motion)}':smoothing=15:optzoom=1:interpol=bicubic"]
    if seg.ramp:
        f.append(f"setpts='{ramp_expression(seg)}'")
    elif abs(seg.speed - 1.0) > 1e-6:
        f.append(f"setpts=PTS/{seg.speed:.6f}")
    f.append(f"fps={t.fps:.5f}")
    f.append(reframe_filter(seg.reframe, t.width, t.height))
    if seg.fade_in > 0:
        f.append(f"fade=t=in:st=0:d={seg.fade_in:.3f}")
    if seg.fade_out > 0:
        f.append(f"fade=t=out:st={max(0.0, duration - seg.fade_out):.3f}:d={seg.fade_out:.3f}")
    f += ["setsar=1", "format=yuv420p", "tpad=stop_mode=clone:stop_duration=1"]
    return ",".join(f)


def audio_filters(seg: Segment, duration: float) -> str:
    f = atempo_chain(seg.speed) + ["aresample=48000", "aformat=channel_layouts=stereo"]
    if abs(seg.volume - 1.0) > 1e-6:
        f.append(f"volume={seg.volume:.3f}")
    if duration > 4 * AUDIO_FADE:
        f.append(f"afade=t=in:st=0:d={AUDIO_FADE}")
        f.append(f"afade=t=out:st={duration - AUDIO_FADE:.4f}:d={AUDIO_FADE}")
    f.append("apad")
    return ",".join(f)


class Renderer:
    def __init__(self, job: Job, edl: EDL, mode: str = "draft", log: Callable[[str], None] = print):
        if mode not in ("draft", "final"):
            raise ValueError("mode must be 'draft' or 'final'")
        self.job, self.edl, self.mode, self.log = job, edl, mode, log
        self.target = target_for(edl, mode)
        self.stats = {"segments_rendered": 0, "segments_cached": 0}

    # one segment -----------------------------------------------------------
    def _input(self, seg: Segment) -> tuple[Path, list[str], bool, str, str]:
        """(file to cut from, colour filters, has audio, kind, fingerprint)."""
        row = self.job.media(self.job.resolve_media(self.edl.sources[seg.source].path))
        if self.mode == "draft" and row.kind == "video":
            proxy = get_proxy(self.job, row)
            if proxy:
                return proxy, [], row.info.has_audio, row.kind, row.fp
        return row.path, colour_filters(row.info, self.job.camera_for(row)), row.info.has_audio, row.kind, row.fp

    def _motion(self, seg: Segment, src: Path, colour: list[str], fp: str) -> Path:
        """Measure the camera shake of this stretch once; the stabiliser reads the result when the clip is drawn."""
        key = hashlib.sha1(json.dumps([RENDER_VERSION, "motion", fp, str(src), seg.in_, seg.out, colour]).encode()).hexdigest()[:20]
        out = self.job.path("cache", "segments", f"{key}.trf")
        if out.exists() and out.stat().st_size > 0:
            return out
        self.log(f"measure shake {seg.id}")
        tmp = out.with_suffix(".part.trf")
        vf = ",".join(list(colour) + STAB_PREP + [f"vidstabdetect=shakiness=6:accuracy=15:result='{esc(tmp)}'"])
        ffmpeg("-ss", f"{seg.in_:.4f}", "-t", f"{seg.out - seg.in_:.4f}", "-i", str(src), "-vf", vf, "-an", "-f", "null", "-")
        tmp.replace(out)
        return out

    def segment(self, seg: Segment, video_only: bool = False) -> Path:
        t = self.target
        src, colour, has_audio, kind, fp = self._input(seg)
        frames = self.edl.frames(seg)
        duration = frames / t.fps
        motion = self._motion(seg, src, colour, fp) if seg.stabilize and kind == "video" else None
        vf = video_filters(seg, colour, t, duration, motion)
        silent = video_only or seg.mute or bool(seg.ramp) or not has_audio or kind != "video"  # a ramped clip plays without its sound
        af = "" if silent else audio_filters(seg, duration)
        key = hashlib.sha1(json.dumps(
            [RENDER_VERSION, fp, str(src), seg.in_, seg.out, vf, af, video_only, t.encoder, frames], sort_keys=True
        ).encode()).hexdigest()[:20]
        out = self.job.path("cache", "segments", f"{key}.mov")
        if out.exists() and out.stat().st_size > 0:
            self.stats["segments_cached"] += 1
            return out
        self.log(f"render {seg.id} ({duration:.2f}s)")
        span = seg.out - seg.in_
        args: list[str] = ["-loop", "1", "-t", f"{span:.4f}", "-i", str(src)] if kind == "image" else ["-ss", f"{seg.in_:.4f}", "-t", f"{span:.4f}", "-i", str(src)]
        maps = ["-map", "0:v:0"]
        if video_only:
            audio = ["-an"]
        elif silent:
            args += ["-f", "lavfi", "-t", f"{duration:.4f}", "-i", "anullsrc=r=48000:cl=stereo"]
            maps += ["-map", "1:a:0"]
            audio = ["-c:a", "pcm_s16le"]
        else:
            maps += ["-map", "0:a:0"]
            audio = ["-af", af, "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]
        tmp = out.with_suffix(".part.mov")
        ffmpeg(
            *args, "-vf", vf, *maps, *audio, *t.encoder,
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-video_track_timescale", "90000", "-t", f"{duration:.5f}", tmp,
        )
        tmp.replace(out)
        self.stats["segments_rendered"] += 1
        return out

    def transition(self, a: Segment, b: Segment) -> tuple[Path, int]:
        """The picture of a cross-dissolve from a into b, and its length in frames. It is laid over the cut, centred on it.

        Each side plays on past its cut point for half the dissolve (its handle). Where the source has no handle
        (b starts at the file's first frame, a ends on its last), the edge frame is held.
        """
        t = self.target
        half = max(1, round(b.dissolve * t.fps / 2))
        h = half / t.fps
        length = 2 * h
        sa = a.ramp[-1][1] if a.ramp else a.speed  # the speed each clip has at the cut
        sb = b.ramp[0][1] if b.ramp else b.speed
        plain = {"fade_in": 0, "fade_out": 0, "ramp": None}
        tail = a.model_copy(update={**plain, "id": f"{a.id} tail", "in_": a.out - h * sa, "out": a.out + h * sa, "speed": sa})
        short = max(0.0, h * sb - b.in_) / sb  # seconds of handle b does not have
        head = b.model_copy(update={**plain, "id": f"{b.id} head", "in_": max(0.0, b.in_ - h * sb), "out": b.in_ + h * sb, "speed": sb})
        pa, pb = self.segment(tail, video_only=True), self.segment(head, video_only=True)
        key = hashlib.sha1(json.dumps([RENDER_VERSION, "dissolve", pa.name, pb.name, half, round(short, 4), t.encoder]).encode()).hexdigest()[:20]
        out = self.job.path("cache", "segments", f"x_{key}.mov")
        if out.exists() and out.stat().st_size > 0:
            return out, 2 * half
        self.log(f"dissolve {a.id} > {b.id} ({length:.2f}s)")
        pad_b = f"tpad=start_mode=clone:start_duration={short:.4f}:stop_mode=clone:stop_duration={length:.4f}"
        graph = (f"[0:v]tpad=stop_mode=clone:stop_duration={length:.4f},trim=duration={length:.5f},setpts=PTS-STARTPTS,fps={t.fps:.5f}[a];"
                 f"[1:v]{pad_b},trim=duration={length:.5f},setpts=PTS-STARTPTS,fps={t.fps:.5f}[b];"
                 f"[a][b]xfade=transition=fade:duration={length:.5f}:offset=0,format=yuv420p[v]")
        tmp = out.with_suffix(".part.mov")
        ffmpeg("-i", pa, "-i", pb, "-filter_complex", graph, "-map", "[v]", "-an", *t.encoder,
               "-video_track_timescale", "90000", "-frames:v", str(2 * half), tmp)
        tmp.replace(out)
        return out, 2 * half

    # whole edit ------------------------------------------------------------
    def _next_output(self) -> Path:
        stem = re.sub(r"[^\w.-]+", "_", self.edl.title).strip("_") or "edit"
        n = 1
        while self.job.path("renders", f"{stem}_{self.mode}_v{n}.mp4").exists():
            n += 1
        return self.job.path("renders", f"{stem}_{self.mode}_v{n}.mp4")

    def _audio_graph(self, music_first_input: int, total: float) -> tuple[list[str], str]:
        """Filter lines mixing clip sound, recorder sound and music; returns (lines, output label)."""
        lines: list[str] = []
        if not self.edl.music:
            return lines, "0:a"
        tracks: dict[str, list[str]] = {"main": [], "music": []}
        ducked = False
        for i, m in enumerate(self.edl.music):
            dur = min(m.duration or total, total - m.at)
            f = [f"atrim=start={m.in_:.4f}:duration={dur:.4f}", "asetpts=PTS-STARTPTS", "aresample=48000",
                 "aformat=channel_layouts=stereo", f"volume={m.gain_db}dB"]
            if m.fade_in > 0:
                f.append(f"afade=t=in:st=0:d={min(m.fade_in, dur / 2):.3f}")
            if m.fade_out > 0:
                fo = min(m.fade_out, dur / 2)
                f.append(f"afade=t=out:st={dur - fo:.3f}:d={fo:.3f}")
            if m.at > 0:
                f.append(f"adelay={int(round(m.at * 1000))}:all=1")
            lines.append(f"[{music_first_input + i}:a]{','.join(f)}[m{i}]")
            tracks[m.role].append(f"[m{i}]")
            ducked = ducked or (m.role == "music" and m.duck)
        voice = "[0:a]"
        if tracks["main"]:  # recorder sound joins the clips' own sound
            lines.append(f"[0:a]{''.join(tracks['main'])}amix=inputs={len(tracks['main']) + 1}:normalize=0:duration=first[voice]")
            voice = "[voice]"
        if not tracks["music"]:
            return lines, voice
        mus = tracks["music"][0]
        if len(tracks["music"]) > 1:
            lines.append(f"{''.join(tracks['music'])}amix=inputs={len(tracks['music'])}:normalize=0:duration=longest[mus]")
            mus = "[mus]"
        if ducked:
            lines.append(f"{voice}asplit[vmain][key]")
            lines.append(f"{mus}[key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[duck]")
            lines.append("[vmain][duck]amix=inputs=2:normalize=0:duration=first[mix]")
        else:
            lines.append(f"{voice}{mus}amix=inputs=2:normalize=0:duration=first[mix]")
        return lines, "[mix]"

    def _measure_loudness(self, inputs: list[str], lines: list[str], label: str) -> dict | None:
        target = self.edl.output.loudness
        graph = ";".join(lines + [f"[{label.strip('[]')}]loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json[ln]"])
        try:
            proc = ffmpeg(*inputs, "-filter_complex", graph, "-map", "[ln]", "-f", "null", "-", loglevel="info")
        except FFError:
            return None
        found = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, re.S)
        if not found:
            return None
        m = json.loads(found[-1])
        try:
            if float(m["input_i"]) < -60:
                return None  # silence: nothing to normalise
        except ValueError:
            return None
        return m

    def render(self) -> Path:
        edl, t = self.edl, self.target
        total = edl.total_duration
        work = self.job.path("cache", "segments")
        parts = [self.segment(s) for s in edl.segments]
        listing = work / f"concat_{os.getpid()}.txt"
        listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
        base = work / f"base_{os.getpid()}.mov"
        ffmpeg("-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", base)

        inputs: list[str] = ["-i", str(base)]
        v_lines: list[str] = []
        v_label = "0:v"
        count = 0  # inputs after the base, in the order they are added

        def lay(clip: Path, at: float, d: float, tag: str, pre: str = "") -> None:
            """Lay a video-only clip over the picture for its own window (the b-roll rule in LESSONS.md)."""
            nonlocal v_label, count
            count += 1
            inputs.extend(["-i", str(clip)])
            v_lines.append(f"[{count}:v]{pre}setpts=PTS-STARTPTS+{at:.4f}/TB[{tag}{count}]")
            v_lines.append(f"[{v_label.strip('[]')}][{tag}{count}]overlay=eof_action=pass:enable='between(t,{at:.4f},{at + d:.4f})'[v{tag}{count}]")
            v_label = f"[v{tag}{count}]"

        timeline = edl.timeline()
        for (a, _, _), (b, start, _) in zip(timeline, timeline[1:]):  # dissolves sit under b-roll and graphics
            if b.dissolve > 0:
                clip, n = self.transition(a, b)
                lay(clip, start - n / 2 / t.fps, n / t.fps, "x")
        for b in edl.broll:
            lay(self.segment(b, video_only=True), b.at, edl.frames(b) / t.fps, "b")
        look = graphics.preset(graphics.preset_name(self.job)) if edl.overlays else {}
        for o in edl.overlays:  # drawn once at full size, scaled to the draft; cached per content
            clip = graphics.render(o.template, o.data, look, edl.output.width, edl.output.height, o.duration, edl.output.fps,
                                   self.job.path("cache", "overlays"), log=self.log)
            lay(clip, o.at, o.duration or graphics.template(o.template)["duration"], "g", pre=f"scale={t.width}:{t.height},")
        pop = edl.captions.enabled and edl.captions.style == "pop"
        if pop and total > captions.POP_MAX_SECONDS:
            self.log(f"captions: animated captions are for videos up to {captions.POP_MAX_SECONDS}s; this one is {total:.0f}s, so the highlighted style is used")
            pop = False
        if pop:  # animated captions are one transparent layer for the whole cut, drawn once per wording and timing
            words, missing = captions.caption_words(self.job, edl)
            if missing:
                self.log(f"captions: {missing} spoken words have no '{edl.captions.translation}' translation and show no caption")
            if words:
                clip = graphics.render("caption-words", captions.pop_data(words, edl.captions), {}, edl.output.width, edl.output.height,
                                       total, edl.output.fps, self.job.path("cache", "overlays"), log=self.log)
                lay(clip, 0.0, total, "c", pre=f"scale={t.width}:{t.height},")
            else:
                self.log("captions: no transcript for this cut, skipped")
        elif edl.captions.enabled:  # captions go last, above every overlay
            ass = captions.write_ass(self.job, edl, work / f"captions_{os.getpid()}.ass")
            missing = captions.caption_words(self.job, edl)[1] if ass else 0
            if missing:
                self.log(f"captions: {missing} spoken words have no '{edl.captions.translation}' translation and show no caption")
            if ass:
                v_lines.append(f"[{v_label.strip('[]')}]ass=filename='{esc(ass)}'[vcap]")
                v_label = "[vcap]"
            else:
                self.log("captions: no transcript for this cut, skipped")
        music_first = 1 + count
        for m in edl.music:
            inputs += ["-i", str(self.job.resolve_media(m.path))]

        a_lines, a_label = self._audio_graph(music_first, total)
        measured = self._measure_loudness(inputs, a_lines, a_label)
        target = edl.output.loudness
        if measured:
            a_lines.append(
                f"[{a_label.strip('[]')}]loudnorm=I={target}:TP=-1.5:LRA=11:measured_I={measured['input_i']}:"
                f"measured_TP={measured['input_tp']}:measured_LRA={measured['input_lra']}:"
                f"measured_thresh={measured['input_thresh']}:offset={measured['target_offset']}:linear=true,aresample=48000[aout]"
            )
            a_label = "[aout]"

        out = self._next_output()
        cmd = list(inputs)
        lines = v_lines + a_lines
        if lines:
            cmd += ["-filter_complex", ";".join(lines)]
        cmd += ["-map", v_label, "-map", a_label]
        cmd += t.encoder if v_lines else ["-c:v", "copy"]
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", f"{total:.5f}", "-movflags", "+faststart", str(out)]
        self.log(f"mix and write {out.name}")
        ffmpeg(*cmd)
        for tmp in (listing, base, work / f"captions_{os.getpid()}.ass"):
            tmp.unlink(missing_ok=True)
        return out


def space_needed_gb(edl: EDL, mode: str) -> float:
    """A rough upper estimate of the disk a render writes (cached pieces, the joined copy and the result)."""
    minutes = edl.total_duration / 60
    return round(1 + minutes * 0.15, 1) if mode == "draft" else round(3 + minutes * 1.5, 1)


def render(job: Job, edl: EDL, mode: str = "draft", log: Callable[[str], None] = print) -> tuple[Path, dict]:
    import shutil

    free = shutil.disk_usage(job.root).free / 2**30
    need = space_needed_gb(edl, mode)
    if free < need:  # running out of disk half-way leaves broken cache files and a lost hour
        raise ValueError(f"Not enough free space for this {mode} render: {free:.1f} GB free on the job's drive, about {need:g} GB needed. "
                         "Free some space (old drafts in the job's renders folder, cache/segments) or move the job to the SSD.")
    r = Renderer(job, edl, mode, log)
    return r.render(), r.stats
