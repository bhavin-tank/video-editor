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


def test_ritual_checklist(wjob):
    from typer.testing import CliRunner

    from engine import rituals
    from engine.cli import app
    from engine.edl import EDL

    assert {"gujarati", "north-indian"} <= set(rituals.names())
    for name in rituals.names():  # every list is well formed: unique ids, at least one must-have
        items = rituals.checklist(name)["rituals"]
        assert len({r["id"] for r in items}) == len(items) > 10 and any(r["must"] for r in items)
    with pytest.raises(ValueError, match="No checklist"):
        rituals.checklist("../engine")
    with pytest.raises(ValueError, match="Say which checklist"):
        rituals.report(wjob)

    found, _ = shots.all_shots(wjob)
    a, b = found[0], found[1]
    shots.set_labels(wjob, {a.id: {"moment": "Varmala, bride laughing", "people": "couple, family"}, b.id: {"moment": "pheras round two"}})
    wjob.update_config(rituals="gujarati", events=[{"id": 1, "name": "vidaai", "start": 0, "end": 10, "clips": 1, "cameras": []}])
    r = rituals.report(Job(wjob.root))
    rows = {x["id"]: x for x in r["rituals"]}
    assert rows["jaimala"]["shots"] == 1 and rows["jaimala"]["best"] == [a.id]  # "varmala" is another spelling of jaimala
    assert rows["mangal-phera"]["shots"] == 1 and rows["saptapadi"]["shots"] == 0
    assert rows["family-portraits"]["shots"] == 0  # "family" under people is not a ritual
    assert rows["vidaai"]["event"] == "vidaai" and "Vidaai" not in r["missing_in_footage"]
    assert "Kanyadaan" in r["missing_in_footage"] and "Jaimala (varmala)" not in r["missing_in_footage"]

    cut = EDL.model_validate({"title": "c", "sources": {"x": {"path": a.file}}, "segments": [{"id": "s1", "source": "x", "in": a.start, "out": a.start + 1.0}]})
    r = rituals.report(Job(wjob.root), edl=cut)
    rows = {x["id"]: x for x in r["rituals"]}
    assert rows["jaimala"]["in_cut"] == 1.0 and r["missing_in_cut"] == ["Mangal phera (four pheras)"]

    out = CliRunner().invoke(app, ["rituals", str(wjob.root), "-l", "north-indian"]).output
    assert "ok   Varmala (jaimala) *: 1 shots" in out and "MISS Haldi *: not found" in out and "NOT IN THE FOOTAGE:" in out


def test_search_across_jobs(wjob, tmp_path):
    from engine import api, search

    found, _ = shots.all_shots(wjob)
    shots.set_labels(wjob, {found[0].id: {"moment": "varmala", "people": "couple laughing"}, found[1].id: {"moment": "drone, venue at sunset"}})
    other = Job.create("other client/reel", [tmp_path])  # an empty job must not break the search
    r = search.search("couple varmala")
    assert r["jobs_searched"] == 2 and [h["shot"] for h in r["hits"]] == [found[0].id] and r["hits"][0]["job"] == "client/wedding"
    assert search.search("laugh")["total"] == 1  # part of a word is enough
    assert search.search("varmala drone")["total"] == 0  # every word must match the same shot
    files = search.search("steady pan")["hits"]
    assert files and files[0]["kind"] == "file" and files[0]["name"] == "steady_pan.mp4"
    assert search.search("varmala", client="other client")["total"] == 0 and api.search("VARMALA", "client")["total"] == 1
    with pytest.raises(ValueError, match="Type what to look for"):
        search.search("  ")
    assert other.root.exists()


def test_stabilised_clip_moves_less(wjob, wedding, tmp_path):
    from engine.edl import EDL
    from engine.ff import ffmpeg

    def cut(title: str, **kw) -> EDL:
        return EDL.model_validate({"title": title, "output": {"width": 960, "height": 540, "fps": 30}, "sources": {"x": {"path": str(wedding / "camA" / "shaky.mp4")}},
                                   "segments": [{"id": "s1", "source": "x", "in": 0.5, "out": 3.0, **kw}]})

    def movement(video) -> float:  # average change from one frame to the next, in the middle of the picture
        out = tmp_path / "m.txt"
        ffmpeg("-i", video, "-vf", "crop=iw/2:ih/2,tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=" + str(out), "-f", "null", "-")
        values = [float(line.split("=")[1]) for line in out.read_text().splitlines() if "YAVG" in line][2:]
        return sum(values) / len(values)

    lines: list[str] = []
    shaky, _ = render.render(wjob, cut("shaky"), "draft", log=lambda _: None)
    steady, _ = render.render(wjob, cut("steady", stabilize=True), "draft", log=lines.append)
    assert any("measure shake s1" in line for line in lines)
    assert abs(probe(steady).duration - probe(shaky).duration) < 0.04
    assert movement(steady) < movement(shaky) * 0.7, (movement(steady), movement(shaky))
    lines.clear()
    render.render(wjob, cut("steady again", stabilize=True), "draft", log=lines.append)
    assert not lines or not any("measure" in line or "render s1" in line for line in lines)  # measured and drawn once
