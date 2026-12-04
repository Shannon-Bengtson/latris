"""A test of the model: a recorded expectation with a criterion that holds or doesn't, and its runs.

A test says what to do to the model (``setup``), what to read (``observe``) and what must be true of it
(``criterion``). It is a thing like any other: it carries the provenance fields (where it came from,
whether a person has confirmed it, why it is what it is), and entries can be about it
(``schema/targets.py``). Running one records a :class:`ModelTestRun`: the outcome, what was measured, and
the fingerprint of the model it ran on, so a test whose model has changed since reads as not run.

The kinds of test and how each runs live in ``operations/test_kinds/``; this module is the shape they
share. Design: ``docs/engineering/MODEL_TESTING.md``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, Provenanced, now_utc

# What a run found. A test that has never run, or not since what it reads changed, is "not-run": that is
# worked out (``operations/model_tests.state``), never stored.
TestOutcome = Literal["passed", "failed", "inconclusive"]
TestState = Literal["passed", "failed", "waived", "inconclusive", "not-run"]
TEST_STATES: tuple[str, ...] = ("passed", "failed", "waived", "inconclusive", "not-run")

Expectation = Literal["increases", "decreases", "unchanged"]


class Change(SchemaModel):
    """One input moved for the test: set ``to`` a value (or a state's name), or moved ``by`` an amount
    relative to the model's own value ("+20%", "-5")."""

    target_id: str
    cell: str | None = None  # which of the factor's parameters, when it holds several
    to: float | str | None = None
    by: str | None = None
    mode: Literal["observe", "set"] | None = None  # a state: seen (evidence) or made so (an intervention)

    @model_validator(mode="after")
    def _one_of(self) -> Change:
        if (self.to is None) == (self.by is None):
            raise ValueError("a change sets an input `to` a value or moves it `by` an amount: give one of them")
        return self


class Setup(SchemaModel):
    """What to do to the model before reading it. Nothing: the model as it stands."""

    changes: list[Change] = Field(default_factory=list)


class Observation(SchemaModel):
    """What the test reads: one output of the model, as one number."""

    target_id: str
    cell: str | None = None  # which of the factor's results, when it has several
    metric: str | None = None  # what number of a time series: final, peak, mean, at:T…
    state: str | None = None  # which state's probability, when the output is a distribution


class Criterion(SchemaModel):
    """What must be true of what was read. Which fields a kind of test uses is the kind's to say."""

    expect: Expectation | None = None  # how the output moves when the inputs change
    min: float | None = None  # bounds on the output, in the model's own units
    max: float | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Criterion:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"the lower bound ({self.min:g}) is above the upper bound ({self.max:g})")
        return self


class Retirement(SchemaModel):
    """A test taken off the active list. It stays on the record with its runs."""

    rationale: str
    author: HumanActor
    at: datetime = Field(default_factory=now_utc)


class ModelTest(Provenanced):
    """One test. ``rationale`` (a provenance field) is why the model must behave this way."""

    id: str
    model_type: str
    kind: str  # one of the kinds in ``operations/test_kinds``
    statement: str
    setup: Setup = Field(default_factory=Setup)
    observe: Observation
    criterion: Criterion
    author: HumanActor
    agent: str | None = None  # the AI that wrote it, when one did
    at: datetime = Field(default_factory=now_utc)
    retired: Retirement | None = None


class ModelTestRegister(SchemaModel):
    tests: list[ModelTest] = Field(default_factory=list)


class ModelTestRun(SchemaModel):
    """One run of one test. Never edited and never removed: a failure stays on the record."""

    id: str
    test_id: str
    outcome: TestOutcome
    measured: float | None = None  # what was read, in the model's own units
    baseline: float | None = None  # the same output before the changes, when the test compares the two
    units: str | None = None
    detail: str = ""  # the outcome in a sentence: what was read against what was required
    # What the test asked when it ran (a hash of its kind, setup, observation and criterion), and the model
    # it ran on (``analysis_results.fingerprint``): the run stands while both are as they were.
    definition: str
    model_fingerprint: str
    commit: str | None = None  # the commit the model was at
    uncommitted_changes: bool = False
    latris_version: str = ""
    author: HumanActor
    agent: str | None = None
    at: datetime = Field(default_factory=now_utc)


__all__ = [
    "TEST_STATES",
    "Change",
    "Criterion",
    "Expectation",
    "ModelTest",
    "ModelTestRegister",
    "ModelTestRun",
    "Observation",
    "Retirement",
    "Setup",
    "TestOutcome",
    "TestState",
]
