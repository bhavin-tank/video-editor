"""Dissolves: a blend centred on the cut that never changes the length, checked in the EDL, the render and the Premiere timeline."""

from __future__ import annotations

from engine import export, render
from engine.edl import check
from engine.ff import ffmpeg, probe

from .conftest import make_edl

SEGMENTS = [
    {"id": "s1", "source": "talk", "in": 0.5, "out": 2.5},
    {"id": "s2", "source": "bars", "in": 0.0, "out": 2.0, "dissolve": 0.6},  # starts at the file's first frame: no handle before it
    {"id": "s3", "source": "talk", "in": 1.0, "out": 3.0},
]


def difference(a, b, tmp) -> dict[float, float]:
    """How different the two videos' pictures are, frame by frame: {time: average brightness of the difference}."""
    out = tmp / "diff.txt"
    ffmpeg("-i", a, "-i", b, "-filter_complex",
           "[0:v][1:v]blend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=" + str(out), "-f", "null", "-")
    found, at = {}, 0.0
    for line in out.read_text().splitlines():
        if "pts_time:" in line:
            at = float(line.split("pts_time:")[1])
        elif "YAVG=" in line:
            found[round(at, 3)] = float(line.split("=")[1])
    return found


def test_edl_checks_dissolves(job, footage):
    probe_ = lambda p: job.media(p).info  # noqa: E731
    assert check(make_edl(footage, broll=[], segments=SEGMENTS), job.resolve_media, probe_) == []
    bad = make_edl(footage, segments=[
        {"id": "s1", "source": "talk", "in": 0.5, "out": 2.5, "dissolve": 0.5},
        {"id": "s2", "source": "bars", "in": 0.0, "out": 0.4, "dissolve": 1.0}],
        broll=[{"id": "b1", "source": "bars", "in": 0.5, "out": 1.0, "at": 0.5, "dissolve": 0.2}])
    text = "\n".join(check(bad, job.resolve_media, probe_))
    for needed in ("'s1': the first clip has nothing to dissolve from", "'s2': a 1s dissolve is longer than the clips it joins", "b-roll cannot dissolve"):
        assert needed in text


def test_dissolve_blends_at_the_cut_and_adds_no_length(job, footage, tmp_path):
    plain = make_edl(footage, broll=[], title="plain", segments=[{**s, "dissolve": 0} for s in SEGMENTS])
    soft = make_edl(footage, broll=[], title="soft", segments=SEGMENTS)
    lines: list[str] = []
    a, _ = render.render(job, plain, "draft", log=lambda _: None)
    b, _ = render.render(job, soft, "draft", log=lines.append)
    assert abs(probe(a).duration - probe(b).duration) < 0.04 and abs(probe(b).duration - 6.0) < 0.05
    assert sum("dissolve s1 > s2" in line for line in lines) == 1

    diff = difference(a, b, tmp_path)
    near = lambda t: diff[min(diff, key=lambda k: abs(k - t))]  # noqa: E731
    # the cut is at 2.0s and the dissolve runs 1.7 to 2.3: the blend grows to the cut, then fades into the next clip
    assert near(1.8) > 5 and near(1.97) > near(1.8) * 1.5 and near(2.07) > near(2.2) * 1.5 > 5, diff
    assert max(v for k, v in diff.items() if k < 1.65 or k > 2.36) < 2, diff  # outside it the two renders are the same picture

    lines.clear()
    render.render(job, soft.model_copy(update={"title": "again"}), "draft", log=lines.append)
    assert not any("dissolve" in line or "render s" in line for line in lines)  # the blend is cached like any segment


def test_dissolve_is_in_the_premiere_timeline(job, footage):
    tl = export.build(job, make_edl(footage, broll=[], segments=SEGMENTS))
    kinds = [type(item).__name__ for item in tl.tracks[0]]
    assert kinds == ["Clip", "Transition", "Clip", "Clip"]
    t = tl.tracks[0][1]
    assert t.in_offset.value == t.out_offset.value == 9 and t.in_offset.rate == 30  # 0.6s centred on the cut
    written = export.export(job, make_edl(footage, broll=[], segments=SEGMENTS), job.path("renders"))
    assert written["otio"].exists() and "fcp7_xml" in written and "Cross Dissolve" in written["fcp7_xml"].read_text()


