"""Undo and redo step through a person's actions; history only ever grows."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations import history as history_ops
from latris.operations import nodes as node_ops
from latris.operations import views as view_ops
from latris.operations.init import init_project
from latris.repo import git
from latris.server.app import create_app


@pytest.fixture
def project(tmp_path: Path, git_identity) -> Path:
    root = tmp_path / "demo"
    init_project(root, statement="Test")
    return root


def _labels(root: Path) -> set[str]:
    return {n.label for n in node_ops.list_nodes(root=root)}


def _count(root: Path) -> int:
    return int(git.run_git(["rev-list", "--count", "HEAD"], cwd=root).stdout)


def test_each_undo_steps_one_action_further_back(project: Path) -> None:
    for label in ("A", "B", "C"):
        node_ops.add_node(label, root=project)
    history_ops.undo(project)
    assert _labels(project) == {"A", "B"}
    history_ops.undo(project)
    assert _labels(project) == {"A"}
    history_ops.undo(project)
    assert _labels(project) == set()


def test_redo_puts_actions_back_in_order_and_undo_takes_them_away_again(project: Path) -> None:
    node_ops.add_node("A", root=project)
    node_ops.add_node("B", root=project)
    history_ops.undo(project)
    history_ops.undo(project)
    _, subject = history_ops.redo(project)
    assert "A" in subject and _labels(project) == {"A"}
    history_ops.redo(project)
    assert _labels(project) == {"A", "B"}
    with pytest.raises(history_ops.NothingToUndo):
        history_ops.redo(project)
    history_ops.undo(project)
    assert _labels(project) == {"A"}
    history_ops.undo(project)
    assert _labels(project) == set()


def test_a_new_action_leaves_nothing_to_redo(project: Path) -> None:
    node_ops.add_node("A", root=project)
    history_ops.undo(project)
    node_ops.add_node("B", root=project)
    assert history_ops.status(project).redo is None
    with pytest.raises(history_ops.NothingToUndo):
        history_ops.redo(project)
    history_ops.undo(project)
    assert _labels(project) == set()


def test_history_only_grows(project: Path) -> None:
    node_ops.add_node("A", root=project)
    before = _count(project)
    history_ops.undo(project)
    history_ops.redo(project)
    assert _count(project) == before + 2
    subjects = git.run_git(["log", "-2", "--format=%s"], cwd=project).stdout.splitlines()
    assert subjects[0].startswith("Redo: ") and subjects[1].startswith("Undo: ")


def test_bookkeeping_is_undone_with_the_action_it_followed(project: Path) -> None:
    """Opening a model type maps the model into it and re-projects: undo must still take the factor away."""
    node_ops.add_node("A", root=project)
    node_ops.add_node("B", root=project)
    view_ops.auto_project("cld", root=project)  # what the app does when Build opens
    last = git.run_git(["log", "-1", "--format=%B"], cwd=project).stdout
    assert "Bookkeeping: derived" in last
    assert history_ops.status(project).undo == 'Added node "B" (concept)'
    history_ops.undo(project)
    assert _labels(project) == {"A"}
    view_ops.auto_project("cld", root=project)
    history_ops.undo(project)
    assert _labels(project) == set()
    history_ops.redo(project)
    assert _labels(project) == {"A"}


def test_undo_stops_at_the_start(project: Path) -> None:
    while history_ops.status(project).undo is not None:  # whatever init committed after the first commit
        history_ops.undo(project)
    with pytest.raises(history_ops.NothingToUndo):
        history_ops.undo(project)


def test_routes(project: Path) -> None:
    client = TestClient(create_app(project_root=project))
    client.post("/api/nodes", json={"label": "A"})
    client.post("/api/nodes", json={"label": "B"})
    assert "B" in client.get("/api/history").json()["undo"]
    r = client.post("/api/history/undo")
    assert r.status_code == 200 and "B" in r.json()["action"] and "B" in r.json()["redo"]
    assert client.post("/api/history/undo").status_code == 200
    assert [n["label"] for n in client.get("/api/nodes").json()] == []
    assert client.post("/api/history/redo").status_code == 200
    assert client.post("/api/history/redo").status_code == 200
    r = client.post("/api/history/redo")
    assert r.status_code == 409 and r.json()["detail"] == "Nothing to redo."
    assert sorted(n["label"] for n in client.get("/api/nodes").json()) == ["A", "B"]


def test_removing_several_at_once_is_one_step(project: Path) -> None:
    from latris.operations import edges as edge_ops

    for label in ("A", "B", "C", "D"):
        node_ops.add_node(label, root=project)
    ab, _ = edge_ops.add_edge("A", "B", root=project)
    cd, _ = edge_ops.add_edge("C", "D", root=project)
    before = _count(project)
    # Two factors (A takes A→B with it) and a link of two factors that stay.
    nodes, edges, _ = node_ops.remove_many(["A", "B"], [ab.id, cd.id], root=project)
    assert _count(project) == before + 1
    assert _labels(project) == {"C", "D"}
    assert set(edges) == {ab.id, cd.id} and len(nodes) == 2
    assert "Removed 2 factors and 1 link" in history_ops.status(project).undo
    history_ops.undo(project)
    assert _labels(project) == {"A", "B", "C", "D"}
    assert {e.id for e in edge_ops.list_edges(root=project)} == {ab.id, cd.id}


def test_removing_one_thing_through_remove_many_reads_as_usual(project: Path) -> None:
    node_ops.add_node("A", root=project)
    node_ops.remove_many(["A"], root=project)
    assert history_ops.status(project).undo.startswith("Removed node")


def test_remove_many_route(project: Path) -> None:
    client = TestClient(create_app(project_root=project))
    for label in ("A", "B"):
        client.post("/api/nodes", json={"label": label})
    r = client.post("/api/nodes/remove", json={"nodes": ["A", "B"]})
    assert r.status_code == 200, r.text
    assert len(r.json()["result"]["node_ids"]) == 2
    assert client.post("/api/history/undo").status_code == 200
    assert sorted(n["label"] for n in client.get("/api/nodes").json()) == ["A", "B"]
    assert client.post("/api/nodes/remove", json={}).status_code == 422


# --- Two people in one project: each steps through their own actions ------------------------------------------


def _as(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """From here on, the person writing (and asking for undo) is ``name``."""
    email = f"{name.lower()}@example.invalid"
    for var, value in (
        ("GIT_AUTHOR_NAME", name),
        ("GIT_AUTHOR_EMAIL", email),
        ("GIT_COMMITTER_NAME", name),
        ("GIT_COMMITTER_EMAIL", email),
    ):
        monkeypatch.setenv(var, value)


@pytest.fixture
def shared(project: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Three factors far enough apart in their file that renaming one doesn't touch the lines of another."""
    for label in ("X", "Y", "Z"):
        node_ops.add_node(label, root=project)
    return project


