"""Properties: shuffling a table's rows never changes any row's result, and two group columns give
what one column holding the pair gives (issue #356).

The order-dependent step templates read order from a column, never from where a row sits, so the same
rows in any order give each row the same answer. Hypothesis generates tables of a few places, each with
its own times (some missing, so there are gaps) and values (some missing), and a shuffle of their rows.
See docs/engineering/TESTING.md → "Property tests".
"""

from __future__ import annotations

import pandas as pd
from hypothesis import given
from hypothesis import strategies as st

from latris.step_templates.cumulative_sum import cumulative_sum
from latris.step_templates.difference import difference
from latris.step_templates.fill_missing import fill_missing
from latris.step_templates.lag import lag
from latris.step_templates.percent_change import percent_change
from latris.step_templates.rolling import rolling
from tests.properties import PROPERTY

_VALUE = st.one_of(st.none(), st.integers(-50, 50).map(float))


@st.composite
def _tables(draw):
    rows = []
    for place in draw(st.lists(st.sampled_from("ABC"), min_size=1, max_size=3, unique=True)):
        times = draw(st.lists(st.integers(0, 12), min_size=1, max_size=8, unique=True))
        rows += [(place, t, draw(_VALUE)) for t in times]
    table = pd.DataFrame(rows, columns=["place", "t", "v"]).astype({"v": "float64"})
    order = draw(st.permutations(range(len(table))))
    return table, table.iloc[list(order)]


_RUNS = [
    lambda t, **k: lag(t, column="v", periods=2, **k),
    lambda t, **k: lag(t, column="v", periods=-1, **k),
    lambda t, **k: difference(t, column="v", **k),
    lambda t, **k: percent_change(t, column="v", **k),
    lambda t, **k: cumulative_sum(t, column="v", **k),
    lambda t, **k: rolling(t, column="v", window=3, statistic="mean", min_periods=1, **k),
    lambda t, **k: rolling(t, column="v", window=2, statistic="std", **k),
    lambda t, **k: fill_missing(t, column="v", method="forward", **k),
    lambda t, **k: fill_missing(t, column="v", method="backward", limit=2, **k),
]
_SPACING = [{"every": 1}, {"gaps": "by-position"}]


@PROPERTY
@given(tables=_tables(), run=st.sampled_from(_RUNS), spacing=st.sampled_from(_SPACING))
def test_shuffling_the_rows_never_changes_a_rows_result(tables, run, spacing):
    table, shuffled = tables
    settings = {"order": "t", "by": "place", **spacing}
    as_given = run(table, **settings)
    reshuffled = run(shuffled, **settings)
    assert list(reshuffled.index) == list(shuffled.index)
    pd.testing.assert_frame_equal(reshuffled.sort_index(), as_given)


@PROPERTY
@given(tables=_tables(), run=st.sampled_from(_RUNS), offset=st.sampled_from([0, 7, 10_000]))
def test_times_in_tenths_give_the_answer_whole_times_do(tables, run, offset):
    """The same times written as tenths (1.3 for 13) with ``every=0.1`` give every row the answer the
    whole numbers give with ``every=1``, though 0.1 steps don't add up exactly (the batch's review, #376)."""
    table, _ = tables
    table = table.assign(t=table["t"] + offset)
    tenths = table.assign(t=table["t"] * 0.1)
    whole = run(table, order="t", by="place", every=1)
    fractional = run(tenths, order="t", by="place", every=0.1)
    # Every column but the order itself, which differs by design: a column the template fills in place
    # (fill_missing without into=) is compared too.
    pd.testing.assert_frame_equal(fractional.drop(columns="t"), whole.drop(columns="t"))


@st.composite
def _paired_tables(draw):
    """Series named by two columns (a place and a sensor), with the pair also written as one column."""
    pairs = st.tuples(st.sampled_from("AB"), st.sampled_from([1, 2]))
    rows = []
    for place, sensor in draw(st.lists(pairs, min_size=1, max_size=4, unique=True)):
        times = draw(st.lists(st.integers(0, 12), min_size=1, max_size=6, unique=True))
        rows += [(place, sensor, f"{place}{sensor}", t, draw(_VALUE)) for t in times]
    table = pd.DataFrame(rows, columns=["place", "sensor", "pair", "t", "v"]).astype({"v": "float64"})
    order = draw(st.permutations(range(len(table))))
    return table, table.iloc[list(order)]


@PROPERTY
@given(
    tables=_paired_tables(),
    run=st.sampled_from(_RUNS),
    spacing=st.sampled_from([*_SPACING, {"every": 0.1}]),
    by=st.sampled_from([["place", "sensor"], ["sensor", "place"]]),
)
def test_two_group_columns_give_what_one_column_of_the_pair_gives(tables, run, spacing, by):
    """Grouping by a place and a sensor is grouping by the pair: no value crosses between two series that
    share a place or share a sensor number, whatever order the rows are in (the review of #356)."""
    table, shuffled = tables
    if spacing.get("every") == 0.1:
        table, shuffled = (frame.assign(t=frame["t"] * 0.1) for frame in (table, shuffled))
    by_pair = run(table, order="t", by="pair", **spacing)
    by_both = run(shuffled, order="t", by=by, **spacing)
    assert list(by_both.index) == list(shuffled.index)
    pd.testing.assert_frame_equal(by_both.sort_index(), by_pair)


@PROPERTY
@given(
    tables=_tables(),
    run=st.sampled_from(_RUNS),
    offset=st.sampled_from([1e6, 1e9, 1e10]),  # past about 5e10, steps of 0.1 are refused as too fine
    scale=st.sampled_from([1.0, 0.25, 0.1]),
)
def test_times_far_from_zero_give_the_answer_small_times_do(tables, run, offset, scale):
    """The same times moved a long way from zero, in whole steps or in fractions, give every row the
    answer the small whole numbers give: a row's neighbour is found, and a missing step is still a gap
    (the review of #356: at a billion, a tolerance that grew with the values hid the gaps)."""
    table, _ = tables
    far = table.assign(t=offset + table["t"] * scale)
    near = run(table, order="t", by="place", every=1)
    moved = run(far, order="t", by="place", every=scale)
    pd.testing.assert_frame_equal(moved.drop(columns="t"), near.drop(columns="t"))


@PROPERTY
@given(
    tables=_tables(),
    run=st.sampled_from(_RUNS),
    dtype=st.sampled_from(["int8", "uint8", "int16", "int32", "float32"]),
    offset=st.sampled_from([0, 100, 115]),
    spacing=st.sampled_from(_SPACING),
)
def test_a_narrow_number_type_gives_the_answer_a_wide_one_does(tables, run, dtype, offset, spacing):
    """The order column's number type doesn't change any row's result: steps are taken at full width,
    so a narrow type neither loses a step to rounding nor wraps round at its end (times here reach 127,
    the end of int8; the review of #356)."""
    table, _ = tables
    wide = table.assign(t=table["t"] + offset)
    narrow = wide.astype({"t": dtype})
    as_wide = run(wide, order="t", by="place", **spacing)
    as_narrow = run(narrow, order="t", by="place", **spacing)
    assert as_narrow["t"].dtype == dtype
    pd.testing.assert_frame_equal(as_narrow.drop(columns="t"), as_wide.drop(columns="t"))
