"""``session show``: one session, its activities and what was said, and its log."""

from __future__ import annotations

from pathlib import Path

from latris.operations import sessions as record
from latris.operations.targets import name_of, names
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.schema.session_views import LogLine, SessionShown

_WALK = 100_000  # commits read for a session's log: every one of any project there has been
_SEP = "\x1f"
_END = "\x1e"


def session_log(paths: ProjectPaths, session_id: str) -> list[LogLine]:
    """The project's history filtered to the session's trailer, oldest first: the session's log is the
    history, not a second copy of it."""
    fmt = _SEP.join(("%H", "%an", "%aI", "%s", f"%(trailers:key={record.TRAILER},valueonly,separator=%x2C)")) + _END
    try:
        text = git.log_text(paths.root, fmt, limit=_WALK)
    except git.GitError:
        return []
    lines = []
    for block in text.split(_END):
        parts = block.strip("\n").split(_SEP)
        if len(parts) == 5 and session_id in {v.strip() for v in parts[4].split(",")}:
            lines.append(LogLine(sha=parts[0], author=parts[1], at=parts[2], subject=parts[3]))
    return lines[::-1]


def show_session(session: str, *, log: bool = False, root: Path | None = None) -> SessionShown:
    """One session in full. With ``log``, the commits its commands made."""
    paths = require_project(root)
    found = record.find_session(record.load(paths), session)
    answers = record.answers(found, record.contributions(paths))
    named = {ask.target_id for activity in found.activities for ask in activity.asks if ask.target_id}
    for said in (c.answer for a in answers for c in a.contributions):
        named |= {i for i in (getattr(said, "from_id", None), getattr(said, "to_id", None)) if i}
    known = names(paths) if named else {}
    return SessionShown(
        session=found, answers=answers, names={i: name_of(i, paths, known=known) for i in sorted(named)},
        log=session_log(paths, found.id) if log else None,
    )
