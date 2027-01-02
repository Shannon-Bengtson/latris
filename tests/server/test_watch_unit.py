"""Unit tests for the file watcher + WebSocket push (server/watch.py).

Covers scope classification paths not tested by the existing
test_websocket.py, the ConnectionManager, and the change notices: a
commit the server made reaches every connection with its revision, and
an outside change is announced even right after one.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from latris import _mutation_signal
from latris.operations.commit import auto_commit
from latris.operations.init import init_project
from latris.repo import git
from latris.server.app import create_app
from latris.server.watch import (
    REVISION_HEADER,
    ConnectionManager,
    _classify_scope,
    _commit_read,
    _remember,
    mark_own_mutation,
    outside_notice,
)

# ── _classify_scope — paths not covered by test_websocket.py ────────


def test_classify_data_datasets() -> None:
    assert _classify_scope("/project/data/datasets.yaml") == "datasets"


def test_classify_analysis_interpretation() -> None:
    assert _classify_scope("/project/analysis/interpretation.yaml") == "interpretation"


def test_classify_analysis_findings() -> None:
    assert _classify_scope("/project/analysis/findings.jsonl") == "findings"


def test_classify_lineage_node() -> None:
    assert _classify_scope("/project/tests/tests.yaml") == "tests"
    assert _classify_scope("/project/tests/runs.jsonl") == "tests"
    assert _classify_scope("/project/lineage-node.yaml") == "lineage"


def test_classify_milestones() -> None:
    assert _classify_scope("/project/milestones.yaml") == "lineage"


def test_classify_unknown() -> None:
    assert _classify_scope("/project/something/random.txt") == "unknown"


def test_classify_windows_backslashes() -> None:
    assert _classify_scope("C:\\project\\substrate\\conceptual.yaml") == "substrate"


def test_classify_windows_provenance() -> None:
    assert _classify_scope("C:\\project\\provenance\\assumptions.yaml") == "provenance"


# ── ConnectionManager ───────────────────────────────────────────────


def _run(coro):
    """Helper to run an async coroutine synchronously."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_connect_and_count() -> None:
    mgr = ConnectionManager()
    ws = AsyncMock()
    _run(mgr.connect(ws))
    assert mgr.active_count == 1
    ws.accept.assert_awaited_once()


def test_disconnect() -> None:
    mgr = ConnectionManager()
    ws = AsyncMock()
    _run(mgr.connect(ws))
    mgr.disconnect(ws)
    assert mgr.active_count == 0


def test_disconnect_nonexistent_is_noop() -> None:
    mgr = ConnectionManager()
    ws = AsyncMock()
    mgr.disconnect(ws)  # should not raise
    assert mgr.active_count == 0


def test_broadcast_sends_to_all() -> None:
    mgr = ConnectionManager()
    ws1 = AsyncMock()
    ws2 = AsyncMock()
    _run(mgr.connect(ws1))
    _run(mgr.connect(ws2))
    _run(mgr.broadcast({"type": "test"}))
    ws1.send_text.assert_awaited_once()
    ws2.send_text.assert_awaited_once()


def test_broadcast_removes_dead_connections() -> None:
    mgr = ConnectionManager()
    live_ws = AsyncMock()
    dead_ws = AsyncMock()
    dead_ws.send_text.side_effect = RuntimeError("connection closed")
    _run(mgr.connect(live_ws))
    _run(mgr.connect(dead_ws))
    assert mgr.active_count == 2

    _run(mgr.broadcast({"type": "test"}))
    assert mgr.active_count == 1  # dead one removed
    live_ws.send_text.assert_awaited_once()


# ── Change notices ──────────────────────────────────────────────────


@pytest.fixture
def project(tmp_path: Path, git_identity) -> Path:
    root = tmp_path / "demo"
    init_project(root, statement="Q?")
    return root.resolve()


def test_a_server_commit_reaches_every_connection(project: Path, git_identity) -> None:
    """Two browsers on one server: both hear of one's change, and the response names the same commit."""
    with (
        TestClient(create_app(project_root=project)) as client,
        client.websocket_connect("/ws") as first,
        client.websocket_connect("/ws") as second,
    ):
        response = client.post("/api/nodes", json={"label": "Rainfall"})
        assert response.status_code == 200
        revision = response.headers[REVISION_HEADER]
        assert revision == git.head_sha(project)
        for ws in (first, second):
            notice = ws.receive_json()
            assert notice["type"] == "state_changed"
            assert notice["revision"] == revision
            assert notice["by"] == git_identity[0]
            assert notice["what"] == git.recent_commits(project, 1)[0]["subject"]
            assert "substrate" in notice["scopes"]


def test_a_request_that_commits_nothing_names_no_revision(project: Path) -> None:
    client = TestClient(create_app(project_root=project))
    assert REVISION_HEADER not in client.get("/api/state").headers
    assert REVISION_HEADER not in client.post("/api/nodes", json={}).headers  # refused: nothing committed


