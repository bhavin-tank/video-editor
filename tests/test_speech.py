"""Transcript-driven steps, tested with a hand-made transcript (no speech model needed)."""

from __future__ import annotations

from engine import captions, pack, render, transcribe
from engine.edl import EDL, Captions
from engine.ff import ffmpeg, probe

WORDS = [  # two spoken stretches with a 1.2 s silence between them
    ("नमस्ते", 0.30, 0.70), ("दोस्तों।", 0.75, 1.20), ("आज", 1.30, 1.50), ("हम", 1.55, 1.70),
    ("नई", 2.90, 3.10), ("दुकान", 3.15, 3.50), ("दिखाएंगे।", 3.55, 3.95),
]


def seed(job, footage):
    row = job.media(footage / "camA" / "talk.mp4")
    data = {"language": "hi", "words": [{"w": w, "s": s, "e": e} for w, s, e in WORDS]}
    job.catalog.put(row.fp, "transcript:auto", data, transcribe.TRANSCRIPT_VERSION)
    return row


def test_corrections_are_permanent(job, footage):
    row = seed(job, footage)
    transcribe.correct(job, row, 4, "नयी")
    transcribe.correct(job, row, 3, "")
    words = transcribe.get_transcript(job, row)["words"]
    assert [w["w"] for w in words][3:5] == ["नयी", "दुकान"]
    assert [w["i"] for w in words] == [0, 1, 2, 4, 5, 6]  # indexes stay stable after a deletion


def test_pack_lists_phrases_and_silence(job, footage):
    row = seed(job, footage)
    text = pack.transcript_pack(job, [row, job.media(footage / "b-roll" / "bars.mp4")])
    assert "## talk" in text and "language hi" in text
    assert "[0.30-1.20] #0-1  नमस्ते दोस्तों।" in text
    assert "(silence 1.2s)" in text
    assert "## bars" in text and "not transcribed" in text


def test_autocut_removes_silence_on_word_edges(job, footage):
    row = seed(job, footage)
    edl = pack.autocut(job, [row], "reel", 1080, 1920, 30)
    assert [(s.in_, s.out) for s in edl.segments] == [(0.22, 1.78), (2.82, 4.0)]
    assert edl.captions.enabled and edl.sources["talk"].fingerprint == row.fp


def test_caption_words_follow_the_cut(job, footage):
    row = seed(job, footage)
    edl = pack.autocut(job, [row], "reel", 1080, 1920, 30)
    edl.segments.reverse()  # open on the second line
    words = captions.timeline_words(job, edl)
    assert [w["w"] for w in words][:3] == ["नई", "दुकान", "दिखाएंगे।"]
    assert abs(words[0]["s"] - (2.90 - 2.82)) < 0.01
    first_len = edl.timeline()[0][2]
    assert abs(words[3]["s"] - (first_len + 0.30 - 0.22)) < 0.01
    ass = captions.build_ass(words, Captions(enabled=True, max_words=3), 1080, 1920)
    assert "Kohinoor Devanagari" in ass and "PlayResY: 1920" in ass
    assert ass.count("Dialogue:") == len(words)
    assert "नई दुकान" in ass.replace("{\\c&H0000D4FF}", "").replace("{\\c&H00FFFFFF}", "")


def test_script_detection():
    assert captions.script_of("આજે") == "gujarati"
    assert captions.script_of("आज") == "devanagari"
    assert captions.script_of("today") == "latin"


def test_render_burns_captions(job, footage):
    row = seed(job, footage)
    edl = pack.autocut(job, [row], "reel", 1080, 1920, 30)
    out, _ = render.render(job, edl, "draft", log=lambda _: None)
    plain = EDL.model_validate({**edl.model_dump(by_alias=True), "title": "plain", "captions": {"enabled": False}})
    out2, stats = render.render(job, plain, "draft", log=lambda _: None)
    assert stats["segments_cached"] == 2  # captions do not invalidate cut segments
    # the caption band differs between the two renders
    diff = out.with_suffix(".diff.txt")
    ffmpeg("-i", out, "-i", out2, "-filter_complex",
           "[0:v]crop=iw:ih*0.2:0:ih*0.6[a];[1:v]crop=iw:ih*0.2:0:ih*0.6[b];[a][b]blend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YMAX:file=" + str(diff),
           "-frames:v", "20", "-f", "null", "-")
    peaks = [float(line.split("=")[1]) for line in diff.read_text().splitlines() if "YMAX" in line]
    assert max(peaks) > 100
    assert abs(probe(out).duration - edl.total_duration) < 0.1


def test_timeline_view_makes_an_image(footage, tmp_path):
    out = pack.timeline_view(footage / "camA" / "talk.mp4", 0.5, 2.5, tmp_path / "v.jpg", frames=4)
    assert probe(out).width == 1600
    out2 = pack.timeline_view(footage / "b-roll" / "bars.mp4", 0.5, 2.5, tmp_path / "v2.jpg", frames=4)
    assert out2.exists()
