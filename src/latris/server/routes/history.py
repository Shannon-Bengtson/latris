"""Undo and redo; and, built from the operations' specs as ``latris log``, ``status`` and ``diff`` are, the
history and what changed (``changes``)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from latris.operations import history as history_ops
from latris.server.deps import Root
from latris.server.routes._envelope import Response
from latris.server.routes._spec import router as spec_router

router = APIRouter(prefix="/api/history", tags=["history"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "versions"

changes = APIRouter()  # GET /api/history/log, /status, /diff
for _group in ("log", "status", "diff"):
    changes.include_router(spec_router(_group))


class HistoryState(Response):
    """What the caller's undo and redo would do next: each the action's description, or None when there is none."""

    undo: str | None
    redo: str | None


class Stepped(HistoryState):
    """An action undone or redone (as a new commit), and what undo and redo would do next."""

    commit_sha: str
    message: str  # "Undid: <action>" or "Redid: <action>"
    action: str  # the action's description


def _status(root: Root) -> dict[str, str | None]:
    s = history_ops.status(root)
    return {"undo": s.undo, "redo": s.redo}


@router.get("")
def history_status(root: Root) -> HistoryState:
    """What the caller's undo and redo would do next: the action's description, or null when there is none."""
    return HistoryState(**_status(root))


@router.post("/undo")
def undo(root: Root) -> Stepped:
    """Take back the caller's last action (a new commit; nothing is rewritten). Repeat to step further back.
    409 when there is none, or when a later change (the message names whose) builds on it."""
    try:
        sha, subject = history_ops.undo(root)
    except (history_ops.NothingToUndo, history_ops.CannotUndo) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Stepped(commit_sha=sha, message=f"Undid: {subject}", action=subject, **_status(root))


@router.post("/redo")
def redo(root: Root) -> Stepped:
    """Put back the caller's last action undone. Their own new action leaves nothing to redo; another
    person's doesn't."""
    try:
        sha, subject = history_ops.redo(root)
    except (history_ops.NothingToUndo, history_ops.CannotUndo) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Stepped(commit_sha=sha, message=f"Redid: {subject}", action=subject, **_status(root))
