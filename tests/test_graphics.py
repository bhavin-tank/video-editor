"""Templates: the page that is built, field checks, overlays in a cut, and whole videos. Real renders need HyperFrames."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from engine import graphics, render
from engine.cli import app
from engine.edl import check
from engine.ff import ffmpeg, probe

from .conftest import make_edl

needs_renderer = pytest.mark.skipif(not graphics.HYPERFRAMES.exists(), reason="HyperFrames not installed (npm install in overlays/)")
needs_remotion = pytest.mark.skipif(not graphics.REMOTION_CLI.exists(), reason="Remotion not installed (npm install in overlays/remotion)")


def test_every_template_is_well_formed():
    found = graphics.templates()
    assert {"lower-third", "title-card", "end-card", "festival-greeting", "wedding-invite", "quote", "photo-slideshow"} <= {t["name"] for t in found}
    for t in found:
        assert t["kind"] in ("overlay", "video") and t["renderer"] in graphics.RENDERERS and t["about"]
        if t["renderer"] == "remotion":  # its picture is a composition with the template's name
            root = (graphics.REMOTION / "src" / "Root.tsx").read_text()
            assert f'"{t["name"]}":' in root and (graphics.REMOTION / "src" / f"{t['name']}.tsx").exists(), t["name"]
            source = (graphics.REMOTION / "src" / f"{t['name']}.tsx").read_text()
            used = set(__import__("re").findall(r"\bd\.(\w+)", source))
            assert used <= {f["id"] for f in t["fields"]}, t["name"]
            with pytest.raises(ValueError, match="no page to show"):
                graphics.page(t, {}, {}, 1080, 1920, 5, 30)
            continue
        html = (graphics.TEMPLATES / t["name"] / "index.html").read_text()
        for needed in ("{{W}}", "{{H}}", "{{DURATION}}", "<!--VX_LIB-->", 'data-composition-id="main"', "VX.scene("):
            assert needed in html, (t["name"], needed)
        used = set(__import__("re").findall(r'data-(?:text|image)="(\w+)"', html)) - {"logo"}
        assert used <= {f["id"] for f in t["fields"]}, t["name"]  # the page shows no field the form does not offer


def test_values_and_page(tmp_path, footage):
    meta = graphics.template("lower-third")
    assert graphics.values(meta, {"name": "रिया"}) == {"name": "रिया", "role": "Founder, Studio Nine", "side": "left"}
    with pytest.raises(ValueError, match="no field nmae"):
        graphics.values(meta, {"nmae": "x"})
    with pytest.raises(ValueError, match="side must be one of"):
        graphics.values(meta, {"side": "top"})
    with pytest.raises(ValueError, match="No template"):
        graphics.template("../engine")
    html = graphics.page(meta, {"name": "</script>रिया", "role": "", "side": "left"}, {"accent": "#FF0000"}, 1080, 1920, 4, 30, dest=tmp_path)
    assert 'data-width="1080"' in html and 'data-duration="4"' in html and "{{" not in html
    assert "<\\/script>रिया" in html and '"accent": "#FF0000"' in html and "gsap" in html.lower()

    quote = graphics.template("quote")
    html = graphics.page(quote, graphics.values(quote, {"photo": str(footage / "photo.jpg")}), {}, 1080, 1080, 5, 30, dest=tmp_path)
    assert '"photo": "assets/' in html and len(list((tmp_path / "assets").iterdir())) == 1
    linked = graphics.page(quote, graphics.values(quote, {"photo": str(footage / "photo.jpg")}), {}, 1080, 1080, 5, 30, link=lambda p: f"/m?{p.name}")
    assert '"photo": "/m?photo.jpg"' in linked
    with pytest.raises(ValueError, match="Picture not found"):
        graphics.page(quote, {"photo": "/nope.jpg"}, {}, 1080, 1080, 5, 30, dest=tmp_path)


def test_preset_falls_back_to_default(tmp_path, monkeypatch):
    monkeypatch.setattr(graphics, "PRESETS", tmp_path)
    (tmp_path / "default.yaml").write_text("accent: '#111111'\ntext: '#222222'\n")
    (tmp_path / "acme.yaml").write_text("accent: '#333333'\nlogo: logos/a.png\n")
    assert graphics.preset("nobody") == {"accent": "#111111", "text": "#222222"}
    acme = graphics.preset("acme")
    assert acme["accent"] == "#333333" and acme["text"] == "#222222" and acme["logo"] == str((tmp_path / "logos/a.png").resolve())


def test_edl_checks_overlays(job, footage):
    probe_ = lambda p: job.media(p).info  # noqa: E731
    good = make_edl(footage, overlays=[{"id": "o1", "template": "lower-third", "at": 0.5, "duration": 2, "data": {"name": "Riya"}}])
    assert check(good, job.resolve_media, probe_) == []
    bad = make_edl(footage, overlays=[
        {"id": "s1", "template": "lower-third", "at": 3, "data": {}},
        {"id": "o2", "template": "quote", "at": 0, "duration": 1},
        {"id": "o3", "template": "nope", "at": 0},
        {"id": "o4", "template": "title-card", "at": 0, "duration": 1, "data": {"heading": "x"}}])
    text = "\n".join(check(bad, job.resolve_media, probe_))
    for needed in ("overlay 's1': duplicate id", "runs past the end", "makes a whole video", "No template 'nope'", "no field heading"):
        assert needed in text


@needs_renderer
def test_overlay_is_transparent_cached_and_drawn_on_the_cut(job, footage):
    edl = make_edl(footage, broll=[], music=[], overlays=[{"id": "o1", "template": "lower-third", "at": 0.5, "duration": 2, "data": {"name": "Riya"}}])
    lines: list[str] = []
    out, _ = render.render(job, edl, "draft", log=lines.append)
    clip = next(job.path("cache", "overlays").glob("lower-third_*.mov"))
    info = probe(clip)
    assert (info.width, info.height) == (1080, 1920) and abs(info.duration - 2) < 0.05
    assert any("graphic lower-third" in line for line in lines)
    plain = make_edl(footage, broll=[], music=[], title="plain")
    out2, _ = render.render(job, plain, "draft", log=lambda _: None)
    assert abs(probe(out).duration - probe(out2).duration) < 0.05  # an overlay never adds length

    def band_difference(at: float) -> float:
        diff = out.with_suffix(".d.txt")
        ffmpeg("-ss", str(at), "-i", out, "-ss", str(at), "-i", out2, "-filter_complex",
               "[0:v]crop=iw:ih*0.2:0:ih*0.68[a];[1:v]crop=iw:ih*0.2:0:ih*0.68[b];[a][b]blend=all_mode=difference,signalstats,"
               "metadata=print:key=lavfi.signalstats.YAVG:file=" + str(diff), "-frames:v", "3", "-f", "null", "-")
        # the first frame after a seek compares against a not-yet-decoded picture; take the settled value
        return min(float(l.split("=")[1]) for l in diff.read_text().splitlines() if "YAVG" in l)

    on, off = band_difference(1.5), band_difference(3.5)
    assert on > 10  # the card is on screen
    assert off < 3 and on > 4 * off  # and gone after its window (only re-encoding noise is left)
    lines.clear()
    render.render(job, edl.model_copy(update={"title": "again"}), "draft", log=lines.append)
    assert not any("graphic" in line for line in lines)  # drawn once

    from engine import export

    two = edl.model_copy(update={"overlays": [*edl.overlays, edl.overlays[0].model_copy(update={"id": "o2", "at": 1.5})]})  # overlaps o1
    written = export.export(job, two, job.path("renders"), "cut", log=lines.append)
    kept = sorted(written["graphics"].glob("*.mov"))
    assert len(kept) == 2 and probe(kept[0]).width == 1080 and not any("graphic" in line for line in lines)  # copied from the cache, not drawn again
    timeline = export.build(job, two, export.overlay_files(job, two, job.path("renders")))  # keep it alive while its tracks are read
    tracks = {t.name: t for t in timeline.tracks}
    assert {"V graphics 1", "V graphics 2"} <= set(tracks)  # graphics that overlap in time get a track each
    clip = [c for c in tracks["V graphics 1"] if type(c).__name__ == "Clip"][0]
    assert clip.media_reference.target_url.endswith(".mov") and clip.source_range.duration.value == 60 and clip.metadata["vx_template"] == "lower-third"
    assert "lower-third: o1" in written["fcp7_xml"].read_text()


@needs_renderer
def test_graphic_video_with_music(job, footage, tmp_path):
    spec = tmp_path / "g.json"
    spec.write_text(json.dumps({"template": "quote", "title": "Monday quote", "shape": "1:1", "duration": 3,
                                "data": {"quote": "Start small.", "author": "Someone"}, "music": str(footage / "song.wav")}))
    r = CliRunner().invoke(app, ["graphic", str(job.root), str(spec)])
    assert r.exit_code == 0, r.output
    out = job.path("renders", "Monday_quote_final_v1.mp4")
    info = probe(out)
    assert (info.width, info.height, info.has_audio) == (1080, 1080, True) and abs(info.duration - 3) < 0.1
    assert "loudness -1" in r.output and job.path("cache", "graphic_Monday_quote_final_v1.jpg").exists()
    spec.write_text(json.dumps({"template": "quote", "colour": "red"}))
    r = CliRunner().invoke(app, ["graphic", str(job.root), str(spec)])
    assert r.exit_code == 1 and "unknown setting colour" in r.output
    assert "wedding-invite" in CliRunner().invoke(app, ["templates"]).output


@needs_remotion
def test_remotion_template_as_video_overlay_and_still(job, footage, tmp_path, monkeypatch):
    from engine import api

    monkeypatch.setattr(graphics, "PRESETS", tmp_path)
    (tmp_path / "default.yaml").write_text(f"accent: '#00FF00'\nlogo: {footage / 'photo.jpg'}\n")
    spec = tmp_path / "n.json"
    spec.write_text(json.dumps({"template": "stat-counter", "title": "Counter", "shape": "1:1", "duration": 2,
                                "data": {"value": "125000", "label": "ખુશ ગ્રાહકો"}}))
    r = CliRunner().invoke(app, ["graphic", str(job.root), str(spec)])
    assert r.exit_code == 0, r.output
    info = probe(job.path("renders", "Counter_final_v1.mp4"))
    assert (info.width, info.height, info.has_audio) == (1080, 1080, True) and abs(info.duration - 2) < 0.1

    lines: list[str] = []
    clip = graphics.render("stat-counter", {"value": "7"}, {}, 540, 960, 1, 30, tmp_path / "c", alpha=True, log=lines.append)
    assert clip.suffix == ".mov" and "remotion" in lines[0]
    corner = tmp_path / "corner.txt"  # a corner of an overlay is see-through
    ffmpeg("-i", clip, "-vf", "crop=40:40:0:0,alphaextract,signalstats,metadata=print:key=lavfi.signalstats.YMAX:file=" + str(corner),
           "-frames:v", "1", "-f", "null", "-")
    assert float(corner.read_text().split("YMAX=")[1].split()[0]) < 300  # of 4095
    graphics.render("stat-counter", {"value": "7"}, {}, 540, 960, 1, 30, tmp_path / "c", alpha=True, log=lines.append)
    assert len(lines) == 1  # drawn once

    shown = api.template_preview("stat-counter", {"value": "42"}, "9:16")
    assert shown["still"] and "data:image/jpeg;base64," in shown["html"]
    with pytest.raises(ValueError, match="no field colour"):
        api.template_preview("stat-counter", {"colour": "red"})


@needs_renderer
def test_animated_captions_layer(tmp_path):
    from engine import captions
    from engine.edl import Captions

    words = [{"w": "नमस्ते", "s": 0.2, "e": 0.6, "seg": 0}, {"w": "दोस्तों", "s": 0.6, "e": 1.0, "seg": 0}, {"w": "next", "s": 2.5, "e": 2.9, "seg": 0}]
    data = captions.pop_data(words, Captions(enabled=True, style="pop", highlight="#00FF00"))
    assert [[w["w"] for w in g] for g in data["groups"]] == [["नमस्ते", "दोस्तों"], ["next"]]  # a pause starts a new line
    assert data["font"] == "Kohinoor Devanagari" and data["highlight"] == "#00FF00"
    clip = graphics.render("caption-words", data, {}, 540, 960, 1.5, 30, tmp_path / "c")
    assert clip.suffix == ".mov" and abs(probe(clip).duration - 1.5) < 0.05

    def ink(at: float) -> float:  # how much of the caption band is drawn (not see-through) at a time
        out = tmp_path / "a.txt"
        ffmpeg("-i", clip, "-vf", f"trim=start={at},crop=iw:ih*0.12:0:ih*0.66,alphaextract,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file={out}",
               "-frames:v", "1", "-f", "null", "-")
        return float(out.read_text().split("YAVG=")[1].split()[0])

    empty = ink(0.05)  # nothing before the first word is said (a see-through 12-bit picture reads 256, not 0)
    one, two, gone = ink(0.45) - empty, ink(0.9) - empty, ink(1.3) - empty
    assert empty < 260 and one > 20 and two > one * 1.3, (empty, one, two)  # one word, then two
    assert abs(gone) < 1, gone  # the line leaves when it has been said
    assert "caption-words" not in {t["name"] for t in __import__("engine.api", fromlist=["x"]).templates()["templates"]}  # not offered in the UI
