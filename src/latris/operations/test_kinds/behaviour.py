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

import math
from dataclasses import replace
from typing import Any

from latris.operations import contract as contract_ops
from latris.operations import formalisms
from latris.operations.predictors import MODEL, Candidate, Predictor, key
from latris.operations.test_kinds import Kind, Measured, Options, register, thin
from latris.operations.units import with_units
from latris.repo.layout import ProjectPaths
from latris.schema.contract import ContractOutput
from latris.schema.model_tests import Change, ModelTest, Observation, RunSeries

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
    """What a test calls an input or output: its label, or for one of a factor's several parameters the
    name the model type gives it (``Price (weight)``; ``names`` holds those by key, see ``cell_names``)."""
    if cell and key(target_id, cell) in names:
        return names[key(target_id, cell)]
    base = "the model" if target_id == MODEL else names.get(target_id, "something since removed")
    return f"{base} ({cell})" if cell else base


def cell_names(tests: list[ModelTest], paths: ProjectPaths) -> dict[str, str]:
    """The model type's own name for each parameter the tests address by cell, by ``key``.

    A model that can't be loaded names none: the test's words fall back to the cell's id."""
    wanted: dict[str, set[str]] = {}
    for test in tests:
        sides: list[tuple[str, list[Any]]] = [(test.model_type, [
            test.observe, *test.setup.changes, test.setup.sweep, test.criterion.than])]
        if test.other is not None:
            sides.append((test.other.model_type, [test.other.observe, *test.other.changes]))
        for model_type, said in sides:
            wanted.setdefault(model_type, set()).update(key(x.target_id, x.cell) for x in said if x and x.cell)
    out: dict[str, str] = {}
    for model_type, keys in wanted.items():
        if not keys:
            continue
        try:
            predictor = contract_ops.predictor_for(model_type, paths)
            found = [*predictor.inputs(), *predictor.outputs()]
        except Exception:  # noqa: BLE001 — a model that no longer loads still has its tests listed
            continue
        out.update((c.key, c.label) for c in found if c.key in keys)
    return out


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


def _keeps_series(metric: str | None) -> bool:
    """Whether a run read with ``metric`` keeps the series it was read from: not for a mean or a total, which
    no thinned series gives again, while #564 is open (docs/engineering/MODEL_TESTING.md)."""
    return (metric or "final").strip().lower() not in _WHOLE_RUN_METRICS


_WHOLE_RUN_METRICS = frozenset({"mean", "total"})


