"""Routes the app reads on most screens: readiness, report configuration, model choices, identity."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations import build as build_ops
from latris.operations.init import init_project
from latris.server.app import create_app

SPEC = """
factors:
  - {label: Workload}
  - {label: Burnout}
  - {label: Departures}
links:
  - {from: Workload, to: Burnout, polarity: "+"}
  - {from: Burnout, to: Departures, polarity: "+"}
  - {from: Departures, to: Workload, polarity: "+"}
"""


@pytest.fixture
def client(tmp_path: Path, git_identity) -> TestClient:
    root = tmp_path / "p"
    init_project(root, statement="Why do volunteers leave?")
    build_ops.build_from_spec(build_ops.load_spec(SPEC), root=root)
    return TestClient(create_app(project_root=root))


def test_gates_and_checks(client: TestClient) -> None:
    client.post("/api/model-choices/select", json={"model_type_id": "cld", "rationale": "Feedback"})
    gates = client.get("/api/gates").json()
    assert [(g["from_stage"], g["to_stage"]) for g in gates][-1] == ("interpret", "communicate")
    into = client.get("/api/gates", params={"stage": "analyse", "model_type": "cld"}).json()
    assert into["to_stage"] == "analyse" and into["model_types"] == ["cld"]
    assert client.get("/api/gates", params={"stage": "nowhere"}).status_code == 422
    assert client.get("/api/checks/integrity").json()["ok"] is True
    assert isinstance(client.get("/api/checks/coherence").json(), list)


def test_model_choices_choose_revise_retire(client: TestClient) -> None:
    r = client.post("/api/project/choose", json={"model_type": "fcm", "rationale": "Weights"})
    assert r.status_code == 200 and "fcm" in r.json()["result"]["selected_model_types"]
    assert "fcm" in client.get("/api/project").json()["selected_model_types"]
    assert client.post("/api/project/revise", json={"model_type": "fcm", "rationale": "Strengths"}).status_code == 200
    # The choice is a decision about the project, with the other decisions: one, with the newest reason.
    def decisions() -> list[dict]:
        entries = client.get("/api/state").json()["provenance"]["decisions"]["entries"]
        return [d for d in entries if d["attribute"] == "model_type:fcm"]

    assert [(d["rationale"], d["closed"]) for d in decisions()] == [("Strengths", None)]
    assert client.post("/api/project/retire", json={"model_type": "fcm"}).status_code == 200
    assert "fcm" not in client.get("/api/project").json()["selected_model_types"]
    assert [d["closed"]["outcome"] for d in decisions()] == ["reversed"]  # kept on record


def test_report_config_round_trips(client: TestClient) -> None:
    config = client.get("/api/report-config", params={"model_type": "cld"}).json()["result"]
    config["voice"] = "plain"
    r = client.put("/api/report-config", json=config)
    assert r.status_code == 200, r.text
    assert client.get("/api/report-config", params={"model_type": "cld"}).json()["result"]["voice"] == "plain"


def test_identity(client: TestClient) -> None:
    r = client.get("/api/identity")
    assert r.status_code == 200 and "name" in r.json()
