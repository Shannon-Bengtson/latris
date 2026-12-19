"""Server route tests for /api/sd/*."""

from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient

from latris.server.app import create_app


@pytest.fixture
def client(sd_bathtub_root) -> TestClient:
    return TestClient(create_app(project_root=sd_bathtub_root))


@pytest.fixture
def diagram_client(sd_diagram_root) -> TestClient:
    return TestClient(create_app(project_root=sd_diagram_root))


def test_reads(client):
    roles = client.get("/api/sd/roles").json()
    assert roles["count"] == 7
    eqs = client.get("/api/sd/equations").json()
    assert {e["expression"] for e in eqs["equations"]} == {"inflow_rate", "water * drain_rate"}
    assert client.get("/api/sd/stocks").json()["stocks"][0]["units"] == "liter"
    assert client.get("/api/sd/constants").json()["count"] == 2
    assert client.get("/api/sd/tables").json()["count"] == 0


def test_check_ready(client):
    body = client.get("/api/checks/structure", params={"model_type": "sd"}).json()[0]
    assert body["ready"] is True and [p for p in body["problems"] if p["severity"] == "gap"] == []


def test_check_not_ready(diagram_client):
    body = diagram_client.get("/api/checks/structure", params={"model_type": "sd"}).json()[0]
    assert body["ready"] is False
    gaps = [p for p in body["problems"] if p["severity"] == "gap"]
    assert {g["kind"] for g in gaps} == {"unclassified", "no_stocks"}
    assert all(g["label"] for g in gaps)


def test_mutations(diagram_client):
    r = diagram_client.post("/api/sd/role", json={"node": "Water", "role": "stock"})
    assert r.status_code == 200 and r.json()["commit_sha"]
    r = diagram_client.post("/api/sd/stocks", json={"node": "Water", "value": 3, "units": "liter"})
    assert r.status_code == 200 and r.json()["result"]["initial_value"] == 3

    r = diagram_client.post("/api/sd/role", json={"node": "Water", "role": "reservoir"})
    assert r.status_code == 422

    diagram_client.post("/api/sd/role", json={"node": "Drain Rate", "role": "constant"})
    r = diagram_client.post("/api/sd/constants", json={"node": "Drain Rate", "value": 0.1, "units": "1/year"})
    assert r.status_code == 200

    diagram_client.post("/api/sd/role", json={"node": "Outflow", "role": "flow"})
    r = diagram_client.post("/api/sd/equation", json={"node": "Outflow", "expression": "water * drain_rate",
                                                      "units": "liter/year"})
    assert r.status_code == 200 and r.json()["result"]["expression"] == "water * drain_rate"
    r = diagram_client.post("/api/sd/equation", json={"node": "Outflow", "expression": "water +",
                                                      "units": "liter/year"})
    assert r.status_code == 422 and "cannot parse" in r.json()["detail"]

    r = diagram_client.post("/api/sd/tables", json={
        "node": "Outflow", "points": [{"x": 0, "y": 0}, {"x": 1, "y": 1}],
        "x_units": "dimensionless", "y_units": "dimensionless",
    })
    assert r.status_code == 200 and len(r.json()["result"]["points"]) == 2


def test_simulate(client):
    pytest.importorskip("scipy")
    r = client.post("/api/sd/simulate", json={"final_time": 10, "saveper": 5, "record": True})
    assert r.status_code == 200
    body = r.json()
    assert body["result"]["success"] is True
    assert body["result"]["baseline"]["times"] == [0.0, 5.0, 10.0]
    assert body["result"]["run_id"] and body["commit_sha"]


def test_simulate_rejects_bad_requests(client):
    assert client.post("/api/sd/simulate", json={"method": "midpoint"}).status_code == 422
    assert client.post("/api/sd/simulate", json={"final_time": -1, "record": False}).status_code == 422


def test_simulate_incomplete_model(diagram_client):
    r = diagram_client.post("/api/sd/simulate", json={"record": False})
    assert r.status_code == 422 and "not ready to simulate" in r.json()["detail"]


