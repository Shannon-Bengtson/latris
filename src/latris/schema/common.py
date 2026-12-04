from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator

from latris.schema._base import SchemaModel


def now_utc() -> datetime:
    """Current UTC time with tzinfo set. ISO-8601 on serialisation."""
    return datetime.now(UTC)


# -- Provenance axes (M11) --------------------------------------------------

ProvenanceOrigin = Literal[
    "human-direct",
    "human-elicited",
    "ai-proposed",
    "data-derived",
    "imported",
    "mixed",
    "computed",  # worked out from the model by Latris: a result, a question Latris raised
]

DEFAULT_ORIGIN_ENV = "LATRIS_DEFAULT_ORIGIN"


@dataclass(frozen=True)
class Producing:
    """What is producing the things being written now: its origin, the record of it (an AI call, a
    run) and the agent that did the work."""

    origin: ProvenanceOrigin
    source_id: str | None
    agent: str | None = None


_PRODUCING: ContextVar[Producing | None] = ContextVar("latris_producing", default=None)


@contextmanager
def produced_by(
    source_id: str, *, origin: ProvenanceOrigin = "ai-proposed", agent: str | None = None
) -> Iterator[None]:
    """Everything created inside came from the record ``source_id``: it is stamped with that origin and
    points at that record, whoever's session it is. How an applied AI proposal says which call made it."""
    token = _PRODUCING.set(Producing(origin=origin, source_id=source_id, agent=agent))
    try:
        yield
    finally:
        _PRODUCING.reset(token)


@contextmanager
def stamped_as(origin: ProvenanceOrigin | None) -> Iterator[None]:
    """Everything created inside has this origin, as the model it is brought in from says. None changes
    nothing. Whatever record is producing the work (``produced_by``) is still what it points at."""
    if origin is None:
        yield
        return
    now = _PRODUCING.get()
    token = _PRODUCING.set(Producing(origin=origin, source_id=now.source_id if now else None,
                                     agent=now.agent if now else None))
    try:
        yield
    finally:
        _PRODUCING.reset(token)


def producing() -> Producing | None:
    """What is producing the things being written now, when something other than the session is."""
    return _PRODUCING.get()


def default_source_id() -> str | None:
    """The record to point a thing created now at, when one is producing it (``produced_by``)."""
    now = _PRODUCING.get()
    return now.source_id if now else None


def default_provenance() -> dict:
    """The ``origin`` and ``source_id`` to stamp on a thing created without them."""
    return {"origin": default_origin(), "source_id": default_source_id()}


def default_origin() -> ProvenanceOrigin:
    """Origin to stamp on things created without an explicit one.

    ``human-direct`` unless ``LATRIS_DEFAULT_ORIGIN`` says otherwise — an AI
    agent driving the CLI sets it to ``ai-proposed`` so what it creates isn't
    recorded as a person's work — or unless a record is producing what is
    written (``produced_by``: an applied AI proposal). Applied by the
    operations that *create* nodes, links, attribute values, evidence and
    findings — never at load time, so existing files keep the origin they
    were saved with.
    """
    import os
    from typing import get_args

    now = _PRODUCING.get()
    if now is not None:
        return now.origin
    value = os.environ.get(DEFAULT_ORIGIN_ENV, "").strip()
    if not value:
        return "human-direct"
    if value not in get_args(ProvenanceOrigin):
        raise ValueError(f"{DEFAULT_ORIGIN_ENV}={value!r} isn't a provenance origin: {get_args(ProvenanceOrigin)}")
    return value  # type: ignore[return-value]



# -- AI interrogation Phase 1 audit axes (Evidence only) ----------------
# A single "verified" badge can't carry the four orthogonal questions a
# reviewer needs to answer about an evidence link. The four axes below
# split the concern: who proposed it (verified_by), what they actually
# saw (SourceAccess), whether the source backs the specific claim
# (SupportVerdict), and where exactly (quote + QuoteLocation). See
# docs/engineering/AI_LAYER.md.

SourceAccess = Literal[
    "title_only",  # proposer saw only title + bibkey
    "abstract",  # proposer saw an abstract or short snapshot
    "full_text_chunk",  # proposer saw a top-k chunk from full text
    "full_text",  # proposer saw the full document
]

SupportVerdict = Literal[
    "unverified",  # no claim-level verification has been performed
    "supports",  # source supports the specific claim (verbatim quote)
    "contradicts",  # source contradicts the claim
    "orthogonal",  # source is on-topic but doesn't address the claim
    "insufficient_extract",  # extract is too narrow to decide
]


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


class HumanActor(_Base):
    kind: Literal["human"] = "human"
    name: str
    email: str | None = None


class AIActor(_Base):
    kind: Literal["ai"] = "ai"
    model_id: str  # e.g. "claude-opus-4-6", "gpt-4o"


class ExpertActor(_Base):
    """Domain expert participating in structured elicitation."""

    kind: Literal["expert"] = "expert"
    name: str
    email: str | None = None
    credentials: str | None = None
    affiliation: str | None = None
    calibration_score: float | None = None


Actor = Annotated[HumanActor | AIActor | ExpertActor, Field(discriminator="kind")]


class Check(_Base):
    """A person's confirmation that a thing is right as recorded: the second rung of the ladder
    (proposed, checked, signed off). Only a person checks; changing the thing clears it.
    Design: docs/engineering/PROVENANCE.md → "One ladder"."""

    author: HumanActor
    at: datetime = Field(default_factory=now_utc)
    # The model it was made in, when it came here with an import (a library model, a share link, a spec
    # exported from another project): "Asia (library)". None for a check made in this project.
    given_in: str | None = None


class Provenanced(_Base):
    """The provenance fields, the same on every thing and every entry: where it came from, what
    produced it, whether a person has checked it, and why it is what it is.
    Design: docs/engineering/PROVENANCE.md → "Provenance fields"."""

    origin: ProvenanceOrigin = "human-direct"
    source_id: str | None = None  # the record of what produced it: an AI call, a run, a session
    checked: Check | None = None
    rationale: str = ""

    @field_validator("rationale", mode="before")
    @classmethod
    def _no_rationale_is_empty(cls, value: object) -> object:
        return "" if value is None else value


PROVENANCE_FIELDS = frozenset(Provenanced.model_fields)  # for a dump of what a thing is, without its provenance


class QuoteLocation(_Base):
    """Pointer to a verbatim span in a source document.

    Populated by Phase 4's source-verification flow; defined here so
    Phase 1's Evidence schema is forward-compatible without
    further migration. `chunk_hash` identifies a stable extract; `page`
    and `offset` locate the span within it.
    """

    chunk_hash: str
    page: int | None = None
    offset: int | None = None
