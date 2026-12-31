"""The order-dependent step templates, against answers worked by hand (issue #356).

The table: two stations by date. Station A has no row for 4 January; B has every day. Its rows are
stored out of order, and its index isn't 0..n-1, so a template that relied on either would show it.

    date     A: x   y      B: x    y
    1 Jan       1   1         10   -
    2 Jan       2   -         30   5
    3 Jan       4   -         60   -
    4 Jan       (no row)     100   -
    5 Jan       8   -        150   7
"""

from __future__ import annotations

import ast
import inspect
import math
import pkgutil
import re
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pandas as pd
import pytest

from latris import step_templates
from latris.step_templates.cumulative_sum import cumulative_sum
from latris.step_templates.difference import difference
from latris.step_templates.fill_missing import fill_missing
from latris.step_templates.lag import lag
from latris.step_templates.percent_change import percent_change
from latris.step_templates.rolling import rolling
from tests.step_templates._inputs import data_arguments

NAN = float("nan")
PACKAGE = Path(step_templates.__file__).parent
ORDER_DEPENDENT = ["lag", "difference", "percent_change", "cumulative_sum", "rolling", "fill_missing"]
TEMPLATES = {
    "lag": lag,
    "difference": difference,
    "percent_change": percent_change,
    "cumulative_sum": cumulative_sum,
    "rolling": rolling,
    "fill_missing": fill_missing,
}
# The least each template needs besides order, by and every.
NEEDS = {
    "lag": {"column": "x"},
    "difference": {"column": "x"},
    "percent_change": {"column": "x"},
    "cumulative_sum": {"column": "x"},
    "rolling": {"column": "x", "window": 2, "statistic": "mean"},
    "fill_missing": {"column": "y", "method": "forward"},
}
OUT = {
    "lag": "x_lag1",
    "difference": "x_diff1",
    "percent_change": "x_pct1",
    "cumulative_sum": "x_cumsum",
    "rolling": "x_rolling2_mean",
    "fill_missing": "y",
}

ROWS = [  # (station, day, x, y): stored out of order
    ("B", 3, 60.0, NAN),
    ("A", 5, 8.0, NAN),
    ("A", 1, 1.0, 1.0),
    ("B", 1, 10.0, NAN),
    ("B", 5, 150.0, 7.0),
    ("A", 3, 4.0, NAN),
    ("B", 2, 30.0, 5.0),
    ("B", 4, 100.0, NAN),
    ("A", 2, 2.0, NAN),
]
# Read every answer below in this order.
READ = [("A", 1), ("A", 2), ("A", 3), ("A", 5), ("B", 1), ("B", 2), ("B", 3), ("B", 4), ("B", 5)]


def _table() -> pd.DataFrame:
    station, day, x, y = zip(*ROWS, strict=True)
    return pd.DataFrame(
        {
            "station": station,
            "date": pd.to_datetime([f"2024-01-0{d}" for d in day]),
            "x": x,
            "y": y,
        },
        index=[70 + i * 3 for i in range(len(ROWS))],
    )


def _read(result: pd.DataFrame, column: str) -> list[float]:
    """``column`` in the order of READ."""
    by_key = {(s, d.day): v for s, d, v in zip(result["station"], result["date"], result[column], strict=True)}
    return [by_key[key] for key in READ]


def _same(got: list[float], want: list[float]) -> bool:
    return len(got) == len(want) and all(
        (math.isnan(g) and math.isnan(w)) if (isinstance(w, float) and math.isnan(w)) else g == pytest.approx(w)
        for g, w in zip(got, want, strict=True)
    )


DAILY = {"order": "date", "by": "station", "every": "1D"}
ROWWISE = {"order": "date", "by": "station", "gaps": "by-position"}

#                                                              A: 1    2    3    5    B: 1     2     3     4      5
CASES = [
    ("lag, daily", lag, {"column": "x", **DAILY}, "x_lag1", [NAN, 1, 2, NAN, NAN, 10, 30, 60, 100]),
    ("lag, by row", lag, {"column": "x", **ROWWISE}, "x_lag1", [NAN, 1, 2, 4, NAN, 10, 30, 60, 100]),
    ("lag of 2", lag, {"column": "x", "periods": 2, **DAILY}, "x_lag2", [NAN, NAN, 1, 4, NAN, NAN, 10, 30, 60]),
    ("lead", lag, {"column": "x", "periods": -1, **DAILY}, "x_lead1", [2, 4, NAN, NAN, 30, 60, 100, 150, NAN]),
    ("difference", difference, {"column": "x", **DAILY}, "x_diff1", [NAN, 1, 2, NAN, NAN, 20, 30, 40, 50]),
    (
        "difference, by row",
        difference,
        {"column": "x", **ROWWISE},
        "x_diff1",
        [NAN, 1, 2, 4, NAN, 20, 30, 40, 50],
    ),
    (
        "percent change",
        percent_change,
        {"column": "x", **DAILY},
        "x_pct1",
        [NAN, 1, 1, NAN, NAN, 2, 1, 40 / 60, 0.5],
    ),
    (
        "cumulative sum",
        cumulative_sum,
        {"column": "x", **DAILY},
        "x_cumsum",
        [1, 3, 7, NAN, 10, 40, 100, 200, 350],
    ),
    (
        "cumulative sum, by row",
        cumulative_sum,
        {"column": "x", **ROWWISE},
        "x_cumsum",
        [1, 3, 7, 15, 10, 40, 100, 200, 350],
    ),
    (
        "rolling mean of 2",
        rolling,
        {"column": "x", "window": 2, "statistic": "mean", **DAILY},
        "x_rolling2_mean",
        [NAN, 1.5, 3, NAN, NAN, 20, 45, 80, 125],
    ),
    (
        "rolling mean of 2, partial windows",
        rolling,
        {"column": "x", "window": 2, "statistic": "mean", "min_periods": 1, **DAILY},
        "x_rolling2_mean",
        [1, 1.5, 3, 8, 10, 20, 45, 80, 125],
    ),
    (
        "rolling sum of 3, by row",
        rolling,
        {"column": "x", "window": 3, "statistic": "sum", **ROWWISE},
        "x_rolling3_sum",
        [NAN, NAN, 7, 14, NAN, NAN, 100, 190, 310],
    ),
    (
        "rolling sample std of 3",
        rolling,
        {"column": "x", "window": 3, "statistic": "std", **DAILY},
        "x_rolling3_std",
        # Sample variances: A 1,2,4 -> 7/3; B 10,30,60 -> 1900/3; 30,60,100 -> 3700/3; 60,100,150 -> 6100/3.
        [NAN, NAN, math.sqrt(7 / 3), NAN, NAN, NAN, math.sqrt(1900 / 3), math.sqrt(3700 / 3), math.sqrt(6100 / 3)],
    ),
    (
        "rolling count of 3, partial windows",
        rolling,
        {"column": "x", "window": 3, "statistic": "count", "min_periods": 1, **DAILY},
        "x_rolling3_count",
        [1, 2, 3, 2, 1, 2, 3, 3, 3],
    ),
    (
        "rolling median of 3, by row",
        rolling,
        {"column": "x", "window": 3, "statistic": "median", **ROWWISE},
        "x_rolling3_median",
        [NAN, NAN, 2, 4, NAN, NAN, 30, 60, 100],
    ),
    (
        "fill forward",
        fill_missing,
        {"column": "y", "method": "forward", **DAILY},
        "y",
        [1, 1, 1, 1, NAN, 5, 5, 5, 7],
    ),
    (
        "fill forward, at most a day",
        fill_missing,
        {"column": "y", "method": "forward", "limit": 1, **DAILY},
        "y",
        [1, 1, NAN, NAN, NAN, 5, 5, NAN, 7],
    ),
    (
        "fill forward, at most two days",
        fill_missing,
        {"column": "y", "method": "forward", "limit": 2, **DAILY},
        "y",
        [1, 1, 1, NAN, NAN, 5, 5, 5, 7],
    ),
    (
        "fill forward, at most two rows",
        fill_missing,
        {"column": "y", "method": "forward", "limit": 2, **ROWWISE},
        "y",
        [1, 1, 1, NAN, NAN, 5, 5, 5, 7],
    ),
    (
        "fill backward",
        fill_missing,
        {"column": "y", "method": "backward", **DAILY},
        "y",
        [1, NAN, NAN, NAN, 5, 5, 7, 7, 7],
    ),
    (
        "fill backward into a new column, at most a day",
        fill_missing,
        {"column": "y", "method": "backward", "limit": 1, "into": "y_filled", **DAILY},
        "y_filled",
        [1, NAN, NAN, NAN, 5, 5, NAN, 7, 7],
    ),
]


