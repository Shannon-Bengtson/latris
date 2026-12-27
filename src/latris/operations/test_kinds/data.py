"""Tests against data: the model's output against observations it was not fitted to.

``held-out-fit`` compares one output with one column of a dataset, on the rows the split holds out, and
reports a measure beside the same measure for a naive forecast. The split is the test's own: the version
of the dataset, the seed and a hash of the held-out rows are recorded when the test is written, and a run
on a dataset that has changed since is inconclusive. Fitting for the test happens inside it, on the
training rows only. A model type can have these when it declares ``Formalism.data_tester``: a module with
``observations``, ``check`` and ``evaluate``, and ``MEASURES``, the measures it can report (the first is
its default).

A split holds rows out once (``none``, ``temporal``, ``holdout``) or in turn (``k-fold``,
``leave-one-out``, ``grouped``); the measure is taken over every held-out row together. Three families of
measure: for a quantity (RMSE, mean absolute error, bias, R²), for a probability over states (log loss,
Brier score, accuracy), and for an interval (coverage: the share of held-out observations inside the
model's 90% interval, with the 50% interval's beside it).

The criterion is the person's: a threshold on the measure, with their reason. Latris ships none. With no
threshold, the test asks only that the model beat the naive forecast, and says that this default was
used. Design: ``docs/engineering/MODEL_TESTING.md`` → "Tests against data".
"""

from __future__ import annotations

import hashlib
import importlib
import math
import random
from dataclasses import dataclass, field
from typing import Any

from latris.operations import formalisms
from latris.operations.test_kinds import Kind, Measured, Options, register
from latris.operations.test_kinds.behaviour import _name, number
from latris.operations.units import with_units
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import DataSetup, DataSplit, ModelTest

STEP = "test.data"

MEASURES = {
    "rmse": "RMSE", "mae": "mean absolute error", "bias": "bias (mean error)", "r2": "R²",
    "log-loss": "log loss", "brier": "Brier score", "accuracy": "accuracy",
    "coverage": "coverage of the 90% interval",
}
QUANTITY = ("rmse", "mae", "bias", "r2")
PROBABILITY = ("log-loss", "brier", "accuracy")
# The measures where larger is better: held above a threshold (--min). The rest are held below one (--max).
_LARGER = ("r2", "accuracy", "coverage")
HOLDOUT_FRACTION, FOLDS, SEED = 0.2, 5, 1  # what a split states when the person doesn't
_RESAMPLES = 1000  # for the interval on the measure
_TURNS = ("k-fold", "leave-one-out", "grouped")  # the splits that hold rows out in turn


def _measure_name(data: DataSetup, measure: str | None = None) -> str:
    measure = measure or data.measure
    # R² counted from the training mean is out of sample; with no split there is no training mean.
    return "out-of-sample R²" if measure == "r2" and data.split.design != "none" else MEASURES[measure]


@dataclass(frozen=True)
class Observed:
    """The observed rows a test reads, in the order the split deals them. ``values`` are numbers; for an
    output with states they are positions in ``states``."""

    times: list[float]
    values: list[float]
    units: str | None = None
    groups: list[str] | None = None  # a grouped split: the group each row is in
    states: list[str] | None = None  # an output with states


@dataclass(frozen=True)
class Evaluation:
    """What a model type's data tester found for one set of held-out rows."""

    predicted: list[float] = field(default_factory=list)  # a quantity: the model's values at the held-out rows
    probabilities: list[list[float]] | None = None  # an output with states: its distribution at each row
    intervals: list[tuple[float, float, float, float]] | None = None  # (5%, 95%, 25%, 75%) at each row
    fitted: dict[str, float] = field(default_factory=dict)  # what was fitted on the training rows, by label
    fitted_elsewhere: list[str] = field(default_factory=list)  # factor IDs fitted to this dataset outside the test


def unable(model_type: str) -> str | None:
    plugin = formalisms.get(model_type)
    if plugin is not None and plugin.data_tester:
        return None
    able = ", ".join(sorted(f.model_type for f in formalisms.all_formalisms() if f.data_tester))
    return f"{model_type} has no tests against data yet. The model types that do: {able}"


def _tester(model_type: str) -> Any:
    plugin = formalisms.get(model_type)
    if plugin is None or not plugin.data_tester:
        raise ValueError(unable(model_type) or "")
    return importlib.import_module(plugin.data_tester)


def asked(tester: Any, test: ModelTest) -> dict[str, Any]:
    """What a tester is told besides the dataset and the output's factor: the cell, where it reads one."""
    return {"cell": test.observe.cell} if getattr(tester, "WANTS_CELL", False) else {}


