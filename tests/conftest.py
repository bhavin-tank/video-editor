"""Synthetic footage so the whole pipeline can be tested without client files."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

os.environ.setdefault("VX_SOFTWARE_ENCODE", "")


def _ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def footage(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("footage")
    (root / "camA").mkdir()
    (root / "b-roll").mkdir()
    x264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    # landscape 1080p30 with tone
    _ff("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=4", "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
        *x264, "-c:a", "aac", str(root / "camA" / "talk.mp4"))
    # 720p25, no audio
    _ff("-f", "lavfi", "-i", "smptebars=size=1280x720:rate=25:duration=3", *x264, str(root / "b-roll" / "bars.mp4"))
    # portrait 60 fps with tone
    _ff("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=60:duration=3", "-f", "lavfi", "-i", "sine=frequency=880:duration=3",
        *x264, "-c:a", "aac", str(root / "camA" / "portrait.mov"))
    _ff("-f", "lavfi", "-i", "sine=frequency=220:duration=12", str(root / "song.wav"))
    _ff("-f", "lavfi", "-i", "color=c=teal:size=1600x1200", "-frames:v", "1", str(root / "photo.jpg"))
    return root


def _texture(seed: int) -> str:
    # one detailed still frame with hard edges, tinted per clip, held for the whole clip
    return f"testsrc2=s=2200x1300:r=30,hue=h={seed * 23},loop=loop=-1:size=1:start=0"


@pytest.fixture(scope="session")
def wedding(tmp_path_factory) -> Path:
    """Clips with known faults: steady, shaky, blurred, dark, half blurred, and one with a loud moment."""
    root = tmp_path_factory.mktemp("wedding")
    (root / "camA").mkdir()
    (root / "drone").mkdir()
    x264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", "30"]

    def clip(name: str, seed: int, tail: str, seconds: float, audio: str | None = None) -> None:
        args = ["-f", "lavfi", "-i", f"{_texture(seed)},{tail}"]
        if audio:
            args += ["-f", "lavfi", "-i", audio]
        _ff(*args, "-t", str(seconds), *x264, *(["-c:a", "aac"] if audio else []), str(root / name))

    clip("camA/steady_pan.mp4", 1, "crop=1920:1080:'100+t*30':100", 6)
    clip("camA/shaky.mp4", 4, "crop=1920:1080:'140+110*sin(t*23)+90*sin(t*37)':'110+90*cos(t*29)'", 5)
    clip("camA/blurry.mp4", 7, "crop=1920:1080:100:100,gblur=sigma=14", 5)
    clip("camA/dark.mp4", 9, "crop=1920:1080:100:100,lutyuv=y=val*0.12", 4)
    clip("drone/half_good.mp4", 12, "crop=1920:1080:100:'100+t*10',gblur=sigma=14:enable='gte(t,4)'", 8)
    clip("camA/cheer.mp4", 15, "crop=1920:1080:'100+t*15':100", 6,
         "sine=frequency=300:duration=6,volume='if(between(t,3,3.6),1,0.02)':eval=frame")
    # 120 BPM: a short low thump on every beat, louder in the second half
    _ff("-f", "lavfi", "-i",
        "sine=frequency=90:duration=24,volume='exp(-18*mod(t,0.5))*if(gt(t,12),1,0.6)':eval=frame",
        "-ar", "44100", str(root / "song.wav"))
    return root


CEREMONY = {"camA/a1.mp4": (10.0, 40.0, 1.0), "camA/a2.mp4": (62.0, 30.0, 1.0), "camB/b1.mp4": (20.0, 150.0, 1.0003)}


@pytest.fixture(scope="session")
def ceremony(tmp_path_factory) -> Path:
    """A 200 s recorder file and camera clips cut from it at known times.

    Camera sound is quieter, noisier and band-limited, like a camera mic far from
    the stage. camB's clock runs 0.03 % fast (drift).
    """
    import wave

    import numpy as np

    root = tmp_path_factory.mktemp("ceremony")
    for d in ("recorder", "camA", "camB"):
        (root / d).mkdir()
    rate, seconds = 48000, 200
    rng = np.random.default_rng(7)
    level = np.repeat(rng.uniform(0.05, 1.0, seconds * 4) ** 2, rate // 4)  # loudness changes 4 times a second
    room = (rng.standard_normal(rate * seconds) * 0.2 * level).astype(np.float32)
    with wave.open(str(root / "recorder" / "zoom0001.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(room, -1, 1) * 32767).astype(np.int16).tobytes())
    x264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", "30"]
    for n, (name, (start, length, stretch)) in enumerate(CEREMONY.items()):
        tempo = f"asetrate={rate * stretch:.2f},aresample={rate}," if stretch != 1 else ""
        _ff("-f", "lavfi", "-i", f"{_texture(n + 2)},crop=1280:720:'100+t*8':100",
            "-ss", str(start), "-t", str(length * stretch), "-i", str(root / "recorder" / "zoom0001.wav"),
            "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.02:sample_rate=48000",
            "-filter_complex", f"[1:a]{tempo}lowpass=f=3500,volume=0.4[c];[c][2:a]amix=inputs=2:normalize=0:duration=first[a]",
            "-map", "0:v", "-map", "[a]", "-t", str(length), *x264, "-c:a", "aac", str(root / name))
    return root


@pytest.fixture(scope="session")
def reference(tmp_path_factory) -> Path:
    """A 9:16 reference reel: eight 1-second shots cut on a 120 BPM beat, then one dissolve."""
    root = tmp_path_factory.mktemp("reference")
    inputs, labels = [], []
    for n in range(10):
        inputs += ["-f", "lavfi", "-t", "1" if n < 8 else "2", "-i", f"testsrc2=s=540x960:r=30,hue=h={n * 67},loop=loop=-1:size=1:start=0"]
        if n < 8:
            labels.append(f"[{n}:v]")
    graph = (f"{''.join(labels)}concat=n=8:v=1:a=0[hard];[8:v][9:v]xfade=transition=fade:duration=0.6:offset=1.4[soft];"
             "[hard][soft]concat=n=2:v=1:a=0[v]")
    _ff(*inputs, "-f", "lavfi", "-i", "sine=frequency=90:duration=11.4,volume='exp(-18*mod(t,0.5))':eval=frame",
        "-filter_complex", graph, "-map", "[v]", "-map", "10:a", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(root / "ref_reel.mp4"))
    return root / "ref_reel.mp4"


@pytest.fixture()
def job(tmp_path, footage, monkeypatch):
    from engine.job import Job

    monkeypatch.setenv("VX_MEDIA_ROOT", str(tmp_path / "media"))
    return Job.create("client/test", [footage])


def make_edl(footage: Path, **overrides):
    from engine.edl import EDL

    data = {
        "title": "test cut",
        "output": {"width": 1080, "height": 1920, "fps": 30},
        "sources": {
            "talk": {"path": str(footage / "camA" / "talk.mp4")},
            "bars": {"path": str(footage / "b-roll" / "bars.mp4")},
            "portrait": {"path": str(footage / "camA" / "portrait.mov")},
            "photo": {"path": str(footage / "photo.jpg")},
        },
        "segments": [
            {"id": "s1", "source": "talk", "in": 0.5, "out": 2.5, "chapter": "intro"},
            {"id": "s2", "source": "portrait", "in": 0.0, "out": 2.0, "speed": 2.0},
            {"id": "s3", "source": "photo", "in": 0, "out": 1.5, "reframe": {"mode": "blur"}, "chapter": "outro"},
        ],
        "broll": [{"id": "b1", "source": "bars", "in": 0.5, "out": 1.5, "at": 0.5}],
        "music": [{"path": str(footage / "song.wav"), "gain_db": -10}],
        "markers": [{"at": 1.0, "name": "check hook"}],
    }
    data.update(overrides)
    return EDL.model_validate(data)
