"""Reading ``provenance/sessions.yaml``: the one reader of the session file.

Apart from ``operations/sessions/`` (which changes sessions) because the entries read it too:
``operations/provenance.py`` leaves out of a screen the answers of an activity that isn't revealed yet,
and the sessions package writes its contributions through that module. Design: docs/engineering/SESSIONS.md.
"""

from __future__ import annotations

from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model_or_default, load_raw
from latris.schema.sessions import SessionLog


def old_shape(paths: ProjectPaths) -> bool:
    """Whether ``provenance/sessions.yaml`` holds sessions in the shape Latris wrote before sessions
    had activities (a date, attendees and notes). Those are no longer read, and are not converted."""
    path = paths.sessions_yaml
    if not path.exists():
        return False
    data = load_raw(path)
    entries = data.get("entries") if isinstance(data, dict) else None
    return any(isinstance(e, dict) and ("attendees" in e or "held_at" in e) for e in entries or [])


def load(paths: ProjectPaths) -> SessionLog:
    """Every session of the project. A file in the old shape is read as holding none (``latris check``
    says it is there)."""
    if old_shape(paths):
        return SessionLog()
    return load_model_or_default(SessionLog, paths.sessions_yaml)


def hidden_activities(paths: ProjectPaths) -> set[str]:
    """The IDs of the activities whose answers a screen doesn't show yet."""
    return {a.id for s in load(paths).entries for a in s.activities if a.hidden}
