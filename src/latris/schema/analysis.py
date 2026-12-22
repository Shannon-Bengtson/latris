"""Analysis run schemas.

Append-only log of algorithm executions (structure learning, parameter
estimation, validation, etc.) — distinct from ``AIInteraction`` (LLM calls).
See ``docs/engineering/SCHEMA_NOTES.md → "First-class data and analysis objects"`` for the full design rationale.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, Provenanced, ProvenanceOrigin
from latris.schema.fingerprint import Fingerprint


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


class AnalysisRun(Provenanced):
    """Record of a single algorithm execution against the project: a result.

    It carries the provenance fields like everything else. A result computed here is ``computed`` and
    points at nothing: the run is itself the activity, and records what it read. One computed elsewhere
    and recorded here is ``imported``. ``checked`` says a person has looked at the numbers and accepts
    them; a run that replaces an older one starts unchecked. ``rationale`` is why it was run.
    Design: docs/engineering/PROVENANCE.md → "Results"."""

    id: str
    origin: ProvenanceOrigin = "computed"
    author: HumanActor
    purpose: Literal[
        "structure-learning",
        "parameter-estimation",
        "validation",
        "sensitivity-analysis",
        "inference",
        "calibration",
        "simulation",
        "other",
    ]
    algorithm: str
    library_version: str
    hyperparameters: dict = Field(default_factory=dict)
    seed: int | None = None
    input_dataset_ids: list[str] = Field(default_factory=list)  # dataset IDs, or recipe outputs' references
    # What each input was when the run read it: its reference → its fingerprint (a dataset's bytes, a
    # recipe output's table). The result is out of date once an input's current fingerprint differs.
    input_fingerprints: dict[str, Fingerprint] = Field(default_factory=dict)
    input_model_commit: str = ""
    target_view: str | None = None
    output_summary: str = ""
    output_artifacts: list[str] = Field(default_factory=list)
    metrics: dict = Field(default_factory=dict)
    affected_target_ids: list[str] = Field(default_factory=list)
    duration_seconds: float | None = None
    # What kind of result the artifact holds ("sd-simulation", "bn-query", ...),
    # which runs count as "the same analysis" (the report shows the latest of
    # each), and a fingerprint of the model the run used (to spot stale results).
    result_kind: str = ""
    analysis_key: str = ""
    model_fingerprint: str = ""


class ReportSelection(_Base):
    """Which recorded results the reports leave out (``analysis/report.yaml``)."""

    hidden: list[str] = Field(default_factory=list)
