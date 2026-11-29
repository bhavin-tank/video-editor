"""Phase 9: the spending cap, client looks, batches, the disk check and explainers."""

from __future__ import annotations

import json
import shutil
from collections import namedtuple

import pytest
from typer.testing import CliRunner

from engine import api, graphics, render, repurpose, usage
from engine.cli import app
from engine.ff import ffmpeg, probe
from engine.job import Job, drive_problem

from .conftest import make_edl
from .test_graphics import needs_remotion, needs_renderer  # noqa: F401


def test_spending_cap(job, monkeypatch):
    monkeypatch.setattr(usage, "default_cap", lambda: 2.0)
    ref = str(job.root)
    assert api.usage(ref) == {"spent": 0, "cap": 2.0, "left": 2.0, "turns": 0, "blocked": False, "from_job": False, "last": None}
    api.record_usage(ref, 0.75, 40, "s1")
    job.path("ui", "usage.jsonl").open("a").write("{half a line\n")  # a damaged line is skipped, not fatal
    got = api.record_usage(ref, 1.22, 60, "s1")
    assert got["spent"] == 1.97 and got["turns"] == 2 and got["left"] == 0.03 and got["blocked"]  # too little left for a turn

    raised = api.set_cap(ref, 5)
    assert raised["cap"] == 5 and not raised["blocked"] and raised["from_job"] and Job(job.root).config["cost_cap_usd"] == 5
    assert api.set_cap(ref, 0)["left"] is None and not api.usage(ref)["blocked"]  # 0 means no cap
    with pytest.raises(ValueError, match="US dollars"):
        api.set_cap(ref, -1)
    back = api.set_cap(ref, None)
    assert back["cap"] == 2.0 and back["blocked"] and "cost_cap_usd" not in Job(job.root).config
    assert "footage" in Job(job.root).config  # the rest of job.yaml is kept

    r = CliRunner().invoke(app, ["cost", ref])
    assert "spent $1.97 in 2 turn(s); cap $2.00 (default)" in r.output and "cap is reached" in r.output
    assert "cap $8.50;" in CliRunner().invoke(app, ["cost", ref, "--cap", "8.5"]).output


def test_client_looks(tmp_path, footage, monkeypatch):
    monkeypatch.setattr(graphics, "PRESETS", tmp_path / "presets")
    monkeypatch.setattr(graphics, "_font_installed", lambda name: name == "Avenir Next")
    (tmp_path / "presets").mkdir()
    (tmp_path / "presets" / "default.yaml").write_text("accent: '#111111'\ntext: '#222222'\n")

    saved = api.save_preset("Studio Nine", {"accent": "#ff8800", "text": "", "font": "Avenir Next", "font_body": "No Such Font", "logo": str(footage / "photo.jpg")})
    assert saved["values"] == {"accent": "#FF8800", "font": "Avenir Next", "font_body": "No Such Font", "logo": "logos/Studio Nine.jpg"}
    assert saved["look"]["text"] == "#222222"  # an empty value falls back to the default look
    assert saved["look"]["logo"] == str((tmp_path / "presets/logos/Studio Nine.jpg").resolve()) and (tmp_path / "presets/logos/Studio Nine.jpg").exists()
    assert len(saved["warnings"]) == 1 and "No Such Font" in saved["warnings"][0]
    again = api.save_preset("Studio Nine", saved["values"])  # saving what was read back keeps the stored logo
    assert again["values"]["logo"] == "logos/Studio Nine.jpg"

    for bad, why in (({"accent": "orange"}, "six letters or digits"), ({"colour": "#000000"}, "no setting colour"),
                     ({"logo": "/nope.png"}, "Logo not found"), ({"font": 'x"; }'}, "font's name"), ({"logo": str(footage / "song.wav")}, "must be a picture")):
        with pytest.raises(ValueError, match=why):
            api.save_preset("Studio Nine", bad)
    with pytest.raises(ValueError, match="Name the preset"):
        api.save_preset("../evil", {})

    listed = api.presets()
    assert [p["name"] for p in listed["presets"]] == ["default", "Studio Nine"] and listed["keys"][0] == "accent"
    assert api.roots()["roots"][-1] == str(tmp_path / "presets" / "logos")

    shown = api.template_preview("quote", {}, "1:1", look={"accent": "#ABCDEF", "text": "", "logo": "logos/Studio Nine.jpg", "nonsense": "x"})["html"]
    assert '"accent": "#ABCDEF"' in shown and '"text": "#222222"' in shown and "nonsense" not in shown and "Studio%20Nine.jpg" in shown
    assert '"accent": "#111111"' in api.template_preview("quote", {}, "1:1")["html"]


