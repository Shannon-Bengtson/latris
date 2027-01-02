"""Sessions: the record of who said what, about which part of the model, and why.

One package, one small module per command (``start``, ``activity``, ``reveal``, ``answer``, ``close``,
``listing``, ``show``): a later command is a new module here and a new module in
``operations/specs/session/``, and edits neither package's other files. This module holds what they
share: writing ``provenance/sessions.yaml`` (reading it is ``operations/session_file.py``), finding a
session, an activity and a
participant, the commit every session command makes (it carries the ``Session: <id>`` trailer, so
the session's log is the project's history filtered to it), and what a screen is shown of a session.

A contribution is a provenance entry, so it is constructed and written by ``operations/provenance.py``
alone; ``answer`` calls in there. Design: docs/engineering/SESSIONS.md.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.operations.session_file import hidden_activities, load, old_shape
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model_or_default
from latris.schema.provenance import Contribution
from latris.schema.session_views import ActivityAnswers
from latris.schema.sessions import Participant, Session, SessionActivity, SessionLog

TRAILER = "Session"
"""The trailer on every commit a session command makes: ``Session: <the session's ID>``."""

__all__ = ["TRAILER", "hidden_activities", "load", "old_shape"]

_MIN_PREFIX = 4  # of an ID, after its kind (the convention in ``operations/_resolve.py``)


# ── The file ─────────────────────────────────────────────────────────────


def load_for_writing(paths: ProjectPaths) -> SessionLog:
    """The sessions, to change and ``save``. A file in the old shape is refused: writing would lose it."""
    if old_shape(paths):
        raise ValueError(
            "provenance/sessions.yaml holds sessions in an older shape, which Latris no longer reads and "
            "doesn't convert. Remove the file (git keeps its history) and run the command again."
        )
    return load_model_or_default(SessionLog, paths.sessions_yaml)


def save(paths: ProjectPaths, log: SessionLog) -> Path:
    """Write the sessions back, every one held to the session's own rules. Returns the file, for the commit."""
    log = SessionLog.model_validate(log.model_dump())
    dump_model(log, paths.sessions_yaml)
    return paths.sessions_yaml


def commit(paths: ProjectPaths, session: Session, *, subject: str, body: str = "", files: list[Path]) -> str:
    """The commit of a session command: it names its session in a trailer."""
    return auto_commit(paths.root, subject=subject, body=body, paths=files, trailers=[f"{TRAILER}: {session.id}"])


# ── Finding things ───────────────────────────────────────────────────────


def _by_id(ref: str, things: list[Any], what: str) -> Any | None:
    """The thing whose ID is ``ref`` or starts with it (with or without its kind); None when none does."""
    exact = [t for t in things if t.id == ref]
    if exact:
        return exact[0]
    if "_" not in ref and len(ref) < _MIN_PREFIX:
        return None
    starts = [t for t in things if t.id.startswith(ref) or t.id.partition("_")[2].startswith(ref)]
    if len(starts) > 1:
        raise ValueError(f"{ref!r} could be any of these {what}: {', '.join(t.id for t in starts)}")
    return starts[0] if starts else None


def find_session(log: SessionLog, ref: str) -> Session:
    """The session ``ref`` names: its ID, an unambiguous start of it, or its title."""
    ref = (ref or "").strip()
    titled = [s for s in log.entries if s.title.casefold() == ref.casefold()]
    if len(titled) == 1:
        return titled[0]
    found = _by_id(ref, log.entries, "sessions") if ref else None
    if found is None:
        raise NotFoundError(f"no session is called {ref!r} or has an ID that starts with it")
    return found


def find_activity(session: Session, ref: str) -> SessionActivity:
    """The activity of ``session`` that ``ref`` names: its ID, a start of it, its title, or its place
    in the session ("1" is the first)."""
    ref = (ref or "").strip()
    titled = [a for a in session.activities if a.title.casefold() == ref.casefold()]
    if len(titled) == 1:
        return titled[0]
    if ref.isdigit() and 1 <= int(ref) <= len(session.activities):
        return session.activities[int(ref) - 1]
    found = _by_id(ref, session.activities, "activities") if ref else None
    if found is None:
        raise NotFoundError(
            f"session {session.title!r} has no activity called {ref!r}, numbered so, or with such an ID")
    return found


def find_participant(session: Session, ref: str) -> Participant:
    """The participant of ``session`` that ``ref`` names: their name or label, or their ID. Someone
    who isn't in the session is refused."""
    ref = (ref or "").strip()
    called = [p for p in session.participants if p.called.casefold() == ref.casefold()]
    if called:
        return called[0]
    found = _by_id(ref, session.participants, "participants") if ref else None
    if found is None:
        known = ", ".join(p.called for p in session.participants) or "nobody yet"
        raise ValueError(f"{ref!r} is not a participant of session {session.title!r} (its participants: {known})")
    return found


def require_open(session: Session) -> None:
    if session.phase == "closed":
        raise ValueError(f"session {session.title!r} is closed: nothing more is recorded in it")


def refuse_an_ai(name: str, agent: str | None) -> None:
    """An AI agent relays what a person said; it is never a participant."""
    from latris.operations import provenance

    acting = {a.casefold() for a in (agent, provenance.acting_agent()) if a}
    if name.strip().casefold() in acting:
        raise ValueError(
            f"{name!r} is the AI agent recording this, not a participant: an agent relays what a person said, "
            "and the answer is recorded as that person's"
        )


# ── What a screen shows ──────────────────────────────────────────────────


def contributions(paths: ProjectPaths) -> list[Contribution]:
    """Every contribution on record, as stored: for an operation to work with, not for a screen."""
    from latris.operations import provenance

    return list(provenance.load_entries(paths, Contribution).entries)


def answers(session: Session, said: list[Contribution]) -> list[ActivityAnswers]:
    """What a screen shows of each activity's answers, in the session's order."""
    out = []
    for activity in session.activities:
        mine = [c for c in said if c.activity_id == activity.id and c.session_id == session.id]
        standing = [c for c in mine if c.stands]
        out.append(ActivityAnswers(
            session_id=session.id, activity_id=activity.id, hidden=activity.hidden, answered=len(standing),
            participants=len({c.participant_id for c in standing if c.participant_id}),
            contributions=[] if activity.hidden else mine,
        ))
    return out


def all_answers(paths: ProjectPaths) -> list[ActivityAnswers]:
    """What a screen shows of every activity's answers, session by session: the server's state."""
    said = contributions(paths)
    return [a for session in load(paths).entries for a in answers(session, said)]


def answer_words(answer: Any, name: Callable[[str], str] = str) -> str:
    """An answer in one line, for a reader. ``name`` gives a factor's name for its ID."""
    a = answer.model_dump(mode="json")
    form = a.pop("form")
    if form == "text":
        return str(a["text"])
    if form == "choice":
        return str(a["choice"])
    if form == "quantiles":
        return ", ".join(f"{q['p']:g}: {q['value']:g}" for q in a["quantiles"])
    if form == "interval":
        return f"{a['value']:g} ({a['low']:g} to {a['high']:g})"
    if form in ("signed-link", "link-weight"):
        value = a["polarity"] if form == "signed-link" else format(a["weight"], "g")
        return f"{name(a['from_id'])} → {name(a['to_id'])} {value}"
    return f"{a['value']:g}"