def folds(split: DataSplit, observed: Observed) -> list[list[bool]]:
    """Each set of rows the split holds out together: one for a split that holds out once, several for one
    that holds out in turn. The same rows every time: sampling uses the split's recorded seed."""
    n = len(observed.times)
    if split.design == "none":
        return [[True] * n]
    if split.design == "temporal":
        return [[t > (split.after or 0.0) for t in observed.times]]
    if split.design == "leave-one-out":
        return [[i == j for i in range(n)] for j in range(n)]
    if split.design == "grouped":
        groups = observed.groups or []
        return [[g == name for g in groups] for name in sorted(set(groups))]
    order = list(range(n))
    random.Random(split.seed).shuffle(order)
    if split.design == "holdout":
        held = set(order[:max(1, round((split.fraction or HOLDOUT_FRACTION) * n))])
        return [[i in held for i in range(n)]]
    k = min(split.k or FOLDS, n)
    return [[order.index(i) % k == part for i in range(n)] for part in range(k)]


def rows_hash(times: list[float], values: list[float]) -> str:
    """A hash of held-out rows: the times and the observed values, in order."""
    text = ";".join(f"{t!r},{v!r}" for t, v in zip(times, values, strict=True))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def held_hash(split: DataSplit, observed: Observed) -> str:
    """A hash of the rows the split holds out, set by set: what a test records when it is written."""
    parts = [rows_hash([t for t, out in zip(observed.times, held, strict=True) if out],
                       [v for v, out in zip(observed.values, held, strict=True) if out])
             for held in folds(split, observed)]
    return parts[0] if len(parts) == 1 else hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def measures(observed: list[float], predicted: list[float], reference: float | list[float]
             ) -> dict[str, float | None]:
    """Each measure of ``predicted`` against ``observed``. ``reference`` is the value R² is counted from:
    the training mean with a split (out-of-sample R²; one per row when rows are held out in turn), the
    observed mean without one. Also Theil's split of the mean squared error into bias, unequal variation
    and unequal covariation (Sterman 1984)."""
    n = len(observed)
    refs = reference if isinstance(reference, list) else [reference] * n
    errors = [p - o for p, o in zip(predicted, observed, strict=True)]
    mse = sum(e * e for e in errors) / n
    ss_ref = sum((o - r) ** 2 for o, r in zip(observed, refs, strict=True))
    out: dict[str, float | None] = {
        "rmse": math.sqrt(mse), "mae": sum(abs(e) for e in errors) / n, "bias": sum(errors) / n,
        "r2": 1 - (mse * n) / ss_ref if ss_ref > 0 else None,
        "theil_bias": None, "theil_variation": None, "theil_covariation": None,
    }
    if mse > 0 and n > 1:
        mean_o, mean_p = sum(observed) / n, sum(predicted) / n
        sd_o = math.sqrt(sum((o - mean_o) ** 2 for o in observed) / n)
        sd_p = math.sqrt(sum((p - mean_p) ** 2 for p in predicted) / n)
        bias, variation = (mean_p - mean_o) ** 2 / mse, (sd_p - sd_o) ** 2 / mse
        out.update(theil_bias=bias, theil_variation=variation, theil_covariation=max(0.0, 1 - bias - variation))
    return out


def probability_measures(observed: list[int], probabilities: list[list[float]]) -> dict[str, float | None]:
    """Log loss, the Brier score over every state, and accuracy (the likeliest state is the observed one)."""
    n = len(observed)
    floor = 1e-12  # a state the model rules out and the data shows: a large loss, not an infinite one
    return {
        "log-loss": -sum(math.log(max(p[o], floor)) for o, p in zip(observed, probabilities, strict=True)) / n,
        "brier": sum(sum((q - (1.0 if i == o else 0.0)) ** 2 for i, q in enumerate(p))
                     for o, p in zip(observed, probabilities, strict=True)) / n,
        "accuracy": sum(1.0 for o, p in zip(observed, probabilities, strict=True) if p[o] >= max(p)) / n,
    }


@dataclass
class _Row:
    """One held-out row with what the model and the naive forecast said for it."""

    time: float
    observed: float
    predicted: float = 0.0
    reference: float = 0.0  # what R² is counted from
    naive: float = 0.0
    probabilities: list[float] | None = None
    naive_probabilities: list[float] | None = None
    interval: tuple[float, float, float, float] | None = None


