"""The library routes: browse without a project, load into an empty one."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations.replications import list_replications
from latris.server.app import create_app


@pytest.fixture
def client(empty_project_root: Path) -> TestClient:
    return TestClient(create_app(project_root=empty_project_root))


def test_list(client: TestClient) -> None:
    data = client.get("/api/library").json()
    assert data["count"] == len(list_replications()) == len(data["models"])
    asia = next(m for m in data["models"] if m["id"] == "asia")
    assert asia["model_type"] == "bn" and asia["checks"] == sum(asia["checked"].values())
    assert asia["citation"] and asia["question"] and asia["summary"]


def test_one_model_with_its_checks(client: TestClient) -> None:
    data = client.get("/api/library/sir-epidemic").json()
    assert data["model"]["id"] == "sir-epidemic" and len(data["checks"]) == data["model"]["checks"]
    check = data["checks"][0]
    assert {"id", "claim", "expected", "basis", "where", "checked"} <= set(check) and "measure" not in check


def test_unknown_model_is_404(client: TestClient) -> None:
    assert client.get("/api/library/nope").status_code == 404
    assert client.post("/api/library/nope/load").status_code == 404


def test_no_model_is_called_loaded() -> None:
    assert "loaded" not in {r.id for r in list_replications()}  # /api/library/loaded would shadow it


def test_load_then_loaded(client: TestClient) -> None:
    assert client.get("/api/library/loaded").json() == {"origin": None}
    resp = client.post("/api/library/pearl-backdoor/load")
    assert resp.status_code == 200, resp.text
    loaded = resp.json()["loaded"]
    assert loaded["passed"] and loaded["outcomes"] and all(o["passed"] for o in loaded["outcomes"])
    assert client.get("/api/library/loaded").json()["origin"]["id"] == "pearl-backdoor"
    # A project with a model doesn't take a second one.
    again = client.post("/api/library/asia/load")
    assert again.status_code == 422 and "already has a model" in again.text


def test_browsing_needs_no_project(tmp_path: Path) -> None:
    client = TestClient(create_app(project_root=tmp_path))  # not a project
    assert client.get("/api/library").status_code == 200
    assert client.get("/api/library/asia").status_code == 200


def test_catalogue_says_what_each_model_needs(client: TestClient) -> None:
    models = {m["id"]: m for m in client.get("/api/library").json()["models"]}
    assert models["asia"]["requires"] == ["data", "quant"] and models["flexsurv-bc"]["downloads"] == ["bc.csv"]


def test_a_failed_load_leaves_the_project_as_it_was(
    client: TestClient, empty_project_root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from latris.operations import capabilities
    from latris.repo import git

    head = git.head_sha(empty_project_root)
    monkeypatch.setattr(capabilities, "installed_extras", lambda: {"data": True, "quant": False})
    resp = client.post("/api/library/asia/load")
    assert resp.status_code == 422 and "latris[quant]" in resp.text
    assert git.head_sha(empty_project_root) == head
    assert client.post("/api/library/pearl-backdoor/load").status_code == 200
