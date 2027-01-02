"""``session close``: end a session. What was said in it stays on record."""

from __future__ import annotations

from pathlib import Path

from latris.operations import sessions as record
from latris.repo.project import require_project
from latris.schema.sessions import Session


def close_session(session: str, *, root: Path | None = None) -> tuple[Session, str]:
    """Close a session: nothing more is recorded in it. An activity still waiting to be revealed is
    refused, since its answers could then never be shown. Returns (session, commit_sha)."""
    paths = require_project(root)
    log = record.load_for_writing(paths)
    found = record.find_session(log, session)
    record.require_open(found)
    waiting = [a.title for a in found.activities if a.hidden]
    if waiting:
        raise ValueError(
            f"reveal the answers of {', '.join(repr(t) for t in waiting)} first (`latris session reveal`): "
            "a closed session can't be revealed"
        )
    found.phase = "closed"
    file = record.save(paths, log)
    sha = record.commit(paths, found, subject=f"Closed session: {found.title}", body=f"id: {found.id}", files=[file])
    return found, sha