def _score(measure: str, rows: list[_Row], *, naive: bool = False) -> float | None:
    """The measure over ``rows``, for the model or for the naive forecast."""
    if measure == "coverage":
        return None if naive else sum(1.0 for r in rows if r.interval and r.interval[0] <= r.observed <= r.interval[1]
                                      ) / len(rows)
    if measure in PROBABILITY:
        given = [(r.naive_probabilities if naive else r.probabilities) or [] for r in rows]
        return probability_measures([int(r.observed) for r in rows], given)[measure]
    got = measures([r.observed for r in rows], [r.naive if naive else r.predicted for r in rows],
                   [r.reference for r in rows])[measure]
    return abs(got) if measure == "bias" and got is not None else got


def _interval(measure: str, rows: list[_Row], seed: int | None) -> tuple[float, float] | None:
    """A 95% interval on the measure: the measure over the held-out rows resampled with replacement."""
    if len(rows) < 5:
        return None
    rng = random.Random(seed if seed is not None else SEED)
    found = sorted(v for v in (_score(measure, rng.choices(rows, k=len(rows))) for _ in range(_RESAMPLES))
                   if v is not None)
    if len(found) < _RESAMPLES // 2:
        return None
    return found[int(0.025 * len(found))], found[min(len(found) - 1, int(0.975 * len(found)))]


def _frequencies(values: list[float], states: list[str]) -> list[float]:
    """How often each state was seen, with one added to each count so none is ruled out."""
    counts = [1.0 + sum(1 for v in values if int(v) == i) for i in range(len(states))]
    return [c / sum(counts) for c in counts]


def _prepare(test: ModelTest, paths: ProjectPaths) -> tuple[Any, Observed]:
    data, c = test.data, test.criterion
    if data is None:
        raise ValueError("a test against data names the dataset and the column to compare")
    tester = _tester(test.model_type)
    if data.measure not in tester.MEASURES:
        raise ValueError(f"{test.model_type} is measured against data by {', '.join(tester.MEASURES)}, not "
                         f"{data.measure}")
    for said in ("expect", "equals", "tolerance", "rank"):
        if getattr(c, said) is not None:
            raise ValueError("a test against data holds a measure to a threshold (--max, or --min for R², accuracy "
                             "and coverage): `latris test kinds` says what each kind holds")
    if c.min is not None and c.max is not None:
        raise ValueError("a test against data has one threshold: an upper one, or a lower one for R², accuracy "
                         "and coverage")
    larger = data.measure in _LARGER
    if (c.min is not None and not larger) or (c.max is not None and larger):
        raise ValueError("R², accuracy and coverage are held above a threshold (--min); the other measures are "
                         "held below one (--max)")
    if data.measure == "coverage" and c.min is None:
        raise ValueError("a coverage test says the share of held-out observations the 90% interval must hold "
                         "(--min): there is no naive forecast to beat")
    if test.setup.changes or test.setup.sweep is not None:
        raise ValueError("a test against data runs the model as it stands: it changes no input")
    observed = tester.observations(paths, data, test.observe.target_id, **asked(tester, test))
    sets = folds(data.split, observed)
    held = sum(sum(s) for s in sets)
    if held < 2:
        raise ValueError(f"the split holds out {held} row{'s' if held != 1 else ''}: a measure needs at least two")
    if data.split.design != "none" and any(all(s) for s in sets):
        raise ValueError("the split leaves no rows to learn from"
                         + (": every row is after the time given" if data.split.design == "temporal" else ""))
    training = min(len(s) - sum(s) for s in sets)
    if data.split.fit and training < len(data.split.fit) + 1:
        raise ValueError(f"{training} training rows are too few to fit {len(data.split.fit)} values")
    tester.check(paths, data, test.observe.target_id, **asked(tester, test))
    return tester, observed


def _check(test: ModelTest, paths: ProjectPaths) -> None:
    _prepare(test, paths)


def _fold_rows(data: DataSetup, observed: Observed, held: list[bool], found: Evaluation) -> list[_Row]:
    """The held-out rows of one set, each with the model's answer and the naive forecast's."""
    training = [v for v, out in zip(observed.values, held, strict=True) if not out]
    kept = [(t, v) for t, v, out in zip(observed.times, observed.values, held, strict=True) if out]
    learned = training or [v for _, v in kept]
    mean = sum(learned) / len(learned)
    naive = training[-1] if data.split.design == "temporal" else mean
    frequencies = _frequencies(learned, observed.states) if observed.states else None
    rows = []
    for i, (t, v) in enumerate(kept):
        rows.append(_Row(
            time=t, observed=v, predicted=found.predicted[i] if found.predicted else 0.0, reference=mean,
            naive=naive, probabilities=found.probabilities[i] if found.probabilities else None,
            naive_probabilities=frequencies, interval=found.intervals[i] if found.intervals else None))
    return rows


