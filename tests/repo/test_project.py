"""A project saved in another schema version is refused with the reason, not with the first unknown field."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.repo.layout import ProjectPaths
from latris.repo.project import SchemaVersionError, require_project
from latris.schema.project import SCHEMA_VERSION
from latris.server.app import create_app


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "proj"
    init_project(root, statement="Why?")
    monkeypatch.chdir(root)
    return root


def _saved_as(root: Path, version: int | str) -> None:
    ProjectPaths(root).version_file.write_text(f"{version}\n", encoding="utf-8")


def test_this_version_opens(project: Path) -> None:
    assert require_project(project).root == project.resolve()


def test_an_earlier_version_is_refused_and_says_how_to_carry_it_over(project: Path) -> None:
    _saved_as(project, SCHEMA_VERSION - 1)
    with pytest.raises(SchemaVersionError, match="saved by an earlier Latris") as refused:
        add_node("Workload", root=project)
    message = str(refused.value)
    assert f"schema version {SCHEMA_VERSION - 1}" in message and f"reads version {SCHEMA_VERSION}" in message
    assert "latris export spec" in message and "latris build --spec" in message

    result = CliRunner().invoke(app, ["node", "list"])
    assert result.exit_code == 1 and "saved by an earlier Latris" in " ".join(result.output.split())
    assert "Traceback" not in result.output and "Extra inputs" not in result.output


def test_a_newer_version_is_refused_and_says_to_upgrade(project: Path) -> None:
    _saved_as(project, SCHEMA_VERSION + 1)
    with pytest.raises(SchemaVersionError, match="saved by a newer Latris.*pip install -U latris"):
        require_project(project)


def test_the_server_says_so_too(project: Path) -> None:
    _saved_as(project, SCHEMA_VERSION - 1)
    response = TestClient(create_app(project_root=project)).get("/api/state")
    assert response.status_code == 409
    assert response.json()["error"] == "schema_version" and "earlier Latris" in response.json()["detail"]


def test_a_version_file_that_is_not_a_number_is_left_to_the_loaders(project: Path) -> None:
    _saved_as(project, "seven")
    assert require_project(project).root == project.resolve()
