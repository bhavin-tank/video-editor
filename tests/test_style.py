"""Learning a style from a reference video, reusing it, and checking a render against it."""

from __future__ import annotations

import json

import pytest

from engine import style
from engine.ff import probe


@pytest.fixture()
def styles(tmp_path, monkeypatch):
    monkeypatch.setenv("VX_STYLES_DIR", str(tmp_path / "styles"))
    return tmp_path / "styles"


def test_measures_pacing_beat_and_transitions(reference, styles):
    path, data = style.learn(reference, "Fast Reel")
    m = data["measured"]
    assert path == styles / "fast-reel" / "style.json"
    assert (m["width"], m["height"]) == (540, 960)
    assert m["transition_types"] == {"cut": 8, "dissolve": 1, "fade": 0}, m["transitions"]
    assert [t["t"] for t in m["transitions"] if t["type"] == "cut"] == pytest.approx([1, 2, 3, 4, 5, 6, 7, 8], abs=0.05)
    assert m["shot_length"]["median"] == pytest.approx(1.0, abs=0.05)
    assert abs(m["music"]["tempo"] - 120) < 3 and m["music"]["cuts_on_beat"] == 1.0
    assert m["music"]["beats_per_shot"] == pytest.approx(2.0, abs=0.1)
    assert m["speech_share"] < 0.2 and -40 < m["loudness_lufs"] < 0


def test_frames_are_saved_for_reading_the_look(reference, styles):
    _, data = style.learn(reference, "fast-reel")
    folder = styles / "fast-reel"
    assert {"hook", "shots", "transition_1"} <= set(data["frames"])
    for rel in data["frames"].values():
        assert probe(folder / rel).width > 300


def test_look_survives_relearning_and_feeds_defaults(reference, styles):
    style.learn(reference, "fast-reel")
    style.set_look("fast-reel", {"captions": {"enabled": True, "uppercase": True, "max_words": 2},
                                 "structure": [{"segment": "hook", "seconds": 2}]})
    style.learn(reference, "fast-reel")  # measuring again must not erase what was written by hand
    d = style.defaults("fast-reel")
    assert d["captions"]["max_words"] == 2 and d["structure"][0]["segment"] == "hook"
    assert (d["width"], d["height"], d["fps"]) == (540, 960, 30)
    assert d["beats"]["loud"] == 2 and d["beats"]["quiet"] >= 2


def test_match_report(reference, styles, tmp_path):
    style.learn(reference, "fast-reel")
    same = style.match(reference, "fast-reel")
    assert same["matches"] == same["of"] >= 6
    # a slow, landscape, single-shot video does not match
    from .conftest import _ff
    other = tmp_path / "slow.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=s=960x540:r=30:d=6", "-f", "lavfi", "-i", "sine=frequency=300:duration=6",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(other))
    report = style.match(other, "fast-reel")
    off = {r["what"] for r in report["rows"] if not r["ok"]}
    assert {"cuts per minute", "median shot length (s)", "aspect (width / height)"} <= off


def test_unknown_style_lists_saved_ones(reference, styles):
    style.learn(reference, "fast-reel")
    with pytest.raises(FileNotFoundError, match="fast-reel"):
        style.load("nope")
    assert json.loads((styles / "fast-reel" / "style.json").read_text())["reference"] == "ref_reel.mp4"
