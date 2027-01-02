"""``session list``: every session, in short."""

from __future__ import annotations

from pathlib import Path

from latris.operations import sessions as record
from latris.repo.project import require_project
from latris.schema.session_views import SessionLine


def list_sessions(*, root: Path | None = None) -> list[SessionLine]:
    """Every session of the project, oldest first."""
    paths = require_project(root)
    said = record.contributions(paths)
    return [
        SessionLine(
            id=s.id, title=s.title, dates=s.dates, protocol=s.protocol, phase=s.phase, people=s.people,
            participants=len(s.participants), activities=len(s.activities),
            answered=sum(1 for c in said if c.session_id == s.id and c.stands),
        )
        for s in record.load(paths).entries
    ]
