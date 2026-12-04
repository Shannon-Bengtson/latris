"""Tests for the 4 untested provenance endpoints (T10)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.server.app import create_app


@pytest.fixture
def project(empty_project_root: Path) -> Path:
    return empty_project_root


@pytest.fixture
def client(project: Path) -> TestClient:
    return TestClient(create_app(project_root=project))


def test_record_signoff(client: TestClient) -> None:
    resp = client.post(
        "/api/provenance/signoffs",
        json={
            "role": "Lead modeller",
            "statement": "v0.1 structure",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["result"]["role"] == "Lead modeller"


def test_record_session(client: TestClient) -> None:
    resp = client.post(
        "/api/provenance/sessions",
        json={
            "held_at": "2026-04-15",
            "attendees": ["Alice", "Bob"],
            "notes": "Kickoff workshop",
        },
    )
    assert resp.status_code == 201
    assert len(resp.json()["result"]["attendees"]) == 2


def test_add_exclusion(client: TestClient) -> None:
    resp = client.post(
        "/api/provenance/exclusions",
        json={
            "statement": "Indoor air quality excluded",
            "rationale": "Separate regulatory domain",
        },
    )
    assert resp.status_code == 201
    assert "Indoor" in resp.json()["result"]["statement"]


def test_add_prediction(client: TestClient) -> None:
    resp = client.post(
        "/api/provenance/predictions",
        json={
            "statement": "AQI improves 15%",
            "horizon": "3 years",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["result"]["horizon"] == "3 years"


# -- the block, the register, and the shared verbs ------------------------------------------------------


@pytest.fixture
def linked(project: Path) -> Path:
    from latris.operations.edges import add_edge
    from latris.operations.nodes import add_node

    a, _ = add_node("Workload", root=project)
    b, _ = add_node("Burnout", root=project)
    add_edge(a.id, b.id, root=project)
    return project


def test_the_same_verbs_for_any_kind_of_entry(linked: Path, client: TestClient) -> None:
    made = client.post("/api/provenance/entries", json={
        "kind": "question", "statement": "Does it differ by site?", "target": "Workload -> Burnout",
        "attribute": "existence"})
    assert made.status_code == 201, made.text
    entry = made.json()["result"]
    eid = entry["id"]
    assert eid.startswith("question_") and entry["attribute"] == "existence"

    listed = client.get("/api/provenance/entries", params={"kind": "question", "target": "Workload -> Burnout"})
    assert [e["id"] for e in listed.json()["result"]] == [entry["id"]]

    shown = client.get(f"/api/provenance/entries/{eid}").json()["result"]
    assert shown["about"] == "Workload → Burnout" and shown["by"] == "Test Runner" and shown["stands"] is True

    edited = client.patch(f"/api/provenance/entries/{eid}", json={"statement": "Does it differ by region?"})
    assert edited.json()["result"]["statement"] == "Does it differ by region?"

    no_outcome = client.post(f"/api/provenance/entries/{eid}/close", json={"rationale": "Pooled."})
    assert no_outcome.status_code == 422 and "Say which" in no_outcome.text
    closed = client.post(f"/api/provenance/entries/{eid}/close",
                         json={"outcome": "answered", "rationale": "No: the regions were pooled."})
    assert closed.json()["result"]["closed"]["outcome"] == "answered"
    assert client.get("/api/provenance/entries", params={"open": True}).json()["result"] == []

    assert client.delete(f"/api/provenance/entries/{eid}").json()["commit_sha"]
    assert client.get(f"/api/provenance/entries/{eid}").status_code == 404


def test_a_things_block_and_the_register(linked: Path, client: TestClient) -> None:
    client.post("/api/provenance/entries", json={
        "kind": "assumption", "statement": "Hours are reported honestly", "target": "Workload"})
    client.post("/api/provenance/signoffs", json={"role": "Reviewer"})

    block = client.get("/api/provenance", params={"target": "Workload"}).json()["result"]
    assert block["kind"] == "factor" and block["name"] == "Workload" and block["rung"] == "proposed"
    assert block["origin_words"] == "written by a person"
    assert [v["statement"] for v in block["entries"]["assumption"]] == ["Hours are reported honestly"]

    model = client.get("/api/provenance", params={"model": True}).json()["result"]
    assert model["target_id"] is None and model["rung"] == "signed-off"

    register = client.get("/api/provenance").json()["result"]
    assert [(v["kind"], v["about"]) for v in register] == [("assumption", "Workload"), ("signoff", "the model")]
    assert client.get("/api/provenance", params={"target": "Nothing"}).status_code in (404, 422)
