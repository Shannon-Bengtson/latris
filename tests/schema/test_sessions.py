"""The session record's own rules (``schema/sessions.py``, ``schema/provenance.Contribution``):
what a session, an activity, an ask and an answer refuse, whatever wrote them."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import TypeAdapter, ValidationError

from latris.schema import Contribution, HumanActor
from latris.schema.provenance import ENTRY_KINDS, VERBS_NOT_FOR
from latris.schema.sessions import (
    ANSWER_FORMS,
    Answer,
    Ask,
    Consent,
    Participant,
    Scale,
    Session,
    SessionActivity,
    Shown,
)

ADA = HumanActor(name="Ada")
ANSWER: TypeAdapter = TypeAdapter(Answer)


def _session(**fields) -> Session:
    return Session(**{"id": "session_1", "title": "Workshop", "dates": [date(2026, 1, 5)], "facilitator": ADA, **fields})


def _activity(**fields) -> SessionActivity:
    return SessionActivity(**{"id": "activity_1", "title": "Aloud", "asks": [Ask(structure=True)], **fields})


def test_a_session_starts_open_custom_and_shows_the_least() -> None:
    s = _session()
    assert (s.phase, s.protocol, s.people) == ("open", "custom", "named")
    assert s.report == Shown(participants="hidden", answers="unattributed")


@pytest.mark.parametrize(("fields", "why"), [
    ({"title": " "}, "needs a title"),
    ({"dates": []}, "at least one date"),
    ({"dates": [date(2026, 1, 6), date(2026, 1, 5)]}, "in order"),
    ({"notes": "a", "notes_file": "b.md"}, "notes or a notes file"),
    ({"participants": [Participant(id="p1", label="Participant 1")]}, "has a name"),
    ({"people": "labelled", "participants": [Participant(id="p1", name="Ana")]}, "writes no name"),
    ({"participants": [Participant(id="p1", name="Ana"), Participant(id="p2", name="ana")]}, "called the same"),
    ({"participants": [Participant(id="p1", name="Ana"), Participant(id="p1", name="Ben")]}, "same ID"),
    ({"people": "labelled", "report": Shown(participants="names")}, "no names to show"),
    ({"people": "labelled", "report": Shown(answers="names")}, "no names to show"),
    ({"consent": Consent(terms="Notes kept."), "report": Shown(participants="names")}, "may not be named"),
    ({"activities": [SessionActivity(id="a", title="One", asks=[Ask(structure=True)]),
                     SessionActivity(id="a", title="Two", asks=[Ask(structure=True)])]}, "same ID"),
])
def test_what_a_session_refuses(fields: dict, why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        _session(**fields)


def test_names_are_shown_where_the_consent_allows() -> None:
    allowed = _session(consent=Consent(terms="Notes kept.", named=True), report=Shown(participants="names"))
    assert allowed.report.participants == "names"
    assert _session(report=Shown(answers="names")).report.answers == "names"  # no consent recorded: the session's call


@pytest.mark.parametrize(("fields", "why"), [
    ({"name": "Ana", "label": "Participant 1"}, "not both"),
    ({}, "not both"),
    ({"label": "Participant 1", "affiliation": "Council"}, "role in plain words"),
    ({"name": "Ana", "role": "a farmer"}, "labelled participant's"),
])
def test_a_participant_is_named_or_labelled(fields: dict, why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        Participant(id="p1", **fields)


@pytest.mark.parametrize(("fields", "why"), [
    ({}, "exactly one"),
    ({"target_id": "node_X"}, "one attribute"),
    ({"attribute": "polarity", "structure": True}, "exactly one"),
    ({"structure": True, "question": "What?"}, "exactly one"),
    ({"question": "  "}, "needs some words"),
])
def test_an_ask_is_one_of_three(fields: dict, why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        Ask(**fields)


def test_an_ask_about_the_model_itself_needs_no_target() -> None:
    assert Ask(attribute="boundary").key == (None, "boundary", False, None)


@pytest.mark.parametrize(("fields", "why"), [
    ({"title": ""}, "needs a title"),
    ({"asks": []}, "asks something"),
    ({"asks": [Ask(structure=True), Ask(structure=True)]}, "each thing once"),
    ({"entry": "open", "revealed_at": "2026-01-05T10:00:00Z"}, "only a private-then-reveal"),
    ({"form": "rating"}, "needs its scale"),
    ({"scale": Scale(low=1, high=5)}, "only a rating"),
    ({"form": "choice"}, "needs its options"),
    ({"options": ["A"]}, "only a choice"),
    ({"form": "choice", "options": ["A", "A"]}, "named once"),
    ({"round": 0}, "greater than or equal to 1"),
])
def test_what_an_activity_refuses(fields: dict, why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        _activity(**fields)


def test_only_an_unrevealed_private_then_reveal_activity_is_hidden() -> None:
    assert _activity(entry="private-then-reveal").hidden
    assert not _activity(entry="private-then-reveal", revealed_at="2026-01-05T10:00:00Z").hidden
    assert not _activity(entry="private").hidden and not _activity().hidden
    with pytest.raises(ValidationError, match="low end is below"):
        Scale(low=5, high=1)


@pytest.mark.parametrize("answer", [
    {"form": "text", "text": " "},
    {"form": "probability", "value": 1.2},
    {"form": "quantiles", "quantiles": [{"p": 0.5, "value": 1}]},
    {"form": "quantiles", "quantiles": [{"p": 0.5, "value": 1}, {"p": 0.1, "value": 2}]},
    {"form": "quantiles", "quantiles": [{"p": 0.1, "value": 3}, {"p": 0.5, "value": 2}]},
    {"form": "quantiles", "quantiles": [{"p": 0, "value": 1}, {"p": 0.5, "value": 2}]},
    {"form": "interval", "value": 5, "low": 6, "high": 9},
    {"form": "signed-link", "from_id": "node_X", "to_id": "node_Y", "polarity": "up"},
    {"form": "link-weight", "from_id": "node_X", "to_id": "node_Y", "weight": 1.5},
    {"form": "number", "value": "many"},
    {"form": "median", "value": 1},
    {"value": 1},
])
def test_an_answer_is_held_to_its_form(answer: dict) -> None:
    with pytest.raises(ValidationError):
        ANSWER.validate_python(answer)


def test_every_form_has_an_answer() -> None:
    held = {
        "text": {"text": "Sleep."}, "number": {"value": 2}, "probability": {"value": 0.2},
        "quantiles": {"quantiles": [{"p": 0.1, "value": 1}, {"p": 0.9, "value": 1}]},
        "interval": {"value": 2, "low": 2, "high": 2}, "rating": {"value": 4}, "choice": {"choice": "A"},
        "signed-link": {"from_id": "node_X", "to_id": "node_Y", "polarity": "+"},
        "link-weight": {"from_id": "node_X", "to_id": "node_Y", "weight": -1},
    }
    assert set(held) == set(ANSWER_FORMS)
    for form, value in held.items():
        assert ANSWER.validate_python({"form": form, **value}).form == form


def test_a_contribution_is_an_entry_closed_three_ways_and_never_edited() -> None:
    said = Contribution(id="contribution_1", session_id="session_1", activity_id="activity_1", author=ADA,
                        structure=True, answer={"form": "text", "text": "More links."})
    assert said.stands and said.participant_id is None and said.round == 1 and said.statement == ""
    assert said.ask_key == Ask(structure=True).key
    assert Contribution.OUTCOMES == ("withdrawn", "excluded", "superseded")
    with pytest.raises(ValidationError, match="closed as one of"):
        Contribution.model_validate({**said.model_dump(), "closed": {"outcome": "removed", "author": ADA.model_dump()}})
    assert "contribution" in [k.name for k in ENTRY_KINDS]
    assert {verb for kind, verb in VERBS_NOT_FOR if kind == "contribution"} == {"add", "edit", "remove"}
