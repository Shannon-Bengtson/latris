"""Behaviour tests: change inputs, read an output, hold it to what a person says it must do.

One mechanism for every model type with a forward calculation, built on the predictor each already has
(``operations/predictors``): set inputs, read an output, compare. No contract is needed; a test names the
model's own inputs and outputs.

- ``direction``: changing inputs moves an output up, down, or not at all.
- ``magnitude``: an output lies within stated bounds (with the inputs as they are, or changed).
"""

from __future__ import annotations

from typing import Any

from latris.operations import contract as contract_ops
from latris.operations import formalisms
from latris.operations._units import with_units
from latris.operations.predictors import MODEL, Candidate, Predictor, key
from latris.operations.test_kinds import Kind, Measured, register
from latris.repo.layout import ProjectPaths
from latris.schema.contract import ContractOutput
from latris.schema.model_tests import Change, ModelTest

STEP = "test.behaviour"

# Two numbers closer than this, relative to their size, are the same number: a test of "unchanged" is not
# failed by rounding in the last place.
_SAME = 1e-9


def unable(model_type: str) -> str | None:
    plugin = formalisms.get(model_type)
    if plugin is not None and plugin.predictor:
        return None
    able = ", ".join(f.model_type for f in formalisms.all_formalisms() if f.predictor)
    return (f"{model_type} has no behaviour tests: it computes no outputs from inputs to change and read. "
            f"The model types that do: {able}")


def number(x: float) -> str:
    """A number to six significant figures, written out (15,087,600, not 1.50876e+07) unless it is very
    large or very small."""
    if x == 0 or not 1e-4 <= abs(x) < 1e15:
        return f"{x:.6g}"
    rounded = float(f"{x:.6g}")
    return f"{rounded:,.10f}".rstrip("0").rstrip(".") if abs(rounded) < 1e6 and rounded != int(rounded) \
        else f"{rounded:,.0f}" if rounded == int(rounded) else f"{rounded:,.6g}"


# ── what a test names ────────────────────────────────────────────────


def _name(target_id: str, cell: str | None, names: dict[str, str]) -> str:
    base = "the model" if target_id == MODEL else names.get(target_id, "something since removed")
    return f"{base} ({cell})" if cell else base


def _amount(by: str) -> tuple[float, bool]:
    """``"+20%"`` → (0.2, relative); ``"-5"`` → (-5.0, absolute). Refuses anything else."""
    text = (by or "").strip().replace(" ", "")
    relative = text.endswith("%")
    number = text[:-1] if relative else text
    if not number or number[0] not in "+-":
        raise ValueError(f"a change `by` an amount starts with + or -, as in +20% or -5, got {by!r}")
    try:
        amount = float(number)
    except ValueError as exc:
        raise ValueError(f"a change `by` an amount is a number, as in +20% or -5, got {by!r}") from exc
    if amount == 0:
        raise ValueError("a change by nothing changes nothing")
    return (amount / 100 if relative else amount), relative


def _changed_value(change: Change, c: Candidate) -> Any:
    """The value ``change`` gives the input ``c``, in the model's own units (or a state's name)."""
    if "state" in c.kinds:
        if change.by is not None:
            raise ValueError(f"{c.label} takes a state, so it is set `to` one of {', '.join(c.states)}, not moved by "
                             "an amount")
        if str(change.to) not in c.states:
            raise ValueError(f"{change.to!r} is not a state of {c.label} (states: {', '.join(c.states)})")
        return str(change.to)
    if change.to is not None:
        try:
            if isinstance(change.to, bool):
                raise TypeError
            return float(change.to)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{c.label} needs a number, got {change.to!r}") from exc
    amount, relative = _amount(change.by or "")
    if not isinstance(c.value, int | float):
        raise ValueError(f"{c.label} has no value in the model to move by {change.by}: set it `to` a value")
    if relative and c.value == 0:
        raise ValueError(f"{c.label} is 0 in the model, and {change.by} of nothing is nothing: set it `to` a value")
    return c.value * (1 + amount) if relative else c.value + amount


class _Reader:
    """The model loaded once for a test: its inputs set as the test says, one output read."""

    def __init__(self, test: ModelTest, paths: ProjectPaths) -> None:
        self.test = test
        self.predictor: Predictor = contract_ops.predictor_for(test.model_type, paths)
        ins = {c.key: c for c in self.predictor.inputs()}
        outs = {c.key: c for c in self.predictor.outputs()}
        o = test.observe
        out = outs.get(key(o.target_id, o.cell))
        if out is None:
            raise ValueError("what the test reads is no longer an output of the model")
        self.out = out
        kind = "distribution" if "distribution" in out.kinds else "value"
        if kind == "distribution":
            if not o.state:
                raise ValueError(f"{out.label} is a distribution over {', '.join(out.states)}: say which state's "
                                 "probability to read")
            if o.state not in out.states:
                raise ValueError(f"{o.state!r} is not a state of {out.label} (states: {', '.join(out.states)})")
        elif "value" not in out.kinds:
            raise ValueError(f"{out.label} is {' or '.join(out.kinds)}: a behaviour test reads one number")
        elif o.state:
            raise ValueError(f"{out.label} is a single value: it has no states")
        metric = o.metric or ("final" if out.needs_metric else None)
        self.output = ContractOutput(name="observed", target_id=o.target_id, cell=o.cell, kind=kind, metric=metric)
        contract_ops._check_output(out, self.output)
        self.units = contract_ops.model_units(out, kind, metric)
        self.values: dict[str, Any] = {}
        self.modes: dict[str, str] = {}
        for change in test.setup.changes:
            k = key(change.target_id, change.cell)
            c = ins.get(k)
            if c is None:
                raise ValueError("an input the test changes is no longer an input of the model")
            self.values[k] = _changed_value(change, c)
            if "state" in c.kinds:
                self.modes[k] = change.mode or "observe"

    def read(self, *, changed: bool) -> float:
        if self.predictor.problems:
            raise ValueError("the model can't be run: " + "; ".join(self.predictor.problems))
        values, modes = (self.values, self.modes) if changed else ({}, {})
        got = self.predictor.run(values, modes, [self.output]).outputs["observed"]
        if self.output.kind == "distribution":
            got = got[self.test.observe.state]
        return float(got)

    def shown(self, value: float) -> str:
        return with_units(number(value), self.units or "")


