"""What a gate is made of: its light, and the items left before the model moves on."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import ConfigDict, with_config

# Where each item is put right, for a surface to take the reader there: the question (Frame), the links'
# sources, the source library, the findings, the interpretation, the recorded results, the tests, a model
# type's own structure, the choice of model types (approach), or the files.
Area = Literal[
    "frame", "links", "sources", "findings", "interpretation", "results", "tests", "model", "approach", "files",
]
Light = Literal["red", "yellow", "green"]


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class GateItem:
    """One thing left before the model moves on: what, how to fix it, and where it is.

    An item that ``blocks`` turns its gate red: the stage after it refuses (prose generation refuses while
    the gate into Interpret has one). Any other item leaves the gate yellow: worth doing, never refused.
    """

    # no_question | too_few_factors | unconnected | not_linked | model_incomplete | no_model_type
    # | nothing_recorded | no_tests | failed_tests | inconclusive_tests | stale_tests | missing_variables
    # | no_structural_summary | unsourced_links | unchecked_citations | unread_sources | unfound_quotes
    # | short_quotes | high_confidence_on_web | sources_without_year_or_author
    # | unapproved_findings | findings_about_removed | missing_prose | stale_prose | contradictions
    # | stale_results | exploratory_results | missing_rationale | integrity | blocked
    # | unsourced_thresholds
    kind: str
    message: str
    fix: str = ""  # what to do, in plain words
    command: str = ""  # how, from the command line
    area: Area = "model"
    count: int = 1
    examples: list[str] = field(default_factory=list)
    target_ids: list[str] = field(default_factory=list)  # the factors and links concerned, every one
    model_type: str | None = None  # the type whose item it is
    bibkeys: list[str] = field(default_factory=list)  # the sources concerned, every one
    blocks: bool = False


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class Gate:
    """Can the model move from ``from_stage`` to ``to_stage``? Green: nothing left. Yellow: items left, none
    blocking. Red: a blocking item, or an earlier gate is red."""

    from_stage: str
    to_stage: str
    light: Light
    summary: str
    items: list[GateItem] = field(default_factory=list)
    model_types: list[str] = field(default_factory=list)  # the model types it read
    ready: bool = False  # nothing left (worked out from the items)

    def __post_init__(self) -> None:
        self.ready = not self.items


def light_of(items: list[GateItem]) -> Light:
    if any(i.blocks for i in items):
        return "red"
    return "yellow" if items else "green"