def _naive_is(data: DataSetup, states: bool) -> str:
    if states:
        return "how often each state " + ("was seen in the training rows" if data.split.design != "none"
                                          else "is seen in these rows")
    if data.split.design == "temporal":
        return "the last value before the split"
    return "the mean of the training rows" if data.split.design != "none" else "the mean of the observations"


def _held(test: ModelTest, got: float, baseline: float | None) -> tuple[bool, str]:
    """Whether the criterion held, and the criterion in words."""
    c, data = test.criterion, test.data
    assert data is not None
    name = _measure_name(data)
    if c.max is not None:
        return got <= c.max, f"the test requires {name} of at most {number(c.max)}"
    if c.min is not None:
        return got >= c.min, f"the test requires {name} of at least {number(c.min)}"
    assert baseline is not None
    better = got > baseline if data.measure in _LARGER else got < baseline
    return better, "no threshold was set, so the test asks only that the model beat the naive forecast"


def _run(test: ModelTest, paths: ProjectPaths) -> Measured:
    data = test.data
    try:
        tester, observed = _prepare(test, paths)
        assert data is not None
        if held_hash(data.split, observed) != data.held_out:
            return Measured("inconclusive", "The test could not be run: the held-out rows are not the ones the "
                            "test was written for (the dataset has changed). Write the test again for the "
                            "dataset as it is.")
        rows: list[_Row] = []
        found = Evaluation()
        sets = folds(data.split, observed)
        for held in sets:
            found = tester.evaluate(paths, data, test.observe.target_id, held, **asked(tester, test))
            rows += _fold_rows(data, observed, held, found)
    except ValueError as exc:
        return Measured("inconclusive", f"The test could not be run: {exc}")
    wanted = test.criterion.min_rows
    if wanted is not None and len(rows) < wanted:
        return Measured("inconclusive", f"The test could not decide: its criterion asks for at least {wanted} "
                        f"held-out rows, and the split holds out {len(rows)}.")
    got, baseline = _score(data.measure, rows), _score(data.measure, rows, naive=True)
    name = _measure_name(data)
    if got is None or (baseline is None and test.criterion.max is None and test.criterion.min is None):
        return Measured("inconclusive", f"The test could not decide: {name} can't be computed on these rows "
                        "(the observations don't vary).")
    held_ok, required = _held(test, got, baseline)
    units = observed.units if data.measure in ("rmse", "mae", "bias") else None

    def shown(x: float | None) -> str:
        return "not computable" if x is None else with_units(number(x), units or "")

    split = data.split
    after = f" after {data.time} {number(split.after)}" if split.after is not None else ""
    turns = f", held out in {len(sets)} turns" if len(sets) > 1 else ""
    count = f"{len(rows)} {'held-out ' if split.design != 'none' else ''}row{'s' if len(rows) != 1 else ''}"
    against = (f", against {shown(baseline)} for {_naive_is(data, bool(observed.states))}"
               if baseline is not None else "")
    first = f"{name[:1].upper()}{name[1:]} {shown(got)} on {count}{after}{turns}{against}; {required}."
    rest = _beside(test, paths, rows, found, len(observed.times) - sum(sets[-1]))
    return Measured("passed" if held_ok else "failed", " ".join([first, *rest]), got, baseline, units,
                    contaminated=bool(found.fitted_elsewhere))


def _also(data: DataSetup, rows: list[_Row]) -> list[str]:
    """The other measures of the same family, the interval on the measure, and where the error lies."""
    parts = []
    family = PROBABILITY if data.measure in PROBABILITY else QUANTITY if data.measure in QUANTITY else ()
    others = [f"{_measure_name(data, m)} {number(v)}" for m in family
              if m != data.measure and (v := _score(m, rows)) is not None]
    if others:
        parts.append(f"Also: {', '.join(others)}.")
    between = _interval(data.measure, rows, data.split.seed)
    if between is not None:
        parts.append(f"95% interval {number(between[0])} to {number(between[1])}, from the held-out rows "
                     "resampled; it does not decide the test.")
    if data.measure == "coverage":
        inner = sum(1.0 for r in rows if r.interval and r.interval[2] <= r.observed <= r.interval[3]) / len(rows)
        parts.append(f"The 50% interval holds {inner:.0%} of them. Intervals that hold fewer than they claim are "
                     "too narrow; ones that hold more are too wide.")
    if data.measure in QUANTITY:
        theil = measures([r.observed for r in rows], [r.predicted for r in rows], [r.reference for r in rows])
        if theil["theil_bias"] is not None:
            parts.append(f"Of the squared error, {theil['theil_bias']:.0%} is bias, {theil['theil_variation']:.0%} "
                         f"unequal variation and {theil['theil_covariation']:.0%} unequal covariation (Theil).")
        if data.split.design == "leave-one-out":
            worst = max(rows, key=lambda r: abs(r.predicted - r.observed))
            at = f"{data.time} {number(worst.time)}" if data.time else f"row {int(worst.time) + 1}"
            parts.append(f"The row the model misses by most when it is left out is at {at} "
                         f"(by {number(abs(worst.predicted - worst.observed))}).")
    return parts