def test_a_commit_outside_a_request_is_left_to_the_watcher(project: Path) -> None:
    """The command line in this process, or a test calling an operation: nothing is broadcast or raised, and
    the watcher announces it as an outside change, since the server never announced that revision."""
    conceptual = project / "substrate" / "conceptual.yaml"
    conceptual.write_text(conceptual.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    auto_commit(project, subject="Outside")  # fires mark_own_mutation
    mark_own_mutation()
    assert outside_notice(project, [str(conceptual)]) == {
        "type": "state_changed", "scopes": ["substrate"], "revision": git.head_sha(project)}


def test_a_listener_that_fails_never_fails_the_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(_mutation_signal, "_listeners", [broken])
    mark_own_mutation()  # logged, not raised


def _announce_head(root: Path) -> str:
    """What the server does after its own commit: remember HEAD as announced."""
    sha, _by, _what, files = _commit_read(root)  # type: ignore[misc]
    _remember(root, sha, files)
    return sha


def test_the_files_of_an_announced_commit_are_not_news(project: Path) -> None:
    conceptual = project / "substrate" / "conceptual.yaml"
    conceptual.write_text(conceptual.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    auto_commit(project, subject="Server change")
    _announce_head(project)
    assert outside_notice(project, [str(conceptual)]) is None


def test_an_outside_change_right_after_a_server_commit_is_announced(project: Path) -> None:
    """Within two seconds of a server commit being announced, an edit and a commit from outside still reach clients."""
    conceptual = project / "substrate" / "conceptual.yaml"
    conceptual.write_text(conceptual.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    auto_commit(project, subject="Server change")
    announced = _announce_head(project)

    # An editor changes the same file, uncommitted: the file no longer holds what the server committed.
    conceptual.write_text(conceptual.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")
    edited = outside_notice(project, [str(conceptual)])
    assert edited == {"type": "state_changed", "scopes": ["substrate"], "revision": announced}

    # The command line commits it: the project is at a revision the server never announced.
    auto_commit(project, subject="From the command line")
    committed = outside_notice(project, [str(conceptual), str(project / "provenance" / "assumptions.yaml")])
    assert committed is not None
    assert committed["revision"] == git.head_sha(project) != announced
    assert committed["scopes"] == ["provenance", "substrate"]


def test_a_file_put_back_after_an_outside_edit_is_announced(project: Path) -> None:
    """Only one sighting of a server commit's file is left out: an edit, then undoing it by hand, are both news."""
    conceptual = project / "substrate" / "conceptual.yaml"
    conceptual.write_text(conceptual.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    auto_commit(project, subject="Server change")
    _announce_head(project)
    committed = conceptual.read_text(encoding="utf-8")
    assert outside_notice(project, [str(conceptual)]) is None  # the server's own write, seen by the watcher

    conceptual.write_text(committed + "# edited\n", encoding="utf-8")
    assert outside_notice(project, [str(conceptual)]) is not None
    conceptual.write_text(committed, encoding="utf-8")  # put back: the file holds what the server committed
    assert outside_notice(project, [str(conceptual)]) == {
        "type": "state_changed", "scopes": ["substrate"], "revision": git.head_sha(project)}


def test_when_git_cannot_say_every_change_is_news(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conceptual = project / "substrate" / "conceptual.yaml"
    conceptual.write_text(conceptual.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    auto_commit(project, subject="Server change")
    _announce_head(project)

    def fails(*_args: object, **_kwargs: object) -> bool:
        raise git.GitError("git is gone")

    monkeypatch.setattr(git, "paths_uncommitted", fails)
    assert outside_notice(project, [str(conceptual)]) == {"type": "state_changed", "scopes": ["substrate"], "revision": None}


def test_a_batch_that_fails_never_stops_the_watcher(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failure reading one batch announces what changed, and the next batch is read as usual."""
    import watchfiles

    from latris.server import watch

    substrate = str(project / "substrate" / "conceptual.yaml")
    assumptions = str(project / "provenance" / "assumptions.yaml")

    async def batches(*_args: object, **_kwargs: object):
        yield {(1, substrate)}
        yield {(1, assumptions)}

    calls: list[str] = []

    def reads(root: Path, changed: list[str]) -> dict[str, object] | None:
        calls.append(changed[0])
        if len(calls) == 1:
            raise RuntimeError("boom")
        return {"type": "state_changed", "scopes": ["provenance"], "revision": "r2"}

    sent: list[dict[str, object]] = []

    async def broadcast(message: dict[str, object]) -> None:
        sent.append(message)

    monkeypatch.setattr(watchfiles, "awatch", batches)
    monkeypatch.setattr(watch, "outside_notice", reads)
    monkeypatch.setattr(watch.manager, "broadcast", broadcast)
    monkeypatch.setattr(ConnectionManager, "active_count", property(lambda _self: 1))
    _run(watch.watch_project(project, asyncio.Event()))
    assert sent == [
        {"type": "state_changed", "scopes": ["substrate"], "revision": None},
        {"type": "state_changed", "scopes": ["provenance"], "revision": "r2"},
    ]


def test_an_outside_change_ignores_files_no_scope_covers(project: Path) -> None:
    assert outside_notice(project, [str(project / "layout" / "conceptual.layout.yaml")]) is None
