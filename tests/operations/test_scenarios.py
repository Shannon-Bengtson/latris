"""A scenario has an ID: entries about it and the results that ran it follow a rename.

Design: docs/engineering/PROVENANCE.md → "Targets" (Scenario)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import analysis_results as ar
from latris.operations import maturity, provenance, scenarios, sd_scenarios, targets
from latris.operations import provenance_view as pv
from latris.operations import sd as sd_ops
from latris.server.app import create_app

pytest.importorskip("scipy")

SETTINGS = {"final_time": 10, "dt": 0.25, "saveper": 1, "method": "euler"}


def _compare(root, *names: str) -> str:
    payload, runs = sd_ops.simulate_scenarios(list(names), [], **SETTINGS, root=root)
    return sd_ops.record_comparison(payload, runs, root=root)[1]


def test_saving_a_scenario_again_keeps_its_id(sd_bathtub_root) -> None:
    root = sd_bathtub_root
    first, _ = sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], root=root)
    again, _ = sd_scenarios.set_scenario("faster drain", ["Drain Rate=0.3"], root=root)
    other, _ = sd_scenarios.set_scenario("Monthly", ["Drain Rate=0.025 1/month"], root=root)
    assert first.id.startswith("scenario_") and again.id == first.id and other.id != first.id


def test_a_scenario_is_found_by_name_stands_on_the_ladder_and_takes_entries(sd_bathtub_root) -> None:
    root = sd_bathtub_root
    scenario, _ = sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], root=root)
    assert targets.resolve("faster drain", root).target_id == scenario.id
    assert targets.resolve("scenario:Faster drain", root).kind == "scenario"
    assert targets.name_of(scenario.id, root) == "Faster drain"

    made, _ = provenance.add_entry("assumption", "The plughole can be widened.", rationale="Quoted.",
                                   target="Faster drain", root=root)
    assert made.target_id == scenario.id
    maturity.mark_checked("Faster drain", root=root)
    block = pv.block("Faster drain", root=root)
    assert block.kind == "scenario" and block.rung == "checked"
    (row,) = scenarios.list_scenarios(root=root)
    assert row["rung"] == "checked" and row["model_type"] == "sd"


def test_a_rename_keeps_the_entries_the_results_and_the_scenarios_built_on_it(sd_bathtub_root) -> None:
    root = sd_bathtub_root
    scenario, _ = sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], root=root)
    sd_scenarios.set_scenario("Faster and fuller", ["Water=150 L"], extends="Faster drain", root=root)
    made, _ = provenance.add_entry("question", "How wide?", target="Faster drain", root=root)
    run_id = _compare(root, "Faster drain")

    renamed, _ = scenarios.rename_scenario("Faster drain", "Wide plughole", root=root)

    assert renamed.id == scenario.id and renamed.name == "Wide plughole"
    saved = {s.name: s for s in sd_scenarios.list_scenarios(root=root)}
    assert set(saved) == {"Wide plughole", "Faster and fuller"}
    assert saved["Faster and fuller"].extends == "Wide plughole"
    # What was said about it is still about it, under its new name.
    assert [v.id for v in pv.block("Wide plughole", root=root).entries["question"]] == [made.id]
    # The result that ran it is not out of date, and a run under the new name is the same analysis.
    (shown,) = ar.report_results(root=root)
    assert shown.run.id == run_id and not shown.stale
    later = _compare(root, "Wide plughole")
    assert [r.run.id for r in ar.report_results(root=root)] == [later]
    # Changing what it changes still ages the result.
    sd_scenarios.set_scenario("Wide plughole", ["Drain Rate=0.4"], root=root)
    assert ar.report_results(root=root)[0].stale


def test_checking_a_scenario_does_not_age_its_results(sd_bathtub_root) -> None:
    root = sd_bathtub_root
    sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], root=root)
    _compare(root, "Faster drain")
    maturity.mark_checked("Faster drain", root=root)
    assert not ar.report_results(root=root)[0].stale


def test_a_rename_refuses_a_name_in_use_and_something_that_is_not_a_scenario(sd_bathtub_root) -> None:
    root = sd_bathtub_root
    sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], root=root)
    sd_scenarios.set_scenario("Monthly", ["Drain Rate=0.025 1/month"], root=root)
    with pytest.raises(ValueError, match="already a scenario named"):
        scenarios.rename_scenario("Monthly", "faster drain", root=root)
    with pytest.raises(ValueError):
        scenarios.rename_scenario("Nothing", "Something", root=root)


def test_removing_a_scenario_takes_its_evidence_and_keeps_what_was_argued(sd_bathtub_root) -> None:
    root = sd_bathtub_root
    scenario, _ = sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], root=root)
    kept, _ = provenance.add_entry("challenge", "Too optimistic.", target="Faster drain", root=root)
    sd_scenarios.remove_scenario("Faster drain", root=root)
    assert not targets.exists(scenario.id, root)
    assert [e.id for e in provenance.list_entries(root=root)] == [kept.id]
    assert targets.name_of(scenario.id, root) == "a scenario since removed"


def test_the_command_and_the_routes(sd_bathtub_root, monkeypatch) -> None:
    root = sd_bathtub_root
    scenario, _ = sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], root=root)
    monkeypatch.chdir(root)
    runner = CliRunner()
    listed = runner.invoke(app, ["scenario", "list"])
    assert listed.exit_code == 0 and "Faster drain" in listed.output and "proposed" in listed.output
    done = runner.invoke(app, ["scenario", "rename", "Faster drain", "Wide plughole"])
    assert done.exit_code == 0, done.output

    client = TestClient(create_app(project_root=root))
    rows = client.get("/api/scenarios").json()["result"]
    assert [(r["id"], r["name"]) for r in rows] == [(scenario.id, "Wide plughole")]
    path = "/api/scenarios/rename"
    back = client.post(path, json={"scenario": scenario.id, "new_name": "Faster drain"})
    assert back.status_code == 200 and back.json()["result"]["name"] == "Faster drain"
    assert client.post(path, json={"scenario": "Nothing", "new_name": "X"}).status_code in (404, 422)


def test_a_name_two_model_types_both_use_asks_for_the_id(sd_bathtub_root) -> None:
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import dump_model
    from latris.schema.bn import BNScenario, BNScenarioSet

    root = sd_bathtub_root
    mine, _ = sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], root=root)
    other = BNScenario(id="scenario_01J0000000000000000000000Z", name="Faster drain", evidence={"n": "yes"})
    dump_model(BNScenarioSet(scenarios=[other]), ProjectPaths(root).view_attribute_path("bn", "scenarios"))
    with pytest.raises(ValueError, match="2 scenarios are called"):
        targets.resolve("Faster drain", root)
    assert targets.resolve(mine.id, root).target_id == mine.id