@pytest.mark.parametrize(("what", "template", "settings", "out", "want"), CASES, ids=[c[0] for c in CASES])
def test_the_answer_worked_by_hand(what, template, settings, out, want):
    got = _read(template(_table(), **settings), out)
    assert _same(got, want), f"{what}: got {got}, want {want}"


@pytest.mark.parametrize(("what", "template", "settings", "out", "want"), CASES, ids=[c[0] for c in CASES])
def test_sorted_or_not_the_answer_is_the_same(what, template, settings, out, want):
    table = _table()
    ordered = table.sort_values(["station", "date"])
    reverse = table.iloc[::-1]
    for other in (ordered, reverse):
        assert _same(_read(template(other, **settings), out), want), what


@pytest.mark.parametrize(("what", "template", "settings", "out", "want"), CASES, ids=[c[0] for c in CASES])
def test_the_input_is_unchanged_and_the_rows_keep_their_order(what, template, settings, out, want):
    table = _table()
    before = table.copy(deep=True)
    result = template(table, **settings)
    pd.testing.assert_frame_equal(table, before)
    assert list(result.index) == list(table.index)
    kept = [c for c in table.columns if c != out]  # every column but the one it fills
    pd.testing.assert_frame_equal(result[kept], before[kept])


def test_no_value_crosses_from_one_station_to_the_other():
    # Row-wise without groups, B's first lag would be A's last value (the bug the issue names).
    result = lag(_table(), column="x", **ROWWISE)
    first_b = result[(result["station"] == "B") & (result["date"] == "2024-01-01")]["x_lag1"]
    assert first_b.isna().all()
    result = fill_missing(_table(), column="y", method="forward", **ROWWISE)
    first_b = result[(result["station"] == "B") & (result["date"] == "2024-01-01")]["y"]
    assert first_b.isna().all()


def test_a_duplicated_index_is_kept():
    table = _table().set_axis([1, 1, 2, 2, 3, 3, 4, 4, 5])
    for name, template in TEMPLATES.items():
        result = template(table, **NEEDS[name], **DAILY)
        assert list(result.index) == list(table.index), name
        assert _same(_read(result, OUT[name]), _read(template(_table(), **NEEDS[name], **DAILY), OUT[name])), name


def test_a_numeric_order_with_no_groups():
    table = pd.DataFrame({"t": [30, 0, 10, 40], "v": [4.0, 1.0, 2.0, 8.0]})
    result = lag(table, column="v", order="t", every=10)
    assert _same(list(result["v_lag1"]), [NAN, NAN, 1, 4])
    result = cumulative_sum(table, column="v", order="t", every=10)
    assert _same(list(result["v_cumsum"]), [NAN, 1, 3, NAN])
    result = difference(table, column="v", order="t", gaps="by-position")
    assert _same(list(result["v_diff1"]), [2, NAN, 1, 4])


# Fractional steps (the batch's review, #376): 0.2 + 0.1 is 0.30000000000000004, not 0.3, so a step
# matched exactly would make a gap of every row. The answer must be the one the same table gives with
# its times as whole numbers (tenths), where nothing is rounded.
FRACTIONAL = [  # (place, tenths, v): stored out of order, with a gap at 0.4 for "a"
    ("b", 3, 5.0),
    ("a", 1, 1.0),
    ("a", 5, 9.0),
    ("b", 1, 2.0),
    ("a", 2, 2.0),
    ("b", 2, NAN),
    ("a", 3, 4.0),
    ("b", 4, 7.0),
]
FRACTIONAL_RUNS = {
    "lag": {"column": "v"},
    "lead": {"column": "v", "periods": -1},
    "difference": {"column": "v"},
    "percent_change": {"column": "v"},
    "cumulative_sum": {"column": "v"},
    "rolling": {"column": "v", "window": 2, "statistic": "mean", "min_periods": 1},
    "fill_missing": {"column": "v", "method": "forward", "limit": 1},
}


def _fractional(offset: float = 0.0, scale: float = 0.1) -> pd.DataFrame:
    place, tenths, v = zip(*FRACTIONAL, strict=True)
    return pd.DataFrame({"place": place, "t": [offset + n * scale for n in tenths], "v": v}, index=range(10, 18))


def _run(name, table, **settings):
    template = lag if name == "lead" else TEMPLATES[name]
    return template(table, **FRACTIONAL_RUNS[name], **settings)


@pytest.mark.parametrize("name", list(FRACTIONAL_RUNS))
@pytest.mark.parametrize("offset", [0.0, 1000.0])
def test_fractional_steps_give_the_answer_whole_ones_do(name, offset):
    tenths = _fractional(offset=offset * 10, scale=1.0).astype({"t": "int64"})
    want = _run(name, tenths, order="t", by="place", every=1)
    got = _run(name, _fractional(offset=offset), order="t", by="place", every=0.1)
    out = [c for c in got.columns if c not in ("place", "t")]
    pd.testing.assert_frame_equal(got[out], want[out])
    assert not got[out[-1]].isna().all(), "every row a gap: the steps weren't matched"


# A column named like something a template uses inside (the batch's review, #389): cumulative_sum
# kept the values to total in a helper column "value", so a table ordered or grouped by a column of
# that name was totalled in the wrong order, and the fractional match kept row numbers in
# "__latris_row__". The templates now add no helper column; whatever the table's columns are called,
# the answer is the one the same table gives under plain names.
AWKWARD_NAMES = ["value", "__latris_row__", "index", "level_0", "key_0", "0", "_merge", "t_x", "v_y"]
SPACINGS = {
    "whole steps": ({"t": "int64"}, 1.0, {"every": 1}),
    "fractional steps": ({}, 0.1, {"every": 0.1}),
    "by position": ({}, 0.1, {"gaps": "by-position"}),
}


@pytest.mark.parametrize("name", list(FRACTIONAL_RUNS))
@pytest.mark.parametrize("spacing", list(SPACINGS))
@pytest.mark.parametrize("awkward", AWKWARD_NAMES)
def test_a_column_named_like_a_helper_changes_nothing(name, spacing, awkward):
    dtypes, scale, settings = SPACINGS[spacing]
    table = _fractional(scale=scale).astype(dtypes)
    plain = {"column": "v", "order": "t", "by": "place"}
    template = lag if name == "lead" else TEMPLATES[name]
    rest = {**FRACTIONAL_RUNS[name], **settings, "into": "out"}
    want = template(table, **{**rest, **plain})["out"]
    assert want.notna().any(), "nothing to compare"
    for role, column in plain.items():
        renamed = table.rename(columns={column: awkward})
        before = renamed.copy(deep=True)
        got = template(renamed, **{**rest, **plain, role: awkward})
        pd.testing.assert_series_equal(got["out"], want, obj=f"{name}, {role}={awkward!r}")
        pd.testing.assert_frame_equal(got[list(renamed.columns)], before, obj=f"{name}, {role}={awkward!r}")


def test_a_running_total_ordered_by_a_column_named_value():
    # The review's case: totalled in x's own order this gave [11, 1, 111].
    table = pd.DataFrame({"value": [3, 1, 2], "x": [10, 1, 100]})
    assert list(cumulative_sum(table, column="x", order="value")["x_cumsum"]) == [111, 1, 101]
    table = pd.DataFrame({"value": ["a", "b", "a"], "t": [2, 1, 1], "x": [10, 1, 100]})
    assert list(cumulative_sum(table, column="x", order="t", by="value")["x_cumsum"]) == [110, 1, 100]