class _Reader:
    """The model loaded once for a test: its inputs set as the test says, one output read."""

    def __init__(self, test: ModelTest, paths: ProjectPaths, *, choice: bool | None = False) -> None:
        self.test = test
        # The output read is the option the model chooses, not a number. None: whichever the output is.
        self.choice = choice
        self.predictor: Predictor = contract_ops.predictor_for(test.model_type, paths)
        # The time series each reading was taken from (``read``), by whether the test's changes were made:
        # nothing for an output that is a single value.
        self._series: dict[bool, RunSeries] = {}
        self.ins = {c.key: c for c in self.predictor.inputs()}
        self.outs = {c.key: c for c in self.predictor.outputs()}
        self.output, self.units = self._output(test.observe, "observed")
        self.other: ContractOutput | None = None
        if test.criterion.than is not None:
            self.other, other_units = self._output(test.criterion.than, "other")
            if (other_units or "") != (self.units or ""):
                raise ValueError(f"the two outputs are in different units ({self.units or 'none'} and "
                                 f"{other_units or 'none'}): one can't rank above the other")
        # Where the test starts: the model as it stands, or a saved scenario's values.
        self.start: tuple[dict[str, Any], dict[str, str]] = ({}, {})
        if test.setup.scenario:
            from latris.operations import scenarios

            _, values, modes = scenarios.start(test.model_type, test.setup.scenario, paths, self.ins)
            self.start = (values, modes)
            # A change "by" an amount moves the scenario's value, not the model's own.
            self.ins = {k: replace(c, value=values[k]) if k in values and "value" in c.kinds else c
                        for k, c in self.ins.items()}
        self.values: dict[str, Any] = dict(self.start[0])
        self.modes: dict[str, str] = dict(self.start[1])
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
            if any(key(x.target_id, x.cell) == c.key for x in test.setup.changes):
                raise ValueError(f"{c.label} is taken across a range, so it isn't also set to one value")
            self.swept = c

    def _output(self, o: Observation, name: str) -> tuple[ContractOutput, str | None]:
        out = self.outs.get(key(o.target_id, o.cell))
        if out is None:
            raise ValueError("what the test reads is no longer an output of the model")
        if self.choice is None:
            self.choice = out.kinds == ("choice",)
        if self.choice:
            if "choice" not in out.kinds:
                able = ", ".join(c.label for c in self.outs.values() if "choice" in c.kinds)
                raise ValueError(f"{out.label} is not a choice the model makes" + (
                    f": read {able}" if able else "; this model chooses between no options"))
            return ContractOutput(name=name, target_id=o.target_id, cell=o.cell, kind="choice"), None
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

    def _run(self, values: dict[str, Any], modes: dict[str, str], *, changed: bool | None = None,
             ) -> dict[str, float]:
        """Run the model and read what the test reads. ``changed`` says which reading of the test this is
        (with its changes made, or without), for the series it was taken from to be kept (``series``)."""
        if self.predictor.problems:
            raise ValueError("the model can't be run: " + "; ".join(self.predictor.problems))
        asked = [self.output] + ([self.other] if self.other is not None else [])
        run = self.predictor.run(values, modes, asked)
        got = run.outputs
        over_time = run.series.get("observed")
        # A series with a value that isn't a number (a run that overflowed) is not kept: it has no curve to
        # draw, and the outcome already says what was read. Nor is one read with a mean or a total, until #564
        # settles whether a kept series must give that number again (MODEL_TESTING.md).
        if changed is not None and over_time and over_time.get("values") and _keeps_series(
                self.output.metric) and all(
                math.isfinite(x) for x in (*over_time["times"], *over_time["values"])):
            self._series[changed] = thin(over_time["times"], over_time["values"], metric=self.output.metric)
        states = {"observed": self.test.observe.state,
                  "other": self.test.criterion.than.state if self.test.criterion.than else None}
        return {o.name: got[o.name] if o.kind == "choice" else float(
            got[o.name][states[o.name]] if o.kind == "distribution" else got[o.name]) for o in asked}

    def chosen(self) -> str:
        """The option the model chooses, with the test's changes made."""
        return str(self._run(self.values, self.modes)["observed"])

    def read(self, *, changed: bool) -> float:
        return self._run(*((self.values, self.modes) if changed else self.start), changed=changed)["observed"]

    def series(self, *, changed: bool) -> RunSeries | None:
        """The time series ``read`` took its number from, as a run keeps it: None when the output is a single
        value, or that reading wasn't taken."""
        return self._series.get(changed)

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
         "equals": "a value to equal", "tolerance": "a tolerance", "rank": "a ranking against another output",
         "choice": "an option to be chosen"}


def _prepare(test: ModelTest, paths: ProjectPaths, *, uses: tuple[str, ...], needs_changes: bool = False,
             sweeps: bool = False, choice: bool = False) -> _Reader:
    """Refuse a test whose kind can't hold what it says, then load the model for it."""
    _refuse(test, uses=uses, needs_changes=needs_changes, sweeps=sweeps)
    return _Reader(test, paths, choice=choice)


