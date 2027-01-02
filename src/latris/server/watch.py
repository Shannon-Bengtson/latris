"""Change notices over the WebSocket, for every connected client.

Every change is announced to every connection as ``{"type": "state_changed", "scopes": [...],
"revision": ...}`` (ARCHITECTURE.md → "Communication"):

- **A commit this server made** is announced straight away, from the commit itself: the signal
  ``operations/commit.py`` fires after every commit (:mod:`latris._mutation_signal`) reaches
  :func:`_announce_own`, which reads the commit (its files give the scopes, so they are right
  even when the file watcher isn't running) and adds its author's name (``by``) and subject
  (``what``). The request that made it answers with the same revision in the
  :data:`REVISION_HEADER` header (set by the app-wide middleware through :func:`own_changes`),
  so a client ignores the notice of its own change. Nothing is suppressed on the server's side.
- **A change from outside the server** (the command line, another editor, a pull) is seen by
  the file watcher (``watchfiles.awatch``, which already ignores ``.git/``, ``__pycache__/``,
  etc. and debounces) and announced with the revision the project is at. The watcher leaves
  out only the one sighting of each file of a commit this server has already announced, while
  it still holds what the server committed, so an outside change right after a server commit,
  or one that puts a file back, is announced as any other.

Every commit the server makes is made while it serves a request (the watcher is its only
background task, and it commits nothing), so the request's context is where the announcement
finds its project and its loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from starlette.requests import HTTPConnection
from starlette.websockets import WebSocket

from latris._mutation_signal import (
    mark_own_mutation as mark_own_mutation,  # re-exported for callers that already imported it from here
)
from latris._mutation_signal import on_own_mutation
from latris.repo import git

REVISION_HEADER = "X-Latris-Revision"
"""The response header naming the commit a mutating request made (absent when it made none)."""


class ConnectionManager:
    """Track active WebSocket connections and broadcast messages."""

    def __init__(self) -> None:
        self._connections: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self._connections:
            self._connections.remove(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        payload = json.dumps(message)
        dead: list[WebSocket] = []
        for ws in self._connections:
            try:
                await ws.send_text(payload)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    @property
    def active_count(self) -> int:
        return len(self._connections)


manager = ConnectionManager()


def _classify_scope(path_str: str) -> str | None:
    """Map a changed file path to a state scope for the push message.

    Returns ``None`` for files we don't care about (layout, reports/exports).
    """
    p = path_str.replace("\\", "/")
    if "/layout/" in p:
        return None
    if "/reports/exports/" in p:
        return None
    if "/substrate/" in p:
        if "/attributes/" in p:
            return "attributes"
        if "mappings" in p:
            return "mappings"
        return "substrate"
    if "/provenance/" in p:
        if "/elicitations/" in p:
            return "elicitations"
        # Two entry kinds keep the scope of the part of the state they are served in.
        if p.endswith("/evidence.yaml"):
            return "attributes"
        if p.endswith("/challenges.yaml"):
            return "challenges"
        return "provenance"
    if "/ai/" in p:
        return "ai_interactions"
    if "/analysis/" in p:
        if "interpretation" in p:
            return "interpretation"
        return "findings"
    if p.endswith(("/tests/tests.yaml", "/tests/runs.jsonl")):
        return "tests"  # the test register and its runs (``GET /api/tests``)
    if "/data/" in p:
        return "datasets"
    if "/research-base/" in p:
        return "references"
    if "/views/" in p:
        if "completeness-report.yaml" in p:
            return "completeness"
        return "views"
    if "lineage-node.yaml" in p or "milestones.yaml" in p:
        return "lineage"
    if "project.yaml" in p:
        return "project"
    return "unknown"


# ── Commits this server made, and the requests that made them ─────────


@dataclass
class _Request:
    """One HTTP request in flight: where to find its project, the loop to announce on, and the
    revision it committed (the last, when it made several)."""

    connection: HTTPConnection
    loop: asyncio.AbstractEventLoop
    mutating: bool
    revision: str | None = None


_request: ContextVar[_Request | None] = ContextVar("latris_announcing_request", default=None)
_in_flight = 0  # mutating requests running now (read by the watcher, on the loop)

_ANNOUNCED_KEPT = 64
# Each commit this server announced, with the files whose change the watcher hasn't seen yet: the watcher
# leaves out one sighting of each, and every later change to the file is news.
_announced: OrderedDict[tuple[Path, str], set[str]] = OrderedDict()
_announced_lock = threading.Lock()
_MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@contextlib.contextmanager
def own_changes(connection: HTTPConnection) -> Iterator[_Request]:
    """Around one HTTP request (the app-wide middleware): a commit made while it runs is announced
    to every connection, and the request's ``revision`` says which, for its response's header."""
    global _in_flight  # noqa: PLW0603
    made = _Request(connection, asyncio.get_running_loop(), connection.scope.get("method") in _MUTATING)
    token = _request.set(made)
    _in_flight += made.mutating
    try:
        yield made
    finally:
        _in_flight -= made.mutating
        _request.reset(token)


def _root_of(connection: HTTPConnection) -> Path | None:
    from latris.server.deps import get_project_root  # deps reaches operations/; import it only when asked

    try:
        return get_project_root(connection)
    except Exception:  # noqa: BLE001 — no project (or an unreadable one), no notice
        return None


def _commit_read(root: Path) -> tuple[str, str, str, list[str]] | None:
    """HEAD's revision, author's name, subject and the files it changed (against its first parent for
    a merge), or None when there is no commit to read."""
    try:
        lines = git.log_text(root, "%H%x00%an%x00%s", limit=1, name_only=True).splitlines()
    except git.GitError:
        return None
    if not lines or lines[0].count("\0") < 2:
        return None
    sha, by, what = lines[0].split("\0", 2)
    files = [ln for ln in lines[1:] if ln.strip()]
    if not files:  # a merge lists none of its own
        with contextlib.suppress(git.GitError):
            files = git.changed_paths(root, f"{sha}^", sha, ["."])
    return sha, by, what, files


def _scopes(files: list[str]) -> list[str]:
    return sorted({s for f in files if (s := _classify_scope("/" + f.replace("\\", "/"))) is not None})


def _remember(root: Path, revision: str, files: list[str]) -> bool:
    """Record *revision* as announced by this server; False when it already was."""
    with _announced_lock:
        key = (root, revision)
        if key in _announced:
            return False
        _announced[key] = {f.replace("\\", "/") for f in files}
        while len(_announced) > _ANNOUNCED_KEPT:
            _announced.popitem(last=False)
        return True


def _unseen_files(root: Path, revision: str | None) -> set[str]:
    """When *revision* is a commit this server announced: the files of its announced commits in *root*
    whose change the watcher hasn't seen yet. Empty when it isn't, so every change is news."""
    with _announced_lock:
        if revision is None or (root, revision) not in _announced:
            return set()
        return set().union(*(files for (r, _), files in _announced.items() if r == root))


def _seen(root: Path, rels: list[str]) -> None:
    """The watcher has seen these files change: a later change to any of them is news."""
    with _announced_lock:
        for (r, _), files in _announced.items():
            if r == root:
                files.difference_update(rels)


def _own_notice(sha: str, by: str, what: str, files: list[str]) -> dict[str, Any]:
    return {"type": "state_changed", "scopes": _scopes(files), "revision": sha, "by": by, "what": what}


def _announce_own() -> None:
    """Listener on :func:`latris._mutation_signal.mark_own_mutation`: announce the commit just made.

    Runs in the thread that committed. Outside a request (the command line, a test calling an
    operation) there is nobody to tell."""
    made = _request.get()
    if made is None:
        return
    root = _root_of(made.connection)
    if root is None:
        return
    read = _commit_read(root)
    if read is None:
        return
    notice = _own_notice(*read)
    made.revision = notice["revision"]
    if _remember(root, notice["revision"], read[3]) and notice["scopes"]:
        asyncio.run_coroutine_threadsafe(manager.broadcast(notice), made.loop)


on_own_mutation(_announce_own)


def outside_notice(root: Path, changed: list[str]) -> dict[str, Any] | None:
    """The notice for files the watcher saw change (absolute paths), or None when there is nothing
    to announce: the files no scope covers, and the one sighting of each file of a commit this server
    already announced while it still holds what the server committed (the project being at one of
    its commits). When git can't say, every changed file is news."""
    try:
        return _outside_notice(root, changed)
    except git.GitError:
        return _notice(_scopes_of(changed), None)


