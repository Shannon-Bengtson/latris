"""Behaviour tests: change inputs, read an output, hold it to what a person says it must do.

One mechanism for every model type with a forward calculation, built on the predictor each already has
(``operations/predictors``): set inputs, read an output, compare. No contract is needed; a test names the
model's own inputs and outputs.

- ``direction``: changing inputs moves an output up, down, or not at all.
- ``monotonic``: across a range of one input, an output only rises (or only falls).
- ``magnitude``: an output lies within stated bounds (with the inputs as they are, or changed).
- ``response-size``: changing inputs changes an output by no more (or no less) than a stated factor.
- ``extreme-condition``: with inputs at a limit, an output takes a known value.
- ``limiting-case``: under stated conditions, the model gives a result known from elsewhere.
- ``ordering``: one output ranks above (or below) another.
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
from latris.schema.model_tests import Change, ModelTest, Observation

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
        self.ins = {c.key: c for c in self.predictor.inputs()}
        self.outs = {c.key: c for c in self.predictor.outputs()}
        self.output, self.units = self._output(test.observe, "observed")
        self.other: ContractOutput | None = None
        if test.criterion.than is not None:
            self.other, other_units = self._output(test.criterion.than, "other")
            if (other_units or "") != (self.units or ""):
                raise ValueError(f"the two outputs are in different units ({self.units or 'none'} and "
                                 f"{other_units or 'none'}): one can't rank above the other")
        self.values: dict[str, Any] = {}
        self.modes: dict[str, str] = {}
        for change in test.setup.changes:
            k = key(change.target_id, change.cell)
            c = self.ins.get(k)
            if c is None:
                raise ValueError("an input the test changes is no longer an input of the model")
            self.values[k] = _changed_value(change, c)
            if "state" in c.kinds:
                self.modes[k] = change.mode or "observe"
        self.swept: Candidate | None = None
        sweep = test.setup.sweep
        if sweep is not None:
            c = self.ins.get(key(sweep.target_id, sweep.cell))
            if c is None:
                raise ValueError("the input the test takes across a range is no longer an input of the model")
            if "state" in c.kinds:
                raise ValueError(f"{c.label} takes a state, so it has no range to cross")
            if c.key in self.values:
                raise ValueError(f"{c.label} is taken across a range, so it isn't also set to one value")
            self.swept = c

    def _output(self, o: Observation, name: str) -> tuple[ContractOutput, str | None]:
        out = self.outs.get(key(o.target_id, o.cell))
        if out is None:
            raise ValueError("what the test reads is no longer an output of the model")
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
        output = ContractOutput(name=name, target_id=o.target_id, cell=o.cell, kind=kind, metric=metric)
        contract_ops._check_output(out, output)
        return output, contract_ops.model_units(out, kind, metric)

    def _run(self, values: dict[str, Any], modes: dict[str, str]) -> dict[str, float]:
        if self.predictor.problems:
            raise ValueError("the model can't be run: " + "; ".join(self.predictor.problems))
        asked = [self.output] + ([self.other] if self.other is not None else [])
        got = self.predictor.run(values, modes, asked).outputs
        states = {"observed": self.test.observe.state,
                  "other": self.test.criterion.than.state if self.test.criterion.than else None}
        return {o.name: float(got[o.name][states[o.name]] if o.kind == "distribution" else got[o.name])
                for o in asked}

    def read(self, *, changed: bool) -> float:
        return self._run(*((self.values, self.modes) if changed else ({}, {})))["observed"]

    def both(self) -> tuple[float, float]:
        """The output and the one it is ranked against, with the test's changes made."""
        got = self._run(self.values, self.modes)
        return got["observed"], got["other"]

    def across(self) -> list[tuple[float, float]]:
        """(the swept input's value, the output) at each point of the range, the test's other changes made."""
        sweep, swept = self.test.setup.sweep, self.swept
        assert sweep is not None and swept is not None
        step = (sweep.high - sweep.low) / (sweep.points - 1)
        xs = [sweep.low + i * step for i in range(sweep.points - 1)] + [sweep.high]
        return [(x, self._run({**self.values, swept.key: x}, self.modes)["observed"]) for x in xs]

    def shown(self, value: float) -> str:
        return with_units(number(value), self.units or "")


