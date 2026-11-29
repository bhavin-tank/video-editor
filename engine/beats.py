"""Beat grid and energy of a song, and cutting picked shots to it."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .edl import EDL
from .job import Job
from .shots import Shot

BEATS_VERSION = 1


def analyse_song(path: Path) -> dict:
    import librosa

    y, sr = librosa.load(str(path), sr=22050, mono=True)
    onset = librosa.onset.onset_strength(y=y, sr=sr)
    tempo, frames = librosa.beat.beat_track(onset_envelope=onset, sr=sr, trim=False)
    beats = librosa.frames_to_time(frames, sr=sr)
    # bar starts: of the four possible phases, the one whose beats hit hardest
    strength = onset[np.clip(frames, 0, len(onset) - 1)] if len(frames) else np.array([])
    phase = int(np.argmax([strength[p::4].mean() if len(strength[p::4]) else 0 for p in range(4)])) if len(strength) >= 4 else 0
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=512)[0]
    per_sec = int(sr / 512)
    n = len(rms) // per_sec
    energy = rms[: n * per_sec].reshape(n, per_sec).mean(axis=1) if n else np.array([])
    if len(energy):
        energy = energy / (np.percentile(energy, 95) + 1e-9)
    return {
        "duration": round(len(y) / sr, 2),
        "tempo": round(float(np.atleast_1d(tempo)[0]), 1),
        "beats": [round(float(b), 3) for b in beats],
        "downbeat_phase": phase,
        "energy": [round(float(min(e, 1.5)), 2) for e in energy],  # one value per second, 1.0 = loud part
    }


def song(job: Job, path: Path, force: bool = False) -> tuple[dict, bool]:
    row = job.media(path)
    return job.catalog.cached(row.fp, "beats", BEATS_VERSION, lambda: analyse_song(row.path), force)


def beatcut(job: Job, title: str, song_path: Path, picks: list[dict], shots: dict[str, Shot],
            song_start: float = 0.0, length: float | None = None, width: int = 1080, height: int = 1920,
            fps: float = 30, music_gain: float = -3.0, beats_loud: int = 2, beats_quiet: int = 4) -> tuple[EDL, list[str]]:
    """Lay picked shots on the beat grid.

    Each pick: {"shot": id, "from": seconds into the shot (optional), "beats": how many
    beats it holds (optional), "speed": optional, "reframe": optional}. Without "beats",
    loud parts of the song get 2-beat shots and quiet parts 4.
    """
    data, _ = song(job, song_path)
    beats = np.array([b for b in data["beats"] if b >= song_start - 0.02])
    if len(beats) < 2:
        raise ValueError("Could not find beats in this song.")
    end_time = song_start + length if length else data["duration"]
    energy = data["energy"]
    notes: list[str] = []
    sources: dict[str, dict] = {}
    segments: list[dict] = []
    frame0 = round(float(beats[0]) * fps)
    lead_in = float(beats[0]) - song_start  # song before the first beat is skipped
    i = 0
    for n, pick in enumerate(picks, 1):
        shot = shots[pick["shot"]]
        if i >= len(beats) - 1 or beats[i] >= end_time:
            notes.append(f"target length reached before pick {n} ({shot.id}); {len(picks) - n + 1} picks unused")
            break
        sec = int(beats[i])
        loud = energy[sec] >= 0.8 if sec < len(energy) else False
        hold = int(pick.get("beats") or (beats_loud if loud else beats_quiet))
        j = min(i + hold, len(beats) - 1)
        frames = round(float(beats[j]) * fps) - round(float(beats[i]) * fps)
        speed = float(pick.get("speed", 1.0))
        need = frames / fps * speed
        start = shot.start + float(pick.get("from", max(0.0, (shot.duration - need) / 2)))
        if start + need > shot.end + 1e-6:
            if need <= shot.duration:
                start = shot.end - need
            else:  # shot too short for its slot: slow it down to fit, never show a rejected stretch
                speed = max(0.25, shot.duration / (frames / fps))
                start, need = shot.start, frames / fps * speed
                notes.append(f"pick {n} ({shot.id}) is {shot.duration:.1f}s, slot needs {frames / fps:.1f}s: slowed to {speed:.2f}x")
        sid = f"f_{shot.fp[:8]}"
        sources[sid] = {"path": shot.file, "fingerprint": shot.fp}
        seg = {"id": f"p{n:03d}", "source": sid, "in": round(start, 4), "out": round(start + need, 4), "speed": round(speed, 4),
               "mute": True, "note": f"{shot.id} " + "; ".join(f"{k}: {v}" for k, v in shot.label.items())}
        if pick.get("reframe"):
            seg["reframe"] = pick["reframe"]
        elif shot.face_x is not None:
            seg["reframe"] = {"x": float(np.clip(shot.face_x, 0, 1))}
        if pick.get("chapter"):
            seg["chapter"] = pick["chapter"]
        segments.append(seg)
        i = j
    if not segments:
        raise ValueError("No picks could be placed.")
    segments[0]["fade_in"] = 0.3
    segments[-1]["fade_out"] = min(0.8, (segments[-1]["out"] - segments[-1]["in"]) / segments[-1]["speed"] / 2)
    total_frames = round(float(beats[i]) * fps) - frame0
    edl = EDL.model_validate({
        "title": title, "output": {"width": width, "height": height, "fps": fps},
        "sources": sources, "segments": segments,
        "music": [{"path": str(song_path), "in": round(song_start + lead_in, 3), "gain_db": music_gain, "duck": False,
                   "fade_in": 0.05, "fade_out": 1.0}],
    })
    if abs(edl.total_duration - total_frames / fps) > 1 / fps:
        notes.append("warning: cut does not line up with the beat grid")
    return edl, notes


def on_beat_share(edl: EDL, beats: list[float], tolerance: float = 0.05) -> float:
    """Share of cuts that land on a beat, measured against the song position."""
    if not edl.music:
        return 0.0
    offset = edl.music[0].in_ - edl.music[0].at
    grid = np.array(beats)
    cuts = [start + offset for _, start, _ in edl.timeline()][1:]
    if not cuts or not len(grid):
        return 0.0
    return float(np.mean([np.abs(grid - c).min() <= tolerance for c in cuts]))
