"""``session start``: open a session, with who takes part and what they agreed to."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from latris.operations import provenance
from latris.operations import sessions as record
from latris.repo.project import require_project
from latris.schema import HumanActor, new_id
from latris.schema.common import now_utc
from latris.schema.sessions import Consent, Participant, Session, Shown


def start_session(
    title: str,
    *,
    participants: list[dict[str, Any]] | None = None,
    people: str = "named",
    dates: list[date] | None = None,
    facilitator: str | None = None,
    report_participants: str | None = None,
    report_answers: str | None = None,
    consent: str | None = None,
    consent_named: bool = False,
    withdraw_until: date | None = None,
    notes: str | None = None,
    notes_file: str | None = None,
    agent: str | None = None,
    root: Path | None = None,
) -> tuple[Session, str]:
    """Start a session. Each participant is what ``schema/sessions.Participant`` holds, less its ID: a
    name (with an affiliation and credentials) in a named session, a label (with a role) in a labelled
    one. The facilitator is the configured person unless named. A report shows the least unless told:
    no names for answers, and the participant list as the session has it only when asked.
    Returns (session, commit_sha)."""
    paths = require_project(root)
    log = record.load_for_writing(paths)
    if notes_file is not None and not (paths.root / notes_file).is_file():
        raise ValueError(f"the notes file {notes_file!r} isn't in the project: give a path relative to it")
    taking_part = []
    for given in participants or []:
        record.refuse_an_ai(str(given.get("name") or given.get("label") or ""), agent)
        taking_part.append(Participant(id=new_id("participant"), **given))
    session = Session(
        id=new_id("session"),
        title=(title or "").strip(),
        dates=sorted(set(dates or [now_utc().date()])),
        facilitator=HumanActor(name=facilitator.strip()) if facilitator and facilitator.strip()
        else provenance.responsible(paths),
        people=people,  # type: ignore[arg-type]
        participants=taking_part,
        report=Shown(**{k: v for k, v in (("participants", report_participants), ("answers", report_answers))
                        if v is not None}),
        consent=Consent(terms=consent, named=consent_named, withdraw_until=withdraw_until)
        if consent is not None else None,
        notes=notes,
        notes_file=notes_file,
    )
    if consent is None and (consent_named or withdraw_until is not None):
        raise ValueError("say what the participants agreed to (the consent's terms) to record what it allows")
    log.entries.append(session)
    file = record.save(paths, log)
    sha = record.commit(
        paths, session, subject=f"Started session: {session.title}",
        body=f"id: {session.id}\npeople: {session.people}\nparticipants: {len(session.participants)}", files=[file],
    )
    return session, sha
