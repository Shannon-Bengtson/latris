"""What produced a thing: the records a ``source_id`` points at, and the one shape they are read in.

A thing's ``origin`` says how it came to be; its ``source_id`` points at the record of what
produced it: an AI call, an analysis run, an elicitation or working session, a person's answer at
a checkpoint. Each kind of record keeps its own file and its own fields (a call its prompt and
cost, a run its seed and settings, a session its attendees). This module registers the kinds, says
which origins may point at each, and gives the shape a surface shows any of them in: who, when,
with what. ``operations/origins.py`` finds one.

A new kind of record is one entry here and one reader there; ``check integrity`` reads its table of
which origin may point at which from this registry. Design: docs/engineering/PROVENANCE.md →
"One shape for what a thing came from".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import get_args

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, ProvenanceOrigin
from latris.schema.ids import IDKind


class OriginRecord(SchemaModel):
    """What produced a thing, in the shape every kind of record is shown in. Read from the stored
    record (``operations/origins.py``); never stored itself."""

    id: str
    kind: IDKind  # the kind of record, which is also the kind of its ID
    words: str  # the kind for a reader: "an AI call"
    author: HumanActor | None = None  # the responsible person, when the record names one
    agent: str | None = None  # the AI model or agent that did the work, when one did
    at: datetime | None = None
    read: list[str] = Field(default_factory=list)  # what it read: datasets, things in the model, a model commit
    summary: str = ""


@dataclass(frozen=True)
class OriginKind:
    """One kind of record a ``source_id`` can point at."""

    id_kind: IDKind
    words: str  # for a reader: "an AI call"
    origins: tuple[ProvenanceOrigin, ...]  # the origins whose ``source_id`` may point at one


ORIGIN_KINDS: tuple[OriginKind, ...] = (
    OriginKind("interaction", "an AI call", ("ai-proposed",)),
    # A value fitted to data, and a result worked out from the model, both come from a run.
    OriginKind("analysis-run", "an analysis run", ("data-derived", "computed")),
    OriginKind("elicitation", "an elicitation session", ("human-elicited",)),
    OriginKind("session", "a working session", ("human-elicited",)),
    OriginKind("person-input", "a person's answer at a checkpoint", ("human-direct",)),
    OriginKind("review-session", "a review session", ("human-direct",)),
    # The record of a model brought in. No origin points at it: what came with an import keeps the
    # origin and the pointer it had where it was made.
    OriginKind("import", "a model brought in", ()),
)

_BY_ID_KIND: dict[str, OriginKind] = {k.id_kind: k for k in ORIGIN_KINDS}

# Origins whose ``source_id`` follows another rule than "one of the kinds registered for it".
ANY_KIND: tuple[ProvenanceOrigin, ...] = ("mixed",)  # several things produced it: any registered record
NOT_HERE: tuple[ProvenanceOrigin, ...] = ("imported",)  # the source project's pointer: it needn't resolve here


def origin_kind(id_kind: str) -> OriginKind | None:
    """The registered kind of record with this kind of ID, or None."""
    return _BY_ID_KIND.get(id_kind)


def kind_of_source(source_id: str) -> OriginKind | None:
    """The kind of record a well-formed ``source_id`` names, or None if it names no registered kind."""
    return origin_kind(source_id.partition("_")[0])


def kinds_for(origin: str) -> tuple[OriginKind, ...]:
    """The kinds of record a thing with this origin may point at."""
    if origin in ANY_KIND:
        return ORIGIN_KINDS
    return tuple(k for k in ORIGIN_KINDS if origin in k.origins)


ALL_ORIGINS: tuple[ProvenanceOrigin, ...] = get_args(ProvenanceOrigin)

ORIGIN_WORDS: dict[ProvenanceOrigin, str] = {
    "human-direct": "written by a person",
    "human-elicited": "elicited",
    "ai-proposed": "proposed by an AI",
    "data-derived": "from data",
    "imported": "imported",
    "mixed": "from several origins",
    "computed": "computed",
}
"""Each origin for a reader: the same words in the report, the command line and the app."""