def _beside(test: ModelTest, paths: ProjectPaths, rows: list[_Row], found: Evaluation, training: int) -> list[str]:
    """What is reported with the measure: the other measures, an interval on it, where the error lies, what
    was fitted, whether the rows were really unseen, and how many times they have been looked at."""
    from latris.operations import model_tests

    data = test.data
    assert data is not None
    parts = _also(data, rows)
    if found.fitted:
        each = " (in the last turn)" if data.split.design in _TURNS else ""
        # A quantity fitted shows its value; a table learned is named.
        what = ", ".join(k if data.measure in PROBABILITY else f"{k} {number(v)}" for k, v in found.fitted.items())
        parts.append(f"Fitted on the {training} training rows{each}: {what}.")
    if found.fitted_elsewhere:
        from latris.operations.targets import names

        labels = names(paths)
        parts.append("Not out of sample: " + ", ".join(labels.get(i, i) for i in found.fitted_elsewhere)
                     + (" was" if len(found.fitted_elsewhere) == 1 else " were")
                     + " fitted to this dataset outside the test, held-out rows included.")
    times = 1 + sum(1 for r in model_tests.runs(paths) if r.test_id == test.id)
    if times > 1:
        parts.append(f"These rows have now been evaluated {times} times: one evaluation is a test; many, "
                     "with changes in between, is a fit.")
    return parts


def _split_words(data: DataSetup, names: dict[str, str]) -> str:
    split = data.split
    said = {
        "none": ", every row (the model's values did not come from it)",
        "temporal": f", rows after {data.time} {number(split.after or 0)} held out",
        "holdout": f", {(split.fraction or HOLDOUT_FRACTION):.0%} of rows held out (seed {split.seed})",
        "k-fold": f", each of {split.k} parts held out in turn (seed {split.seed})",
        "leave-one-out": ", each row held out in turn",
        "grouped": f", each {split.group} held out in turn",
    }[split.design]
    if split.fit:
        said += "; " + ", ".join(names.get(i, i) for i in split.fit) + " fitted on the " + (
            "rows before" if split.design == "temporal" else "training rows")
    return said


def _words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    data, c = test.data, test.criterion
    what = _name(test.observe.target_id, test.observe.cell, names)
    if data is None:
        return "", what
    only = "".join(f", {column} {value}" for column, value in data.where.items())
    setup = f"{names.get(data.dataset_id, 'the dataset')} ({data.column}{only})" + _split_words(data, names)
    name = _measure_name(data)
    rows = f", on at least {c.min_rows} rows" if c.min_rows is not None else ""
    if c.max is not None:
        return setup, f"{what}: {name} at most {number(c.max)}{rows}"
    if c.min is not None:
        return setup, f"{what}: {name} at least {number(c.min)}{rows}"
    return setup, f"{what}: {name} better than a naive forecast's{rows}"


def _needs_time(model_type: str) -> tuple[str, ...]:
    """A model that runs over time is compared with a dataset at its time column; a case of one that doesn't is
    a row (``TIMELESS``)."""
    try:
        tester = _tester(model_type)
    except ValueError:
        return ()
    return () if getattr(tester, "TIMELESS", False) else ("time",)


HELD_OUT_FIT = register(Kind(
    name="held-out-fit", step=STEP, title="Fit to held-out data",
    holds="An output matches observations the model was not fitted to, by a measure held to a threshold "
          "(or, with none, better than a naive forecast).",
    unable=unable, prepare=_check, run=_run, words=_words,
    options=Options(
        required=("observe", "dataset"),
        optional=("cell", "state", "time", "column", "hold_out_after", "split", "fraction", "folds", "seed",
                  "group_by", "where", "min_rows", "fit", "fit_column", "log_scale", "measure", "min", "max"),
        edits=("min", "max", "clear"), required_in=_needs_time),
))
