"""``session start``."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, field_validator

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.operations.specs.session import BASE, STEP
from latris.schema.sessions import People, Session, ShownAnswers, ShownParticipants


class ParticipantInput(BaseModel):
    """Someone taking part: a name (with an affiliation and credentials) in a named session, a label
    (with a role in plain words) in a labelled one."""

    name: str | None = None
    affiliation: str | None = None
    credentials: str | None = None
    label: str | None = None
    role: str | None = None


def _participants(value: Any, people: str) -> Any:
    """The command line's form, ``'Ana Ruiz; Coast Council; hydrologist'`` (a labelled session's:
    ``'Participant 3; a farmer'``), as a participant; one given as an object passes through."""
    if not isinstance(value, list):
        return value
    out = []
    for item in value:
        if isinstance(item, str):
            parts = [p.strip() or None for p in item.split(";")]
            keys = ("label", "role") if people == "labelled" else ("name", "affiliation", "credentials")
            if len(parts) > len(keys) or not parts[0]:
                raise ValueError(f"a participant of a {people} session is '{'; '.join(keys)}', got {item!r}")
            item = dict(zip(keys, parts, strict=False))
        out.append(item)
    return out


class SessionStartInput(BaseModel):
    title: str = Arg(help="What the session is called.")
    people: People = Opt("named", "--people", help="Whether participants are named, or labelled (no name is "
                         "written anywhere in the project's files).")
    participants: list[ParticipantInput | str] = Opt(
        [], "--participant", "-p",
        help="Someone taking part (repeatable). Named: 'name; affiliation; credentials'. Labelled: "
             "'label; role in plain words'. Only the first part is needed.")
    dates: list[date] = Opt([], "--date", help="A date it is held (YYYY-MM-DD; repeatable; default today).")
    facilitator: str | None = Opt(None, "--facilitator", help="Who runs it (default: you).")
    report_participants: ShownParticipants | None = Opt(
        None, "--report-participants", help="What a report may show of who took part (default: hidden).")
    report_answers: ShownAnswers | None = Opt(
        None, "--report-answers", help="Who a report may say gave each answer (default: unattributed).")
    consent: str | None = Opt(None, "--consent", help="What the participants agreed to, in words.")
    consent_named: bool = Opt(False, "--consent-named", help="They agreed to being named in outputs.")
    withdraw_until: date | None = Opt(None, "--withdraw-until",
                                      help="The date until which an answer can be withdrawn (YYYY-MM-DD).")
    notes: str | None = Opt(None, "--notes", help="Short notes.")
    notes_file: str | None = Opt(None, "--notes-file", help="A notes file in the project (a path relative to it).")

    @field_validator("participants", mode="before")
    @classmethod
    def _text(cls, value: Any, info: Any) -> Any:
        return _participants(value, info.data.get("people", "named"))


@operation("session.start", cli="session start", route=("POST", BASE), step=STEP, mutates=True, output=Session,
           examples=[{"title": "Scoping workshop", "participants": ["Ana Ruiz; Coast Council", "Ben Ode"],
                      "dates": ["2026-01-05"], "facilitator": "Cy Lam", "consent": "Notes are kept; no recording.",
                      "withdraw_until": "2026-02-01"},
                     {"title": "Farm interviews", "people": "labelled", "dates": ["2026-01-06", "2026-01-07"],
                      "participants": ["Participant 1; a farmer", "Participant 2"], "report_participants": "labels"}])
def start(inp: SessionStartInput, ctx: OpContext) -> Done[Session]:
    """Start a session: a workshop, an interview or an elicitation, with who takes part and what they agreed to.

    Add what is asked with `session activity`, record what people say with `session answer`, and end it
    with `session close`. In a labelled session no name is stored: participants are labels."""
    from latris.operations.sessions.start import start_session

    taking_part = [p.model_dump(exclude_none=True) for p in inp.participants if isinstance(p, ParticipantInput)]
    session, sha = start_session(
        inp.title, participants=taking_part, people=inp.people,
        dates=list(inp.dates), facilitator=inp.facilitator, report_participants=inp.report_participants,
        report_answers=inp.report_answers, consent=inp.consent, consent_named=inp.consent_named,
        withdraw_until=inp.withdraw_until, notes=inp.notes, notes_file=inp.notes_file, agent=ctx.agent,
        root=ctx.root,
    )
    return Done(session, sha)
