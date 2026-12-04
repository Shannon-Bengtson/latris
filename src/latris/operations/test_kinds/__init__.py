"""The kinds of test, each a plugin: where it sits in the Test stage, which model types can have one,
what its criterion must say, and how it runs.

A kind never branches on a model type's name: it says what it needs of one (a forward calculation, say)
and reads that from the type's ``Formalism``. ``operations/model_tests.py`` keeps the register and its
rules and calls a kind only through this registry. Design: ``docs/engineering/MODEL_TESTING.md``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import ModelTest, TestOutcome
from latris.schema.workflow import require_step


@dataclass(frozen=True)
class Measured:
    """What one run of a test found."""

    outcome: TestOutcome
    detail: str  # the outcome in a sentence: what was read against what was required
    measured: float | None = None
    baseline: float | None = None
    units: str | None = None
    contaminated: bool = False  # held-out rows the model was fitted to outside the test


@dataclass(frozen=True)
class Kind:
    """One kind of test."""

    name: str  # "direction"
    step: str  # its step of the Test stage (``schema/workflow.py``)
    title: str  # for a reader: "Direction"
    holds: str  # what its criterion says, in a line
    # model type → why it can't have one of these (None: it can)
    unable: Callable[[str], str | None]
    # Refuse a test this kind can't run as written (ValueError, in words a person can act on).
    prepare: Callable[[ModelTest, ProjectPaths], None]
    run: Callable[[ModelTest, ProjectPaths], Measured]
    # The setup and the criterion as a reader is shown them: ("Contact rate +20%", "Infected (peak) increases").
    # (test, each thing's name by its ID) → no model is loaded to say what a test is.
    words: Callable[[ModelTest, dict[str, str]], tuple[str, str]]
    # Latris adds one itself for every model type that can have it: the check needs no criterion from a
    # person. Nobody writes one by hand.
    automatic: bool = False
    # Its criterion is a result from a source: a test of this kind names the reference that reports it.
    cites: bool = False
    # It reads the model's structure, not an output of a run: its test names factors and says what the
    # structure implies of them (``add_test(independence=…)``).
    structural: bool = False
    # Nobody writes one: where it comes from instead, as a refusal says it ("it comes with a model started
    # from the library").
    comes_with: str | None = None
    # What a run of it read besides the model, as text: a change to it makes the run one of an earlier
    # state (the recorded results a ``reproduces`` test re-ran).
    also_reads: Callable[[ModelTest, ProjectPaths], str] | None = None

    def __post_init__(self) -> None:
        require_step(self.step, "test")


_KINDS: dict[str, Kind] = {}


def register(kind: Kind) -> Kind:
    if kind.name in _KINDS and _KINDS[kind.name] != kind:
        raise ValueError(f"test kind {kind.name!r} is already registered")
    _KINDS[kind.name] = kind
    return kind


def _load() -> None:
    from latris.operations.test_kinds import (  # noqa: F401 — register their kinds
        behaviour,
        comparison,
        data,
        independence,
        library,
        refutation,
        verification,
    )


def kinds() -> list[Kind]:
    """Every kind of test, in the order of the stage's steps."""
    from latris.schema.workflow import step_ids

    _load()
    order = {s: i for i, s in enumerate(step_ids("test"))}
    return sorted(_KINDS.values(), key=lambda k: order[k.step])


def kind(name: str) -> Kind:
    _load()
    found = _KINDS.get((name or "").strip().lower())
    if found is None:
        raise ValueError(f"unknown kind of test {name!r}; the kinds are: {', '.join(k.name for k in kinds())}")
    return found


__all__ = ["Kind", "Measured", "kind", "kinds", "register"]
