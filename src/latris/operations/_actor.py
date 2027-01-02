"""Shared actor resolution for operations that record human provenance.

Most operations stamp the responsible human by reading the git identity:
the person the request running now is from, when the server was told
(:mod:`latris.caller`), and the configured identity otherwise. This is the
single home for that ``ensure_identity`` → ``HumanActor`` step, replacing
the per-module ``_author`` copies.

Note: ``analysis_runs`` and ``datasets`` deliberately use different identity
sources (``get_effective_identity`` / ``head_author``); they do not use this.
``get_effective_identity`` answers with a request's person first, as
``ensure_identity`` does.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from latris.operations.commit import FOR_PERSON_ENV, RECORDED_BY_AGENT_ENV
from latris.repo import git
from latris.schema import Check, Closure, HumanActor
from latris.schema.common import default_origin, default_provenance, producing

# The person responsible for what is being written now, when it arrives with an import and says who that is.
_WRITTEN_BY: ContextVar[str | None] = ContextVar("latris_written_by", default=None)


@contextmanager
def written_by_person(name: str | None) -> Iterator[None]:
    """Inside, what is written names this person as responsible for it: the one the model it is brought
    in from names. None changes nothing."""
    token = _WRITTEN_BY.set(name)
    try:
        yield
    finally:
        _WRITTEN_BY.reset(token)


def author(root: Path) -> HumanActor:
    """The responsible human: the person an import says wrote it, else the person the request running now
    is from, else the configured git identity (``git.ensure_identity`` answers with the last two)."""
    carried = _WRITTEN_BY.get()
    if carried:
        return HumanActor(name=carried)
    name, email = git.ensure_identity(root)
    return HumanActor(name=name, email=email)


def agent() -> str | None:
    """The AI doing the writing: the model whose proposal is being applied, or the agent driving this
    session; None for a person."""
    now = producing()
    if now is not None and now.agent:
        return now.agent
    return os.environ.get(RECORDED_BY_AGENT_ENV, "").strip() or None


def written_by(root: Path) -> dict:
    """Who is writing an entry now, as the fields it stores: the responsible person, where the entry
    comes from (a person, or an AI's proposal) and the agent that wrote it when one did."""
    return {"author": author(root), **default_provenance(), "agent": agent()}


def closure(root: Path, outcome: str, rationale: str | None = None) -> Closure:
    """An entry closed now, by the configured person: the outcome and the reason."""
    return Closure(outcome=outcome, rationale=(rationale or "").strip(), author=author(root))


# The check that came with what is being written now, when it arrives with an import: a check made in the
# model it was taken from, by the person and on the date it says there. See ``carry``.
_CARRIED: ContextVar[Check | None] = ContextVar("latris_carried_check", default=None)


def carry(carried: Check | None) -> None:
    """The next thing written as checked was checked elsewhere: it keeps that check (its person, its date,
    the model it was made in) instead of getting one made now. None ends it. An import sets this before
    each thing it writes (``formalisms.spec_checked``) and clears it when it is done (``carrying``)."""
    _CARRIED.set(carried)


@contextmanager
def carrying(carried: Check | None = None) -> Iterator[None]:
    """Inside, checks set with ``carry`` are kept; on the way out nothing is carried any more."""
    token = _CARRIED.set(carried)
    try:
        yield
    finally:
        _CARRIED.reset(token)


def check(root: Path, checked: bool = True) -> Check | None:
    """The check a person makes now (``checked``), or none: what a thing's ``checked`` field holds.

    Only a person checks: the check names the configured identity, and a session an AI agent drives
    (``LATRIS_DEFAULT_ORIGIN`` set to anything but a person's own work) is refused one, unless the
    agent is recording what the person told it (``--confirmed-by-person``; the commit then says so).
    Design: docs/engineering/PROVENANCE.md → "One ladder"."""
    if not checked:
        return None
    carried = _CARRIED.get()
    if carried is not None:
        return carried  # made by a person, elsewhere: kept as it is, whoever brings it in
    if default_origin() != "human-direct" and os.environ.get(FOR_PERSON_ENV) != "1":
        raise ValueError(
            "only a person can mark something checked, and this session is driven by an AI agent: "
            "leave it for the person to check"
        )
    return Check(author=author(root))


def require_person(action: str) -> None:
    """Refuse an act that is a person's judgement when an AI agent drives the session, unless the agent
    is recording what the person told it (``--confirmed-by-person``; the commit then says so)."""
    if default_origin() != "human-direct" and os.environ.get(FOR_PERSON_ENV) != "1":
        raise ValueError(
            f"{action} is a person's call, and this session is driven by an AI agent. If the person asked "
            "you to record it, say so (--confirmed-by-person on the command line); otherwise leave it for them."
        )


def with_check(root: Path, changed: dict) -> dict:
    """The fields an edit writes, with ``checked`` as it should be stored: the check made now when the caller
    says a person has checked it, and none otherwise. Changing a thing clears its check, so an edit that
    doesn't say so leaves it unchecked."""
    return {**changed, "checked": check(root, changed.get("checked") is True)}
