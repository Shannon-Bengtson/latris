"""`/api/tests`: the test register over HTTP, mirroring `latris test` (the same fields as its options)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.server.app import create_app
from latris.testing import build_example


@pytest.fixture(autouse=True)
def only_the_tests_written_here(monkeypatch) -> None:
    """These are about the tests a person or an agent writes. The checks Latris adds itself when tests run
    (units, conservation, step size) have their own file: tests/operations/test_verification_tests.py."""
    from latris.operations import model_tests as register

    monkeypatch.setattr(register, "_add_automatic", lambda paths, tests: [])


@pytest.fixture
def client(tmp_path: Path, git_identity) -> TestClient:
    return TestClient(create_app(project_root=build_example("equation_model", tmp_path / "channel")))


def _add(client: TestClient, **body) -> dict:
    resp = client.post("/api/tests", json={"observe": "Discharge", "rationale": "Because.", **body})
    assert resp.status_code == 200, resp.text
    return resp.json()["result"]


def test_no_tests_is_said(client: TestClient) -> None:
    assert client.get("/api/tests").json() == {"summary": "No tests recorded.", "tests": []}
    kinds = client.get("/api/tests/kinds", params={"model_type": "dag"}).json()
    assert {k["kind"] for k in kinds} >= {"direction", "magnitude"}
    behaviour = [k for k in kinds if k["step"] == "test.behaviour"]
    assert len(behaviour) == 8 and all("no behaviour tests" in k["unable"] for k in behaviour)
    assert {k["kind"] for k in kinds if k["step"] == "test.verification"} == {
        "units", "conservation", "step-size", "reproduces", "convergence"}
    # With no type named, the project's first: an equation model can have behaviour tests.
    own = client.get("/api/tests/kinds").json()
    assert all(k["unable"] is None for k in own if k["step"] == "test.behaviour" and k["kind"] != "choice")
    ran = client.post("/api/tests/run", json={}).json()
    assert ran["commit_sha"] is None and ran["result"]["ran"] == []


def test_add_run_get_waive_retire_remove(client: TestClient) -> None:
    deeper = _add(client, kind="direction", change=["Flow depth=+20%"], expect="increases")
    low = _add(client, kind="magnitude", min=100000, statement="Out of reach")
    assert (deeper["state"], low["statement"]) == ("not-run", "Out of reach")
    deeper_id, low_id = deeper["id"], low["id"]

    ran = client.post("/api/tests/run", json={}).json()
    assert ran["commit_sha"] and [t["state"] for t in ran["result"]["ran"]] == ["passed", "failed"]
    assert ran["result"]["summary"] == "2 tests: 1 passed, 1 failed."

    one = client.get(f"/api/tests/{low_id}").json()
    assert one["last_run"]["outcome"] == "failed" and len(one["runs_history"]) == 1
    assert [q["by"] for q in one["provenance"]["entries"]["question"]] == ["raised by Latris"]

    assert client.post(f"/api/tests/{low_id}/waive", json={}).status_code == 422  # a waiver needs its reason
    waived = client.post(f"/api/tests/{low_id}/waive", json={"rationale": "Never meant to hold."})
    assert waived.status_code == 200 and waived.json()["result"]["target_id"] == low["id"]
    assert client.get(f"/api/tests/{low_id}").json()["state"] == "waived"

    confirmed = client.post(f"/api/tests/{deeper_id}/confirm").json()["result"]
    assert confirmed["checked"]["author"]["name"] == "Test Runner"

    assert client.delete(f"/api/tests/{low_id}").status_code == 422  # it has run: retired, not removed
    retired = client.post(f"/api/tests/{low_id}/retire", json={"rationale": "Not a real expectation."})
    assert retired.json()["result"]["retired"]["rationale"] == "Not a real expectation."
    assert [t["id"] for t in client.get("/api/tests").json()["tests"]] == [deeper["id"]]
    assert len(client.get("/api/tests", params={"retired": True}).json()["tests"]) == 2

    fresh_id = _add(client, kind="magnitude", max=1e9)["id"]
    assert client.delete(f"/api/tests/{fresh_id}").status_code == 200
    assert client.get(f"/api/tests/{fresh_id}").status_code == 404


def test_a_test_that_cannot_run_is_refused(client: TestClient) -> None:
    resp = client.post("/api/tests", json={"kind": "direction", "observe": "Discharge",
                                           "expect": "increases", "rationale": "x"})
    assert resp.status_code == 422 and "changes at least one input" in resp.text


def test_the_workflow_has_the_test_stage_and_the_checks_track(client: TestClient) -> None:
    wf = client.get("/api/workflow").json()
    wf = wf.get("result", wf)
    stages = [s["id"] for s in wf["stages"]]
    assert stages[stages.index("analyse") + 1:stages.index("interpret")] == ["test"]
    assert "checks" in [t["id"] for t in wf["tracks"]] and "validation" not in [t["id"] for t in wf["tracks"]]


def test_edit_and_the_other_kinds(client: TestClient) -> None:
    rises = _add(client, kind="monotonic", across="Flow depth=0.5..3", expect="increases")
    assert rises["setup"]["sweep"]["points"] == 11
    known_id = _add(client, kind="extreme-condition", set_to=["Bed slope=0"], equals=0)["id"]
    assert client.post("/api/tests/run", json={}).json()["result"]["summary"] == "2 tests: 2 passed."
    edited = client.patch(f"/api/tests/{known_id}", json={"equals": 1, "rationale": "Changed."})
    assert edited.status_code == 200 and edited.json()["commit_sha"]
    assert (edited.json()["result"]["state"], edited.json()["result"]["edited_after_run"]) == ("not-run", True)
    assert client.patch(f"/api/tests/{known_id}", json={}).status_code == 422
    assert client.patch(f"/api/tests/{known_id}", json={"observe": "x"}).status_code == 422  # what a test reads isn't edited


def test_a_published_value_test_cites_its_source(client: TestClient) -> None:
    body = {"kind": "published-value", "observe": "Velocity", "equals": 0.85, "tolerance": "5%",
            "rationale": "The survey's mean velocity."}
    assert client.post("/api/tests", json=body).status_code == 422  # it names its source
    made = client.post("/api/references", json={"bibkey": "survey2019", "title": "Hydraulic survey of the reach"})
    assert made.status_code == 200, made.text
    test_id = _add(client, **body, source="survey2019")["id"]
    one = client.get(f"/api/tests/{test_id}").json()
    assert one["step"] == "test.comparison"
    assert len(one["provenance"]["entries"]["evidence"]) == 1 and "survey2019" in str(one["provenance"])
