"""Interpretation schemas — persistent storage for the Interpret phase.

The Interpret phase bridges Model (analysis results) and Communicate
(report assembly).  Each InterpretSection pairs template-generated claims
(deterministic, from findings/analysis) with AI-generated prose
(editable by the user).

Ten section types span two audiences:

- **Technical** (for the modeller): structural_summary, key_findings,
  sensitivity, assumptions_limitations, evidence_gaps, evidence_coverage
- **Stakeholder** (flows to report): answer_to_question, implications,
  confidence_assessment, open_questions
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, now_utc

InterpretSectionId = Literal[
    "structural_summary",
    "key_findings",
    "sensitivity",
    "assumptions_limitations",
    "evidence_gaps",
    "evidence_coverage",
    "answer_to_question",
    "implications",
    "confidence_assessment",
    "open_questions",
]

INTERPRET_SECTION_IDS: tuple[InterpretSectionId, ...] = (
    "structural_summary",
    "key_findings",
    "sensitivity",
    "assumptions_limitations",
    "evidence_gaps",
    "evidence_coverage",
    "answer_to_question",
    "implications",
    "confidence_assessment",
    "open_questions",
)

InterpretSectionGenerationState = Literal[
    "empty",
    "claims_only",
    "generated",
    "edited",
]

InterpretTextSource = Literal["ai", "human-edit"]


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


class InterpretTextVersion(_Base):
    """A single version of the prose text for an interpretation section.

    Creation timestamp derives from ``version_id`` via ``id_timestamp``.

    A version that brings back an earlier one (``latris interpret restore-prose``) is a new version, so
    nothing is lost: it keeps the earlier one's text and source (who wrote the words), and says which version
    it restores and who restored it.
    """

    version_id: str
    text: str
    source: InterpretTextSource
    model_commit: str = ""
    restored_from: str | None = None  # the version_id of the earlier version this one brings back
    restored_by: HumanActor | None = None  # the person who brought it back


class InterpretSection(_Base):
    """A single interpretation section combining claims and prose."""

    id: str
    section_type: InterpretSectionId
    model_type: str

    # Template-generated claims (current state from analysis/findings)
    claims: list[str] = Field(default_factory=list)

    # Claims that were active when prose was last written (staleness check)
    claims_at_generation: list[str] = Field(default_factory=list)

    # Editable prose (AI-generated, then human-edited)
    prose: str = ""
    prose_versions: list[InterpretTextVersion] = Field(default_factory=list)

    # Content-derivation state (renamed from `status` — the word is
    # reserved for the unified Maturity ladder; see
    # docs/engineering/SCHEMA_NOTES.md → "The ladder").
    generation_state: InterpretSectionGenerationState = "empty"
    model_commit: str = ""

    # Staleness signal — the moment prose was last regenerated. Creation
    # is derived from ``id`` via ``id_timestamp``.
    updated_at: datetime = Field(default_factory=now_utc)

    def is_stale(self, current_claims: list[str] | None = None) -> bool:
        """The prose was written against claims that have since changed.

        Compares with ``current_claims`` when given (freshly extracted),
        else with the stored ``claims`` (as of the last refresh). Prose
        written when the model gave no claims is stale once it gives some.
        """
        if not self.prose.strip():
            return False
        current = self.claims if current_claims is None else current_claims
        return list(current) != list(self.claims_at_generation)


class InterpretationStore(_Base):
    """Top-level container persisted to interpretation.yaml."""

    sections: list[InterpretSection] = Field(default_factory=list)
