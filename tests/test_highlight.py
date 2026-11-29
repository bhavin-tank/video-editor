"""Footage measurement, shot selection, contact sheets and cutting to the beat."""

from __future__ import annotations

import numpy as np
import pytest

from engine import analyse, beats, ingest, render, sheets, shots, verify
from engine.ff import probe
from engine.job import Job


@pytest.fixture()
def wjob(tmp_path, wedding, monkeypatch):
    monkeypatch.setenv("VX_MEDIA_ROOT", str(tmp_path / "media"))
    job = Job.create("client/wedding", [wedding])
    ingest.ingest(job, log=lambda _: None)
    for row in job.catalog.files("video"):
        analyse.metrics(job, row)
    return job


def by_name(job):
    found, rejects = shots.all_shots(job)
    names: dict[str, list] = {}
    for s in found:
        names.setdefault(s.file.split("/")[-1], []).append(s)
    return names, {k.split("/")[-1]: v for k, v in rejects.items()}


def test_measuring_runs_once(wjob):
    row = wjob.catalog.files("video")[0]
    assert analyse.metrics(wjob, row)[1] is True
    m = wjob.catalog.get(row.fp, "metrics")
    assert len(m["video"]["t"]) == len(m["video"]["blur"]) == len(m["video"]["dx"]) > 30


def test_faulty_footage_is_rejected(wjob):
    names, rejects = by_name(wjob)
    assert len(names["steady_pan.mp4"]) == 1 and names["steady_pan.mp4"][0].duration > 5
    assert "shaky.mp4" not in names and "shaky" in rejects["shaky.mp4"]
    assert "blurry.mp4" not in names and "blurry" in rejects["blurry.mp4"]
    assert "dark.mp4" not in names and "dark" in rejects["dark.mp4"]
    half = names["half_good.mp4"]
    assert len(half) == 1 and half[0].start < 0.3 and 3.5 < half[0].end < 4.3  # only the sharp half survives
    assert names["cheer.mp4"][0].loud > 20  # the loud moment is noticed
    assert names["steady_pan.mp4"][0].steady > 0.8


def test_labels_are_saved_and_survive(wjob):
    names, _ = by_name(wjob)
    sid = names["steady_pan.mp4"][0].id
    assert "UNLABELLED" in shots.footage_log(wjob)
    assert shots.set_labels(wjob, {sid: {"moment": "varmala", "people": "couple"}, "nope-1": {"moment": "x"}}) == 1
    assert shots.find(wjob, sid).label == {"moment": "varmala", "people": "couple"}
    assert "moment: varmala; people: couple" in shots.footage_log(wjob)


def test_contact_sheet(wjob):
    found, _ = shots.all_shots(wjob)
    made = sheets.contact_sheets(wjob, found)
    assert len(made) == 1 and made[0][1] == [s.id for s in found]
    info = probe(made[0][0])
    assert (info.width, info.height) == (960, 180 * len(found))


def test_no_faces_in_abstract_footage(wjob):
    row = next(r for r in wjob.catalog.files("video") if r.path.name == "steady_pan.mp4")
    data, cached = analyse.faces(wjob, row)
    assert data["samples"] == [] and cached is False
    assert analyse.faces(wjob, row)[1] is True


def test_beats_found(wjob, wedding):
    d, _ = beats.song(wjob, wedding / "song.wav")
    assert abs(d["tempo"] - 120) < 3
    gaps = np.diff(d["beats"])
    assert 44 <= len(d["beats"]) <= 49 and abs(np.median(gaps) - 0.5) < 0.02
    assert np.mean(d["energy"][14:22]) > np.mean(d["energy"][2:10])  # second half is louder


def test_cut_to_the_beat(wjob, wedding):
    found, _ = shots.all_shots(wjob)
    by_id = {s.id: s for s in found}
    picks = [{"shot": s.id} for s in found] * 3
    picks[1]["beats"] = 8  # longer than the shot allows at normal speed
    edl, notes = beats.beatcut(wjob, "highlight", wedding / "song.wav", picks, by_id, length=10)
    grid = beats.song(wjob, wedding / "song.wav")[0]["beats"]
    assert beats.on_beat_share(edl, grid) == 1.0
    assert 8 <= edl.total_duration <= 11
    assert all(seg.mute for seg in edl.segments)
    for seg in edl.segments:  # never reaches into a rejected stretch
        shot = by_id[seg.note.split()[0]]
        assert shot.start - 1e-3 <= seg.in_ and seg.out <= shot.end + 1e-3
    out, _ = render.render(wjob, edl, "draft", log=lambda _: None)
    report = verify.verify(out, edl)
    assert report["problems"] == [], report["problems"]