# Two group columns (the review of #356, round 1): a sensor at a station. Stations A and B both have a
# sensor 1, and station A has sensors 1 and 2, so grouping by either column alone would mix two series.
#                (station, sensor, day, x, y)
PAIRED_ROWS = [
    ("A", 2, 2, 20.0, NAN),
    ("B", 1, 1, 100.0, 7.0),
    ("A", 1, 1, 1.0, 5.0),
    ("A", 2, 1, 10.0, NAN),
    ("B", 1, 3, 400.0, 8.0),
    ("A", 1, 3, 4.0, NAN),
    ("A", 1, 2, 2.0, NAN),
    ("A", 2, 3, 40.0, 6.0),
    ("B", 1, 2, 200.0, NAN),
]
PAIRED_READ = [(s, n, d) for s, n in (("A", 1), ("A", 2), ("B", 1)) for d in (1, 2, 3)]
#                                                                    A1: 1    2    3  A2: 1    2    3  B1: 1     2     3
PAIRED_CASES = [
    ("lag", lag, {"column": "x"}, "x_lag1", [NAN, 1, 2, NAN, 10, 20, NAN, 100, 200]),
    ("lead", lag, {"column": "x", "periods": -1}, "x_lead1", [2, 4, NAN, 20, 40, NAN, 200, 400, NAN]),
    ("difference", difference, {"column": "x"}, "x_diff1", [NAN, 1, 2, NAN, 10, 20, NAN, 100, 200]),
    ("percent change", percent_change, {"column": "x"}, "x_pct1", [NAN, 1, 1, NAN, 1, 1, NAN, 1, 1]),
    ("running total", cumulative_sum, {"column": "x"}, "x_cumsum", [1, 3, 7, 10, 30, 70, 100, 300, 700]),
    (
        "rolling mean of 2",
        rolling,
        {"column": "x", "window": 2, "statistic": "mean"},
        "x_rolling2_mean",
        [NAN, 1.5, 3, NAN, 15, 30, NAN, 150, 300],
    ),
    ("fill forward", fill_missing, {"column": "y", "method": "forward"}, "y", [5, 5, 5, NAN, NAN, 6, 7, 7, 8]),
    (
        "fill forward one step",
        fill_missing,
        {"column": "y", "method": "forward", "limit": 1},
        "y",
        [5, 5, NAN, NAN, NAN, 6, 7, 7, 8],
    ),
    ("fill backward", fill_missing, {"column": "y", "method": "backward"}, "y", [5, NAN, NAN, 6, 6, 6, 7, 8, 8]),
]
PAIRED_SPACINGS = {
    "dates": (lambda d: pd.Timestamp(f"2024-01-0{d}"), {"every": "1D"}),
    "whole steps": (lambda d: d, {"every": 1}),
    "fractional steps": (lambda d: d * 0.1, {"every": 0.1}),
    "by position": (lambda d: d, {"gaps": "by-position"}),
}


@pytest.mark.parametrize(
    ("what", "template", "settings", "out", "want"), PAIRED_CASES, ids=[c[0] for c in PAIRED_CASES]
)
@pytest.mark.parametrize("spacing", list(PAIRED_SPACINGS))
@pytest.mark.parametrize("by", [["station", "sensor"], ("sensor", "station")], ids=["list", "tuple"])
def test_two_group_columns_keep_each_pair_apart(what, template, settings, out, want, spacing, by):
    when, spaced = PAIRED_SPACINGS[spacing]
    station, sensor, day, x, y = zip(*PAIRED_ROWS, strict=True)
    table = pd.DataFrame({"station": station, "sensor": sensor, "t": [when(d) for d in day], "x": x, "y": y})
    result = template(table, **settings, order="t", by=by, **spaced)
    found = dict(zip(zip(station, sensor, day, strict=True), result[out], strict=True))
    got = [found[key] for key in PAIRED_READ]
    assert _same(got, want), f"{what}, {spacing}: got {got}, want {want}"


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
@pytest.mark.parametrize("by", [{"station"}, {"station": 1}, pd.Series(["station"]), iter(["station"])])
def test_a_by_that_is_no_column_or_list_of_columns_is_refused(name, by):
    with pytest.raises(ValueError, match=f"{name}: by= must be a column's name or a list of them"):
        TEMPLATES[name](_table(), **NEEDS[name], order="date", by=by, every="1D")


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_a_by_naming_no_column_is_refused_whatever_its_type(name):
    with pytest.raises(ValueError, match=f"{name}: there is no column 1"):
        TEMPLATES[name](_table(), **NEEDS[name], order="date", by=1, every="1D")
    with pytest.raises(ValueError, match=f"{name}: there is no column 'sensor'"):
        TEMPLATES[name](_table(), **NEEDS[name], order="date", by=["station", "sensor"], every="1D")


# Large order values (the review of #356, round 2): the tolerance grew with the largest value, so at
# a billion a step of 1 was "within tolerance" of a step of 2 and a missing row was no gap.
@pytest.mark.parametrize("offset", [1e9, 1e12, 4e15])
def test_a_missing_step_is_a_gap_however_large_the_order_values(offset):
    table = pd.DataFrame({"t": [offset, offset + 1, offset + 3], "x": [1.0, 2.0, 4.0]})
    assert _same(list(lag(table, column="x", order="t", every=1)["x_lag1"]), [NAN, 1, NAN])
    assert _same(list(lag(table, column="x", order="t", every=1, periods=-1)["x_lead1"]), [2, NAN, NAN])
    assert _same(list(difference(table, column="x", order="t", every=1)["x_diff1"]), [NAN, 1, NAN])
    assert _same(list(percent_change(table, column="x", order="t", every=1)["x_pct1"]), [NAN, 1, NAN])
    assert _same(list(cumulative_sum(table, column="x", order="t", every=1)["x_cumsum"]), [1, 3, NAN])
    mean = rolling(table, column="x", order="t", every=1, window=2, statistic="mean")
    assert _same(list(mean["x_rolling2_mean"]), [NAN, 1.5, NAN])
    holes = table.assign(x=[1.0, NAN, NAN])
    filled = fill_missing(holes, column="x", order="t", every=1, method="forward", limit=1)
    assert _same(list(filled["x"]), [1, 1, NAN])
    for name, template in TEMPLATES.items():
        with pytest.raises(ValueError, match="evenly spaced"):
            template(table.rename(columns={"x": "y"}).assign(x=table["x"]), **NEEDS[name], order="t")


def test_the_reviews_two_rows_a_billion_along():
    table = pd.DataFrame({"t": [1e9, 1e9 + 2], "x": [1.0, 2.0]})
    assert _same(list(cumulative_sum(table, column="x", order="t", every=1)["x_cumsum"]), [1, NAN])
    assert _same(list(lag(table, column="x", order="t", every=1)["x_lag1"]), [NAN, NAN])


@pytest.mark.parametrize("offset", [1e6, 1e9])
def test_fractional_steps_at_a_large_offset(offset):
    # Quarters are exact in binary and tenths are not: both must find each row's neighbour, and the gap.
    for scale in (0.25, 0.1):
        table = pd.DataFrame({"t": [offset + n * scale for n in (0, 1, 2, 4)], "x": [1.0, 2.0, 4.0, 8.0]})
        assert _same(list(lag(table, column="x", order="t", every=scale)["x_lag1"]), [NAN, 1, 2, NAN]), scale
        assert _same(list(cumulative_sum(table, column="x", order="t", every=scale)["x_cumsum"]), [1, 3, 7, NAN])
        with pytest.raises(ValueError, match="evenly spaced"):
            lag(table, column="x", order="t")
        even = table.iloc[:3]
        assert _same(list(lag(even, column="x", order="t")["x_lag1"]), [NAN, 1, 2]), scale


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_steps_too_fine_for_the_size_of_the_order_values_are_refused(name):
    # At 1e13 neighbouring floating-point numbers are 0.002 apart: too coarse to tell a step of 0.1 from a near miss.
    table = _table().assign(t=[1e13 + n * 0.1 for n in range(9)])
    with pytest.raises(ValueError, match=f"{name}: the order values reach 1e\\+13, too large for steps of 0.1"):
        TEMPLATES[name](table, **NEEDS[name], order="t", every=0.1)
    with pytest.raises(ValueError, match=f"{name}: .*(too large|evenly spaced|share their)"):
        TEMPLATES[name](table, **NEEDS[name], order="t")


