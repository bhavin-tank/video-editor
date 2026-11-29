from __future__ import annotations

import shutil

import opentimelineio as otio
import pytest
from pydantic import ValidationError

from engine import export, ingest, render, verify
from engine.catalog import fingerprint
from engine.edl import EDL, check
from engine.ff import MediaInfo, probe
from engine.job import Camera
from engine.normalise import colour_filters
from engine.render import atempo_chain, reframe_filter, target_for

from .conftest import make_edl


# --- probe / catalog --------------------------------------------------------
def test_probe_reads_basic_facts(footage):
    info = probe(footage / "camA" / "talk.mp4")
    assert (info.kind, info.width, info.height, info.has_audio) == ("video", 1920, 1080, True)
    assert abs(info.duration - 4) < 0.1 and abs(info.fps - 30) < 0.01
    assert probe(footage / "song.wav").kind == "audio"
    assert probe(footage / "photo.jpg").kind == "image"


def test_fingerprint_survives_rename(footage, tmp_path):
    src = footage / "camA" / "talk.mp4"
    copy = tmp_path / "renamed.mp4"
    shutil.copy(src, copy)
    assert fingerprint(src) == fingerprint(copy)
    assert fingerprint(src) != fingerprint(footage / "b-roll" / "bars.mp4")


def test_ingest_runs_once(job, footage):
    first = ingest.ingest(job, log=lambda _: None)
    assert first["files"] == 5 and first["new"] == 5 and first["proxies_made"] == 3
    again = ingest.ingest(job, log=lambda _: None)
    assert again["new"] == 0 and again["proxies_made"] == 0 and again["proxies_cached"] == 3
    rows = {r.path.name: r for r in job.catalog.files()}
    assert rows["talk.mp4"].camera == "camA"
    assert rows["bars.mp4"].roll == "b-roll"
    proxy = probe(ingest.get_proxy(job, rows["talk.mp4"]))
    assert min(proxy.width, proxy.height) == 540


def test_step_cache_reruns_only_on_version_change(job, footage):
    row = job.media(footage / "camA" / "talk.mp4")
    calls = []
    compute = lambda: calls.append(1) or {"v": len(calls)}  # noqa: E731
    assert job.catalog.cached(row.fp, "demo", 1, compute) == ({"v": 1}, False)
    assert job.catalog.cached(row.fp, "demo", 1, compute) == ({"v": 1}, True)
    assert job.catalog.cached(row.fp, "demo", 2, compute) == ({"v": 2}, False)
    assert len(calls) == 2


# --- colour -----------------------------------------------------------------
def test_colour_filters():
    sdr = MediaInfo(kind="video")
    assert colour_filters(sdr, None) == []
    assert colour_filters(sdr, Camera(lut="/luts/s log:3.cube")) == ["lut3d=file='/luts/s log\\:3.cube'"]
    hdr = MediaInfo(kind="video", hdr=True)
    assert "tonemap" in colour_filters(hdr, Camera(lut="/x.cube"))[0]


# --- EDL --------------------------------------------------------------------
def test_edl_rejects_unknown_fields_and_bad_values(footage):
    edl = make_edl(footage)
    raw = edl.model_dump(by_alias=True)
    raw["segments"][0]["colour"] = "red"
    with pytest.raises(ValidationError):
        EDL.model_validate(raw)
    with pytest.raises(ValidationError):
        make_edl(footage, segments=[])


def test_edl_roundtrip_and_duration(footage, tmp_path):
    edl = make_edl(footage)
    assert edl.total_duration == pytest.approx(2.0 + 1.0 + 1.5)
    edl.save(tmp_path / "e.json")
    assert '"in": 0.5' in (tmp_path / "e.json").read_text()
    assert EDL.load(tmp_path / "e.json") == edl


def test_check_finds_real_problems(job, footage):
    good = make_edl(footage)
    look = lambda p: job.media(p).info  # noqa: E731
    assert check(good, job.resolve_media, look) == []
    bad = make_edl(footage, segments=[
        {"id": "s1", "source": "talk", "in": 1, "out": 9},
        {"id": "s1", "source": "nope", "in": 0, "out": 1},
    ], broll=[{"id": "b", "source": "bars", "in": 0, "out": 2, "at": 8}])
    problems = "\n".join(check(bad, job.resolve_media, look))
    assert "past the end of the source" in problems
    assert "duplicate id" in problems and "unknown source" in problems
    assert "runs past the end of the video" in problems


# --- render helpers ---------------------------------------------------------
def test_filter_builders(footage):
    assert atempo_chain(1.0) == []
    assert atempo_chain(4.0) == ["atempo=2.0", "atempo=2.000000"]
    assert atempo_chain(0.25) == ["atempo=0.5", "atempo=0.500000"]
    edl = make_edl(footage)
    t = target_for(edl, "draft")
    assert (t.width, t.height) == (540, 960)
    assert (target_for(edl, "final").width, target_for(edl, "final").height) == (1080, 1920)
    assert "crop=540:960" in reframe_filter(edl.segments[0].reframe, 540, 960)


# --- end to end -------------------------------------------------------------
def test_render_verify_export(job, footage):
    ingest.ingest(job, log=lambda _: None)
    edl = make_edl(footage)
    out, stats = render.render(job, edl, "draft", log=lambda _: None)
    assert stats == {"segments_rendered": 4, "segments_cached": 0}
    info = probe(out)
    assert (info.width, info.height) == (540, 960) and info.has_audio
    report = verify.verify(out, edl)
    assert report["problems"] == [], report["problems"]
    assert abs(report["integrated_lufs"] - (-14)) < 1.5
    assert len(report["cuts"]) == 2 and (out.with_suffix(".cuts.jpg")).exists()

    # a revision that changes one segment re-renders only that segment
    edl.segments[0].out = 2.0
    out2, stats2 = render.render(job, edl, "draft", log=lambda _: None)
    assert stats2 == {"segments_rendered": 1, "segments_cached": 3}
    assert out2 != out and abs(probe(out2).duration - 4.0) < 0.1

    written = export.export(job, edl, job.path("renders"), "test")
    tl = otio.adapters.read_from_file(str(written["otio"]))
    names = [t.name for t in tl.tracks]
    assert names == ["V1 main", "V2 b-roll", "A1 main", "A2 music"]
    v1 = tl.tracks[0]
    assert [c.name for c in v1] == ["s1", "s2", "s3"]
    assert v1[0].media_reference.target_url.startswith("file://")
    assert v1[1].effects[0].time_scalar == 2.0
    assert tl.duration().to_seconds() == pytest.approx(edl.total_duration, abs=0.05)
    assert {m.name for m in tl.tracks.markers} == {"intro", "outro", "check hook"}
    assert "fcp7_xml" in written, written
    assert "<xmeml" in written["fcp7_xml"].read_text()[:300]


def test_final_render_is_full_size(job, footage):
    edl = make_edl(footage, broll=[], music=[], segments=[{"id": "s1", "source": "talk", "in": 0, "out": 1.0}])
    out, _ = render.render(job, edl, "final", log=lambda _: None)
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920)
    assert verify.verify(out, edl)["ok"]