def _prepare(test: ModelTest, paths: ProjectPaths, *, needs_changes: bool) -> _Reader:
    reader = _Reader(test, paths)
    if needs_changes and not test.setup.changes:
        raise ValueError("a direction test changes at least one input: say which, and by how much")
    return reader


def _observed(test: ModelTest, names: dict[str, str]) -> str:
    o = test.observe
    base = _name(o.target_id, o.cell, names)
    if o.state:
        return f"P({base} = {o.state})"
    return f"{base} ({o.metric})" if o.metric else base


def _changes(test: ModelTest, names: dict[str, str]) -> str:
    said = []
    for c in test.setup.changes:
        name = _name(c.target_id, c.cell, names)
        if c.by is not None:
            said.append(f"{name} {c.by}")
        elif c.mode == "set":
            said.append(f"{name} made {c.to}")
        else:
            said.append(f"{name} = {number(c.to)}" if isinstance(c.to, int | float) else f"{name} = {c.to}")
    return ", ".join(said)


def _could_not_run(exc: Exception) -> Measured:
    return Measured("inconclusive", f"The test could not be run: {exc}")


# ── direction ────────────────────────────────────────────────────────

_MOVED = {"increases": "rose", "decreases": "fell", "unchanged": "did not change"}


def _moved(before: float, after: float) -> str:
    if abs(after - before) <= _SAME * max(abs(before), abs(after)):
        return "unchanged"
    return "increases" if after > before else "decreases"


def _prepare_direction(test: ModelTest, paths: ProjectPaths) -> None:
    c = test.criterion
    if c.expect is None:
        raise ValueError("a direction test says what the output should do: increases, decreases or unchanged")
    if c.min is not None or c.max is not None:
        raise ValueError("a direction test has no bounds: a magnitude test holds an output within bounds")
    _prepare(test, paths, needs_changes=True)


def _run_direction(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare(test, paths, needs_changes=True)
        before, after = reader.read(changed=False), reader.read(changed=True)
    except ValueError as exc:
        return _could_not_run(exc)
    moved = _moved(before, after)
    went = (f"did not change (it stayed at {reader.shown(after)})" if moved == "unchanged"
            else f"{_MOVED[moved]} from {reader.shown(before)} to {reader.shown(after)}")
    held = moved == test.criterion.expect
    detail = f"It {went}" + ("." if held else f"; the test expects that it {test.criterion.expect}.")
    return Measured("passed" if held else "failed", detail, after, before, reader.units)


def _words_direction(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    return _changes(test, names), f"{_observed(test, names)} {test.criterion.expect}"


# ── magnitude ────────────────────────────────────────────────────────


def _bounds(test: ModelTest, units: str | None = None) -> str:
    lo, hi = test.criterion.min, test.criterion.max

    def n(x: float) -> str:
        return with_units(number(x), units or "")

    if lo is not None and hi is not None:
        return f"between {number(lo)} and {n(hi)}"
    return f"at least {n(lo)}" if lo is not None else f"at most {n(hi)}" if hi is not None else ""


def _prepare_magnitude(test: ModelTest, paths: ProjectPaths) -> None:
    c = test.criterion
    if c.min is None and c.max is None:
        raise ValueError("a magnitude test holds an output within bounds: give a lower bound, an upper bound or both")
    if c.expect is not None:
        raise ValueError("a magnitude test has bounds, not a direction: a direction test says which way an output "
                         "moves")
    _prepare(test, paths, needs_changes=False)


def _run_magnitude(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare(test, paths, needs_changes=False)
        got = reader.read(changed=True)
    except ValueError as exc:
        return _could_not_run(exc)
    lo, hi = test.criterion.min, test.criterion.max
    held = (lo is None or got >= lo) and (hi is None or got <= hi)
    detail = f"It is {reader.shown(got)}" + ("." if held else f"; the test requires {_bounds(test, reader.units)}.")
    return Measured("passed" if held else "failed", detail, got, None, reader.units)


def _words_magnitude(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    return _changes(test, names), f"{_observed(test, names)} is {_bounds(test)}"


DIRECTION = register(Kind(
    name="direction", step=STEP, title="Direction",
    holds="Changing an input moves an output up, down, or not at all.",
    unable=unable, prepare=_prepare_direction, run=_run_direction, words=_words_direction,
))
MAGNITUDE = register(Kind(
    name="magnitude", step=STEP, title="Magnitude",
    holds="An output lies within stated bounds.",
    unable=unable, prepare=_prepare_magnitude, run=_run_magnitude, words=_words_magnitude,
))
