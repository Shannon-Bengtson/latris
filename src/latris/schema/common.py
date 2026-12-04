from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field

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


def default_origin() -> ProvenanceOrigin:
    """Origin to stamp on things created without an explicit one.

    ``human-direct`` unless ``LATRIS_DEFAULT_ORIGIN`` says otherwise — an AI
    agent driving the CLI sets it to ``ai-proposed`` so what it creates isn't
    recorded as a person's work. Applied by the operations that *create*
    nodes, links, attribute values, evidence and findings — never at load
    time, so existing files keep the origin they were saved with.
    """
    import os
    from typing import get_args

    value = os.environ.get(DEFAULT_ORIGIN_ENV, "").strip()
    if not value:
        return "human-direct"
    if value not in get_args(ProvenanceOrigin):
        raise ValueError(f"{DEFAULT_ORIGIN_ENV}={value!r} isn't a provenance origin: {get_args(ProvenanceOrigin)}")
    return value  # type: ignore[return-value]



# -- AI interrogation Phase 1 audit axes (EvidenceLink only) ----------------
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


class Provenanced(_Base):
    """The provenance fields, the same on every thing and every entry: where it came from, what
    produced it, whether a person has checked it, and why it is what it is.
    Design: docs/engineering/PROVENANCE.md → "Provenance fields"."""

    origin: ProvenanceOrigin = "human-direct"
    source_id: str | None = None  # the record of what produced it: an AI call, a run, a session
    checked: Check | None = None
    rationale: str = ""


class Informants(_Base):
    """Who did what to an attribute. Every role is a list of actors."""

    proposed_by: list[HumanActor | AIActor | ExpertActor] = Field(default_factory=list)
    extended_by: list[HumanActor | AIActor | ExpertActor] = Field(default_factory=list)
    contested_by: list[HumanActor | AIActor | ExpertActor] = Field(default_factory=list)
    approved_by: list[HumanActor | AIActor | ExpertActor] = Field(default_factory=list)


class QuoteLocation(_Base):
    """Pointer to a verbatim span in a source document.

    Populated by Phase 4's source-verification flow; defined here so
    Phase 1's EvidenceLink schema is forward-compatible without
    further migration. `chunk_hash` identifies a stable extract; `page`
    and `offset` locate the span within it.
    """

    chunk_hash: str
    page: int | None = None
    offset: int | None = None