# What a criterion can say, and which kind of test says each.
_SAYS = {"expect": "a direction (increases, decreases, unchanged)", "min": "a lower bound", "max": "an upper bound",
         "equals": "a value to equal", "tolerance": "a tolerance", "rank": "a ranking against another output"}


def _prepare(test: ModelTest, paths: ProjectPaths, *, uses: tuple[str, ...], needs_changes: bool = False,
             sweeps: bool = False) -> _Reader:
    """Refuse a test whose kind can't hold what it says, then load the model for it."""
    c, a = test.criterion, test.kind.replace("-", " ")
    for said, what in _SAYS.items():
        if getattr(c, said) is not None and said not in uses:
            raise ValueError(f"a {a} test has no use for {what}: `latris test kinds` says what each kind holds")
    if needs_changes and not test.setup.changes:
        raise ValueError(f"a {a} test changes at least one input: say which, and to what")
    if sweeps != (test.setup.sweep is not None):
        raise ValueError(f"a {a} test takes one input across a range: say which, and from what to what" if sweeps
                         else f"a {a} test doesn't take an input across a range: a monotonic test does")
    return _Reader(test, paths)


def _observed(test: ModelTest, names: dict[str, str]) -> str:
    o = test.observe
    base = _name(o.target_id, o.cell, names)
    if o.state:
        return f"P({base} = {o.state})"
    return f"{base} ({o.metric})" if o.metric else base


def _changes(test: ModelTest, names: dict[str, str]) -> str:
    said = []
    sweep = test.setup.sweep
    if sweep is not None:
        said.append(f"{_name(sweep.target_id, sweep.cell, names)} from {number(sweep.low)} to {number(sweep.high)}")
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
    if test.criterion.expect is None:
        raise ValueError("a direction test says what the output should do: increases, decreases or unchanged")
    _prepare(test, paths, uses=("expect",), needs_changes=True)