# A narrow number type in the order column (the review of #356, round 3): the step was added in the
# column's own type, so at a million a float32 plus 0.01 was the same float32 and each row matched
# itself, and an int8 at 127 plus 1 wrapped round to -128.
def test_a_float32_order_is_stepped_at_full_width():
    t = pd.Series([1_000_000.0, 1_000_000.0625, 1_000_000.125], dtype="float32")
    table = pd.DataFrame({"t": t, "x": [1.0, 2.0, 3.0], "y": [1.0, NAN, NAN]})
    fine = {"order": "t", "every": 0.01}  # no row is 0.01 before another: every row follows a gap
    assert _same(list(lag(table, column="x", **fine)["x_lag1"]), [NAN, NAN, NAN])
    assert _same(list(lag(table, column="x", periods=-1, **fine)["x_lead1"]), [NAN, NAN, NAN])
    assert _same(list(difference(table, column="x", **fine)["x_diff1"]), [NAN, NAN, NAN])
    assert _same(list(percent_change(table, column="x", **fine)["x_pct1"]), [NAN, NAN, NAN])
    assert _same(list(cumulative_sum(table, column="x", **fine)["x_cumsum"]), [1, NAN, NAN])
    mean = rolling(table, column="x", window=2, statistic="mean", min_periods=1, **fine)
    assert _same(list(mean["x_rolling2_mean"]), [1, 2, 3])
    filled = fill_missing(table, column="y", method="forward", limit=1, **fine)
    assert _same(list(filled["y"]), [1, NAN, NAN])
    exact = {"order": "t", "every": 0.0625}  # the spacing the rows do have
    result = lag(table, column="x", **exact)
    assert _same(list(result["x_lag1"]), [NAN, 1, 2])
    assert _same(list(cumulative_sum(table, column="x", **exact)["x_cumsum"]), [1, 3, 6])
    assert result["t"].dtype == "float32" and result["t"].equals(t)  # the column itself is left as it was
    assert _same(list(lag(table, column="x", order="t")["x_lag1"]), [NAN, 1, 2])  # evenly spaced, by row


def test_whole_numbers_in_float32_past_its_exact_range():
    # Past 16,777,216 float32 holds only even numbers: 20,000,000 + 1 stays 20,000,000 there.
    t = pd.Series([20_000_000, 20_000_002, 20_000_004], dtype="float32")
    table = pd.DataFrame({"t": t, "x": [1.0, 2.0, 3.0]})
    assert _same(list(lag(table, column="x", order="t", every=1)["x_lag1"]), [NAN, NAN, NAN])
    assert _same(list(cumulative_sum(table, column="x", order="t", every=1)["x_cumsum"]), [1, NAN, NAN])
    assert _same(list(lag(table, column="x", order="t", every=2)["x_lag1"]), [NAN, 1, 2])


@pytest.mark.parametrize("dtype", ["int8", "uint8", "int16", "float32"])
def test_a_step_past_the_end_of_a_narrow_type_does_not_wrap(dtype):
    low = 0 if dtype == "uint8" else -128
    table = pd.DataFrame({"t": pd.Series([126, 127, low], dtype=dtype), "x": [1.0, 2.0, 3.0]})
    # 127 has no row one step later; in int8, 127 + 1 is -128, which is a row of the table.
    assert _same(list(lag(table, column="x", order="t", every=1, periods=-1)["x_lead1"]), [2, NAN, NAN])
    assert _same(list(lag(table, column="x", order="t", every=1)["x_lag1"]), [NAN, 1, NAN])
    assert _same(list(cumulative_sum(table, column="x", order="t", every=1)["x_cumsum"]), [NAN, NAN, 3])
    high = pd.DataFrame({"t": pd.Series([254, 255, 0], dtype="uint8"), "x": [1.0, 2.0, 3.0]})
    assert _same(list(lag(high, column="x", order="t", every=1, periods=-1)["x_lead1"]), [2, NAN, NAN])
    assert _same(list(difference(high, column="x", order="t", every=1)["x_diff1"]), [NAN, 1, NAN])


def test_a_fractional_step_finds_the_row_before_it():
    table = pd.DataFrame({"t": [0.1, 0.2, 0.3], "x": [1.0, 2.0, 3.0]})
    assert _same(list(lag(table, column="x", order="t", every=0.1)["x_lag1"]), [NAN, 1, 2])
    assert _same(list(lag(table, column="x", order="t")["x_lag1"]), [NAN, 1, 2])


def test_a_missing_fractional_step_is_still_a_gap():
    table = pd.DataFrame({"t": [0.1, 0.2, 0.4], "x": [1.0, 2.0, 4.0]})
    assert _same(list(lag(table, column="x", order="t", every=0.1)["x_lag1"]), [NAN, 1, NAN])
    assert _same(list(cumulative_sum(table, column="x", order="t", every=0.1)["x_cumsum"]), [1, 3, NAN])
    with pytest.raises(ValueError, match="evenly spaced"):
        lag(table, column="x", order="t")
    with pytest.raises(ValueError, match="evenly spaced"):
        lag(_fractional(), column="v", order="t", by="place")


def test_a_missing_value_makes_the_running_total_unknown_from_there():
    table = pd.DataFrame({"t": [1, 2, 3, 4], "v": [1.0, NAN, 2.0, 3.0]})
    assert _same(list(cumulative_sum(table, column="v", order="t")["v_cumsum"]), [1, NAN, NAN, NAN])


def test_a_change_from_zero_is_missing_not_infinite():
    table = pd.DataFrame({"t": [1, 2, 3], "v": [0.0, 5.0, 10.0]})
    assert _same(list(percent_change(table, column="v", order="t")["v_pct1"]), [NAN, NAN, 1])


