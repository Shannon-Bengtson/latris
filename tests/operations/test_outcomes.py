"""Tests against outcomes: the prediction register with claims in numbers, outcomes recorded and scored
(docs/engineering/MODEL_TESTING.md → "Tests against outcomes")."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import outcomes
from latris.repo.layout import ProjectPaths
from latris.server.app import create_app
from latris.testing import build_example


def _build_channel(base: Path) -> Path:
    root = build_example("equation_model", base / "channel")
    return root


@pytest.fixture
def channel(built_once, monkeypatch) -> Path:
    root = built_once(_build_channel)
    monkeypatch.chdir(root)
    return root


def _by_statement(root: Path, today: date | None = None) -> dict[str, outcomes.Scored]:
    return {s.prediction.statement: s for s in outcomes.scored(today=today, root=root)}


def test_a_statement_and_a_horizon_are_a_claim_resolved_by_hand(channel: Path) -> None:
    p, sha = outcomes.add_prediction("The reach floods this winter", "by spring", root=channel)
    assert sha and (p.resolution, p.agent, p.observe) == ("pending", None, None)
    [s] = outcomes.scored(root=channel)
    assert (s.claim, s.found, s.overdue) == ("", "", False)
    assert outcomes.summary([s]) == "1 claim: 1 pending."

    with pytest.raises(ValueError, match="say what happened"):
        outcomes.resolve_prediction(p.id, root=channel)
    done, _ = outcomes.resolve_prediction(p.id[:20], resolution="confirmed", notes="It did, in January", root=channel)
    assert (done.resolution, done.resolved_by.name, done.resolved_agent) == ("confirmed", "Test Runner", None)
    assert done.resolved_at is not None and done.resolution_notes == "It did, in January"
    with pytest.raises(ValueError, match="already resolved as confirmed"):
        outcomes.resolve_prediction(p.id, resolution="refuted", root=channel)
    again, _ = outcomes.resolve_prediction(p.id, resolution="refuted", again=True, root=channel)
    assert again.resolution == "refuted"


def test_a_claimed_interval_about_an_output_is_resolved_by_what_was_observed(channel: Path) -> None:
    p, _ = outcomes.add_prediction("Next year's gauged discharge stays in range", "12 months",
                                   observe={"target": "Discharge"}, low=10, high=30, due="2027-12-01", root=channel)
    assert p.observe is not None and p.units and p.due == date(2027, 12, 1)
    s = _by_statement(channel)[p.statement]
    assert s.claim.startswith("Discharge: between 10 and 30 ")
    assert _by_statement(channel, today=date(2028, 1, 1))[p.statement].overdue
    assert "(1 past its due date)" in outcomes.summary(outcomes.scored(today=date(2028, 1, 1), root=channel))

    with pytest.raises(ValueError, match="outside the interval claimed, so the claim is refuted"):
        outcomes.resolve_prediction(p.id, observed=34, resolution="confirmed", root=channel)
    done, _ = outcomes.resolve_prediction(p.id, observed=34, root=channel)
    assert (done.resolution, done.observed) == ("refuted", 34)
    s = _by_statement(channel, today=date(2028, 1, 1))[p.statement]
    assert s.found.startswith("observed 34") and s.found.endswith("outside the interval") and not s.overdue


def test_a_claimed_value_says_how_far_off_it_was_and_is_resolved_by_hand(channel: Path) -> None:
    p, _ = outcomes.add_prediction("Velocity at the bridge", "the next survey", value=0.85, units="m/s", root=channel)
    with pytest.raises(ValueError, match="say what happened"):
        outcomes.resolve_prediction(p.id, observed=0.9, root=channel)  # no interval: how close is close enough?
    outcomes.resolve_prediction(p.id, observed=0.9, resolution="confirmed", root=channel)
    [s] = outcomes.scored(root=channel)
    assert s.claim == "0.85 m/s" and s.error == pytest.approx(0.05)
    assert s.found == "observed 0.9 m/s; 0.05 above the value claimed"


def test_resolved_probability_claims_give_a_brier_score(channel: Path) -> None:
    likely, _ = outcomes.add_prediction("The culvert is replaced", "this year", probability=0.8, root=channel)
    unlikely, _ = outcomes.add_prediction("The bank fails", "this year", probability=0.1, root=channel)
    open_, _ = outcomes.add_prediction("The gauge is moved", "this year", probability=0.5, root=channel)
    assert outcomes.brier_score(outcomes.scored(root=channel)) is None
    with pytest.raises(ValueError, match="say whether it did"):
        outcomes.resolve_prediction(likely.id, observed=1, root=channel)
    outcomes.resolve_prediction(likely.id, resolution="confirmed", root=channel)
    outcomes.resolve_prediction(unlikely.id, resolution="confirmed", root=channel)
    found = outcomes.scored(root=channel)
    value, n = outcomes.brier_score(found)
    assert n == 2 and value == pytest.approx(((0.8 - 1) ** 2 + (0.1 - 1) ** 2) / 2)
    assert "2 confirmed, 1 pending. Brier score across 2 resolved probability claims: 0.425" in outcomes.summary(found)

    outcomes.resolve_prediction(open_.id, resolution="superseded", notes="The gauge was decommissioned", root=channel)
    assert outcomes.brier_score(outcomes.scored(root=channel))[1] == 2  # a superseded claim is not scored


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"probability": 1.2}, "between 0 and 1"),
    ({"probability": 0.5, "value": 3}, "not both"),
    ({"low": 5, "high": 1}, "at or below its upper end"),
    ({"due": "next spring"}, "YYYY-MM-DD"),
    ({"observe": {"target": "Discharge"}, "probability": 0.5}, "a claim about an output says its value"),
    ({"observe": {"target": "Nothing here"}, "value": 1}, "Nothing here"),
])
def test_a_claim_that_cannot_be_scored_as_written_is_refused(channel: Path, kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        outcomes.add_prediction("x", "y", root=channel, **kwargs)
    assert outcomes.load(ProjectPaths(channel)) == []


def test_an_ai_agent_writing_or_resolving_a_claim_is_named(channel: Path, monkeypatch) -> None:
    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    monkeypatch.setenv("LATRIS_RECORDED_BY_AGENT", "test-agent")
    p, _ = outcomes.add_prediction("The reach floods", "by spring", probability=0.3, root=channel)
    done, _ = outcomes.resolve_prediction(p.id, resolution="refuted", root=channel)
    assert (p.agent, done.resolved_agent, done.resolved_by.name) == ("test-agent", "test-agent", "Test Runner")

    from latris.exporters import markdown

    report = markdown.render(ProjectPaths(channel), pack="audit", ai=False)
    section = report[report.index("## Tests against outcomes"):]
    assert "written by an AI: test-agent" in section and "Recorded by an AI (test-agent) for Test Runner" in section


def test_the_report_lists_each_claim_its_outcome_and_what_is_overdue(channel: Path) -> None:
    from latris.exporters import markdown

    late, _ = outcomes.add_prediction("Discharge next year", "12 months", observe={"target": "Discharge"}, low=10,
                                      high=30, due="2020-01-01", root=channel)
    hit, _ = outcomes.add_prediction("The culvert is replaced", "this year", probability=0.8, root=channel)
    outcomes.resolve_prediction(hit.id, resolution="confirmed", notes="Council minutes, March", root=channel)
    report = markdown.render(ProjectPaths(channel), pack="audit", ai=False)
    section = report[report.index("## Tests against outcomes"):].split("\n## ")[0]
    assert "2 claims: 1 confirmed, 1 pending (1 past its due date). Brier score across 1 resolved" in section
    assert "**past its due date, no outcome recorded**" in section
    assert "(80% likely)" in section and "It came true. Council minutes, March. Recorded by Test Runner" in section
    assert "Tests against outcomes" not in report[report.index("### What was not tested"):report.index(
        "## Tests against outcomes")]


def test_from_the_command_line(channel: Path) -> None:
    import json

    runner = CliRunner()
    made = runner.invoke(app, ["prediction", "add", "Discharge next year", "--horizon", "12 months", "--observe",
                               "Discharge", "--low", "10", "--high", "30", "--due", "2027-12-01"])
    assert made.exit_code == 0, made.output
    listed = json.loads(runner.invoke(app, ["prediction", "list", "--json"]).output)
    [one] = listed["predictions"]
    assert listed["summary"] == "1 claim: 1 pending." and one["claim"].startswith("Discharge: between 10 and 30")
    both = runner.invoke(app, ["prediction", "resolve", one["id"], "--confirmed", "--refuted"])
    assert both.exit_code != 0 and "one of --confirmed" in both.output
    done = runner.invoke(app, ["prediction", "resolve", one["id"], "--observed", "21", "--notes", "Gauge record"])
    assert done.exit_code == 0 and "confirmed" in done.output and "inside the interval" in done.output
    shown = runner.invoke(app, ["prediction", "list"])
    assert "1 claim: 1 confirmed." in shown.output


def test_over_http(channel: Path) -> None:
    client = TestClient(create_app(project_root=channel))
    assert client.get("/api/provenance/predictions").json()["result"] == {"summary": "No claims recorded.",
                                                                          "predictions": []}
    made = client.post("/api/provenance/predictions", json={
        "statement": "Discharge next year", "horizon": "12 months", "observe": {"target": "Discharge"},
        "low": 10, "high": 30, "due": "2027-12-01"})
    assert made.status_code == 201, made.text
    prediction_id = made.json()["result"]["id"]
    assert client.post(f"/api/provenance/predictions/{prediction_id}/resolve", json={}).status_code == 422
    done = client.post(f"/api/provenance/predictions/{prediction_id}/resolve", json={"observed": 34}).json()
    assert done["commit_sha"] and done["result"]["resolution"] == "refuted"
    assert done["result"]["found"].endswith("outside the interval")
    listed = client.get("/api/provenance/predictions").json()["result"]
    assert listed["summary"] == "1 claim: 1 refuted."
    assert client.post("/api/provenance/predictions/prediction_nope/resolve", json={"observed": 1}).status_code == 404