def test_scenarios_and_results(client):
    pytest.importorskip("scipy")
    bad = client.post("/api/sd/scenario", json={"name": "Wrong", "assignments": ["Drain Rate=1 liter"]})
    assert bad.status_code == 422 and "can't replace" in bad.json()["detail"]
    ok = client.post("/api/sd/scenario", json={"name": "Faster drain", "assignments": ["Drain Rate=0.2"]})
    assert ok.status_code == 200 and ok.json()["commit_sha"]
    assert client.get("/api/sd/scenarios").json()["count"] == 1

    body = client.post("/api/sd/simulate", json={"final_time": 5, "scenarios": ["Faster drain"]}).json()
    assert [s["name"] for s in body["result"]["comparison"]["scenarios"]] == ["baseline", "Faster drain"]
    run_id = body["result"]["run_id"]

    listed = client.get("/api/results").json()
    assert [r["run"]["id"] for r in listed["results"]] == [run_id]
    row = listed["results"][0]
    assert row["model_type"] == "sd"
    assert row["heading"] == "Simulation: baseline vs Faster drain"  # the report's own heading
    assert client.get(f"/api/results/{run_id}").json()["result"]["scenarios"][1]["name"] == "Faster drain"
    assert client.post(f"/api/results/{run_id}/hide").json()["result"]["hidden"] is True
    assert client.get("/api/results").json()["count"] == 0
    assert client.get("/api/results", params={"all": True}).json()["results"][0]["hidden"] is True
    assert client.get("/api/results/nope").status_code == 404
    assert client.delete("/api/sd/scenario/Faster drain").status_code == 200


def test_uncertainty_monte_carlo_and_sensitivity(client):
    pytest.importorskip("scipy")
    bad = client.post("/api/ranges", json={"model_type": "sd", "target": "Drain Rate", "distribution": "uniform",
                                           "min": 1, "max": 2})
    assert bad.status_code == 422
    ok = client.post("/api/ranges", json={"model_type": "sd", "target": "Drain Rate", "distribution": "uniform",
                                          "min": 0.05, "max": 0.2})
    assert ok.status_code == 200
    assert len(client.get("/api/ranges", params={"model_type": "sd"}).json()["ranges"]) == 1
    settings = {"final_time": 5, "method": "euler"}
    mc = client.post("/api/analysis/uncertainty", json={"model_type": "sd",
                                                        "options": {"runs": 20, "settings": settings}}).json()
    assert mc["result"]["result"]["succeeded"] == 20 and mc["result"]["run_id"]
    sens = client.post("/api/analysis/sensitivity", json={
        "model_type": "sd", "method": "tornado", "options": {"variable": "Water", "settings": {"final_time": 5}},
        "record": False}).json()
    assert sens["result"]["result"]["parameters"][0]["label"] == "Drain Rate" and sens["result"]["run_id"] is None
    assert client.post("/api/analysis/sensitivity", json={"model_type": "sd", "method": "tornado",
                                                          "options": {"variable": "Nope"}}).status_code == 422
    assert client.post("/api/ranges/clear", json={"model_type": "sd", "target": "Drain Rate"}).status_code == 200


def test_loops_route(client):
    pytest.importorskip("scipy")
    body = client.post("/api/sd/loops", json={"final_time": 5, "dt": 0.1, "method": "euler"}).json()
    assert body["result"]["result"]["loops"][0]["id"] == "B1" and body["result"]["run_id"]
    assert client.post("/api/sd/loops", json={"start": 4, "end": 1}).status_code == 422


def _node_id(root, label: str) -> str:
    from latris.operations.nodes import list_nodes

    return next(e.id for e in list_nodes(root=root) if e.label == label)