def test_a_monthly_series_needs_every_or_by_position():
    table = pd.DataFrame({"m": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01"]), "v": [1.0, 2.0, 3.0]})
    with pytest.raises(ValueError, match="evenly spaced"):
        lag(table, column="v", order="m")
    assert _same(list(lag(table, column="v", order="m", every="1MS")["v_lag1"]), [NAN, 1, 2])


# --- Refusals: each says what to give ---------------------------------------------------------------

REFUSALS = [
    ("no column", {"order": "date", "by": "station", "every": "1D"}, "give column="),
    ("no order", {"column": "x", "by": "station", "every": "1D"}, "give order="),
    ("an unknown column", {"column": "z", **DAILY}, "no column 'z'"),
    ("an unknown group", {"column": "x", "order": "date", "by": "place", "every": "1D"}, "no column 'place'"),
    ("the column is the order", {"column": "date", "order": "date", "every": "1D"}, "is the order or a group"),
    ("uneven spacing", {"column": "x", "order": "date", "by": "station"}, "evenly spaced"),
    ("a bad gaps", {"column": "x", "order": "date", "by": "station", "gaps": "skip"}, "gaps= must be one of"),
    ("gaps with every", {"column": "x", **DAILY, "gaps": "by-position"}, "applies only without every"),
    (
        "a bad every for dates",
        {"column": "x", "order": "date", "by": "station", "every": "fortnightly"},
        "pandas offset",
    ),
    ("a negative every", {"column": "x", "order": "date", "by": "station", "every": "-1D"}, "positive"),
]


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
@pytest.mark.parametrize(("what", "settings", "message"), REFUSALS, ids=[r[0] for r in REFUSALS])
def test_a_wrong_or_missing_setting_is_refused(name, what, settings, message):
    settings = {**{k: v for k, v in NEEDS[name].items() if k != "column"}, **settings}
    if name == "fill_missing" and settings.get("column") == "x":
        settings["column"] = "y"
    with pytest.raises(ValueError, match=re.escape(message)):
        TEMPLATES[name](_table(), **settings)


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_two_rows_for_one_place_and_time_are_refused(name):
    table = pd.concat([_table(), _table().iloc[:1]])
    with pytest.raises(ValueError, match="share their"):
        TEMPLATES[name](table, **NEEDS[name], **DAILY)


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_a_row_with_no_time_is_refused(name):
    table = _table()
    table.loc[table.index[0], "date"] = pd.NaT
    with pytest.raises(ValueError, match="have no value"):
        TEMPLATES[name](table, **NEEDS[name], **DAILY)


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_another_column_already_there_is_refused_as_into(name):
    with pytest.raises(ValueError, match="already has a column 'station'.*overwrite=True"):
        TEMPLATES[name](_table(), **NEEDS[name], **DAILY, into="station")


def _another(name: str) -> str:
    """A column of the table that isn't the template's column, its order or its group."""
    return "x" if NEEDS[name]["column"] == "y" else "y"


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_overwrite_replaces_another_column_with_the_answer(name):
    table = _table()
    into = _another(name)
    as_new = TEMPLATES[name](table, **NEEDS[name], **DAILY, into="fresh")
    replaced = TEMPLATES[name](table, **NEEDS[name], **DAILY, into=into, overwrite=True)
    assert list(replaced.columns) == list(table.columns)
    pd.testing.assert_series_equal(replaced[into], as_new["fresh"], check_names=False)
    pd.testing.assert_frame_equal(replaced.drop(columns=into), table.drop(columns=into))
    assert table.equals(_table())


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_into_the_column_itself_replaces_it_without_overwrite(name):
    column = NEEDS[name]["column"]
    as_new = TEMPLATES[name](_table(), **NEEDS[name], **DAILY, into="fresh")
    replaced = TEMPLATES[name](_table(), **NEEDS[name], **DAILY, into=column)
    pd.testing.assert_series_equal(replaced[column], as_new["fresh"], check_names=False)


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
@pytest.mark.parametrize("overwrite", ["yes", 1, None])
def test_overwrite_must_be_true_or_false(name, overwrite):
    with pytest.raises(ValueError, match="overwrite= must be True or False"):
        TEMPLATES[name](_table(), **NEEDS[name], **DAILY, overwrite=overwrite)


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_the_data_must_be_a_table(name):
    with pytest.raises(ValueError, match="must be a pandas DataFrame"):
        TEMPLATES[name](_table().to_dict(), **NEEDS[name], **DAILY)


@pytest.mark.parametrize("name", ["difference", "percent_change", "cumulative_sum", "rolling"])
def test_text_is_refused_where_numbers_are_needed(name):
    table = _table().assign(x=lambda t: t["x"].astype(str))
    with pytest.raises(ValueError, match="not numbers"):
        TEMPLATES[name](table, **NEEDS[name], **DAILY)


@pytest.mark.parametrize(
    ("template", "settings", "message"),
    [
        (lag, {"column": "x", "periods": 0}, "other than 0"),
        (lag, {"column": "x", "periods": 1.5}, "whole number"),
        (difference, {"column": "x", "periods": -1}, "1 or more"),
        (percent_change, {"column": "x", "periods": True}, "1 or more"),
        (rolling, {"column": "x", "statistic": "mean"}, "give window="),
        (rolling, {"column": "x", "window": 3}, "give statistic="),
        (rolling, {"column": "x", "window": 3, "statistic": "mode"}, "give statistic="),
        (rolling, {"column": "x", "window": 3, "statistic": "mean", "min_periods": 4}, "from 1 to the window"),
        (fill_missing, {"column": "y"}, "give method="),
        (fill_missing, {"column": "y", "method": "nearest"}, "give method="),
        (fill_missing, {"column": "y", "method": "forward", "limit": 0}, "1 or more"),
    ],
)
def test_a_wrong_template_setting_is_refused(template, settings, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        template(_table(), **settings, **DAILY)


# --- The convention ----------------------------------------------------------------------------------


def _template_modules() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules([str(PACKAGE)]) if not m.name.startswith("_"))


def test_the_order_dependent_templates_are_all_there():
    assert set(ORDER_DEPENDENT) <= set(_template_modules())


@pytest.mark.parametrize("name", _template_modules())
def test_a_template_imports_nothing_of_latris(name):
    tree = ast.parse((PACKAGE / f"{name}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{name}: a relative import won't run once the file is copied"
    imported = {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    # shapely, for a template handed shapes, inside its function (test_convention.py holds where)
    assert imported <= {"__future__", "numbers", "math", "typing", "pandas", "shapely"}, f"{name} imports {imported}"


@pytest.mark.parametrize("name", _template_modules())
def test_a_template_has_one_function_its_name_and_version(name):
    module = import_module(f"latris.step_templates.{name}")
    assert name == module.TEMPLATE
    assert isinstance(module.VERSION, int) and module.VERSION >= 1
    public = [
        n
        for n, v in vars(module).items()
        if inspect.isfunction(v) and not n.startswith("_") and v.__module__ == module.__name__
    ]
    assert public == [name]
    # Nothing else is public: a copied file offers its function, its name and its version, and what
    # it uses inside (the choices a setting allows, the helpers) starts with an underscore.
    others = sorted(
        n for n, v in vars(module).items() if not n.startswith("_") and not inspect.ismodule(v) and n != "annotations"
    )
    assert others == sorted([name, "TEMPLATE", "VERSION"])
    function = getattr(module, name)
    assert function.__doc__ and len(function.__doc__) > 200, f"{name}: the docstring says every choice"
    parameters = list(inspect.signature(function).parameters.values())
    data = len(data_arguments(function))  # the table, or a grid template's grids
    assert data >= 1 and parameters[0].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in parameters[data:]), \
        f"{name}: settings are keyword-only"


def _shared(name: str) -> str:
    text = (PACKAGE / f"{name}.py").read_text(encoding="utf-8")
    found = re.search(r"# --- shared:.*?# --- end shared ---", text, re.S)
    assert found, f"{name}: no shared block"
    return found.group(0)


@pytest.mark.parametrize("name", ORDER_DEPENDENT[1:])
def test_the_shared_helpers_are_the_same_in_every_order_dependent_template(name):
    assert _shared(name) == _shared(ORDER_DEPENDENT[0]), f"copy the shared block of lag.py into {name}.py"


def test_a_template_runs_as_a_copied_file(tmp_path):
    """Using a template copies its file into a project: it must run there with nothing of Latris."""
    for name in ORDER_DEPENDENT:
        (tmp_path / f"{name}.py").write_text((PACKAGE / f"{name}.py").read_text(encoding="utf-8"), encoding="utf-8")
    script = (
        "import sys; sys.modules['latris'] = None\n"
        "import pandas as pd\n"
        "from rolling import rolling\n"
        "t = pd.DataFrame({'t': [1, 2, 3], 'v': [1.0, 2.0, 3.0]})\n"
        "print(rolling(t, column='v', order='t', window=2, statistic='sum')['v_rolling2_sum'].tolist())\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(tmp_path)!r})\n" + script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert done.stdout.strip() == "[nan, 3.0, 5.0]"


# The review of the piece as handed over after round 3 (three findings).


def test_a_row_is_always_in_its_own_window_whatever_the_spacing_adds_up_to():
    # Month ends, stepped by month ends. The row itself was looked up as "no steps back", and with some
    # offsets adding none isn't nothing; a row's own value is now never looked up.
    table = pd.DataFrame({"t": pd.to_datetime(["2024-01-31", "2024-02-29", "2024-04-30"]), "x": [5.0, 7.0, 9.0]})
    own = rolling(table, column="x", order="t", every="1ME", window=1, statistic="mean")
    assert _same(list(own["x_rolling1_mean"]), [5, 7, 9])
    two = rolling(table, column="x", order="t", every="1ME", window=2, statistic="sum", min_periods=1)
    assert _same(list(two["x_rolling2_sum"]), [5, 12, 9])  # March has no row, so April stands alone
    one_row = pd.DataFrame({"t": [pd.Timestamp("2024-01-01")], "x": [5.0]})
    alone = rolling(one_row, column="x", order="t", every="1MS", window=1, statistic="mean")
    assert _same(list(alone["x_rolling1_mean"]), [5])


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_dates_that_do_not_sit_on_the_spacing_are_refused(name):
    # The review's table: 15 January with every='1MS'. Adding no month-starts to 15 January gives
    # 1 February, so the window lost the row itself; and a step back from 15 February is 1 February,
    # so a lag was missing on every row with nothing said. Both are refused, in words.
    table = pd.DataFrame({"t": pd.to_datetime(["2024-01-15", "2024-02-15", "2024-03-15"]), "x": [1.0, 2.0, 3.0]})
    with pytest.raises(ValueError, match=r"3 date\(s\) in 't' don't fall on every='1MS' \(the first is 2024-01-15"):
        TEMPLATES[name](table, **{**NEEDS[name], "column": "x"}, order="t", every="1MS")
    one_row = table.iloc[:1]
    with pytest.raises(ValueError, match="don't fall on every='1MS'"):
        rolling(one_row, column="x", order="t", every="1MS", window=1, statistic="mean")
    # By position nothing is stepped, so the same dates are answered.
    by_row = lag(table, column="x", order="t", gaps="by-position")
    assert _same(list(by_row["x_lag1"]), [NAN, 1, 2])
    # And dates with a time of day sit on a spacing of days.
    timed = pd.DataFrame({"t": pd.to_datetime(["2024-01-15 06:30", "2024-01-16 06:30"]), "x": [1.0, 2.0]})
    assert _same(list(lag(timed, column="x", order="t", every="1D")["x_lag1"]), [NAN, 1])


@pytest.mark.parametrize(
    "values, dtype",
    [
        ([-(2**63), -1, 2**63 - 2], "int64"),  # steps of 2**63 - 1 twice: even, but the subtraction wraps
        ([-(2**63), 0, 2**63 - 1], "int64"),  # steps of 2**63 and 2**63 - 1: uneven, and passed for even
        ([-(2**63), 0, 1], "int64"),  # the review's
        ([0, 2**63, 2**64 - 2], "uint64"),
        ([0, 1, 2**62], "int64"),
    ],
)
@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_whole_numbers_too_far_apart_to_subtract_are_refused_when_spacing_is_checked(name, values, dtype):
    table = pd.DataFrame({"t": pd.Series(values, dtype=dtype), "x": [1.0, 2.0, 3.0]})
    with pytest.raises(ValueError, match="too large for their spacing to be checked|aren't evenly spaced"):
        TEMPLATES[name](table, **{**NEEDS[name], "column": "x"}, order="t")
    by_row = TEMPLATES[name](table, **{**NEEDS[name], "column": "x"}, order="t", gaps="by-position")
    assert len(by_row) == 3


def test_large_whole_numbers_within_reach_are_still_checked_for_spacing():
    base = 10**15  # below 2**53, where whole numbers are still exact as the spacing is worked out
    even = pd.DataFrame({"t": pd.Series([base, base + 5, base + 10], dtype="int64"), "x": [1.0, 2.0, 3.0]})
    assert _same(list(lag(even, column="x", order="t")["x_lag1"]), [NAN, 1, 2])
    uneven = pd.DataFrame({"t": pd.Series([base, base + 5, base + 11], dtype="int64"), "x": [1.0, 2.0, 3.0]})
    with pytest.raises(ValueError, match="aren't evenly spaced"):
        lag(uneven, column="x", order="t")


@pytest.mark.parametrize("every", [float("inf"), float("-inf"), float("nan"), 0, -1, 0.0, True])
@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_a_spacing_that_is_not_a_positive_finite_number_is_refused(name, every):
    # The review, round 2: every=inf passed "positive", made the tolerance infinite, and every row then
    # counted as one step from every other: a running total over [0, 1] ran on where it had a gap.
    for dtype in ("float64", "int64"):
        table = pd.DataFrame({"t": pd.Series([0, 1], dtype=dtype), "x": [1.0, 2.0], "y": [1.0, NAN]})
        with pytest.raises(ValueError, match="every= must be a positive, finite number"):
            TEMPLATES[name](table, **NEEDS[name], order="t", every=every)


@pytest.mark.parametrize(
    "times", [[0.0, 1.0, float("inf")], [0.0, float("-inf"), float("inf")], [float("-inf"), 0.0, 1.0]]
)
@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_an_infinite_time_is_refused_unless_rows_are_counted(name, times):
    # The same fault from the other side: an infinite value in the order column made the tolerance
    # infinite when spacing was checked, and [-inf, 0, inf] passed for evenly spaced.
    table = pd.DataFrame({"t": times, "x": [1.0, 2.0, 3.0], "y": [1.0, NAN, 3.0]})
    for spacing in ({}, {"every": 1}):
        with pytest.raises(ValueError, match="'t' holds an infinite value"):
            TEMPLATES[name](table, **NEEDS[name], order="t", **spacing)
    assert len(TEMPLATES[name](table, **NEEDS[name], order="t", gaps="by-position")) == 3


def test_a_step_past_the_end_of_whole_numbers_matches_no_row():
    # The review, round 3: 2**62 + 2**62 wraps round to -2**63, which was a row of the table, so the
    # row at 2**62 was taken for the one a step before -2**63.
    big = 2**62
    table = pd.DataFrame({"t": pd.Series([-(2**63), big], dtype="int64"), "x": [1.0, 2.0], "y": [1.0, NAN]})
    step = {"order": "t", "every": big}
    assert _same(list(lag(table, column="x", **step)["x_lag1"]), [NAN, NAN])  # neither has a row a step before
    assert _same(list(lag(table, column="x", periods=-1, **step)["x_lead1"]), [NAN, NAN])
    assert _same(list(difference(table, column="x", **step)["x_diff1"]), [NAN, NAN])
    assert _same(list(percent_change(table, column="x", **step)["x_pct1"]), [NAN, NAN])
    mean = rolling(table, column="x", window=2, statistic="sum", min_periods=1, **step)
    assert _same(list(mean["x_rolling2_sum"]), [1, 2])  # each row alone in its window
    assert _same(list(fill_missing(table, column="y", method="forward", limit=1, **step)["y"]), [1, NAN])
    assert _same(list(cumulative_sum(table, column="x", **step)["x_cumsum"]), [1, NAN])  # the second follows a gap
    # Unsigned: 2**63 + 2**63 wraps round to 0.
    unsigned = pd.DataFrame({"t": pd.Series([0, 2**63], dtype="uint64"), "x": [1.0, 2.0]})
    assert _same(list(lag(unsigned, column="x", order="t", every=2**63)["x_lag1"]), [NAN, 1])  # 0 is a step before
    assert _same(list(lag(unsigned, column="x", order="t", every=2**63, periods=-1)["x_lead1"]), [2, NAN])
    assert _same(list(lag(unsigned, column="x", order="t", every=2**63, periods=2)["x_lag2"]), [NAN, NAN])
    # A step of 1 at the very end of the range: whole numbers are stepped exactly at any size.
    ends = pd.DataFrame({"t": pd.Series([2**63 - 3, 2**63 - 2, 2**63 - 1], dtype="int64"), "x": [1.0, 2.0, 3.0]})
    assert _same(list(lag(ends, column="x", order="t", every=1, periods=-1)["x_lead1"]), [2, 3, NAN])
    assert _same(list(lag(ends, column="x", order="t", every=1)["x_lag1"]), [NAN, 1, 2])


# One group's table at small whole-number times: rows at 0, 10, 20 and 40 (no row at 30).
#     t     x    y
#     0     1    1
#    10     2    -
#    20     4    -
#    40     8    -
WHOLE = {
    "lag": [NAN, 1, 2, NAN],
    "difference": [NAN, 1, 2, NAN],
    "percent_change": [NAN, 1, 1, NAN],  # a fraction: doubled is 1
    "rolling": [NAN, 1.5, 3, NAN],  # the mean of a row and the one a step before
    "fill_missing": [1, 1, NAN, NAN],  # forward by at most one step
    "cumulative_sum": [1, 3, 7, NAN],  # missing from the first row after a gap
}


def _whole_table(start: int, kind: str) -> pd.DataFrame:
    times = pd.Series([start, start + 10, start + 20, start + 40], dtype=kind)
    return pd.DataFrame({"t": times, "x": [1.0, 2.0, 4.0, 8.0], "y": [1.0, NAN, NAN, NAN]})


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
@pytest.mark.parametrize(
    ("kind", "start"),
    [
        ("int64", 0),
        ("int64", 2**53 + 1),  # past where floating-point numbers hold every whole number
        ("int64", 2**60 + 7),
        ("int64", 2**63 - 41),  # the last row is the largest int64
        ("int64", -(2**63)),  # the first is the smallest
        ("uint64", 2**63 - 20),  # across the end of int64
        ("uint64", 2**64 - 41),
        ("Int64", 2**60 + 7),  # pandas' own whole-number types
        ("UInt64", 2**64 - 41),
    ],
)
def test_whole_numbers_are_stepped_exactly_at_any_size(name, kind, start):
    """An integer column stepping by a whole number is matched exactly wherever on the number line it
    sits: the same answers at 2**60 as at 0, where floating-point arithmetic would lose the last digits."""
    table = _whole_table(start, kind)
    extra = {"limit": 1} if name == "fill_missing" else {}
    got = TEMPLATES[name](table, **NEEDS[name], order="t", every=10, **extra)
    column = "y" if name == "fill_missing" else next(c for c in got.columns if c not in table.columns)
    assert _same(list(got[column]), WHOLE[name])


def test_whole_numbers_one_apart_past_2_to_the_53_are_not_the_same_step():
    # 2**60 and 2**60 + 1025 are 1025 apart, not 1024. As floating-point numbers the two can't be told
    # from a step of 1024, so whole numbers this large were refused; they are matched as whole numbers.
    table = pd.DataFrame({"t": pd.Series([2**60, 2**60 + 1025], dtype="int64"), "x": [1.0, 2.0]})
    assert _same(list(lag(table, column="x", order="t", every=1024)["x_lag1"]), [NAN, NAN])
    exact = pd.DataFrame({"t": pd.Series([2**60, 2**60 + 1024], dtype="int64"), "x": [1.0, 2.0]})
    assert _same(list(lag(exact, column="x", order="t", every=1024)["x_lag1"]), [NAN, 1])
    # A whole step written with a decimal point (1024.0) is the same whole step.
    assert _same(list(lag(exact, column="x", order="t", every=1024.0)["x_lag1"]), [NAN, 1])
    assert _same(list(lag(table, column="x", order="t", every=1024.0)["x_lag1"]), [NAN, NAN])
    # With a step large enough the floating-point match was not refused, and took a near row for the
    # step: -2**63 and -2**62 - 1 are 2**62 - 1 apart, and passed for 2**62.
    near = pd.DataFrame({"t": pd.Series([-(2**63), -(2**62) - 1], dtype="int64"), "x": [1.0, 2.0]})
    assert _same(list(lag(near, column="x", order="t", every=2**62)["x_lag1"]), [NAN, NAN])
    assert _same(list(cumulative_sum(near, column="x", order="t", every=2**62)["x_cumsum"]), [1, NAN])
    on = pd.DataFrame({"t": pd.Series([-(2**63), -(2**62)], dtype="int64"), "x": [1.0, 2.0]})
    assert _same(list(lag(on, column="x", order="t", every=2**62)["x_lag1"]), [NAN, 1])
    assert _same(list(cumulative_sum(on, column="x", order="t", every=2**62)["x_cumsum"]), [1, 3])


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_uneven_whole_numbers_past_2_to_the_53_are_seen_as_uneven(name):
    # Steps of 1 and then 2: as floating-point numbers both differences round to the same, so whole
    # numbers this large were refused whether even or not. They are subtracted as whole numbers.
    uneven = pd.DataFrame({"t": pd.Series([2**60, 2**60 + 1, 2**60 + 3], dtype="int64"), "x": [1.0, 2.0, 4.0]})
    uneven["y"] = [1.0, NAN, NAN]
    with pytest.raises(ValueError, match="aren't evenly spaced"):
        TEMPLATES[name](uneven, **NEEDS[name], order="t")
    even = uneven.assign(t=pd.Series([2**60, 2**60 + 1, 2**60 + 2], dtype="int64"))
    assert len(TEMPLATES[name](even, **NEEDS[name], order="t")) == 3


def test_a_step_larger_than_the_columns_type_holds_is_no_rows_step():
    # From the smallest int64 to the largest is 2**64 - 1, more than an int64 holds, and a step all the same.
    ends = pd.DataFrame({"t": pd.Series([-(2**63), 2**63 - 1], dtype="int64"), "x": [1.0, 2.0]})
    assert _same(list(lag(ends, column="x", order="t", every=2**64 - 1)["x_lag1"]), [NAN, 1])
    assert _same(list(lag(ends, column="x", order="t", every=2**64 - 1, periods=-1)["x_lead1"]), [2, NAN])
    assert _same(list(lag(ends, column="x", order="t", every=2**64)["x_lag1"]), [NAN, NAN])
    assert _same(list(cumulative_sum(ends, column="x", order="t", every=2**64 - 1)["x_cumsum"]), [1, 3])
    # A narrow column and a step far past it: nothing is a step away, and it is an answer, not an error.
    narrow = pd.DataFrame({"t": pd.Series([-128, -127], dtype="int8"), "x": [1.0, 2.0]})
    for periods in (1, -1, 2, -2):
        out = lag(narrow, column="x", order="t", every=2**62, periods=periods)
        assert _same(list(out.iloc[:, -1]), [NAN, NAN])
    small = pd.DataFrame({"t": pd.Series([0, 1], dtype="uint8"), "x": [1.0, 2.0]})
    assert _same(list(lag(small, column="x", order="t", every=2**63, periods=-1)["x_lead1"]), [NAN, NAN])


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_the_smallest_whole_number_counts_at_its_full_size(name):
    # The size of -2**63 doesn't fit an int64. Half-steps beside numbers that large can't be told
    # apart, which is refused; the column used to be measured as if it held only small numbers.
    table = pd.DataFrame({"t": pd.Series([-(2**63), 0], dtype="int64"), "x": [1.0, 2.0], "y": [1.0, NAN]})
    with pytest.raises(ValueError, match="too large for steps of 0.5"):
        TEMPLATES[name](table, **NEEDS[name], order="t", every=0.5)


def test_pandas_own_unsigned_type_is_matched_within_groups():
    # UInt64 past the end of int64, with a group column: the rows are matched on both.
    table = pd.DataFrame(
        {
            "g": ["a", "a", "b"],
            "t": pd.Series([2**64 - 11, 2**64 - 6, 2**64 - 1], dtype="UInt64"),
            "x": [1.0, 2.0, 3.0],
        }
    )
    assert _same(list(lag(table, column="x", order="t", by="g", every=5)["x_lag1"]), [NAN, 1, NAN])
    assert _same(list(cumulative_sum(table, column="x", order="t", by="g", every=5)["x_cumsum"]), [1, 3, 3])
    # Either side of 2**63 with a group column. (Built from uint64: pandas rounds a list that mixes
    # numbers below and above 2**63 when it makes a UInt64 column from it directly.)
    middle = pd.DataFrame(
        {
            "g": ["a", "a", "b", "b", "a"],
            "t": pd.Series([2**63 + 1, 2**63 - 2, 2**63 - 1, 2**63 + 3, 2**63 + 3], dtype="uint64").astype("UInt64"),
            "x": [1.0, 2.0, 3.0, 4.0, 5.0],
        }
    )
    # a: 2**63-2 → 2, +1 → 1, +3 → 5.  b: -1 → 3, +3 → 4.  Three steps of 1 back:
    assert _same(list(lag(middle, column="x", order="t", by="g", every=1, periods=3)["x_lag3"]), [2, NAN] + [NAN] * 3)
    twice = middle.assign(g="a")  # now the last two rows are one group's same time
    with pytest.raises(ValueError, match="share their"):
        lag(twice, column="x", order="t", by="g", every=1)


# The second review of the whole-number change, round 1.
#
# One group at even times 1, 2, 3 (and two groups, "a" and "b", at 1 and 2), stored under an index
# whose labels repeat. Worked by hand, with a step of one row:
#     t   x   y        lag   diff   pct   total   mean of 2   filled forward
#     1   1   1         -     -      -     1        -           1
#     2   2   -         1     1      1     3        1.5         1
#     3   4   -         2     2      1     7        3           1
REPEATED = {
    "lag": [NAN, 1, 2],
    "difference": [NAN, 1, 2],
    "percent_change": [NAN, 1, 1],
    "cumulative_sum": [1, 3, 7],
    "rolling": [NAN, 1.5, 3],
    "fill_missing": [1, 1, 1],
}


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
@pytest.mark.parametrize(
    "times",
    [
        pd.Series([1, 2, 3], dtype="int64"),
        pd.Series([1.5, 2.5, 3.5]),
        pd.Series([2**60, 2**60 + 1, 2**60 + 2], dtype="int64"),
        pd.Series(pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"])),
    ],
    ids=["whole", "fractions", "large", "dates"],
)
def test_an_index_whose_labels_repeat_is_answered_when_spacing_is_checked(name, times):
    """Without ``every=`` the spacing of each group is checked first. That check read rows by their
    index labels, and a table whose labels repeat raised pandas' own "cannot reindex" error."""
    table = pd.DataFrame({"t": times.to_numpy(), "x": [1.0, 2.0, 4.0], "y": [1.0, NAN, NAN]}, index=[1, 1, 2])
    result = TEMPLATES[name](table, **NEEDS[name], order="t")
    assert list(result.index) == [1, 1, 2]
    assert _same(list(result[OUT[name]]), REPEATED[name])
    # Two groups under one repeated label, each a row short of the table above.
    both = pd.DataFrame(
        {
            "g": ["a", "b", "a", "b"],
            "t": times.to_numpy()[[0, 0, 1, 1]],
            "x": [1.0, 1.0, 2.0, 2.0],
            "y": [1.0, 1.0, NAN, NAN],
        },
        index=[0, 0, 0, 0],
    )
    grouped = TEMPLATES[name](both, **NEEDS[name], order="t", by="g")
    assert _same(list(grouped[OUT[name]]), [v for v in REPEATED[name][:2] for _ in range(2)])
    # And uneven spacing under repeated labels is still refused as uneven.
    uneven = table.assign(t=times.to_numpy()[[0, 1, 1]] + (times.to_numpy()[[0, 0, 2]] - times.to_numpy()[0]))
    with pytest.raises(ValueError, match="aren't evenly spaced"):
        TEMPLATES[name](uneven, **NEEDS[name], order="t")


def test_whole_numbers_in_a_floating_point_column_stepped_to_2_to_the_53_match_no_row():
    """Floating-point numbers hold every whole number only below 2**53. Two times a step takes to
    2**53 or past it can round to one number: with times 2**53 - 2 and 2**53 - 1 and a step of 2, both
    came to 2**53, and pandas refused the match with its own "merge keys are not unique" error. No
    row of the table is up there, so they are no row's earlier step."""
    top = float(2**53)
    table = pd.DataFrame({"t": [top - 2, top - 1], "x": [1.0, 2.0], "y": [1.0, NAN]})
    two = {"order": "t", "every": 2}
    assert _same(list(lag(table, column="x", **two)["x_lag1"]), [NAN, NAN])  # they are 1 apart, not 2
    assert _same(list(lag(table, column="x", periods=-1, **two)["x_lead1"]), [NAN, NAN])
    assert _same(list(difference(table, column="x", **two)["x_diff1"]), [NAN, NAN])
    assert _same(list(percent_change(table, column="x", **two)["x_pct1"]), [NAN, NAN])
    alone = rolling(table, column="x", window=2, statistic="sum", min_periods=1, **two)
    assert _same(list(alone["x_rolling2_sum"]), [1, 2])  # each row alone in its window
    assert _same(list(fill_missing(table, column="y", method="forward", limit=1, **two)["y"]), [1, NAN])
    assert _same(list(cumulative_sum(table, column="x", **two)["x_cumsum"]), [1, NAN])
    # A step of 1 is there, and is found.
    assert _same(list(lag(table, column="x", order="t", every=1)["x_lag1"]), [NAN, 1])
    assert _same(list(lag(table, column="x", order="t", every=1, periods=-1)["x_lead1"]), [2, NAN])
    # The same at the other end of the exact range, where a lead steps down past -2**53.
    low = pd.DataFrame({"t": [-(top - 2), -(top - 1)], "x": [1.0, 2.0]})
    assert _same(list(lag(low, column="x", periods=-1, **two)["x_lead1"]), [NAN, NAN])
    assert _same(list(lag(low, column="x", order="t", every=1)["x_lag1"]), [2, NAN])


@pytest.mark.parametrize("unit", ["ns", "us"])
def test_a_date_step_past_the_end_of_what_dates_hold_matches_no_row(unit):
    """Dates kept to the nanosecond run from 1677 to 11 April 2262. A day on from the last one doesn't
    exist; adding it raised pandas' overflow error, where the answer is that no row is there."""
    last = pd.DataFrame({"t": pd.to_datetime(["2262-04-10", "2262-04-11"]).astype(f"datetime64[{unit}]")})
    last["x"], last["y"] = [1.0, 2.0], [1.0, NAN]
    daily = {"order": "t", "every": "1D"}
    assert _same(list(lag(last, column="x", **daily)["x_lag1"]), [NAN, 1])
    assert _same(list(lag(last, column="x", periods=-1, **daily)["x_lead1"]), [2, NAN])
    assert _same(list(difference(last, column="x", **daily)["x_diff1"]), [NAN, 1])
    assert _same(list(percent_change(last, column="x", **daily)["x_pct1"]), [NAN, 1])
    assert _same(list(rolling(last, column="x", window=2, statistic="mean", **daily)["x_rolling2_mean"]), [NAN, 1.5])
    assert _same(list(fill_missing(last, column="y", method="forward", limit=1, **daily)["y"]), [1, 1])
    assert _same(
        list(fill_missing(last.assign(y=[NAN, 2.0]), column="y", method="backward", limit=1, **daily)["y"]), [2, 2]
    )
    assert _same(list(cumulative_sum(last, column="x", **daily)["x_cumsum"]), [1, 3])
    # The first dates: a day before 22 September 1677 doesn't exist to the nanosecond either.
    first = pd.DataFrame({"t": pd.to_datetime(["1677-09-22", "1677-09-23"]).astype(f"datetime64[{unit}]")})
    first["x"] = [1.0, 2.0]
    assert _same(list(lag(first, column="x", **daily)["x_lag1"]), [NAN, 1])
    assert _same(list(lag(first, column="x", periods=-1, **daily)["x_lead1"]), [2, NAN])
    # A step that passes the end from a row that isn't the last: 2200 plus a century.
    years = pd.DataFrame(
        {"t": pd.to_datetime(["2100-01-01", "2200-01-01", "2250-01-01"]).astype(f"datetime64[{unit}]")}
    )
    years["x"] = [1.0, 2.0, 4.0]
    century = {"order": "t", "every": "100YS"}
    assert _same(list(lag(years, column="x", **century)["x_lag1"]), [NAN, 1, NAN])
    assert _same(list(cumulative_sum(years, column="x", **century)["x_cumsum"]), [1, 3, NAN])  # 2250 follows a gap
    # With a time zone.
    zoned = last.assign(t=last["t"].dt.tz_localize("UTC"))
    assert _same(list(lag(zoned, column="x", **daily)["x_lag1"]), [NAN, 1])


@pytest.mark.parametrize("name", ORDER_DEPENDENT)
def test_dates_too_far_apart_to_subtract_are_refused_in_words_when_spacing_is_checked(name):
    # To the nanosecond a length of time holds about 292 years: 1680 to 2000 is more, and subtracting
    # them raised pandas' overflow error.
    table = pd.DataFrame({"t": pd.to_datetime(["1680-01-01", "2000-01-01", "2260-01-01"]).astype("datetime64[ns]")})
    table["x"], table["y"] = [1.0, 2.0, 4.0], [1.0, NAN, NAN]
    with pytest.raises(ValueError, match=f"{name}: the dates in 't' are too far apart for their spacing"):
        TEMPLATES[name](table, **NEEDS[name], order="t")
    assert len(TEMPLATES[name](table, **NEEDS[name], order="t", gaps="by-position")) == 3