def _run_direction(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare(test, paths, uses=("expect",), needs_changes=True)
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
    _prepare(test, paths, uses=("min", "max"))


def _run_magnitude(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare(test, paths, uses=("min", "max"))
        got = reader.read(changed=True)
    except ValueError as exc:
        return _could_not_run(exc)
    lo, hi = test.criterion.min, test.criterion.max
    held = (lo is None or got >= lo) and (hi is None or got <= hi)
    detail = f"It is {reader.shown(got)}" + ("." if held else f"; the test requires {_bounds(test, reader.units)}.")
    return Measured("passed" if held else "failed", detail, got, None, reader.units)


def _words_magnitude(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    return _changes(test, names), f"{_observed(test, names)} is {_bounds(test)}"


# ── monotonic ────────────────────────────────────────────────────────

_ONLY = {"increases": "only rises", "decreases": "only falls"}


def _prepare_monotonic(test: ModelTest, paths: ProjectPaths) -> _Reader:
    if test.criterion.expect not in _ONLY:
        raise ValueError("a monotonic test says which way the output goes across the range: increases or decreases")
    return _prepare(test, paths, uses=("expect",), sweeps=True)


def _run_monotonic(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare_monotonic(test, paths)
        curve = reader.across()
    except ValueError as exc:
        return _could_not_run(exc)
    assert reader.swept is not None
    name, expect = reader.swept.label, test.criterion.expect
    (x0, first), (x1, last) = curve[0], curve[-1]
    span = f"as {name} went from {number(x0)} to {number(x1)}"
    against = next(((a, b) for a, b in zip(curve, curve[1:], strict=False)
                    if _moved(a[1], b[1]) not in ("unchanged", expect)), None)
    if against is not None:
        (xa, ya), (xb, yb) = against
        went = "fell" if expect == "increases" else "rose"
        return Measured("failed", f"It {went} from {reader.shown(ya)} to {reader.shown(yb)} between {name} = "
                                  f"{number(xa)} and {number(xb)}; the test expects that it {_ONLY[expect or '']}.",
                        last, first, reader.units)
    if _moved(first, last) == "unchanged":
        return Measured("failed", f"It did not change {span} (it stayed at {reader.shown(last)}); the test expects "
                                  f"that it {_ONLY[expect or '']}.", last, first, reader.units)
    went = "rose" if expect == "increases" else "fell"
    return Measured("passed", f"It {went} from {reader.shown(first)} to {reader.shown(last)} {span}, read at "
                              f"{len(curve)} points.", last, first, reader.units)


def _words_monotonic(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    return _changes(test, names), f"{_observed(test, names)} {_ONLY.get(test.criterion.expect or '', '')}"


# ── response size ────────────────────────────────────────────────────


def _factor_bounds(test: ModelTest) -> str:
    lo, hi = test.criterion.min, test.criterion.max
    if lo is not None and hi is not None:
        return f"between {number(lo)} and {number(hi)}"
    return f"at least {number(lo)}" if lo is not None else f"at most {number(hi)}" if hi is not None else ""


def _prepare_response(test: ModelTest, paths: ProjectPaths) -> _Reader:
    c = test.criterion
    if c.min is None and c.max is None:
        raise ValueError("a response-size test bounds the factor the output changes by: give a lower bound, an upper "
                         "bound or both (2 is doubling, 0.5 halving)")
    if (c.min is not None and c.min < 0) or (c.max is not None and c.max < 0):
        raise ValueError("the bounds of a response-size test are factors, so not negative (2 is doubling, 0.5 halving)")
    return _prepare(test, paths, uses=("min", "max"), needs_changes=True)


def _run_response(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare_response(test, paths)
        before, after = reader.read(changed=False), reader.read(changed=True)
    except ValueError as exc:
        return _could_not_run(exc)
    if before == 0 or (before < 0) != (after < 0):
        return Measured("inconclusive", f"It went from {reader.shown(before)} to {reader.shown(after)}, which is not a "
                                        "change by a factor: a magnitude test can bound the value itself.",
                        None, before, None)
    factor = after / before
    lo, hi = test.criterion.min, test.criterion.max
    held = (lo is None or factor >= lo) and (hi is None or factor <= hi)
    detail = (f"It went from {reader.shown(before)} to {reader.shown(after)}, a factor of {number(factor)}"
              + ("." if held else f"; the test requires a factor of {_factor_bounds(test)}."))
    return Measured("passed" if held else "failed", detail, factor, before, None)


def _words_response(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    return _changes(test, names), f"{_observed(test, names)} changes by a factor of {_factor_bounds(test)}"


# ── a known value: extreme condition, limiting case ──────────────────

# With no tolerance stated, "equals" allows for arithmetic: this fraction of the value (or this much of zero).
_EXACT = 1e-9


def _allowed(test: ModelTest) -> float:
    c = test.criterion
    assert c.equals is not None
    if c.tolerance is None:
        return _EXACT * max(abs(c.equals), 1.0)
    return c.tolerance * abs(c.equals) if c.tolerance_relative else c.tolerance


def _tolerance(test: ModelTest, units: str | None = None) -> str:
    c = test.criterion
    if c.tolerance is None:
        return ""
    return f" (within {number(c.tolerance * 100)}%)" if c.tolerance_relative \
        else f" (within {with_units(number(c.tolerance), units or '')})"


def _prepare_known(test: ModelTest, paths: ProjectPaths) -> _Reader:
    c = test.criterion
    if c.equals is None:
        raise ValueError(f"a {test.kind.replace('-', ' ')} test says the value the output must take")
    if c.tolerance_relative and c.equals == 0:
        raise ValueError("a tolerance that is a share of zero allows nothing: give it as an amount")
    return _prepare(test, paths, uses=("equals", "tolerance"), needs_changes=True)


def _run_known(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare_known(test, paths)
        got = reader.read(changed=True)
    except ValueError as exc:
        return _could_not_run(exc)
    want = test.criterion.equals
    assert want is not None
    held = abs(got - want) <= _allowed(test)
    detail = f"It is {reader.shown(got)}" + (
        "." if held else f"; the test requires {reader.shown(want)}{_tolerance(test, reader.units)}.")
    return Measured("passed" if held else "failed", detail, got, None, reader.units)


def _words_known(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    want = number(test.criterion.equals) if test.criterion.equals is not None else ""
    return _changes(test, names), f"{_observed(test, names)} is {want}{_tolerance(test)}"


# ── ordering ─────────────────────────────────────────────────────────


def _other(test: ModelTest, names: dict[str, str]) -> str:
    o = test.criterion.than
    if o is None:
        return ""
    base = _name(o.target_id, o.cell, names)
    if o.state:
        return f"P({base} = {o.state})"
    return f"{base} ({o.metric})" if o.metric else base


def _prepare_ordering(test: ModelTest, paths: ProjectPaths) -> _Reader:
    c = test.criterion
    if c.than is None:
        raise ValueError("an ordering test names the output this one ranks above or below")
    if (c.than.target_id, c.than.cell, c.than.metric, c.than.state) == (
            test.observe.target_id, test.observe.cell, test.observe.metric, test.observe.state):
        raise ValueError("an output can't rank above or below itself")
    return _prepare(test, paths, uses=("rank",))


def _run_ordering(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare_ordering(test, paths)
        mine, other = reader.both()
    except ValueError as exc:
        return _could_not_run(exc)
    how = _moved(other, mine)  # "increases": this one is the larger
    stands = {"increases": "above", "decreases": "below", "unchanged": "level with"}[how]
    held = stands == test.criterion.rank
    detail = (f"It is {reader.shown(mine)}, {stands} the other ({reader.shown(other)})"
              + ("." if held else f"; the test expects it {test.criterion.rank}."))
    return Measured("passed" if held else "failed", detail, mine, other, reader.units)


def _words_ordering(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    return _changes(test, names), f"{_observed(test, names)} is {test.criterion.rank} {_other(test, names)}"


def _checks(prepare: Any) -> Any:
    def check(test: ModelTest, paths: ProjectPaths) -> None:
        prepare(test, paths)

    return check


DIRECTION = register(Kind(
    name="direction", step=STEP, title="Direction",
    holds="Changing an input moves an output up, down, or not at all.",
    unable=unable, prepare=_prepare_direction, run=_run_direction, words=_words_direction,
))
MONOTONIC = register(Kind(
    name="monotonic", step=STEP, title="Monotonic",
    holds="Across a range of one input, an output only rises (or only falls).",
    unable=unable, prepare=_checks(_prepare_monotonic), run=_run_monotonic, words=_words_monotonic,
))
MAGNITUDE = register(Kind(
    name="magnitude", step=STEP, title="Magnitude",
    holds="An output lies within stated bounds.",
    unable=unable, prepare=_prepare_magnitude, run=_run_magnitude, words=_words_magnitude,
))
RESPONSE_SIZE = register(Kind(
    name="response-size", step=STEP, title="Response size",
    holds="Changing an input changes an output by no more (or no less) than a stated factor.",
    unable=unable, prepare=_checks(_prepare_response), run=_run_response, words=_words_response,
))
EXTREME_CONDITION = register(Kind(
    name="extreme-condition", step=STEP, title="Extreme condition",
    holds="With inputs at a limit, an output takes a known value.",
    unable=unable, prepare=_checks(_prepare_known), run=_run_known, words=_words_known,
))
LIMITING_CASE = register(Kind(
    name="limiting-case", step=STEP, title="Limiting case",
    holds="Under stated conditions, the model gives a result known from elsewhere.",
    unable=unable, prepare=_checks(_prepare_known), run=_run_known, words=_words_known,
))
ORDERING = register(Kind(
    name="ordering", step=STEP, title="Ordering",
    holds="One output ranks above (or below) another.",
    unable=unable, prepare=_checks(_prepare_ordering), run=_run_ordering, words=_words_ordering,
))