def _refuse(test: ModelTest, *, uses: tuple[str, ...], needs_changes: bool = False, sweeps: bool = False) -> None:
    """Refuse a test whose kind can't hold what it says."""
    c, a = test.criterion, test.kind.replace("-", " ")
    for said, what in _SAYS.items():
        if getattr(c, said) is not None and said not in uses:
            raise ValueError(f"a {a} test has no use for {what}: `latris test kinds` says what each kind holds")
    if needs_changes and not test.setup.changes:
        raise ValueError(f"a {a} test changes at least one input: say which, and to what")
    if sweeps != (test.setup.sweep is not None):
        raise ValueError(f"a {a} test takes one input across a range: say which, and from what to what" if sweeps
                         else f"a {a} test doesn't take an input across a range: a monotonic test does")


def _observed(test: ModelTest, names: dict[str, str]) -> str:
    o = test.observe
    base = _name(o.target_id, o.cell, names)
    if o.state:
        return f"P({base} = {o.state})"
    return f"{base} ({o.metric})" if o.metric else base


def _changes(test: ModelTest, names: dict[str, str]) -> str:
    said = []
    if test.setup.scenario:
        said.append(f"the scenario {names.get(test.setup.scenario, '(since removed)')}")
    sweep = test.setup.sweep
    if sweep is not None:
        said.append(f"{_name(sweep.target_id, sweep.cell, names)} from {number(sweep.low)} to {number(sweep.high)}")
    for c in test.setup.changes:
        name = _name(c.target_id, c.cell, names)
        if c.by in _SIGN_OF:
            said.append(f"{name} {'up' if c.by == '+' else 'down'}")
        elif c.by is not None:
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


def by_sign(model_type: str) -> bool:
    """Whether a direction test of this model type reads the sign along its links: it computes no outputs
    (``Formalism.signs_propagate``)."""
    plugin = formalisms.get(model_type)
    return plugin is not None and plugin.signs_propagate and not plugin.predictor


def _unable_direction(model_type: str) -> str | None:
    return None if by_sign(model_type) else unable(model_type)


def sign_candidate(paths: ProjectPaths, target: str, named: dict[str, Any]) -> Candidate:
    """The factor a sign test names: any factor of the map, with nothing more to say about it."""
    from latris.operations._view_store import resolve_factor

    extra = next((x for x in ("cell", "metric", "state") if named.get(x)), None)
    if extra:
        raise ValueError(f"this model computes no outputs, so a test of it names a factor and nothing more "
                         f"(no {extra})")
    target_id, label = resolve_factor(paths, target, link_error=f"{target!r} is a link: a test names a factor")
    return Candidate(target_id, label, ("sign",))


_SIGN_OF = {"+": 1, "-": -1}


def _sign_change(test: ModelTest) -> Change:
    """The one change a sign test makes: a factor up (``+``) or down (``-``)."""
    c = test.criterion
    for said, what in _SAYS.items():
        if getattr(c, said) is not None and said != "expect":
            raise ValueError(f"a direction test has no use for {what}: `latris test kinds` says what each kind "
                             "holds")
    changes = test.setup.changes
    if len(changes) != 1 or test.setup.sweep is not None:
        raise ValueError("this model computes no outputs, so a direction test of it moves one factor and reads "
                         "the sign its links carry to another: give one change")
    if changes[0].by not in _SIGN_OF:
        raise ValueError("this model has signs, not amounts: move the factor by '+' (up) or '-' (down)")
    if changes[0].target_id == test.observe.target_id:
        raise ValueError("the factor moved and the factor read are the same one")
    return changes[0]


