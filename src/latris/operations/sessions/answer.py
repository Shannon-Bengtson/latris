"""``session answer``: record what one participant, or the group, said in an activity."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from latris.operations import provenance
from latris.operations import sessions as record
from latris.operations.targets import resolve
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.schema.provenance import Contribution
from latris.schema.sessions import Answer, Ask, SessionActivity

_ANSWER: TypeAdapter[Any] = TypeAdapter(Answer)
_LINK = re.compile(r"^(?P<from>.+?)\s*->\s*(?P<to>.+?)\s+(?P<value>\S+)$")

FORM_HELP = {
    "text": "their words",
    "number": "a number: 12.5",
    "probability": "a probability from 0 to 1: 0.3",
    "quantiles": "quantiles as probability=value, in rising order: 0.05=10,0.5=20,0.95=40",
    "interval": "a point with its interval, as low,value,high: 10,20,40",
    "rating": "a number on the activity's scale: 4",
    "choice": "one of the activity's options",
    "signed-link": "a link and its sign: 'Workload -> Burnout +'",
    "link-weight": "a link and its weight from -1 to 1: 'Workload -> Burnout 0.6'",
}
"""How an answer in each form is written as text (the command line's form; a route may send the value itself)."""


def _number(text: str, what: str) -> float:
    try:
        return float(text.strip())
    except ValueError:
        raise ValueError(f"{text.strip()!r} is not a number ({what})") from None


def _from_text(text: str, form: str) -> dict[str, Any]:
    """An answer written as text, as the value its form holds."""
    wanted = f"an answer as {form} is {FORM_HELP[form]}"
    if form == "text":
        return {"text": text}
    if form in ("number", "probability", "rating"):
        return {"value": _number(text, wanted)}
    if form == "choice":
        return {"choice": text.strip()}
    if form == "quantiles":
        pairs = [p.partition("=") for p in text.split(",") if p.strip()]
        if not pairs or any(not sep for _, sep, _ in pairs):
            raise ValueError(wanted)
        return {"quantiles": [{"p": _number(p, wanted), "value": _number(v, wanted)} for p, _, v in pairs]}
    if form == "interval":
        parts = text.split(",")
        if len(parts) != 3:
            raise ValueError(wanted)
        low, value, high = (_number(p, wanted) for p in parts)
        return {"low": low, "value": value, "high": high}
    found = _LINK.match(text.strip())
    if found is None:
        raise ValueError(wanted)
    ends = {"from_id": found["from"], "to_id": found["to"]}
    if form == "signed-link":
        return {**ends, "polarity": found["value"]}
    return {**ends, "weight": _number(found["value"], wanted)}


def _answer(given: Any, activity: SessionActivity, paths: ProjectPaths) -> Any:
    """The answer as a structured value, held to the form the activity asks for and to what that form
    allows here: a rating on the activity's scale, a choice among its options, a link between factors
    the model has."""
    form = activity.form
    if isinstance(given, str):
        try:
            value = _from_text(given, form)
        except ValueError as exc:
            raise ValueError(f"activity {activity.title!r} asks for an answer as {form}: {exc}") from None
    elif isinstance(given, dict):
        value = {k: v for k, v in given.items() if k != "form"}
        if given.get("form", form) != form:
            raise ValueError(f"activity {activity.title!r} asks for an answer as {form}, not {given['form']}: "
                             f"{FORM_HELP[form]}")
    else:
        raise ValueError(f"an answer here is {FORM_HELP[form]}")
    if form in ("signed-link", "link-weight"):
        for end in ("from_id", "to_id"):
            address = resolve(str(value.get(end) or ""), paths)
            if address.kind != "factor":
                raise ValueError(f"a link runs between two factors, and {value.get(end)!r} is {address.kind}")
            value[end] = address.target_id
    try:
        answer = _ANSWER.validate_python({**value, "form": form})
    except ValidationError as exc:
        why = "; ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors())
        asks = f"activity {activity.title!r} asks for an answer as {form} ({FORM_HELP[form]})"
        raise ValueError(f"{asks}: {why}") from None
    scale = activity.scale
    if form == "rating" and scale is not None and not scale.low <= answer.value <= scale.high:
        raise ValueError(f"a rating here is from {scale.low:g} to {scale.high:g}, not {answer.value:g}")
    if form == "choice" and answer.choice not in activity.options:
        raise ValueError(f"{answer.choice!r} is not one of the options: {', '.join(activity.options)}")
    return answer


def _asked(activity: SessionActivity, paths: ProjectPaths, *, target: str | None, attribute: str | None,
           structure: bool, question: str | None) -> Ask:
    """Which of the activity's asks the answer is about. One that the activity doesn't ask is refused;
    when it asks one thing only, that is the one meant."""
    named = target is not None or attribute is not None or structure or question is not None
    if not named:
        if len(activity.asks) == 1:
            return activity.asks[0]
        raise ValueError(f"activity {activity.title!r} asks {len(activity.asks)} things: say which this answers "
                         "(a target and its attribute, the structure, or the question)")
    if structure or question is not None:
        about = Ask(structure=structure, question=question.strip() if question else question)
    else:
        address = resolve(target, paths, attribute=attribute)
        about = Ask(target_id=address.target_id, attribute=address.attribute)
    for ask in activity.asks:
        if ask.key == about.key:
            return ask
    raise ValueError(f"activity {activity.title!r} doesn't ask about that: an answer is about something the "
                     "activity asks (`latris session show` lists what)")


def record_answer(
    session: str,
    activity: str,
    answer: Any,
    *,
    by: str | None = None,
    statement: str | None = None,
    rationale: str | None = None,
    target: str | None = None,
    attribute: str | None = None,
    structure: bool = False,
    question: str | None = None,
    agent: str | None = None,
    root: Path | None = None,
) -> tuple[Contribution, str]:
    """Record an answer. ``by`` is the participant who gave it (their name or label), and is left out
    for the group's answer in an activity whose answers aren't attributed. ``answer`` is the value in the
    activity's form, or its text form (``FORM_HELP``); ``statement`` their words and ``rationale``
    their reasons. Refused: an answer in another form, about something the activity doesn't ask, from
    someone who isn't a participant, or without the reasons the activity requires.

    When the same participant has a standing answer to the same ask in this activity, it is closed as
    superseded, in the same commit. An answer an AI agent relays is recorded as relayed (``agent``,
    ``ai-proposed``) and unchecked. Returns (contribution, commit_sha)."""
    paths = require_project(root)
    found = record.find_session(record.load_for_writing(paths), session)
    record.require_open(found)
    act = record.find_activity(found, activity)
    if by is not None:
        record.refuse_an_ai(by, agent)
    if act.attributed:
        if by is None:
            raise ValueError(f"answers in {act.title!r} are each a participant's: say whose this is")
        participant_id: str | None = record.find_participant(found, by).id
    else:
        if by is not None:
            raise ValueError(
                f"answers in {act.title!r} are the group's, not tied to a participant: leave out who said it")
        participant_id = None
    about = _asked(act, paths, target=target, attribute=attribute, structure=structure, question=question)
    value = _answer(answer, act, paths)
    reasons = (rationale or "").strip()
    if act.reasons == "required" and not reasons:
        raise ValueError(f"answers in {act.title!r} come with their reasons: give the rationale")
    if act.reasons == "group" and reasons and participant_id is not None:
        raise ValueError(f"in {act.title!r} reasons are kept for the group's answer only: leave the rationale out")

    log = provenance.load_entries(paths, Contribution)
    earlier = [c for c in log.entries if c.stands and c.activity_id == act.id and c.session_id == found.id
               and c.participant_id == participant_id and c.ask_key == about.key]
    entry = provenance.new_entry(
        Contribution, paths, session_id=found.id, activity_id=act.id, participant_id=participant_id, round=act.round,
        target_id=about.target_id, attribute=about.attribute, structure=about.structure, question=about.question,
        statement=(statement or "").strip(), rationale=reasons, answer=value,
    )
    for old in earlier:
        old.closed = provenance.closed_now(paths, "superseded", f"answered again: {entry.id}")
    log.entries.append(entry)
    file = provenance.save_entries(paths, Contribution, log)
    who = "the group" if participant_id is None else "a participant"
    sha = record.commit(
        paths, found, subject=f"Recorded an answer in: {act.title}",
        body=f"id: {entry.id}\nfrom: {who}" + (f"\nsupersedes: {', '.join(c.id for c in earlier)}" if earlier else ""),
        files=[file],
    )
    return entry, sha
