"""Property: shuffling a table's rows never changes any row's result (issue #356).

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
