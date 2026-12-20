"""`/api/thresholds`: decision thresholds over HTTP, mirroring `latris threshold`."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.server.app import create_app


@pytest.fixture
def client(tmp_path: Path, git_identity) -> TestClient:
    root = tmp_path / "fishery"
    init_project(root, statement="How much can be caught?")
    add_node("Fish stock", root=root)
    return TestClient(create_app(project_root=root))


def test_add_list_show_remove(client: TestClient) -> None:
    assert client.get("/api/thresholds").json() == []
    made = client.post("/api/thresholds", json={"factor": "Fish stock", "direction": "above", "value": 30,
                                                "units": "kt", "time": 10, "description": "The council's line."})
    assert made.status_code == 200, made.text
    row = made.json()["result"]
    assert made.json()["commit_sha"] and row["statement"] == "Fish stock above 30 kt at time 10"
    assert row["supported"] is False and row["rung"] == "proposed"
    assert client.get("/api/thresholds").json() == [row]
    assert client.get(f"/api/thresholds/{row['id']}").json() == row
    assert client.get("/api/project").json()["decision_thresholds"][0]["id"] == row["id"]  # stored with the project

    # An entry attaches to it through the routes every target uses.
    said = client.post("/api/provenance/assumptions", json={"statement": "The 2020 plan still applies.", "target": row["id"]})
    assert said.status_code == 200, said.text
    assert client.get(f"/api/thresholds/{row['id']}").json()["assumptions"] == 1

    gone = client.delete(f"/api/thresholds/{row['id']}")
    assert gone.status_code == 200 and gone.json()["result"]["id"] == row["id"]
    assert client.get("/api/thresholds").json() == []


def test_what_is_refused(client: TestClient) -> None:
    unknown = client.post("/api/thresholds", json={"factor": "Cod stock", "direction": "above", "value": 30})
    assert unknown.status_code == 404 and "isn't one" in unknown.text  # nothing by that name, as for any target
    assert client.post("/api/thresholds", json={"factor": "Fish stock", "direction": "over",
                                                "value": 30}).status_code == 422
    assert client.get("/api/thresholds/threshold_0000").status_code == 404
    assert client.delete("/api/thresholds/threshold_0000").status_code == 404