def test_each_persons_undo_takes_back_their_own_latest_action(shared: Path, monkeypatch) -> None:
    _as(monkeypatch, "Alice")
    node_ops.rename_node("X", "X1", root=shared)
    _as(monkeypatch, "Bob")
    node_ops.rename_node("Z", "Z1", root=shared)
    _as(monkeypatch, "Alice")
    assert "X1" in history_ops.status(shared).undo
    _, subject = history_ops.undo(shared)
    assert "X1" in subject
    assert _labels(shared) == {"X", "Y", "Z1"}  # Bob's rename is still there
    with pytest.raises(history_ops.NothingToUndo):  # Alice has nothing more of her own to undo
        history_ops.undo(shared)
    _as(monkeypatch, "Bob")
    assert "Z1" in history_ops.status(shared).undo
    history_ops.undo(shared)
    assert _labels(shared) == {"X", "Y", "Z"}


def test_someone_elses_action_leaves_your_redo(shared: Path, monkeypatch) -> None:
    _as(monkeypatch, "Alice")
    node_ops.rename_node("X", "X1", root=shared)
    history_ops.undo(shared)
    _as(monkeypatch, "Bob")
    node_ops.rename_node("Z", "Z1", root=shared)
    assert history_ops.status(shared).redo is None  # Bob undid nothing
    _as(monkeypatch, "Alice")
    assert "X1" in history_ops.status(shared).redo
    history_ops.redo(shared)
    assert _labels(shared) == {"X1", "Y", "Z1"}
    # Her own new action still clears her redo.
    history_ops.undo(shared)
    node_ops.rename_node("Y", "Y1", root=shared)
    assert history_ops.status(shared).redo is None


def test_an_undo_blocked_by_someone_elses_change_names_them(shared: Path, monkeypatch) -> None:
    _as(monkeypatch, "Alice")
    node_ops.rename_node("X", "X1", root=shared)
    _as(monkeypatch, "Bob")
    node_ops.rename_node("X1", "X2", root=shared)
    _as(monkeypatch, "Alice")
    before = _count(shared)
    with pytest.raises(history_ops.CannotUndo) as err:
        history_ops.undo(shared)
    message = str(err.value)
    assert "Bob" in message and '"X1" → "X2"' in message
    assert _count(shared) == before and _labels(shared) == {"X2", "Y", "Z"}  # nothing changed


def test_the_route_answers_for_the_caller(shared: Path, monkeypatch) -> None:
    client = TestClient(create_app(project_root=shared))
    _as(monkeypatch, "Alice")
    node_ops.rename_node("X", "X1", root=shared)
    _as(monkeypatch, "Bob")
    node_ops.rename_node("Z", "Z1", root=shared)
    assert "Z1" in client.get("/api/history").json()["undo"]
    _as(monkeypatch, "Alice")
    assert "X1" in client.get("/api/history").json()["undo"]
    node_ops.rename_node("X1", "X2", root=shared)
    history_ops.undo(shared)
    _as(monkeypatch, "Bob")
    node_ops.rename_node("Z1", "Z2", root=shared)
    _as(monkeypatch, "Alice")
    node_ops.rename_node("X1", "X3", root=shared)
    _as(monkeypatch, "Bob")
    r = client.post("/api/history/undo")
    assert r.status_code == 200 and "Z2" in r.json()["action"]
    r = client.post("/api/history/undo")
    assert r.status_code == 200 and "Z1" in r.json()["action"]
    assert _labels(shared) == {"X3", "Y", "Z"}