def test_unset_role(client, sd_bathtub_root):
    from latris.operations import sd as sd_ops
    from latris.repo import git

    water = _node_id(sd_bathtub_root, "Water")
    r = client.delete("/api/sd/role/Water")
    assert r.status_code == 200
    body = r.json()
    assert body["result"]["target_id"] == water and body["result"]["removed"] >= 2  # its role and its stock
    assert body["commit_sha"] == git.head_sha(sd_bathtub_root)
    assert water not in {e.target_id for e in sd_ops.get_roles(root=sd_bathtub_root).entries}
    assert _node_id(sd_bathtub_root, "Water") == water  # the factor stays in the loop map
    assert client.get("/api/sd/stocks").json()["count"] == 0

    again = client.delete("/api/sd/role/Water")
    assert again.status_code == 422 and "has no SD role" in again.json()["detail"]
    assert client.delete("/api/sd/role/Nope").status_code == 404


def test_remove_scenario(client, sd_bathtub_root):
    from latris.operations import sd_scenarios
    from latris.repo import git

    assert client.post("/api/sd/scenario", json={"name": "Faster", "assignments": ["Drain Rate=0.2"]}).status_code == 200
    r = client.delete("/api/sd/scenario/Faster")
    assert r.status_code == 200 and r.json()["result"] == {"removed": "Faster"}
    assert r.json()["commit_sha"] == git.head_sha(sd_bathtub_root)
    assert sd_scenarios.list_scenarios(root=sd_bathtub_root) == []
    missing = client.delete("/api/sd/scenario/Faster")
    assert missing.status_code == 404 and "no scenario named" in missing.json()["detail"]
    assert client.delete("/api/sd/scenario/baseline").status_code == 422


def test_clear_uncertainty(client, sd_bathtub_root):
    from latris.operations import uncertainty
    from latris.repo import git
    from latris.repo.layout import ProjectPaths

    drain = _node_id(sd_bathtub_root, "Drain Rate")
    assert client.post("/api/ranges", json={"model_type": "sd", "target": "Drain Rate", "distribution": "uniform",
                                            "min": 0.05, "max": 0.2}).status_code == 200
    r = client.post("/api/ranges/clear", json={"model_type": "sd", "target": drain})
    assert r.status_code == 200 and r.json()["result"] == {"target": drain}
    assert r.json()["commit_sha"] == git.head_sha(sd_bathtub_root)
    assert uncertainty.load(ProjectPaths(sd_bathtub_root)).entries == []
    again = client.post("/api/ranges/clear", json={"model_type": "sd", "target": drain})
    assert again.status_code == 422 and "no uncertainty range to clear" in again.json()["detail"]
    assert client.post("/api/ranges/clear", json={"model_type": "sd", "target": "Nope"}).status_code == 404


def test_compare_answers_a_threshold_and_records_it(client, sd_bathtub_root):
    pytest.importorskip("scipy")
    from latris.operations import ranges

    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=sd_bathtub_root)
    client.post("/api/sd/scenario", json={"name": "Faster drain", "assignments": ["Drain Rate=0.3"]})
    r = client.post("/api/sd/compare", json={"variable": "Water", "scenarios": ["Faster drain"], "runs": 20,
                                             "final_time": 10, "thresholds": ["Water < 25 at 10"]})
    assert r.status_code == 200, r.text
    body = r.json()["result"]
    by = {row["name"]: row for row in body["result"]["options"]}
    [fast] = by["Faster drain"]["thresholds"]
    # W(10) = I/k + (100 − I/k)·e^(−10k): at k = 0.3 it is 20.8 liter, under the line; at k ≤ 0.2 it is at least
    # 25 + 75·e^−2 ≈ 35, over it. So Faster drain meets it in every draw and the baseline in none.
    assert (fast["met"], fast["runs"], fast["difference"]) == (20, 20, 1.0)
    assert by["baseline"]["thresholds"][0]["met"] == 0
    assert "Water < 25 liter at 10 years: 100% of draws" in body["summary"][1]
    recorded = client.get(f"/api/results/{body['run_id']}").json()
    assert recorded["run"]["hyperparameters"]["thresholds"] == ["Water < 25 at 10"]
    bad = client.post("/api/sd/compare", json={"variable": "Water", "scenarios": ["Faster drain"], "runs": 20,
                                               "final_time": 10, "thresholds": ["Water < 60 at 25"]})
    assert bad.status_code == 422 and "the run covers 0 to 10" in bad.json()["detail"]


