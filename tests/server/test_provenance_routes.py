"""Provenance routes: a kind's own add, the verbs every kind shares, sessions, claims, and a thing's block
and the register (built from ``operations/specs``)."""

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
    assert resp.status_code == 200
    assert resp.json()["result"]["role"] == "Lead modeller"


def test_record_session(client: TestClient) -> None:
    resp = client.post(
        "/api/provenance/sessions",
        json={
            "title": "Kickoff workshop",
            "dates": ["2026-04-15"],
            "participants": [{"name": "Alice", "affiliation": "City Health"}, "Bob; Transit Agency"],
            "notes": "Identified core pathways.",
        },
    )
    assert resp.status_code == 200
    session = resp.json()["result"]
    assert [(p["name"], p["affiliation"]) for p in session["participants"]] == [
        ("Alice", "City Health"), ("Bob", "Transit Agency")]

    base = f"/api/provenance/sessions/{session['id']}"
    added = client.post(f"{base}/activities", json={"title": "Brainstorm", "structure": True,
                                                    "entry": "private-then-reveal"})
    assert added.status_code == 200
    activity = added.json()["result"]["activities"][0]["id"]
    said = client.post(f"{base}/activities/{activity}/answers", json={"answer": {"form": "text", "text": "Sleep."},
                                                                      "participant": "Alice"})
    assert said.status_code == 200 and said.json()["result"]["answer"] == {"form": "text", "text": "Sleep."}
    refused = client.post(f"{base}/activities/{activity}/answers", json={"answer": {"form": "number", "value": 3},
                                                                         "participant": "Bob"})
    assert refused.status_code == 422 and "asks for an answer as text" in refused.text

    # Until it is revealed, the session and the state say that an answer exists, not what it says.
    (hidden,) = client.get(base).json()["answers"]
    assert (hidden["hidden"], hidden["answered"], hidden["participants"], hidden["contributions"]) == (True, 1, 1, [])
    (in_state,) = client.get("/api/state").json()["provenance"]["session_answers"]
    assert in_state == hidden and "Sleep." not in client.get("/api/state").text
    assert client.get("/api/provenance/contributions").json() == []
    assert client.post(f"{base}/activities/{activity}/reveal").status_code == 200
    assert [c["answer"]["text"] for c in client.get(base).json()["answers"][0]["contributions"]] == ["Sleep."]
    assert [c["id"] for c in client.get("/api/provenance/contributions").json()] == [said.json()["result"]["id"]]
    assert client.post(f"{base}/close").json()["result"]["phase"] == "closed"
    assert [s["title"] for s in client.get("/api/provenance/sessions").json()] == ["Kickoff workshop"]


def test_add_exclusion(client: TestClient) -> None:
    resp = client.post(
        "/api/provenance/exclusions",
        json={
            "statement": "Indoor air quality excluded",
            "rationale": "Separate regulatory domain",
        },
    )
    assert resp.status_code == 200
    assert "Indoor" in resp.json()["result"]["statement"]


def test_add_prediction(client: TestClient) -> None:
    resp = client.post(
        "/api/provenance/predictions",
        json={
            "statement": "AQI improves 15%",
            "horizon": "3 years",
        },
    )
    assert resp.status_code == 200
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
    made = client.post("/api/provenance/questions", json={
        "statement": "Does it differ by site?", "target": "Workload -> Burnout", "attribute": "existence"})
    assert made.status_code == 200, made.text
    entry = made.json()["result"]
    eid = entry["id"]
    assert eid.startswith("question_") and entry["attribute"] == "existence"

    listed = client.get("/api/provenance/questions", params={"target": "Workload -> Burnout"})
    assert [e["id"] for e in listed.json()] == [entry["id"]]

    shown = client.get(f"/api/provenance/questions/{eid}").json()
    assert shown["about"] == "Workload → Burnout" and shown["by"] == "Test Runner" and shown["stands"] is True

    edited = client.patch(f"/api/provenance/questions/{eid}", json={"statement": "Does it differ by region?"})
    assert edited.json()["result"]["statement"] == "Does it differ by region?"

    no_outcome = client.post(f"/api/provenance/questions/{eid}/close", json={"rationale": "Pooled."})
    assert no_outcome.status_code == 422 and "Say which" in no_outcome.text
    closed = client.post(f"/api/provenance/questions/{eid}/close",
                         json={"outcome": "answered", "rationale": "No: the regions were pooled."})
    assert closed.json()["result"]["closed"]["outcome"] == "answered"
    assert client.get("/api/provenance/questions", params={"open_only": True}).json() == []

    assert client.delete(f"/api/provenance/questions/{eid}").json()["commit_sha"]
    assert client.get(f"/api/provenance/questions/{eid}").status_code == 404


def test_a_things_block_and_the_register(linked: Path, client: TestClient) -> None:
    client.post("/api/provenance/assumptions", json={
        "statement": "Hours are reported honestly", "target": "Workload"})
    client.post("/api/provenance/signoffs", json={"role": "Reviewer"})

    block = client.get("/api/provenance", params={"target": "Workload"}).json()
    assert block["kind"] == "factor" and block["name"] == "Workload" and block["rung"] == "proposed"
    assert block["origin_words"] == "written by a person"
    assert [v["statement"] for v in block["entries"]["assumption"]] == ["Hours are reported honestly"]

    model = client.get("/api/provenance", params={"model": True}).json()
    assert model["target_id"] is None and model["rung"] == "signed-off"

    register = client.get("/api/provenance").json()
    assert [(v["kind"], v["about"]) for v in register] == [("assumption", "Workload"), ("signoff", "the model")]
    assert client.get("/api/provenance", params={"target": "Nothing"}).status_code in (404, 422)