def _run_sign(test: ModelTest, paths: ProjectPaths) -> Measured:
    from latris.operations.analysis import analyse_propagation

    try:
        change = _sign_change(test)
    except ValueError as exc:
        return _could_not_run(exc)
    found = {e.entity_id: e
             for e in analyse_propagation(change.target_id, root=paths.root, model_type=test.model_type)}
    effect = found.get(test.observe.target_id)
    expect = test.criterion.expect
    if effect is None:
        held = expect == "unchanged"
        return Measured("passed" if held else "failed", "No route of signed links reaches it, so the diagram says "
                        "it does not move" + ("." if held else f"; the test expects that it {expect}."))
    up, down = (effect.paths_positive, effect.paths_negative) if change.by == "+" else (
        effect.paths_negative, effect.paths_positive)
    if effect.effect == "ambiguous":
        first = {"+": 1, "-": -1}.get(effect.direct_effect or "", 0) * _SIGN_OF[change.by or "+"]
        soonest = f" The shortest route {'raises' if first > 0 else 'lowers'} it." if first else ""
        return Measured("inconclusive", f"Routes of both signs reach it ({up} raise it, {down} lower it), so the "
                        f"diagram alone does not say which way it moves.{soonest}")
    moved = "increases" if up else "decreases"
    n = up or down
    went = (f"The diagram says it {'rises' if up else 'falls'}: "
            f"{'each of the ' + str(n) + ' routes' if n > 1 else 'the one route'} to it "
            f"{'raises' if up else 'lowers'} it")
    held = moved == expect
    return Measured("passed" if held else "failed", went + ("." if held else f"; the test expects that it {expect}."))


def _prepare_direction(test: ModelTest, paths: ProjectPaths) -> None:
    if test.criterion.expect is None:
        raise ValueError("a direction test says what the output should do: increases, decreases or unchanged")
    if by_sign(test.model_type):
        _sign_change(test)
        return
    _prepare(test, paths, uses=("expect",), needs_changes=True)


def _run_direction(test: ModelTest, paths: ProjectPaths) -> Measured:
    if by_sign(test.model_type):
        return _run_sign(test, paths)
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
    return Measured("passed" if held else "failed", detail, after, before, reader.units,
                    series=reader.series(changed=True), baseline_series=reader.series(changed=False))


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
    return Measured("passed" if held else "failed", detail, got, None, reader.units,
                    series=reader.series(changed=True))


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
    return Measured("passed" if held else "failed", detail, got, None, reader.units,
                    series=reader.series(changed=True))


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


# ── choice ───────────────────────────────────────────────────────────


def _options(reader: _Reader) -> tuple[str, ...]:
    return reader.outs[key(reader.test.observe.target_id, reader.test.observe.cell)].states