def test_batch_keeps_going_and_skips_what_is_done(job, footage):
    make_edl(footage, title="one").save(job.path("edl", "one.json"))
    make_edl(footage, broll=[], music=[], title="two", segments=[{"id": "s1", "source": "talk", "in": 0, "out": 99}]).save(job.path("edl", "two.json"))
    run = lambda *args: CliRunner().invoke(app, ["batch", str(job.root), *args])  # noqa: E731
    r = run("one.json", "two.json", "missing.json", "--export")
    assert r.exit_code == 2, r.output
    assert "one.json: ok: one_draft_v1.mp4" in r.output and "two.json: FAILED" in r.output and "missing.json: FAILED: no such EDL" in r.output
    assert "1 of 3 fine, 2 need attention" in r.output and list(job.path("renders").glob("one*.otio"))
    r = run("one.json")
    assert r.exit_code == 0 and "up to date: one_draft_v1.mp4" in r.output and len(list(job.path("renders").glob("one_draft_v*.mp4"))) == 1
    assert "Name the EDLs" in run().output
    assert "one.json: up to date" in run("--all").output


def test_render_refuses_when_the_disk_is_nearly_full(job, footage, monkeypatch):
    edl = make_edl(footage, broll=[], music=[])
    assert render.space_needed_gb(edl, "final") > render.space_needed_gb(edl, "draft") >= 1
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _: Usage(500 * 2**30, 499.5 * 2**30, 0.5 * 2**30))
    with pytest.raises(ValueError, match="Not enough free space for this draft render: 0.5 GB free"):
        render.render(job, edl, "draft", log=lambda _: None)
    make_edl(footage, broll=[], music=[]).save(job.path("edl", "edl.json"))
    r = CliRunner().invoke(app, ["render", str(job.root)])
    assert r.exit_code == 1 and "Not enough free space" in r.output and not list(job.path("renders").glob("*.mp4"))


def test_a_shape_never_stacks_in_the_name(footage):
    edl = make_edl(footage, title="hindi_reel_1x1_en")
    assert repurpose.reshape(edl, "4:5").title == "hindi_reel_en_4x5"
    assert repurpose.reshape(repurpose.reshape(make_edl(footage, title="reel"), "1:1"), "16:9").title == "reel_16x9"


def test_unplugged_drive_is_named(monkeypatch, tmp_path):
    monkeypatch.setenv("VX_MEDIA_ROOT", "/Volumes/No Such Drive 123/vx")
    assert "'No Such Drive 123' is not connected" in drive_problem()
    with pytest.raises(FileNotFoundError, match="not connected"):
        api.jobs()
    with pytest.raises(FileNotFoundError, match="not connected"):
        Job.resolve("client/job")
    monkeypatch.setenv("VX_MEDIA_ROOT", str(tmp_path / "fresh"))  # a folder on this Mac that does not exist yet is not a problem
    assert drive_problem() is None and api.jobs() == []


def test_explainer_plan(job, footage, tmp_path):
    voice = tmp_path / "voice.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:duration=2.5", voice)
    spec = {"title": "How it works", "shape": "1:1", "music": str(footage / "song.wav"), "scenes": [
        {"template": "title-card", "duration": 2, "data": {"title": "How it works"}},
        {"template": "points", "voice": str(voice), "data": {"points": ["One", "Two"]}},
        {"template": "points", "voice": str(voice), "duration": 2, "data": {}},
        {"template": "end-card", "duration": 1},
    ]}
    plan = graphics.story_plan(job, spec)
    assert [(s["at"], s["duration"]) for s in plan["scenes"]] == [(0, 2), (2, 3.45), (5.45, 2), (7.45, 1)] and plan["duration"] == 8.45
    assert plan["size"] == (1080, 1080) and plan["music_gain_db"] == -4  # music sits lower when there is a voice
    assert "longer than the scene" in plan["scenes"][2]["notes"][0] and "too short" in plan["scenes"][3]["notes"][0]
    assert plan["scenes"][1]["data"]["heading"]  # defaults are filled in

    for change, why in (({"scenes": []}, "at least one scene"), ({"colour": 1}, "unknown setting colour"), ({"shape": "3:2"}, "Unknown shape"),
                        ({"scenes": [{"template": "nope"}]}, "scene 1: No template"), ({"scenes": [{"template": "points", "data": {"x": 1}}]}, "scene 1: .*no field x"),
                        ({"scenes": [{"template": "points", "voice": "nope.wav"}]}, "voice recording not found"),
                        ({"scenes": [{"template": "points", "speed": 2}]}, "scene 1: unknown setting speed")):
        with pytest.raises(ValueError, match=why):
            graphics.story_plan(job, {**spec, **change})
    path = tmp_path / "s.json"
    path.write_text(json.dumps(spec))
    r = CliRunner().invoke(app, ["explainer", str(job.root), str(path), "--plan"])
    assert r.exit_code == 0 and "scene 2: points at 2.0s for 3.5s, voice 2.5s" in r.output and "total 8.4s, 1:1, with music" in r.output
    assert not list(job.path("renders").glob("*"))  # --plan draws nothing


