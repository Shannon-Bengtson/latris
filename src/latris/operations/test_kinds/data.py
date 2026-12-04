"""Tests against data: the model's output against observations it was not fitted to.

``held-out-fit`` compares one output with one column of a dataset over time, on the rows the split
holds out, and reports a measure beside the same measure for a naive forecast. The split is the test's
own: the version of the dataset and a hash of the held-out rows are recorded when the test is written,
and a run on a dataset that has changed since is inconclusive. Fitting for the test happens inside it,
on the training rows only. A model type can have these when it declares ``Formalism.data_tester``.

The criterion is the person's: a threshold on the measure, with their reason. Latris ships none. With no
threshold, the test asks only that the model beat the naive forecast, and says that this default was
used. Design: ``docs/engineering/MODEL_TESTING.md`` → "Tests against data".
"""

from __future__ import annotations

import hashlib
import importlib
import math
from dataclasses import dataclass, field
from typing import Any

from latris.operations import formalisms
from latris.operations._units import with_units
from latris.operations.test_kinds import Kind, Measured, register
from latris.operations.test_kinds.behaviour import _name, number
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import DataSetup, ModelTest

STEP = "test.data"

MEASURES = {"rmse": "RMSE", "mae": "mean absolute error", "bias": "bias (mean error)", "r2": "R²"}


def _measure_name(data: DataSetup, measure: str | None = None) -> str:
    measure = measure or data.measure
    # R² counted from the training mean is out of sample; with no split there is no training mean.
    return "out-of-sample R²" if measure == "r2" and data.split.design != "none" else MEASURES[measure]
# The measures where smaller is better; R² is the one where larger is.
_SMALLER = ("rmse", "mae", "bias")


@dataclass(frozen=True)
class Observed:
    """The observed series a test reads, in time order, and which rows are held out."""

    times: list[float]
    values: list[float]
    held_out: list[bool]
    units: str | None = None


@dataclass(frozen=True)
class Evaluation:
    """What a model type's data tester found: its values at the held-out times."""

    predicted: list[float]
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


def rows_hash(times: list[float], values: list[float]) -> str:
    """A hash of held-out rows: the times and the observed values, in time order."""
    text = ";".join(f"{t!r},{v!r}" for t, v in zip(times, values, strict=True))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def split_rows(observed: Observed) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """(training rows, held-out rows), each (time, value)."""
    rows = list(zip(observed.times, observed.values, observed.held_out, strict=True))
    return [(t, v) for t, v, out in rows if not out], [(t, v) for t, v, out in rows if out]


def measures(observed: list[float], predicted: list[float], reference: float) -> dict[str, float | None]:
    """Each measure of ``predicted`` against ``observed``. ``reference`` is the value R² is counted from:
    the training mean with a split (out-of-sample R²), the observed mean without one. Also Theil's split
    of the mean squared error into bias, unequal variation and unequal covariation (Sterman 1984)."""
    n = len(observed)
    errors = [p - o for p, o in zip(predicted, observed, strict=True)]
    mse = sum(e * e for e in errors) / n
    ss_ref = sum((o - reference) ** 2 for o in observed)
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


def _prepare(test: ModelTest, paths: ProjectPaths) -> tuple[Any, Observed]:
    data, c = test.data, test.criterion
    if data is None:
        raise ValueError("a test against data names the dataset, its time column and the column to compare")
    for said in ("expect", "equals", "tolerance", "rank"):
        if getattr(c, said) is not None:
            raise ValueError("a test against data holds a measure to a threshold (--max, or --min for R²): "
                             "`latris test kinds` says what each kind holds")
    if c.min is not None and c.max is not None:
        raise ValueError("a test against data has one threshold: an upper one, or for R² a lower one")
    if (c.min is not None) != (data.measure == "r2") and (c.min is not None or c.max is not None):
        raise ValueError("R² is held above a threshold (--min); RMSE, mean absolute error and bias are held "
                         "below one (--max)")
    if test.setup.changes or test.setup.sweep is not None:
        raise ValueError("a test against data runs the model as it stands: it changes no input")
    tester = _tester(test.model_type)
    observed = tester.observations(paths, data, test.observe.target_id)
    training, held = split_rows(observed)
    if len(held) < 2:
        raise ValueError(f"the split holds out {len(held)} row{'s' if len(held) != 1 else ''}: a measure needs "
                         "at least two")
    if data.split.design == "temporal" and not training:
        raise ValueError("the split leaves no rows to learn from: every row is after the time given")
    if data.split.fit and len(training) < len(data.split.fit) + 1:
        raise ValueError(f"{len(training)} training rows are too few to fit {len(data.split.fit)} values")
    tester.check(paths, data, test.observe.target_id)
    return tester, observed


def _check(test: ModelTest, paths: ProjectPaths) -> None:
    _prepare(test, paths)


