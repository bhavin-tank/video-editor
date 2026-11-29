"""The JSON views the web UI reads. They must report what is saved without analysing anything."""

import json

import pytest
from typer.testing import CliRunner

from engine import api
from engine.cli import app
from engine.ingest import ingest
from engine.job import Job

from .conftest import make_edl


def test_job_views_report_the_saved_state(job, footage):
    ingest(job, log=lambda *_: None)
    make_edl(footage).save(job.path("edl", "edl.json"))
    (job.path("edl") / "picks.json").write_text('{"picks": []}')  # not an EDL: must be skipped, not crash

    ref = str(job.root)
    cards = api.jobs()
    assert [c["name"] for c in cards] == [job.root.name]
    assert cards[0]["progress"]["video"] == cards[0]["progress"]["proxies"] > 0

    detail = api.job(ref)
    assert [e["name"] for e in detail["edls"]] == ["edl"]
    assert detail["renders"] == [] and detail["footage"][0]["exists"]

    edl = api.edl(ref, "edl")
    assert edl["problems"] == []
    assert edl["segments"][0]["start"] == 0
    ends = [round(s["start"] + s["duration"], 3) for s in edl["segments"]]
    assert ends[-1] == edl["duration"]  # blocks tile the timeline exactly
    assert all(s["file"] for s in edl["segments"])

    assert {f["name"] for f in api.files(ref)} >= {s["file"] for s in edl["segments"]}
    assert str(job.root) in api.roots(ref)["roots"]


def test_brief_and_create(footage, monkeypatch, tmp_path):
    monkeypatch.setenv("VX_MEDIA_ROOT", str(tmp_path / "root"))
    made = api.create("client-a/reel one", [str(footage)], brief="Thirty seconds, Hindi captions.", language="hi")
    new = Job.resolve(made["ref"])
    assert new.config["language"] == "hi" and "Thirty seconds" in new.path("brief.md").read_text()
    assert api.jobs()[0]["client"] == "client-a" and api.jobs()[0]["brief"].startswith("Thirty seconds")
    api.save_brief(made["ref"], "Changed.")
    assert api.job(made["ref"])["brief"] == "Changed."

    inside = api.create("/abs/looking", [str(footage)])  # a leading slash still lands under the media root
    assert Job.resolve(inside["ref"]).root == (tmp_path / "root" / "abs" / "looking").resolve()

    with pytest.raises(ValueError, match="already exists"):
        api.create("client-a/reel one", [str(footage)])
    with pytest.raises(ValueError, match="not found"):
        api.create("client-a/other", [str(tmp_path / "missing")])
    for bad in ("../outside", "client/..", ".hidden/job", "a/b/c/d", "semi;colon", ""):
        with pytest.raises(ValueError):
            api.create(bad, [str(footage)])


def test_cli_answers_json_and_reports_errors(job):
    runner = CliRunner()
    ok = runner.invoke(app, ["api", "roots", json.dumps({"ref": str(job.root)})])
    assert ok.exit_code == 0 and str(job.root) in json.loads(ok.output)["roots"]
    piped = runner.invoke(app, ["api", "roots", "-"], input=json.dumps({"ref": str(job.root)}))
    assert json.loads(piped.output) == json.loads(ok.output)
    missing = runner.invoke(app, ["api", "job", json.dumps({"ref": "no/such-job"})])
    assert missing.exit_code == 1 and "No job" in json.loads(missing.output)["error"]
    unknown = runner.invoke(app, ["api", "delete_everything"])
    assert unknown.exit_code == 1 and "Unknown call" in json.loads(unknown.output)["error"]
