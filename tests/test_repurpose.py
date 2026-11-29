"""Shorts from picked moments, other shapes, translated captions, subtitle files and cover frames."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from engine import captions, pack, repurpose, shorts, transcribe
from engine.cli import app
from engine.edl import EDL
from engine.ff import probe

from .test_speech import seed

# words 0-3 are one stretch ("नमस्ते दोस्तों। आज हम"), 4-6 another ("नई दुकान दिखाएंगे।")


def test_short_is_cut_on_word_edges_without_touching_left_out_words(job, footage):
    row = seed(job, footage)
    edl, notes = shorts.build(job, row, {"title": "shop", "spans": [[4, 6], [0, 1]]}, "short_01_shop", 1080, 1920, 30, shortest=1, longest=10)
    assert [(s.in_, s.out) for s in edl.segments] == [(2.82, 4.0), (0.22, 1.28)]  # hook first; ends before word 2 starts at 1.30
    assert edl.captions.enabled and notes == []
    _, notes = shorts.build(job, row, {"spans": [[1, 2]]}, "x", 1080, 1920, 30)
    assert any("starts mid-sentence at #1" in n for n in notes) and any("ends mid-sentence at #2" in n for n in notes)
    assert any("shorter than 15s" in n for n in notes)
    with pytest.raises(ValueError):
        shorts.build(job, row, {"spans": [[40, 50]]}, "x", 1080, 1920, 30)


def test_shorts_are_ranked_and_indexed(job, footage):
    seed(job, footage)
    spec = {"source": str(footage / "camA" / "talk.mp4"), "min": 1, "clips": [
        {"title": "Hello friends", "score": 0.4, "spans": [[0, 3]]},
        {"title": "नई दुकान", "score": 0.9, "why": "clear promise", "spans": [[4, 6]]}]}
    made = shorts.build_all(job, spec)
    assert [c["edl"] for c in made] == ["short_01_clip.json", "short_02_hello_friends.json"]
    index = json.loads(job.path("edl", "shorts.json").read_text())["clips"]
    assert index[0]["why"] == "clear promise" and index[0]["duration"] == pytest.approx(1.17, abs=0.05)
    assert EDL.load(job.path("edl", made[1]["edl"])).title == "short_02_hello_friends"


def test_reshape_keeps_the_cut_and_scales_captions(job, footage):
    row = seed(job, footage)
    edl = pack.autocut(job, [row], "reel", 1080, 1920, 30)
    square = repurpose.reshape(edl, "1:1")
    assert (square.output.width, square.output.height, square.title) == (1080, 1080, "reel_1x1")
    assert [(s.in_, s.out) for s in square.segments] == [(s.in_, s.out) for s in edl.segments]
    assert square.captions.size * 1080 == pytest.approx(0.042 * 1920 * 0.75, rel=0.01)  # text area follows picture area
    wide = repurpose.reshape(square, "16:9", "blur")
    assert wide.title == "reel_16x9" and all(s.reframe.mode == "blur" for s in wide.segments)
    assert repurpose.kept_share(1920, 1080, 1080, 1920) == pytest.approx(0.316, abs=0.001)
    assert "fill keeps 100%" in repurpose.crop_report(job, wide)[0]
    with pytest.raises(ValueError):
        repurpose.reshape(edl, "3:2")


def test_translated_captions_follow_the_cut(job, footage):
    row = seed(job, footage)
    edl = pack.autocut(job, [row], "reel", 1080, 1920, 30)
    sheet = repurpose.translation_sheet(job, "en", edl, [])
    assert [(l["first"], l["last"], l["text"]) for l in sheet["lines"]] == [(0, 1, ""), (2, 3, ""), (4, 6, "")]
    sheet["lines"][0]["text"] = "Hello friends."
    sheet["lines"][2]["text"] = "We will show the new shop."
    assert repurpose.save_sheet(job, sheet) == {"talk.mp4": 2}
    assert repurpose.translation_sheet(job, "en", edl, [])["lines"][2]["text"] == "We will show the new shop."  # saved once, reused

    edl.captions.translation = "en"
    edl.segments.reverse()
    words, missing = captions.caption_words(job, edl)
    assert missing == 2  # "आज हम" has no English line
    assert [w["w"] for w in words] == ["We", "will", "show", "the", "new", "shop.", "Hello", "friends."]
    assert words[0]["s"] == pytest.approx(2.90 - 2.82, abs=0.01) and words[5]["e"] == pytest.approx(3.95 - 2.82, abs=0.01)
    assert all(a["e"] <= b["s"] + 1e-6 for a, b in zip(words, words[1:]))
    assert "Avenir Next" in captions.build_ass(words, edl.captions, 1080, 1920)

    text = repurpose.srt(job, edl)
    assert "1\n00:00:00,080 --> 00:00:01,130\nWe will show the new shop.\n" in text and "Hello friends." in text

    edl.captions.translation = "gu"
    with pytest.raises(ValueError, match="No 'gu' translation"):
        captions.caption_words(job, edl)


def test_a_line_split_by_a_cut_is_shown_once(job, footage):
    row = seed(job, footage)
    repurpose.save_translation(job, row, "en", [{"first": 0, "last": 6, "text": "Hello friends, today we show the new shop."}])
    repurpose.save_translation(job, row, "en", [{"first": 4, "last": 6, "text": "The new shop."}])  # replaces the overlapping line
    assert [l["first"] for l in repurpose.translation(job, row, "en")] == [4]
    repurpose.save_translation(job, row, "en", [{"first": 0, "last": 6, "text": "one two three four five six seven"}])
    edl = pack.autocut(job, [row], "reel", 1080, 1920, 30)  # two segments: words 0-3 and 4-6
    edl.captions.translation = "en"
    words, missing = captions.caption_words(job, edl)
    assert missing == 0 and len(words) == 7 and {w["seg"] for w in words} == {0}


def test_cover_frame_and_sheet(job, footage):
    row = seed(job, footage)
    edl = pack.autocut(job, [row], "reel", 1080, 1920, 30)
    still = repurpose.cover(job, edl, 0.5, job.path("renders", "c.jpg"))
    assert (probe(still).width, probe(still).height) == (1080, 1920)
    sheet, times = repurpose.cover_sheet(job, edl, job.path("cache", "sheet.jpg"), count=4)
    assert len(times) == 4 and probe(sheet).width == 4 * 270 + 3 * 4
    with pytest.raises(ValueError):
        repurpose.cover(job, edl, 99, job.path("renders", "c.jpg"))


def test_commands(job, footage, tmp_path):
    row = seed(job, footage)
    pack.autocut(job, [row], "reel", 1080, 1920, 30).save(job.path("edl", "edl.json"))
    run = CliRunner().invoke
    picks = tmp_path / "picks.json"
    picks.write_text(json.dumps({"source": str(row.path), "clips": [{"title": "shop", "score": 0.8, "spans": [[4, 6]]}]}))
    r = run(app, ["shorts", str(job.root), str(picks)])
    assert r.exit_code == 0 and "short_01_shop.json" in r.output and "note: 1.2s is shorter than 15s" in r.output
    r = run(app, ["reshape", str(job.root), "--to", "1:1", "--to", "4:5"])
    assert r.exit_code == 0 and job.path("edl", "reel_4x5.json").exists() and "fill keeps 56%" in r.output
    r = run(app, ["translate", str(job.root), "en", "--edl", "edl.json"])
    assert r.exit_code == 0 and "3 lines, 3 to translate (from hi to en)" in r.output
    sheet = json.loads(job.path("edl", "translate_en.json").read_text())
    for line in sheet["lines"]:
        line["text"] = "English line."
    job.path("edl", "translate_en.json").write_text(json.dumps(sheet))
    assert "3 lines saved" in run(app, ["translate", str(job.root), "en", "--save", str(job.path("edl", "translate_en.json"))]).output
    r = run(app, ["srt", str(job.root)])
    assert r.exit_code == 0 and job.path("renders", "edl_auto.srt").exists()
    r = run(app, ["cover", str(job.root), "--at", "1.0"])
    assert r.exit_code == 0 and job.path("renders", "edl_cover.jpg").exists()
    # a cut asking for a translation nobody saved fails with a plain message
    data = json.loads(job.path("edl", "edl.json").read_text())
    data["captions"]["translation"] = "gu"
    job.path("edl", "gu.json").write_text(json.dumps(data))
    r = run(app, ["render", str(job.root), "gu.json"])
    assert r.exit_code == 1 and "No 'gu' translation" in r.output