def _naive(data: DataSetup, training: list[tuple[float, float]], held: list[tuple[float, float]]) -> tuple[float, str]:
    """The naive forecast for every held-out row, and what it is."""
    if data.split.design == "temporal":
        return training[-1][1], "the last value before the split"
    return sum(v for _, v in held) / len(held), "the mean of the observations"


def _value(measure: str, found: dict[str, float | None]) -> float | None:
    got = found[measure]
    return abs(got) if measure == "bias" and got is not None else got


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
    better = got < baseline if data.measure in _SMALLER else got > baseline
    return better, "no threshold was set, so the test asks only that the model beat the naive forecast"


def _run(test: ModelTest, paths: ProjectPaths) -> Measured:
    data = test.data
    try:
        tester, observed = _prepare(test, paths)
        assert data is not None
        training, held = split_rows(observed)
        if rows_hash([t for t, _ in held], [v for _, v in held]) != data.held_out:
            return Measured("inconclusive", "The test could not be run: the held-out rows are not the ones the "
                            "test was written for (the dataset has changed). Write the test again for the "
                            "dataset as it is.")
        found = tester.evaluate(paths, data, test.observe.target_id)
    except ValueError as exc:
        return Measured("inconclusive", f"The test could not be run: {exc}")
    values = [v for _, v in held]
    naive, naive_is = _naive(data, training, held)
    reference = sum(v for _, v in training) / len(training) if training else sum(values) / len(values)
    mine = measures(values, found.predicted, reference)
    got = _value(data.measure, mine)
    baseline = _value(data.measure, measures(values, [naive] * len(values), reference))
    name = _measure_name(data)
    if got is None or (baseline is None and test.criterion.max is None and test.criterion.min is None):
        return Measured("inconclusive", f"The test could not decide: {name} can't be computed on these rows "
                        "(the observations don't vary).")
    held_ok, required = _held(test, got, baseline)
    units = None if data.measure == "r2" else observed.units

    def shown(x: float | None) -> str:
        return "not computable" if x is None else with_units(number(x), units or "")

    after = f" after {data.time} {number(data.split.after)}" if data.split.after is not None else ""
    rows = f"{len(held)} {'held-out ' if training else ''}row{'s' if len(held) != 1 else ''}"
    first = (f"{name[:1].upper()}{name[1:]} {shown(got)} on {rows}{after}, against {shown(baseline)} for "
             f"{naive_is}; {required}.")
    rest = _beside(test, paths, mine, found, len(training))
    return Measured("passed" if held_ok else "failed", " ".join([first, *rest]), got, baseline, units)


def _beside(test: ModelTest, paths: ProjectPaths, mine: dict[str, float | None], found: Evaluation,
            training: int) -> list[str]:
    """What is reported with the measure: the other measures, where the error lies, what was fitted, whether
    the rows were really unseen, and how many times they have been looked at."""
    from latris.operations import model_tests

    data = test.data
    assert data is not None
    parts = []
    others = [f"{_measure_name(data, m)} {number(v)}" for m in MEASURES
              if m != data.measure and (v := mine[m]) is not None]
    if others:
        parts.append(f"Also: {', '.join(others)}.")
    if mine["theil_bias"] is not None:
        parts.append(f"Of the squared error, {mine['theil_bias']:.0%} is bias, {mine['theil_variation']:.0%} "
                     f"unequal variation and {mine['theil_covariation']:.0%} unequal covariation (Theil).")
    if found.fitted:
        parts.append(f"Fitted on the {training} training rows: "
                     + ", ".join(f"{k} {number(v)}" for k, v in found.fitted.items()) + ".")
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


def _words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    data, c = test.data, test.criterion
    what = _name(test.observe.target_id, test.observe.cell, names)
    if data is None:
        return "", what
    dataset = names.get(data.dataset_id, "the dataset")
    setup = f"{dataset} ({data.column})"
    if data.split.design == "temporal":
        setup += f", rows after {data.time} {number(data.split.after or 0)} held out"
        if data.split.fit:
            setup += "; " + ", ".join(names.get(i, i) for i in data.split.fit) + " fitted on the rows before"
    else:
        setup += ", every row (the model's values did not come from it)"
    name = _measure_name(data)
    if c.max is not None:
        return setup, f"{what}: {name} at most {number(c.max)}"
    if c.min is not None:
        return setup, f"{what}: {name} at least {number(c.min)}"
    return setup, f"{what}: {name} better than a naive forecast's"


HELD_OUT_FIT = register(Kind(
    name="held-out-fit", step=STEP, title="Fit to held-out data",
    holds="An output matches observations the model was not fitted to, by a measure held to a threshold "
          "(or, with none, better than a naive forecast).",
    unable=unable, prepare=_check, run=_run, words=_words,
))
