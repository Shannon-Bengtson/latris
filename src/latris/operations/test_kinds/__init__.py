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
from latris.schema.model_tests import SERIES_POINTS, ModelTest, RunSeries, TestOutcome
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
    # The time series ``measured`` was read from and the one ``baseline`` was, already thinned (:func:`thin`):
    # given by the kinds that read one output, when it runs over time.
    series: RunSeries | None = None
    baseline_series: RunSeries | None = None


def thin(times: list[float], values: list[float], *, metric: str | None = None,
         most: int = SERIES_POINTS) -> RunSeries:
    """The series as a run keeps it: at most ``most`` points, taken evenly along it.

    The first and last points are always kept, and so are the highest and the lowest and, for a number read
    ``at:T``, the two points T lies between: a run's final value, peak, time of peak, minimum and value at a
    time are then the same read from what is kept as from the whole. A mean or a total is of every point of
    the run, and no selection of points gives it again: for a test read with one, a thinned series is the
    shape of the run only, and the number judged is the run's ``measured`` (the founder's decision, #564)."""
    n = len(values)
    if n <= most:
        return RunSeries(times=list(times), values=list(values))
    keep = {0, n - 1, max(range(n), key=values.__getitem__), min(range(n), key=values.__getitem__)}
    if metric and metric.strip().lower().startswith("at:"):
        try:
            at = float(metric.strip()[3:])
        except ValueError:
            at = None
        if at is not None:
            # The first pair of points with T between them: the pair the value at T is read from.
            keep.update(next(((i, i + 1) for i in range(n - 1) if times[i] <= at <= times[i + 1]), ()))
    # The rest are spread evenly. A kept point may fall on one of them: then fewer than ``most`` are kept.
    even = most - len(keep)
    step = (n - 1) / (even - 1) if even > 1 else 0.0
    chosen = sorted(keep | {round(i * step) for i in range(max(even, 0))})
    return RunSeries(times=[times[i] for i in chosen], values=[values[i] for i in chosen])


@dataclass(frozen=True)
class Options:
    """The options of ``latris test add`` a test of one kind takes, and of ``latris test edit``, by the field
    names of the command's inputs (``operations/specs/test.py``: ``TestAddInput``, ``TestEditInput``). What a
    form or a tool for the kind is built from (``latris test kinds``' ``test_schema`` and ``edit_schema``), and
    what ``test add`` holds a test to: an option a kind doesn't list is refused, never ignored.

    The options every test takes (its rationale, statement, source and model type; at ``edit``, its statement
    and rationale) are added to every kind's by ``specs/test.py``, and are not listed here.
    """

    required: tuple[str, ...] = ()
    # Each a set of options of which a test gives at least one (a magnitude test's lower or upper bound).
    one_of: tuple[tuple[str, ...], ...] = ()
    optional: tuple[str, ...] = ()
    edits: tuple[str, ...] = ()  # of ``test edit``: the parts of the criterion it may change (``clear`` among them)
    # model type → the options a test of it also needs there (a test against data of a model that runs over
    # time names the dataset's time column). Each is listed above as well, as optional.
    required_in: Callable[[str], tuple[str, ...]] | None = None
    # What else a test of it needs that depends on what it reads, not on which options are given, in a sentence:
    # the schema's description says it.
    note: str | None = None

    def takes(self) -> tuple[str, ...]:
        """Every option of ``test add`` the kind lists, required first."""
        seen: dict[str, None] = dict.fromkeys(self.required)
        for group in self.one_of:
            seen.update(dict.fromkeys(group))
        seen.update(dict.fromkeys(self.optional))
        return tuple(seen)

    def required_for(self, model_type: str | None) -> tuple[str, ...]:
        more = self.required_in(model_type) if model_type and self.required_in else ()
        return (*self.required, *(x for x in more if x not in self.required))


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
    # The options a test of it is written with (``Options``). A kind nobody writes (``automatic``,
    # ``comes_with``) has none; every other one declares them (``tests/operations/test_model_tests.py``).
    options: Options | None = None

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


__all__ = ["Kind", "Measured", "Options", "kind", "kinds", "register", "thin"]