def test_speed_ramp_length_and_picture(job, footage, tmp_path):
    import math

    import pytest

    from engine.edl import Segment

    seg = lambda **kw: Segment.model_validate({"id": "s", "source": "talk", "in": 0.5, "out": 2.5, **kw})  # noqa: E731
    assert seg(ramp=[[0, 2], [1, 2]]).duration == pytest.approx(1.0)
    assert seg(ramp=[[0, 1], [1, 3]]).duration == pytest.approx(math.log(3))  # two seconds of source, speeding up from 1x to 3x
    slow_middle = seg(ramp=[[0, 1], [0.4, 0.25], [0.6, 0.25], [1, 1]])
    assert slow_middle.duration > 2 and slow_middle.average_speed < 1
    for bad, why in (([[0, 1]], "2 to 8 points"), ([[0.1, 1], [1, 1]], "start at position 0"), ([[0, 1], [0.5, 1], [0.5, 2], [1, 1]], "must increase"),
                     ([[0, 1], [1, 20]], "between 0.1 and 8")):
        with pytest.raises(ValueError, match=why):
            seg(ramp=bad)
    with pytest.raises(ValueError, match="either speed or ramp"):
        seg(ramp=[[0, 1], [1, 2]], speed=2)

    one = lambda title, **kw: make_edl(footage, broll=[], music=[], title=title, segments=[{"id": "s1", "source": "talk", "in": 0.5, "out": 2.5, **kw}])  # noqa: E731
    ramped, _ = render.render(job, one("ramped", ramp=[[0, 1], [1, 3]]), "draft", log=lambda _: None)
    normal, _ = render.render(job, one("normal"), "draft", log=lambda _: None)
    assert abs(probe(ramped).duration - round(math.log(3) * 30) / 30) < 0.04
    assert probe(ramped).has_audio  # a silent track, so the file still plays everywhere

    def frame_difference(at_ramped: float, at_normal: float) -> float:
        out = tmp_path / "d.txt"
        ffmpeg("-i", ramped, "-i", normal, "-filter_complex",
               f"[0:v]trim=start={at_ramped:.3f},setpts=PTS-STARTPTS[a];[1:v]trim=start={at_normal:.3f},setpts=PTS-STARTPTS[b];"
               "[a][b]blend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=" + str(out), "-frames:v", "1", "-f", "null", "-")
        return float(out.read_text().split("YAVG=")[1].split()[0])

    # half a second into the ramp the picture is the source at e^0.5 - 1 = 0.65s, not at 0.5s
    right, wrong = frame_difference(0.5, math.exp(0.5) - 1), frame_difference(0.5, 0.3)
    assert right < wrong * 0.6, (right, wrong)

    tl = export.build(job, one("ramped", ramp=[[0, 1], [1, 3]]))
    clip = tl.tracks[0][0]
    assert clip.effects[0].time_scalar == pytest.approx(2 / math.log(3)) and [list(p) for p in clip.metadata["vx_ramp"]] == [[0, 1], [1, 3]]


def test_editing_a_cut_by_hand(job, footage):
    import pytest

    from engine import api, edit
    from engine.edl import EDL

    base = make_edl(footage, segments=[
        {"id": "s1", "source": "talk", "in": 0.5, "out": 2.5},
        {"id": "s2", "source": "bars", "in": 0.0, "out": 2.0, "dissolve": 0.5},
        {"id": "s3", "source": "talk", "in": 1.0, "out": 3.0}],
        broll=[{"id": "b1", "source": "bars", "in": 0.5, "out": 1.0, "at": 2.2}, {"id": "b2", "source": "bars", "in": 0.5, "out": 1.0, "at": 4.5}],
        markers=[{"at": 1.0, "name": "early"}, {"at": 5.0, "name": "late"}], music=[])
    path = job.path("edl", "edl.json")
    base.save(path)
    ref = str(job.root)
    now = lambda: EDL.load(path)  # noqa: E731

    got = api.edit_edl(ref, "edl", {"do": "trim", "id": "s1", "out": 2.0})  # half a second shorter: everything after s1 moves earlier
    assert got["change"] == -0.5 and got["duration"] == 5.5 and got["undo"] == 1 and "3 later items" in got["notes"][0]
    assert [b.at for b in now().broll] == [1.7, 4.0] and [m.at for m in now().markers] == [1.0, 4.5]

    got = api.edit_edl(ref, "edl", {"do": "remove", "id": "s2"})
    assert [s.id for s in now().segments] == ["s1", "s3"] and got["change"] == -2.0
    assert [b.id for b in now().broll] == ["b2"] and now().broll[0].at == 2.0 and any("removed b-roll 'b1'" in n for n in got["notes"])

    api.edit_edl(ref, "edl", {"do": "move", "id": "s3", "by": -1})
    assert [s.id for s in now().segments] == ["s3", "s1"]
    api.edit_edl(ref, "edl", {"do": "set", "id": "s1", "dissolve": 0.4})
    assert now().segments[1].dissolve == 0.4 and api.edl(ref, "edl")["undo"] == 4 and api.edl(ref, "edl")["segments"][1]["dissolve"] == 0.4
    api.edit_edl(ref, "edl", {"do": "set", "id": "s1", "dissolve": 0})
    assert now().segments[1].dissolve == 0

    before = path.read_text()
    for op, why in (({"do": "trim", "id": "s1", "out": 99}, "would break the edit.*past the end of the source"), ({"do": "trim", "id": "s1", "in": 1.95}, "at least a tenth"),
                    ({"do": "move", "id": "s3", "by": -1}, "already at that end"), ({"do": "remove", "id": "nope"}, "No clip 'nope'"),
                    ({"do": "set", "id": "s1", "speed": 3}, "Only these can be set"), ({"do": "explode", "id": "s1"}, "Unknown change"),
                    ({"do": "set", "id": "s3", "dissolve": 0.5}, "first clip has nothing to dissolve from")):
        with pytest.raises(ValueError, match=why):
            api.edit_edl(ref, "edl", op)
    assert path.read_text() == before  # a refused change saves nothing

    for _ in range(5):
        api.edit_edl(ref, "edl", {"do": "undo"})
    assert now() == base and api.edl(ref, "edl")["undo"] == 0  # every step undone, back to the first cut
    with pytest.raises(ValueError, match="Nothing to undo"):
        api.edit_edl(ref, "edl", {"do": "undo"})
    assert [e["name"] for e in api.job(ref)["edls"]] == ["edl"]  # the history is not listed as edits

    # a trim never lands inside a spoken word
    from engine import transcribe

    row = job.media(footage / "camA" / "talk.mp4")
    job.catalog.put(row.fp, transcribe._step("auto"), {"language": "en", "words": [{"w": "hello", "s": 1.0, "e": 1.6}]}, transcribe.TRANSCRIPT_VERSION)
    got = api.edit_edl(ref, "edl", {"do": "trim", "id": "s1", "out": 1.5})
    assert now().segments[0].out == 1.63 and "does not cut inside the word 'hello'" in got["notes"][0]
    got = api.edit_edl(ref, "edl", {"do": "trim", "id": "s1", "in": 1.1})
    assert now().segments[0].in_ == 0.97