def test_simulate_comparison_is_typed_and_sends_what_was_computed(client, sd_bathtub_root):
    """The typed comparison (#191, #385) is the recorded payload, key for key: describing it changes nothing,
    the baseline's run leaves out what only a scenario has, and a scenario's why is its `rationale`."""
    pytest.importorskip("scipy")
    from latris.operations import sd as sd_ops
    from latris.operations import sd_scenarios

    sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2", "Water=50"], description="Wider plughole",
                              rationale="plumber's quote", origin="ai-proposed", root=sd_bathtub_root)
    sent = client.post("/api/sd/simulate", json={"final_time": 5, "scenarios": ["Faster drain"], "record": False})
    assert sent.status_code == 200
    comparison = sent.json()["result"]["comparison"]
    computed, _ = sd_ops.simulate_scenarios(["Faster drain"], [], final_time=5, root=sd_bathtub_root)
    assert comparison == computed

    baseline, scenario = comparison["scenarios"]
    assert scenario["rationale"] == "plumber's quote" and "reason" not in scenario
    assert {o["attribute"] for o in scenario["overrides"]} == {"constant", "initial_value"}
    assert not {"description", "rationale", "origin", "checked", "source_id", "overrides",
                "change_vs_baseline"} & set(baseline)

    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    assert schemas["Simulation"]["properties"]["comparison"] == {"$ref": "#/components/schemas/SimulationComparison"}
    assert "rationale" in schemas["ComparedRun"]["properties"] and "reason" not in schemas["ComparedRun"]["properties"]


def _sent(x):
    """A computed payload as JSON carries it: a non-finite number goes out as null."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _sent(v) for k, v in x.items()}
    return [_sent(v) for v in x] if isinstance(x, list) else x


def test_a_failed_run_is_sent_as_it_was_computed(client, sd_bathtub_root):
    """A run that blows up (its series ends in infinities) still fits the typed comparison: every key the
    payload holds is sent, the non-finite values as null, as before the comparison had a type."""
    from latris.operations import sd as sd_ops

    blow_up = {"final_time": 400, "dt": 1, "method": "euler"}
    sent = client.post("/api/sd/simulate", json={**blow_up, "assignments": ["Drain Rate=-1000"], "record": False})
    assert sent.status_code == 200
    result = sent.json()["result"]
    assert result["success"] is False

    computed, runs = sd_ops.simulate_scenarios([], ["Drain Rate=-1000"], **blow_up, root=sd_bathtub_root)
    assert [r.result.success for r in runs] == [True, False]
    assert any(not math.isfinite(x) for v in computed["scenarios"][1]["series"].values() for x in v)
    assert result["comparison"] == _sent(computed)
    failed = result["comparison"]["scenarios"][1]
    assert failed["success"] is False and "non-finite" in failed["message"]

    # What was sent, nulls included, is what the response's type says can be sent.
    from latris.operations.specs.sd import SimulationComparison

    assert any(x is None for v in failed["series"].values() for x in v)
    assert any(c["end"] is None for c in failed["change_vs_baseline"].values())
    assert any(s["end"] is None for s in failed["summary"].values())
    SimulationComparison.model_validate(result["comparison"], strict=True)
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    nullable_number = {"anyOf": [{"type": "number"}, {"type": "null"}]}
    assert schemas["ComparedRun"]["properties"]["series"]["additionalProperties"]["items"] == nullable_number
    assert schemas["EndChange"]["properties"]["end"]["anyOf"] == nullable_number["anyOf"]
    assert {"type": "null"} in schemas["SeriesSummary"]["properties"]["end"]["anyOf"]