@needs_renderer
def test_explainer_video_with_voice_and_music(job, footage, tmp_path):
    voice = tmp_path / "voice.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:duration=1.5", voice)
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"title": "Demo", "shape": "1:1", "music": str(footage / "song.wav"), "scenes": [
        {"template": "lower-third", "duration": 1.5, "data": {"name": "Riya"}},  # an overlay template as a scene sits on the background colour
        {"template": "points", "voice": str(voice), "data": {"heading": "दो कदम", "points": ["One", "Two"], "marks": "ticks"}},
    ]}))
    r = CliRunner().invoke(app, ["explainer", str(job.root), str(path)])
    assert r.exit_code == 0, r.output
    out = job.path("renders", "Demo_final_v1.mp4")
    info = probe(out)
    assert (info.width, info.height, info.has_audio) == (1080, 1080, True) and abs(info.duration - 3.95) < 0.1
    assert "loudness -1" in r.output and job.path("cache", "graphic_Demo_final_v1.jpg").exists()
    again = CliRunner().invoke(app, ["explainer", str(job.root), str(path)])
    assert "graphic " not in again.output and job.path("renders", "Demo_final_v2.mp4").exists()  # scenes are drawn once


def test_file_chooser_lists_only_what_can_be_chosen(tmp_path, footage, monkeypatch):
    home = tmp_path / "home"
    (home / "Movies" / "shoot").mkdir(parents=True)
    (home / ".secret").mkdir()
    for name in ("a.mp4", "b.MOV", "notes.txt", "logo.png", ".hidden.mp4"):
        (home / "Movies" / name).write_text("x")
    monkeypatch.setattr("pathlib.Path.home", lambda: home)
    monkeypatch.setenv("VX_MEDIA_ROOT", str(tmp_path / "media"))

    top = api.browse()
    assert top["path"] == str(home.resolve()) and top["parent"] is None and [e["name"] for e in top["entries"]] == ["Movies"]
    assert {"Home", "Movies"} <= {p["name"] for p in top["places"]}
    videos = api.browse(str(home / "Movies"), "video")
    assert [(e["name"], e["dir"]) for e in videos["entries"]] == [("shoot", True), ("a.mp4", False), ("b.MOV", False)] and videos["hidden"] == 2
    assert videos["parent"] == str(home.resolve())
    assert [e["name"] for e in api.browse(str(home / "Movies"), "folder")["entries"]] == ["shoot"]
    assert [e["name"] for e in api.browse(str(home / "Movies"), "image")["entries"]] == ["shoot", "logo.png"]
    for bad, why in ((("/etc",), "cannot be opened"), ((str(home / "Movies" / ".." / ".." / ".."),), "cannot be opened"),
                     ((str(home / "Movies" / "a.mp4"),), "Not a folder"), ((str(home), "exe"), "Unknown kind")):
        with pytest.raises(ValueError, match=why):
            api.browse(*bad)


