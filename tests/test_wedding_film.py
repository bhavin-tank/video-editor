"""Sync by sound, event map, multicam assembly and the merged film."""

from __future__ import annotations

import pytest

from engine import analyse, ingest, sync
from engine.job import Job

from .conftest import CEREMONY


@pytest.fixture(scope="module")
def cjob(tmp_path_factory, ceremony):
    import os

    os.environ["VX_MEDIA_ROOT"] = str(tmp_path_factory.mktemp("media"))
    job = Job.create("client/ceremony", [ceremony])
    ingest.ingest(job, log=lambda _: None)
    for row in job.catalog.files("video"):
        analyse.metrics(job, row)
    job.sync_stats = sync.sync(job, log=lambda _: None)
    return job


def placed(job):
    return {r.path.parent.name + "/" + r.path.name: sync.placement(job, r) for r in job.catalog.files()}


def test_clips_found_on_the_master_clock(cjob):
    assert cjob.sync_stats == {"master_files": 1, "matched": 3, "by_clock": 0, "unplaced": 0, "cached": 0}
    where = placed(cjob)
    assert where["recorder/zoom0001.wav"]["method"] == "master"
    for name, (start, _, _) in CEREMONY.items():
        assert where[name]["method"] == "audio"
        assert abs(where[name]["clock"] - start) < 0.02, (name, where[name])


def test_drift_is_measured(cjob):
    where = placed(cjob)
    assert abs(where["camB/b1.mp4"]["drift"] - 0.0003) < 0.0001
    assert where["camA/a1.mp4"]["drift"] == 0.0  # too short to measure


def test_sync_is_cached(cjob):
    again = sync.sync(cjob, log=lambda _: None)
    assert again["cached"] == 3 and again["matched"] == 0


def test_events_split_on_gaps_and_keep_names(cjob):
    one = sync.events(cjob)
    assert len(one) == 1 and one[0]["clips"] == 3 and one[0]["cameras"] == ["camA", "camB"]
    two = sync.events(cjob, gap=5)
    assert len(two) == 1  # camB bridges the gap between the two camA clips
    one[0]["name"] = "pheras"
    cjob.update_config(events=one)
    assert sync.events(cjob)[0]["name"] == "pheras"


def test_multicam_cuts_between_synced_cameras(cjob):
    from engine import export, multicam, render, verify
    from engine.sync import load_audio, locate, RATE
    import opentimelineio as otio

    edl, notes = multicam.multicam(cjob, "pheras", [(22.0, 58.0), (70.0, 88.0)], min_hold=4, max_hold=8)
    assert edl.total_duration == pytest.approx(54.0, abs=0.1)
    cams = [s.note.split()[0] for s in edl.segments]
    assert set(cams) == {"camA", "camB"} and len(edl.segments) >= 5
    assert any(a != b for a, b in zip(cams, cams[1:]))
    # camA's first clip ends at 50 s, so only camB can cover 50-58
    late = [s for s in edl.segments if float(s.note.rsplit("clock ", 1)[1][:-1]) + s.duration > 50.5 and float(s.note.rsplit("clock ", 1)[1][:-1]) < 58]
    assert late and all(s.note.startswith("camB") for s in late)
    # each cut starts at the right place in its own clip
    where = {r.fp: (sync.placement(cjob, r), r) for r in cjob.catalog.files("video")}
    for s in edl.segments:
        clock_t = float(s.note.rsplit("clock ", 1)[1][:-1])
        p, _ = where[edl.sources[s.source].fingerprint]
        assert abs(s.in_ - (clock_t - p["clock"]) / (1 + p["drift"])) < 1e-3
    assert all(s.mute for s in edl.segments) and all(m.role == "main" for m in edl.music)
    assert any(s.alternates for s in edl.segments)

    out, _ = render.render(cjob, edl, "draft", log=lambda _: None)
    assert verify.verify(out, edl)["problems"] == []
    # the film's sound is the recorder's, in sync: the first 5 s match the recorder from 22 s
    got = load_audio(out, 0, 5)
    ref = load_audio(next(r.path for r in cjob.catalog.files("audio")), 21.0, 7)
    lag, conf = locate(got - got.mean(), ref - ref.mean())
    assert conf > 20 and abs(lag / RATE - 1.0) < 0.02

    written = export.export(cjob, edl, cjob.path("renders"), "pheras")
    tl = otio.adapters.read_from_file(str(written["otio"]))
    names = [t.name for t in tl.tracks]
    assert names[0] == "V1 main" and any(n.startswith("V alt cam") for n in names) and any("recorder" in n for n in names)
    alt = next(t for t in tl.tracks if t.name.startswith("V alt"))
    assert all(not c.enabled for c in alt if isinstance(c, otio.schema.Clip))


def test_chapters_merge_into_one_film(cjob):
    from engine import multicam, render, verify

    a, _ = multicam.multicam(cjob, "varmala", [(22.0, 34.0)], chapter="varmala")
    b, _ = multicam.multicam(cjob, "pheras", [(70.0, 84.0)], chapter="pheras")
    film = multicam.merge("wedding film", [a, b])
    assert film.total_duration == pytest.approx(a.total_duration + b.total_duration, abs=1e-6)
    assert [s.chapter for s in film.segments if s.chapter] == ["varmala", "pheras"]
    assert len({s.id for s in film.segments}) == len(film.segments)
    second = [m for m in film.music if m.at >= a.total_duration - 1e-6]
    assert second and second[0].at == pytest.approx(a.total_duration, abs=1e-3)
    out, stats = render.render(cjob, film, "draft", log=lambda _: None)
    assert verify.verify(out, film)["problems"] == []


def test_footage_log_shows_clock_times(cjob):
    from engine import shots

    assert "clock 10." in shots.footage_log(cjob) or "clock 10.0" in shots.footage_log(cjob)
