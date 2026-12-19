"""A decision threshold: the number a decision turns on.

"Stock above 30 kt at year 10", "failure below 1 in 10,000 a year", "cost under 2 million": the line a
result is read against. It is about one factor, says which side of the value is meant, and may name a
time. It is a thing like any other: it carries the provenance fields (where it came from, whether a
person has checked it) and entries can be about it (``schema/targets.py``), so the source of the number,
an assumption behind it or the decision that set it are evidence, an assumption and a decision about
the threshold, never fields of its own.

Thresholds are stored with the project (``ProjectFoundation.decision_thresholds``). Design:
``docs/engineering/SCHEMA_NOTES.md`` → "Decision thresholds".
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from latris.schema.common import HumanActor, Provenanced, now_utc

ThresholdDirection = Literal["above", "below"]


class DecisionThreshold(Provenanced):
    """One threshold: the factor it is about must be ``direction`` ``value`` (in ``units``), at ``time``
    on the model's clock when one is given."""

    id: str
    factor_id: str
    direction: ThresholdDirection
    value: float
    units: str = ""  # as the person wrote them; empty: the factor's own, or a pure number
    time: float | None = None  # when the value is read, on the model's clock; None: no time is named
    description: str = ""  # what the threshold is, in the person's words
    author: HumanActor
    agent: str | None = None  # the AI that wrote it, when one did
    at: datetime = Field(default_factory=now_utc)

    @field_validator("value", "time")
    @classmethod
    def _a_number(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("a threshold is a finite number")
        return value
