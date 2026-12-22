from __future__ import annotations

from typing import ClassVar

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.thresholds import DecisionThreshold

SCHEMA_VERSION = 8
# The scale of probability words a project uses when it has chosen none (``operations/reader.py`` holds the
# scales; its ``DEFAULT_SCALE`` is this).
DEFAULT_PROBABILITY_SCALE = "icd203"


class ProjectFoundation(SchemaModel):
    """Anchors the project with a modelling question.

    The modelling question drives AI behaviour and default report packs
    downstream. Creation and last-update timestamps are read from git
    history (first commit, HEAD commit) rather than persisted here.
    """

    name: str = ""
    statement: str
    background: str = ""
    boundary: str = ""
    exclusions: str = ""
    predictions: str = ""
    # Scope contract — optional prose that sharpens AI structural output by
    # pinning down what the model should span, at what resolution, and for whom.
    coverage_dimensions: str = ""  # themes/subsystems the model must span
    granularity_level: str = ""  # intended resolution / abstraction level
    audience: str = ""  # who the model is for
    selected_model_types: list[str] = Field(default_factory=list)
    # The numbers the decision turns on (``schema/thresholds.py``); none for a project that records none.
    decision_thresholds: list[DecisionThreshold] = Field(default_factory=list)
    # The published scale of probability words every reader-facing probability in the project is worded on,
    # by its id in ``operations/reader.SCALES``: one per project, never mixed. The operations that set it
    # refuse an id the registry doesn't hold.
    probability_scale: str = DEFAULT_PROBABILITY_SCALE

    # Left out of ``project.yaml`` while empty (``repo/yaml_io.dump_model``): a project that records no
    # threshold is written exactly as before the field existed, so an earlier Latris still opens it.
    OMIT_WHEN_EMPTY: ClassVar[tuple[str, ...]] = ("decision_thresholds",)
    # Left out while it holds its default, for the same reason: a project that chose no scale is written as
    # before the field existed.
    OMIT_WHEN_DEFAULT: ClassVar[tuple[str, ...]] = ("probability_scale",)
    schema_version: int = SCHEMA_VERSION
