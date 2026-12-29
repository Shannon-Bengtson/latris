"""Tests for export endpoints (T7)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations import nodes as node_ops
from latris.operations.init import init_project
from latris.server.app import create_app


@pytest.fixture
def project(tmp_path: Path, git_identity) -> Path:
    root = tmp_path / "demo"
    init_project(root, statement="What drives air quality?")
    node_ops.add_node("Price", kind="variable", root=root)
    node_ops.add_node("Demand", kind="variable", root=root)
    return root


@pytest.fixture
def client(project: Path) -> TestClient:
    return TestClient(create_app(project_root=project))


def test_export_markdown_returns_text(client: TestClient) -> None:
    resp = client.get("/api/export/markdown")
    assert resp.status_code == 200
    assert "text/markdown" in resp.headers["content-type"]
    assert "Price" in resp.text


def test_export_markdown_with_pack(client: TestClient) -> None:
    resp = client.get("/api/export/markdown?pack=client")
    assert resp.status_code == 200
    assert len(resp.text) > 0


def test_export_dot_contains_digraph(client: TestClient) -> None:
    resp = client.get("/api/export/dot")
    assert resp.status_code == 200
    assert "digraph" in resp.text


def test_export_spec_refuses_an_unknown_model_type(client: TestClient) -> None:
    assert client.get("/api/export/spec").status_code == 200
    assert client.get("/api/export/spec", params={"model_type": "cld"}).status_code == 200
    resp = client.get("/api/export/spec", params={"model_type": "zzz"})
    assert resp.status_code == 422 and "unknown model type 'zzz'" in resp.json()["detail"]


# ── the report's structure (#480) ──────────────────────────────────────


def test_export_sections_gives_the_major_sections_and_the_packs(client: TestClient) -> None:
    body = client.get("/api/export/sections").json()
    assert [m["heading"] for m in body["major_sections"]] == [
        None, "Summary", "The model", "What the analysis shows", "How confident we are", "Technical appendix"]
    nodes = next(s for m in body["major_sections"] for s in m["sections"] if s["id"] == "nodes")
    assert set(nodes) == {"id", "label", "description", "packs", "applies", "former_ids"}
    assert nodes["label"] == "Nodes" and "client" in nodes["packs"] and nodes["applies"] is True
    assert [p["name"] for p in body["packs"]] == ["client", "audit", "review", "workshop", "publication"]
    listed = {s["id"] for m in body["major_sections"] for s in m["sections"]}
    assert all(set(p["sections"]) <= listed for p in body["packs"])
    client_pack = client.get("/api/export/sections", params={"pack": "client"}).json()
    assert [s["label"] for s in client_pack["major_sections"][1]["sections"]][:2] == ["The answer", "How sure we are"]
    assert client.get("/api/export/sections", params={"model_type": "cld"}).status_code == 200
    assert client.get("/api/export/sections", params={"model_type": "zzz"}).status_code == 422


def test_export_markdown_takes_a_pack_with_the_sections_to_keep(client: TestClient) -> None:
    pack = client.get("/api/export/markdown", params={"pack": "client"}).text
    assert "## Technical appendix" in pack and "### Nodes" in pack
    listed = client.get("/api/export/sections").json()
    held = next(p["sections"] for p in listed["packs"] if p["name"] == "client")
    assert client.get("/api/export/markdown", params={"pack": "client", "sections": held}).text == pack
    without = client.get("/api/export/markdown", params={"pack": "client",
                                                         "sections": [s for s in held if s != "nodes"]}).text
    assert "### Nodes" not in without and "# What drives air quality?" in without
    chosen = client.get("/api/export/markdown", params={"sections": ["nodes"]}).text
    assert "## Technical appendix\n\n### Nodes" in chosen and "`node_" in chosen


def test_export_markdown_refuses_an_unknown_section(client: TestClient) -> None:
    resp = client.get("/api/export/markdown", params={"sections": ["nodes", "interp_answr"]})
    assert resp.status_code == 422
    assert "Unknown report section: interp_answr" in resp.json()["detail"] and "answer_to_question" in resp.json()["detail"]
    assert client.get("/api/export/markdown", params={"sections": ["nodes", "interp_answer"]}).status_code == 200


def test_export_markdown_makes_no_ai_call(client: TestClient, project: Path, monkeypatch) -> None:
    """The route writes the plain wording worked out from the model, as the shared page and chat do, so a
    download reads the same wherever it comes from and every time; it never asks an AI."""
    from latris.exporters import markdown as md_exporter
    from latris.exporters import narrative
    from latris.repo.layout import ProjectPaths

    def no_ai(*args, **kwargs):
        raise AssertionError("the Markdown route asked an AI")

    monkeypatch.setattr(narrative, "_try_ai_narrative", no_ai)
    for params in ({}, {"pack": "client"}, {"pack": "client", "sections": ["structure", "history"]}):
        resp = client.get("/api/export/markdown", params=params)
        assert resp.status_code == 200, resp.text
        plain = md_exporter.render(ProjectPaths(project), pack=params.get("pack"), sections=params.get("sections"),
                                   ai=False)
        assert resp.text == plain
