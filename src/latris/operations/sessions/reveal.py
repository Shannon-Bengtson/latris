"""``session reveal``: open a private-then-reveal activity's answers."""

from __future__ import annotations

from pathlib import Path

from latris.operations import sessions as record
from latris.repo.project import require_project
from latris.schema.common import now_utc
from latris.schema.sessions import Session


def reveal(session: str, activity: str, *, root: Path | None = None) -> tuple[Session, str]:
    """Reveal an activity's answers: from now a screen shows what each says. Only an activity entered
    private-then-reveal is revealed, and once. Returns (session, commit_sha)."""
    paths = require_project(root)
    log = record.load_for_writing(paths)
    found = record.find_session(log, session)
    record.require_open(found)
    act = record.find_activity(found, activity)
    if act.entry != "private-then-reveal":
        raise ValueError(f"activity {act.title!r} is entered {act.entry}: only a private-then-reveal one is revealed")
    if act.revealed_at is not None:
        raise ValueError(f"activity {act.title!r} is already revealed")
    act.revealed_at = now_utc()
    file = record.save(paths, log)
    sha = record.commit(paths, found, subject=f"Revealed the answers of: {act.title}", body=f"id: {act.id}",
                        files=[file])
    return found, sha