def _outside_notice(root: Path, changed: list[str]) -> dict[str, Any] | None:
    revision: str | None
    try:
        revision = git.head_sha(root)
    except git.GitError:
        revision = None
    unseen = _unseen_files(root, revision)
    fresh: list[str] = []
    own: dict[str, str] = {}  # path as seen -> path in the repository
    for path_str in changed:
        if _classify_scope(path_str) is None:
            continue
        rel = _relative(root, path_str)
        if rel is not None and rel in unseen:
            own[path_str] = rel
        else:
            fresh.append(path_str)
    if own:
        if git.paths_uncommitted(root, list(own.values())):  # some changed again since: find which
            fresh += [p for p, rel in own.items() if git.paths_uncommitted(root, [rel])]
        _seen(root, list(own.values()))
    return _notice(_scopes_of(fresh), revision)


def _scopes_of(paths: list[str]) -> list[str]:
    return sorted({s for p in paths if (s := _classify_scope(p)) is not None})


def _notice(scopes: list[str], revision: str | None) -> dict[str, Any] | None:
    return {"type": "state_changed", "scopes": scopes, "revision": revision} if scopes else None


def _relative(root: Path, path_str: str) -> str | None:
    try:
        return Path(path_str).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return None


_SETTLE_SECONDS = 10.0
_SETTLE_STEP = 0.05


async def watch_project(root: Path, stop_event: asyncio.Event) -> None:
    """Watch the project directory and announce changes from outside the server.

    Runs as a background task; cancelled via ``stop_event``. A batch of changes seen while a
    mutating request of this server is running is read once it ends (up to ten seconds), so the
    files it commits are read as the commit it announced, not as news.
    """
    try:
        from watchfiles import awatch
    except ImportError:
        return  # watchfiles not installed; watcher disabled

    async for changes in awatch(root, stop_event=stop_event, debounce=1600):
        for _step in range(int(_SETTLE_SECONDS / _SETTLE_STEP)):
            if not _in_flight:
                break
            await asyncio.sleep(_SETTLE_STEP)
        paths = [p for _change, p in changes]
        try:
            notice = await asyncio.to_thread(outside_notice, root, paths)
        except Exception:  # noqa: BLE001 — never let one batch stop the watcher: announce what changed
            logging.getLogger("latris.server").warning("reading a change failed", exc_info=True)
            notice = _notice(_scopes_of(paths), None)
        if notice is not None and manager.active_count > 0:
            await manager.broadcast(notice)