def test_cameras_and_luts_from_the_ui(job, footage, tmp_path):
    from engine import ingest

    ingest.ingest(job, log=lambda *_: None)
    ref = str(job.root)
    lut = tmp_path / "flat.cube"  # an identity LUT is enough to prove it is applied and remembered
    lut.write_text("LUT_3D_SIZE 2\n" + "".join(f"{r} {g} {b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)))

    for bad, why in (({"A7": {"match": ""}}, "which files"), ({"A/7": {"match": "*"}}, "letters, numbers"), ({"A7": {"match": "*", "lut": "/nope.cube"}}, "must be a .cube file"),
                     ({"A7": {"match": "*", "lut": str(footage / "photo.jpg")}}, "must be a .cube file"), ({"A7": {"match": "*", "colour": 1}}, "unknown setting colour")):
        with pytest.raises(ValueError, match=why):
            api.save_cameras(ref, bad)

    got = api.save_cameras(ref, {"Main": {"match": "camA/*", "lut": str(lut), "log": "slog3"}, "Drone": {"match": "*_DJI_*"}})
    assert got["cameras"]["Main"] == {"match": "camA/*", "lut": str(lut.resolve()), "log": "slog3"} and got["unmatched"] == ["Drone"]
    assert got["files"]["Main"] >= 2 and got["proxies_to_remake"] >= 1  # camA's small copies were made without the LUT
    fresh = Job(job.root)
    row = next(r for r in fresh.catalog.files("video") if r.path.name == "talk.mp4")
    assert row.camera == "Main" and ingest.get_proxy(fresh, row) is None
    stats = ingest.ingest(fresh, log=lambda *_: None)
    assert stats["proxies_made"] == got["proxies_to_remake"] and ingest.get_proxy(fresh, row)
    assert api.save_cameras(ref, got["cameras"])["proxies_to_remake"] == 0  # saving the same again changes nothing
    assert api.job(ref)["camera_setup"]["Drone"]["lut"] is None


def test_gujarati_script_and_emphasised_words():
    from engine import captions
    from engine.edl import Captions
    from engine.transcribe import to_gujarati

    assert to_gujarati("चटरपटर स्पेशल ऑफर। hello 50%") == "ચટરપટર સ્પેશલ ઑફર। hello 50%"  # letters change script; danda, Latin and numbers stay
    assert captions.word_key("ચટરપટર,") == captions.word_key("चटरपटर") and captions.word_key(" Offer! ") == "offer"

    words = [{"w": "आज", "s": 0, "e": 0.4, "seg": 0}, {"w": "ऑफर,", "s": 0.4, "e": 0.9, "seg": 0}]
    c = Captions(enabled=True, emphasis=["ઑફર"], emphasis_color="#00FF00")  # typed in Gujarati, spoken word saved in Devanagari
    ass = captions.build_ass(words, c, 1080, 1920)
    assert ass.count("\\fscx135\\fscy135\\c&H0000FF00}ऑफर,") == 2  # bigger and green in both lines, whether or not it is the word being said
    assert "\\fscx135" not in captions.build_ass(words, Captions(enabled=True), 1080, 1920)
    plain = captions.build_ass(words, c.model_copy(update={"style": "plain"}), 1080, 1920)
    assert plain.count("Dialogue:") == 1 and "\\fscx135" in plain
    data = captions.pop_data(words, c)
    assert [w.get("em", False) for w in data["groups"][0]] == [False, True] and data["emphasis_color"] == "#00FF00"


def test_transcriber_retries_empty_stretches_and_drops_words_at_one_instant(tmp_path, monkeypatch):
    import wave

    from engine import transcribe

    wav = tmp_path / "a.wav"
    with wave.open(str(wav), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0\0" * 16000 * 20)
    (tmp_path / "model.bin").write_text("x")
    monkeypatch.setattr(transcribe, "MODEL", tmp_path / "model.bin")  # any file that exists
    monkeypatch.setattr(transcribe, "speech_regions", lambda _wav, _d: [(1.0, 9.0), (12.0, 16.0)])
    calls: list[list[str]] = []

    def item(text: str, a: float, b: float) -> dict:
        return {"text": text, "offsets": {"from": int(a * 1000), "to": int(b * 1000)}}

    def fake_whisper(args, **_):
        files = [Path(a) for a in args if str(a).endswith(".wav")]
        calls.append([f.name for f in files])
        for f in files:
            if f.name == "chunk_00000.wav":  # the first try of the long stretch: one made-up word for eight seconds of speech
                items = [item("Scient.com", 0.1, 0.5)]
            elif f.name.startswith("chunk_00000_r"):
                items = [item(f"w{k}", k * 0.5, k * 0.5 + 0.4) for k in range(16)]
            else:  # the second stretch: fine, but it ends by writing the next sentence at its last instant, and one word after its end
                items = [item("one", 0.2, 0.6), item("two", 0.7, 1.1), item("three", 1.2, 1.6), item("four", 1.7, 2.0), item("five", 2.1, 2.5),
                         item("next", 3.98, 3.98), item("sentence", 3.98, 3.98), item("here", 3.98, 3.98), item("late", 4.3, 4.6)]
            Path(str(f) + ".json").write_text(json.dumps({"result": {"language": "gu"}, "transcription": items}))

    from pathlib import Path

    monkeypatch.setattr(transcribe, "run", fake_whisper)
    notes: list[str] = []
    got = transcribe.run_whisper(wav, "gu", log=notes.append)
    words = [w["w"] for w in got["words"]]
    assert words == [f"w{k}" for k in range(16)] + ["one", "two", "three", "four", "five"] and got["weak_stretches"] == 0
    assert calls == [["chunk_00000.wav", "chunk_00001.wav"], ["chunk_00000_r0.wav"]]  # only the failed stretch is tried again, once is enough
    assert got["words"][0]["s"] == 0.8 and "tried again; all fine now" in notes[0]  # the retry began 0.2s earlier and its times follow


def test_transcribe_remembers_the_language(job, footage, monkeypatch):
    from engine import transcribe

    monkeypatch.setattr(transcribe, "transcribe", lambda j, row, language=None, force=False: ({"language": language, "words": [], "weak_stretches": 1}, False))
    r = CliRunner().invoke(app, ["transcribe", str(job.root), str(footage / "camA" / "talk.mp4"), "-l", "gu"])
    assert "language is now 'gu'" in r.output and "CHECK: 1 stretch(es) may be wrong" in r.output
    assert Job(job.root).config["language"] == "gu"
    assert "language is now" not in CliRunner().invoke(app, ["transcribe", str(job.root), str(footage / "camA" / "talk.mp4"), "-l", "gu"]).output


def test_a_long_stretch_that_stops_early_is_carried_on(tmp_path, monkeypatch):
    """Real Gujarati footage: Whisper wrote about 8 seconds of a 21-second stretch and stopped, its last word cut short
    with an end time stretched to the end of the stretch. The rest is heard again from that word."""
    import json
    import wave
    from pathlib import Path

    from engine import transcribe

    wav = tmp_path / "a.wav"
    with wave.open(str(wav), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0\0" * 16000 * 22)
    (tmp_path / "model.bin").write_text("x")
    monkeypatch.setattr(transcribe, "MODEL", tmp_path / "model.bin")
    monkeypatch.setattr(transcribe, "speech_regions", lambda _wav, _d: [(1.0, 21.0)])
    calls: list[str] = []

    def item(text: str, a: float, b: float) -> dict:
        return {"text": text, "offsets": {"from": int(a * 1000), "to": int(b * 1000)}}

    def fake_whisper(args, **_):
        for f in [Path(a) for a in args if str(a).endswith(".wav")]:
            calls.append(f.name)
            with wave.open(str(f)) as w:
                length = w.getnframes() / w.getframerate()
            begin = 21.0 - length  # where in the recording this piece starts
            said = [(f"w{k}", 1.0 + k * 0.5) for k in range(40)]  # a word every half second, from 1.0 to 20.5
            heard = [(t, at) for t, at in said if at >= begin - 0.01][:16]  # only 16 words fit in one pass
            items = [item(t, at - begin, at - begin + 0.4) for t, at in heard]
            if len(heard) == 16 and heard[-1][1] < 20.0:
                items[-1] = item("cut", heard[-1][1] - begin, length)  # the last one is mangled and runs to the end
            Path(str(f) + ".json").write_text(json.dumps({"result": {"language": "gu"}, "transcription": items}))

    monkeypatch.setattr(transcribe, "run", fake_whisper)
    notes: list[str] = []
    got = transcribe.run_whisper(wav, "gu", log=notes.append)
    assert [w["w"] for w in got["words"]] == [f"w{k}" for k in range(40)]  # every word once, none mangled
    assert [round(w["s"], 2) for w in got["words"]] == [round(1.0 + k * 0.5, 2) for k in range(40)]
    assert calls == ["chunk_00000.wav", "chunk_00000_c0.wav", "chunk_00000_c1.wav"]
    assert "stopped early" in notes[0]