def _same(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def is_choice(paths: ProjectPaths, model_type: str, named: dict[str, Any]) -> bool:
    """Whether the output named with its cell is a choice the model makes."""
    cell = named.get("cell")
    if not cell or by_sign(model_type):
        return False
    return any(c.cell == cell and c.kinds == ("choice",)
               for c in contract_ops.predictor_for(model_type, paths).outputs())


def choice_named(paths: ProjectPaths, model_type: str, named: dict[str, Any]) -> dict[str, Any]:
    """What a choice test reads, with the cell filled in when the factor named (or "model") makes one
    choice: nobody should need to know that the top option is ``mcda:best``."""
    if named.get("cell") or by_sign(model_type):
        return named
    from latris.operations._resolve import resolve_target
    from latris.repo.yaml_io import load_model
    from latris.schema.substrate import Substrate

    target = str(named.get("target") or "").strip()
    choices = [c for c in contract_ops.predictor_for(model_type, paths).outputs() if "choice" in c.kinds]
    try:
        tid = MODEL if target == MODEL else resolve_target(target, load_model(Substrate, paths.conceptual_yaml))
    except ValueError:
        return named
    mine = [c for c in choices if c.target_id == tid]
    return {**named, "cell": mine[0].cell} if len(mine) == 1 else named


def _prepare_choice(test: ModelTest, paths: ProjectPaths) -> _Reader:
    wanted = test.criterion.choice
    if not wanted:
        raise ValueError("a choice test names the option the model must choose")
    reader = _prepare(test, paths, uses=("choice",), choice=True)
    options = _options(reader)
    if options and not any(_same(wanted, o) for o in options):
        raise ValueError(f"{wanted!r} is not one of the options ({', '.join(options)})")
    return reader


def _run_choice(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare_choice(test, paths)
        chosen = reader.chosen()
    except ValueError as exc:
        return _could_not_run(exc)
    held = _same(chosen, test.criterion.choice or "")
    return Measured("passed" if held else "failed",
                    f"The model chooses {chosen}" + ("." if held else f"; the test expects {test.criterion.choice}."))


def _words_choice(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    return _changes(test, names), f"{_observed(test, names)} is {test.criterion.choice}"


def _checks(prepare: Any) -> Any:
    def check(test: ModelTest, paths: ProjectPaths) -> None:
        prepare(test, paths)

    return check


# The options of ``test add`` every behaviour test reads (``Options``): the output it reads, and what it
# changes before reading it.
READS = ("cell", "metric", "state")
CHANGES = ("change", "set_to", "do")
SETUP = (*CHANGES, "from_scenario")


def _written_with(*required: str, one_of: tuple[tuple[str, ...], ...] = (), optional: tuple[str, ...] = (),
             edits: tuple[str, ...] = ()) -> Options:
    named = {*required, *(x for group in one_of for x in group)}
    rest = tuple(x for x in (*optional, *READS, *SETUP) if x not in named)
    return Options(required=("observe", *required), one_of=one_of, optional=tuple(dict.fromkeys(rest)), edits=edits)


DIRECTION = register(Kind(
    name="direction", step=STEP, title="Direction",
    holds="Changing an input moves an output up, down, or not at all.",
    unable=_unable_direction, prepare=_prepare_direction, run=_run_direction, words=_words_direction,
    options=_written_with("expect", one_of=(CHANGES,), edits=("expect",)),
))
MONOTONIC = register(Kind(
    name="monotonic", step=STEP, title="Monotonic",
    holds="Across a range of one input, an output only rises (or only falls).",
    unable=unable, prepare=_checks(_prepare_monotonic), run=_run_monotonic, words=_words_monotonic,
    options=_written_with("expect", "across", optional=("points",), edits=("expect",)),
))
MAGNITUDE = register(Kind(
    name="magnitude", step=STEP, title="Magnitude",
    holds="An output lies within stated bounds.",
    unable=unable, prepare=_prepare_magnitude, run=_run_magnitude, words=_words_magnitude,
    options=_written_with(one_of=(("min", "max"),), edits=("min", "max", "clear")),
))
RESPONSE_SIZE = register(Kind(
    name="response-size", step=STEP, title="Response size",
    holds="Changing an input changes an output by no more (or no less) than a stated factor.",
    unable=unable, prepare=_checks(_prepare_response), run=_run_response, words=_words_response,
    options=_written_with(one_of=(("min", "max"), CHANGES), edits=("min", "max", "clear")),
))
KNOWN = _written_with("equals", one_of=(CHANGES,), optional=("tolerance",), edits=("equals", "tolerance", "clear"))
EXTREME_CONDITION = register(Kind(
    name="extreme-condition", step=STEP, title="Extreme condition",
    holds="With inputs at a limit, an output takes a known value.",
    unable=unable, prepare=_checks(_prepare_known), run=_run_known, words=_words_known,
    options=KNOWN,
))
LIMITING_CASE = register(Kind(
    name="limiting-case", step=STEP, title="Limiting case",
    holds="Under stated conditions, the model gives a result known from elsewhere.",
    unable=unable, prepare=_checks(_prepare_known), run=_run_known, words=_words_known,
    options=KNOWN,
))
CHOICE = register(Kind(
    name="choice", step=STEP, title="Choice",
    holds="The option the model chooses is the one named.",
    unable=unable, prepare=_checks(_prepare_choice), run=_run_choice, words=_words_choice,
    options=_written_with("chooses", edits=("chooses",)),
))
ORDERING = register(Kind(
    name="ordering", step=STEP, title="Ordering",
    holds="One output ranks above (or below) another.",
    unable=unable, prepare=_checks(_prepare_ordering), run=_run_ordering, words=_words_ordering,
    options=_written_with(one_of=(("above", "below"),), optional=("than_cell", "than_state"),
                     edits=("above", "below", "than_cell", "than_state")),
))
