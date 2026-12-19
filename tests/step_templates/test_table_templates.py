"""The table step templates (#357), each against an answer worked by hand.

Every case also checks that the input table is unchanged. The refusals are in ``test_refusals.py``.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from latris.step_templates.aggregate import aggregate
from latris.step_templates.bin_values import bin_values
from latris.step_templates.cast_column import cast_column
from latris.step_templates.change_case import change_case
from latris.step_templates.clip import clip
from latris.step_templates.date_parts import date_parts
from latris.step_templates.deduplicate import deduplicate
from latris.step_templates.fill_value import fill_value
from latris.step_templates.filter_rows import filter_rows
from latris.step_templates.label_encode import label_encode
from latris.step_templates.log import log
from latris.step_templates.melt import melt
from latris.step_templates.normalise import normalise
from latris.step_templates.one_hot import one_hot
from latris.step_templates.pivot import pivot
from latris.step_templates.rank import rank
from latris.step_templates.ratio import ratio
from latris.step_templates.remove_columns import remove_columns
from latris.step_templates.remove_missing import remove_missing
from latris.step_templates.remove_outliers import remove_outliers
from latris.step_templates.rename_columns import rename_columns
from latris.step_templates.reorder_columns import reorder_columns
from latris.step_templates.replace_values import replace_values
from latris.step_templates.round_values import round_values
from latris.step_templates.sort_rows import sort_rows
from latris.step_templates.split_string import split_string
from latris.step_templates.standardise import standardise
from latris.step_templates.trim import trim

NA = pd.NA
NAN = float("nan")


def run(function, table: pd.DataFrame, **settings) -> pd.DataFrame:
    """Run *function* and check it left *table* as it was."""
    before = table.copy(deep=True)
    result = function(table, **settings)
    assert_frame_equal(table, before)
    assert result is not table
    return result


def same(result: pd.DataFrame, expected: dict, **kw) -> None:
    assert_frame_equal(result.reset_index(drop=True), pd.DataFrame(expected), check_dtype=False, **kw)


# ── Columns ─────────────────────────────────────────────────────────────


def test_rename_columns():
    t = pd.DataFrame({"a": [1], "b": [2], "c": [3]})
    out = run(rename_columns, t, names={"a": "b", "b": "a"})  # a swap is two renames at once
    assert list(out.columns) == ["b", "a", "c"]
    assert list(out.iloc[0]) == [1, 2, 3]
    assert list(run(rename_columns, t, names={"c": "c"}).columns) == ["a", "b", "c"]


def test_remove_and_reorder_columns():
    t = pd.DataFrame({"a": [1], "b": [2], "c": [3]})
    same(run(remove_columns, t, columns=["b"]), {"a": [1], "c": [3]})
    same(run(reorder_columns, t, columns=["c", "a", "b"]), {"c": [3], "a": [1], "b": [2]})


def test_cast_column_to_each_type():
    t = pd.DataFrame({"v": ["1", "2", None], "f": [1.0, 2.5, NAN], "b": ["Yes", " false ", "1"]})
    ints = run(cast_column, t, column="v", to="integer")["v"]
    assert str(ints.dtype) == "Int64" and list(ints[:2]) == [1, 2] and ints[2] is NA
    assert list(run(cast_column, t, column="v", to="decimal")["v"][:2]) == [1.0, 2.0]
    text = run(cast_column, t, column="f", to="text")["f"]
    assert list(text[:2]) == ["1.0", "2.5"] and pd.isna(text[2])
    assert list(run(cast_column, t, column="b", to="boolean")["b"]) == [True, False, True]
    assert str(run(cast_column, t, column="v", to="category")["v"].dtype) == "category"
    # 2.5 isn't a whole number: refused by default, missing when asked.
    as_int = run(cast_column, t, column="f", to="integer", invalid="missing")["f"]
    assert list(as_int[:1]) == [1] and as_int[1] is NA and as_int[2] is NA


def test_cast_column_to_date():
    t = pd.DataFrame({"d": ["2024-01-05", "2024-01-05 10:30", None], "n": [20240105, 20240229, 20241231]})
    dates = run(cast_column, t, column="d", to="date")["d"]
    assert list(dates[:2]) == [pd.Timestamp("2024-01-05"), pd.Timestamp("2024-01-05 10:30")]
    assert pd.isna(dates[2])
    numbers = run(cast_column, t, column="n", to="date", date_format="%Y%m%d")["n"]
    assert list(numbers) == [pd.Timestamp("2024-01-05"), pd.Timestamp("2024-02-29"), pd.Timestamp("2024-12-31")]


# ── Rows ────────────────────────────────────────────────────────────────


def test_remove_missing():
    t = pd.DataFrame({"a": [1, NAN, NAN, 4], "b": ["x", "y", None, ""]})
    same(run(remove_missing, t), {"a": [1.0, 4.0], "b": ["x", ""]})  # "" is a value
    same(run(remove_missing, t, how="all"), {"a": [1.0, NAN, 4.0], "b": ["x", "y", ""]})
    same(run(remove_missing, t, columns=["b"]), {"a": [1.0, NAN, 4.0], "b": ["x", "y", ""]})


@pytest.mark.parametrize(
    ("test", "value", "kept"),
    [
        ("eq", 2, [2]),
        ("ne", 2, [1, 3]),  # the missing row isn't kept, even by ne
        ("gt", 1, [2, 3]),
        ("lt", 3, [1, 2]),
        ("ge", 2, [2, 3]),
        ("le", 2, [1, 2]),
        ("isin", [1, 3, 9], [1, 3]),
    ],
)
def test_filter_rows_on_numbers(test, value, kept):
    t = pd.DataFrame({"n": [1, 2, NAN, 3]})
    assert list(run(filter_rows, t, column="n", test=test, value=value)["n"]) == kept


def test_filter_rows_contains_is_plain_text():
    t = pd.DataFrame({"s": ["a.b", "axb", None, "A.B"]})
    assert list(run(filter_rows, t, column="s", test="contains", value=".")["s"]) == ["a.b", "A.B"]


def test_sort_rows_is_stable_and_puts_missing_last():
    t = pd.DataFrame({"k": [2, 1, NAN, 1, 2], "id": ["a", "b", "c", "d", "e"]})
    assert list(run(sort_rows, t, by="k")["id"]) == ["b", "d", "a", "e", "c"]
    assert list(run(sort_rows, t, by="k", descending=True, missing="first")["id"]) == ["c", "a", "e", "b", "d"]
    assert list(run(sort_rows, t, by=["k", "id"], descending=[False, True])["id"]) == ["d", "b", "e", "a", "c"]


def test_deduplicate_says_which_row_it_keeps():
    t = pd.DataFrame({"k": [1, 1, 2, NAN, NAN], "id": ["a", "b", "c", "d", "e"]})
    assert list(run(deduplicate, t, columns=["k"])["id"]) == ["a", "c", "d"]  # two missing are the same
    assert list(run(deduplicate, t, columns=["k"], keep="last")["id"]) == ["b", "c", "e"]
    assert list(run(deduplicate, t, columns=["k"], keep="none")["id"]) == ["c"]
    assert len(run(deduplicate, t)) == 5


def test_remove_outliers_iqr_by_hand():
    # Values 1..8 and 100. Linear quantiles (type 7) over n=9: Q1 at position 2 → 3, Q3 at 6 → 7.
    # IQR 4, fences -3 and 13: 100 goes. A missing value stays.
    t = pd.DataFrame({"v": [1, 2, 3, 4, 5, 6, 7, 8, 100, NAN]})
    assert list(run(remove_outliers, t, column="v")["v"].fillna(-1)) == [1, 2, 3, 4, 5, 6, 7, 8, -1]
    # With "lower", Q1 = 3 and Q3 = 7 too, but a factor of 0.25 puts the fences at 2 and 8: 1 and 100 go.
    kept = run(remove_outliers, t, column="v", factor=0.25, quantile_method="lower")["v"].dropna()
    assert list(kept) == [2, 3, 4, 5, 6, 7, 8]


def test_remove_outliers_quantile_method_matters():
    # n=4, values 0, 10, 20, 1000. Q1 sits at position 0.75 and Q3 at 2.25 (counting from 0).
    # linear: Q1 7.5, Q3 265, IQR 257.5, upper fence 651.25: 1000 goes.
    # higher: Q1 10, Q3 1000, IQR 990, upper fence 2485: every value stays.
    t = pd.DataFrame({"v": [0.0, 10.0, 20.0, 1000.0]})
    assert run(remove_outliers, t, column="v")["v"].tolist() == [0, 10, 20]
    assert len(run(remove_outliers, t, column="v", quantile_method="higher")) == 4


def test_remove_outliers_zscore_by_hand():
    # Values 0 (×9) and 10: mean 1, sample sd = sqrt(90/9) = sqrt(10) ≈ 3.162; z of 10 is 2.846.
    t = pd.DataFrame({"v": [0.0] * 9 + [10.0]})
    assert len(run(remove_outliers, t, column="v", method="zscore", threshold=3)) == 10
    assert len(run(remove_outliers, t, column="v", method="zscore", threshold=2.8)) == 9
    # ddof=0: sd = sqrt(90/10) = 3, z = 3: not above 3, kept; above 2.9, removed.
    assert len(run(remove_outliers, t, column="v", method="zscore", threshold=3, ddof=0)) == 10
    assert len(run(remove_outliers, t, column="v", method="zscore", threshold=2.9, ddof=0)) == 9
    flat = pd.DataFrame({"v": [5.0, 5.0, NAN]})
    assert len(run(remove_outliers, flat, column="v", method="zscore")) == 3  # no spread, no outliers


# ── Values ──────────────────────────────────────────────────────────────


def test_replace_values_whole_values_only_and_types_apart():
    t = pd.DataFrame({"s": ["a", "b", "N/A", "N/A today", None], "n": [1, 2, 1, 3, 1]})
    out = run(replace_values, t, column="s", replacements={"a": "b", "b": "c", "N/A": None})
    assert list(out["s"][:2]) == ["b", "c"] and pd.isna(out["s"][2]) and out["s"][3] == "N/A today"
    assert pd.isna(out["s"][4])
    assert list(run(replace_values, t, column="n", replacements={"1": 9})["n"]) == [1, 2, 1, 3, 1]
    assert list(run(replace_values, t, column="n", replacements={1.0: 9})["n"]) == [9, 2, 9, 3, 9]


def test_trim_and_change_case_leave_non_text_alone():
    t = pd.DataFrame({"s": ["  a b\t", "Straße", None, 3]})
    trimmed = run(trim, t, columns=["s"])["s"]
    assert list(trimmed[:2]) == ["a b", "Straße"] and trimmed[2] is None and trimmed[3] == 3
    upper = run(change_case, t, column="s", case="upper")["s"]
    assert list(upper[:2]) == ["  A B\t", "STRASSE"] and upper[3] == 3
    assert run(change_case, t, column="s", case="lower")["s"][1] == "straße"


def test_clip():
    t = pd.DataFrame({"v": [-5, 0, 5, 10, NAN]})
    assert list(run(clip, t, column="v", lower=0, upper=6)["v"].fillna(-1)) == [0, 0, 5, 6, -1]
    assert list(run(clip, t, column="v", upper=1)["v"].fillna(-1)) == [-5, 0, 1, 1, -1]


def test_log():
    t = pd.DataFrame({"v": [1.0, math.e, 100.0, NAN, 0.0]})
    out = run(log, t, column="v", nonpositive="missing")["v_log"]
    assert out[:3].tolist() == pytest.approx([0.0, 1.0, math.log(100)])
    assert pd.isna(out[3]) and pd.isna(out[4])
    ten = run(log, t.iloc[:3], column="v", base=10, into="v10")["v10"]
    assert ten.tolist() == pytest.approx([0.0, math.log10(math.e), 2.0])
    two = run(log, pd.DataFrame({"v": [8.0]}), column="v", base=2, into="v")["v"]
    assert two.tolist() == pytest.approx([3.0])


def test_normalise():
    t = pd.DataFrame({"v": [2.0, 4.0, 10.0, NAN]})
    assert run(normalise, t, column="v")["v"][:3].tolist() == [0.0, 0.25, 1.0]
    flat = run(normalise, pd.DataFrame({"v": [3.0, 3.0, NAN]}), column="v", into="w")
    assert flat["w"][:2].tolist() == [0.0, 0.0] and pd.isna(flat["w"][2]) and flat["v"][0] == 3.0


def test_standardise_ddof():
    # 2, 4, 6: mean 4; sample sd 2, population sd sqrt(8/3).
    t = pd.DataFrame({"v": [2.0, 4.0, 6.0, NAN]})
    assert run(standardise, t, column="v")["v"][:3].tolist() == [-1.0, 0.0, 1.0]
    pop = math.sqrt(8 / 3)
    assert run(standardise, t, column="v", ddof=0)["v"][:3].tolist() == pytest.approx([-2 / pop, 0.0, 2 / pop])
    assert pd.isna(run(standardise, t, column="v")["v"][3])


def test_round_values_halves():
    t = pd.DataFrame({"v": [0.125, 2.5, -2.5, 2.675, 1.234, NAN, math.inf]})
    even = run(round_values, t, column="v")["v"].tolist()
    assert even[:5] == [0.12, 2.5, -2.5, 2.68, 1.23] and math.isnan(even[5]) and even[6] == math.inf
    assert run(round_values, t, column="v", decimals=0)["v"].tolist()[:3] == [0.0, 2.0, -2.0]
    away = run(round_values, t, column="v", decimals=0, halves="away")["v"].tolist()
    assert away[:3] == [0.0, 3.0, -3.0]
    assert run(round_values, t, column="v", halves="away")["v"].tolist()[0] == 0.13
    assert run(round_values, pd.DataFrame({"v": [1250, 1350]}), column="v", decimals=-2)["v"].tolist() == [1200, 1400]


def test_bin_values_equal_width_and_edges():
    # 0..10 in five bins of width 2: (0,2] holds 0 too; 2 → bin 0, 2.1 → bin 1, 10 → bin 4.
    t = pd.DataFrame({"v": [0.0, 2.0, 2.1, 10.0, NAN]})
    out = run(bin_values, t, column="v")["v_bin"]
    assert out[:4].tolist() == [0, 0, 1, 4] and out[4] is NA
    left = run(bin_values, t, column="v", closed="left")["v_bin"]
    assert left[:4].tolist() == [0, 1, 1, 4]  # 2 starts the second bin; 10 is in the last
    named = run(bin_values, t, column="v", bins=[0, 5, 10], labels=["low", "high"], into="band")["band"]
    assert named[:4].tolist() == ["low", "low", "low", "high"] and pd.isna(named[4])


def test_rank_methods():
    t = pd.DataFrame({"v": [10, 20, 20, 30, NAN]})
    assert run(rank, t, column="v")["v"][:4].tolist() == [1.0, 2.5, 2.5, 4.0]
    assert run(rank, t, column="v", method="min")["v"][:4].tolist() == [1, 2, 2, 4]
    assert run(rank, t, column="v", method="max")["v"][:4].tolist() == [1, 3, 3, 4]
    assert run(rank, t, column="v", method="first")["v"][:4].tolist() == [1, 2, 3, 4]
    dense = run(rank, t, column="v", method="dense", descending=True, into="r")
    assert dense["r"][:4].tolist() == [3, 2, 2, 1] and dense["r"][4] is NA


def test_ratio_and_division_by_zero():
    t = pd.DataFrame({"a": [6.0, 1.0, 0.0, -2.0, NAN], "b": [3.0, 0.0, 0.0, 0.0, 1.0]})
    ok = run(ratio, t.iloc[[0]], numerator="a", denominator="b")
    assert ok["a_over_b"].tolist() == [2.0]
    missing = run(ratio, t, numerator="a", denominator="b", zero="missing")["a_over_b"]
    assert missing[0] == 2.0 and missing[1:].isna().all()
    inf = run(ratio, t, numerator="a", denominator="b", zero="infinite", into="r")["r"].tolist()
    assert inf[0] == 2.0 and inf[1] == math.inf and math.isnan(inf[2]) and inf[3] == -math.inf
    assert math.isnan(inf[4])


def test_date_parts():
    t = pd.DataFrame({"d": ["2024-03-31 13:45", "2024-12-30", None]})
    out = run(date_parts, t, column="d", parts=["year", "quarter", "month", "day", "dayofweek", "dayofyear", "hour"])
    assert out.loc[0, ["d_year", "d_quarter", "d_month", "d_day", "d_dayofweek", "d_dayofyear", "d_hour"]].tolist() == [
        2024,
        1,
        3,
        31,
        6,
        91,
        13,  # 31 March 2024 was a Sunday, day 31 + 29 + 31 of a leap year
    ]
    assert out.loc[1, "d_dayofweek"] == 0  # a Monday
    assert out.loc[2, "d_year"] is NA
    assert list(run(date_parts, t, column="d").columns) == ["d", "d_year", "d_month", "d_day"]
    bad = pd.DataFrame({"d": ["2024-01-01", "soon"]})
    assert run(date_parts, bad, column="d", invalid="missing")["d_year"][1] is NA
    numbers = run(date_parts, pd.DataFrame({"d": [20240105]}), column="d", date_format="%Y%m%d", parts=["day"])
    assert numbers["d_day"].tolist() == [5]


def test_label_encode():
    t = pd.DataFrame({"s": ["b", "a", None, "c", "a"]})
    out = run(label_encode, t, column="s")["s"]
    assert out.tolist()[:2] == [1, 0] and out[2] is NA and out.tolist()[3:] == [2, 0]
    ordered = run(label_encode, t, column="s", order=["c", "b", "a"], into="code")
    assert ordered["code"].tolist()[:2] == [1, 2] and ordered["s"][0] == "b"


def test_one_hot():
    t = pd.DataFrame({"id": [1, 2, 3], "c": ["red", None, "blue"]})
    out = run(one_hot, t, column="c")
    same(out, {"id": [1, 2, 3], "c_blue": [0, 0, 1], "c_red": [1, 0, 0]})
    kept = run(one_hot, t, column="c", prefix="is", keep_column=True)
    assert list(kept.columns) == ["id", "c", "is_blue", "is_red"]


def test_split_string():
    t = pd.DataFrame({"s": ["a,b,c", "d", None, "e,,f"]})
    out = run(split_string, t, column="s")
    assert list(out.columns) == ["s", "s_0", "s_1", "s_2"]
    assert out.loc[0, ["s_0", "s_1", "s_2"]].tolist() == ["a", "b", "c"]
    assert out.loc[1, "s_0"] == "d" and pd.isna(out.loc[1, "s_1"])
    assert out.loc[2, ["s_0", "s_1", "s_2"]].isna().all()
    assert out.loc[3, ["s_0", "s_1", "s_2"]].tolist() == ["e", "", "f"]
    once = run(split_string, t, column="s", max_splits=1)
    assert once.loc[0, ["s_0", "s_1"]].tolist() == ["a", "b,c"]
    dots = run(split_string, pd.DataFrame({"s": ["1.2"]}), column="s", delimiter=".")
    assert dots.loc[0, ["s_0", "s_1"]].tolist() == ["1", "2"]  # "." is a dot, not "any character"


# ── Groups and reshaping ────────────────────────────────────────────────


def test_aggregate_rows_and_groups():
    t = pd.DataFrame({"g": ["x", "y", "x", None, "y"], "v": [1.0, 10.0, 3.0, 5.0, NAN]})
    rows = run(aggregate, t, by="g", column="v")["v_mean_by_g"].tolist()
    assert rows[:3] == [2.0, 10.0, 2.0] and math.isnan(rows[3]) and rows[4] == 10.0
    groups = run(aggregate, t, by="g", column="v", statistic="sum", shape="groups")
    same(groups, {"g": ["x", "y"], "v_sum": [4.0, 10.0]})
    counts = run(aggregate, t, by=["g"], column="v", statistic="count", shape="groups", into="n")
    assert counts["n"].tolist() == [2, 1]
    # Sample variance of 1 and 3 is 2; population variance is 1. y's one value has no sample variance.
    var = run(aggregate, t, by="g", column="v", statistic="var", shape="groups")["v_var"].tolist()
    assert var[0] == 2.0 and math.isnan(var[1])
    assert run(aggregate, t, by="g", column="v", statistic="var", ddof=0, shape="groups")["v_var"].tolist() == [
        1.0,
        0.0,
    ]
    none = run(aggregate, pd.DataFrame({"g": ["x"], "v": [NAN]}), by="g", column="v", statistic="sum", shape="groups")
    assert math.isnan(none["v_sum"][0])  # a group with no values sums to missing, not 0


def test_melt_keeps_each_rows_values_together():
    t = pd.DataFrame({"site": ["A", "B"], "jan": [1, 3], "feb": [2, NAN]})
    out = run(melt, t, keep=["site"])
    same(out, {"site": ["A", "A", "B", "B"], "variable": ["jan", "feb", "jan", "feb"], "value": [1.0, 2.0, 3.0, NAN]})
    named = run(melt, t, keep=[], columns=["feb"], name_column="month", value_column="rain")
    assert list(named.columns) == ["month", "rain"] and named["month"].tolist() == ["feb", "feb"]


def test_pivot_by_first_appearance():
    t = pd.DataFrame(
        {"site": ["B", "B", "A", "A"], "month": ["jan", "feb", "feb", "mar"], "rain": [1.0, 2.0, 3.0, 4.0]}
    )
    out = run(pivot, t, index="site", columns="month", values="rain")
    same(out, {"site": ["B", "A"], "jan": [1.0, NAN], "feb": [2.0, 3.0], "mar": [NAN, 4.0]})
    two = run(pivot, t.assign(snow=[0.0, 1.0, 0.0, 2.0]), index=["site"], columns="month", values=["rain", "snow"])
    assert list(two.columns) == ["site", "rain_jan", "rain_feb", "rain_mar", "snow_jan", "snow_feb", "snow_mar"]
    repeated = pd.concat([t, t.iloc[[0]].assign(rain=5.0)], ignore_index=True)
    assert run(pivot, repeated, index="site", columns="month", values="rain", statistic="mean")["jan"][0] == 3.0
    assert run(pivot, repeated, index="site", columns="month", values="rain", statistic="last")["jan"][0] == 5.0
    keys = pd.DataFrame({"s": ["A", "A"], "y": [1, 2], "m": ["j", "j"], "v": [1.0, 2.0]})
    same(run(pivot, keys, index=["s", "y"], columns="m", values="v"), {"s": ["A", "A"], "y": [1, 2], "j": [1.0, 2.0]})


def test_pivot_sum_of_no_values_is_missing_and_a_true_zero_stays_zero():
    t = pd.DataFrame({"r": ["a", "a", "b", "b"], "c": ["x", "x", "x", "x"], "v": [NAN, NAN, 1.0, -1.0]})
    summed = run(pivot, t, index="r", columns="c", values="v", statistic="sum")
    assert math.isnan(summed["x"][0])  # two missing values sum to missing
    assert summed["x"][1] == 0.0  # 1 + -1 is a true zero
    partly = pd.DataFrame({"r": ["a", "a"], "c": ["x", "x"], "v": [NAN, 2.0]})
    assert run(pivot, partly, index="r", columns="c", values="v", statistic="sum")["x"][0] == 2.0
    counted = run(pivot, t, index="r", columns="c", values="v", statistic="count")
    assert counted["x"].tolist() == [0, 2]
    for how in ("mean", "min", "max", "first", "last"):
        assert math.isnan(run(pivot, t, index="r", columns="c", values="v", statistic=how)["x"][0]), how


def test_numeric_templates_keep_integers_where_they_can():
    assert run(clip, pd.DataFrame({"v": [1, 5]}), column="v", upper=3)["v"].tolist() == [1, 3]
    assert np.issubdtype(run(clip, pd.DataFrame({"v": [1, 5]}), column="v", upper=3)["v"].dtype, np.integer)


def test_cast_column_reads_numbers_as_booleans_and_one_hot_sorts_mixed_values_as_text():
    t = pd.DataFrame({"n": [1, 0, 1], "m": [2, "a", 10]})
    assert run(cast_column, t, column="n", to="boolean")["n"].tolist() == [True, False, True]
    assert list(run(one_hot, t, column="m").columns) == ["n", "m_10", "m_2", "m_a"]


def test_rows_removed_or_sorted_keep_their_index():
    t = pd.DataFrame({"v": [3.0, NAN, 1.0, 2.0]}, index=[10, 20, 30, 40])
    assert run(remove_missing, t).index.tolist() == [10, 30, 40]
    assert run(filter_rows, t, column="v", test="gt", value=1)["v"].index.tolist() == [10, 40]
    assert run(sort_rows, t, by="v").index.tolist() == [30, 40, 10, 20]
    assert run(deduplicate, t.assign(v=1.0)).index.tolist() == [10]
    assert run(remove_outliers, t, column="v", factor=0).index.tolist() == [20, 40]


def test_fill_value():
    t = pd.DataFrame({"n": [1.0, NAN, 3.0], "s": ["a", None, ""]}, index=[7, 8, 9])
    out = run(fill_value, t, column="n", value=0)
    assert out["n"].tolist() == [1.0, 0.0, 3.0] and out.index.tolist() == [7, 8, 9]
    assert run(fill_value, t, column="s", value="none")["s"].tolist() == ["a", "none", ""]  # "" isn't missing


def test_fill_value_on_dates_and_categories():
    """The second review of the piece, round 1, finding 2: a date column took any text (and became a
    column of mixed values), and a value outside the categories failed inside pandas."""
    t = pd.DataFrame(
        {
            "d": pd.to_datetime(["2020-01-01", None, "2020-03-01"]),
            "c": pd.Categorical(["u", None, "v"], categories=["u", "v"]),
        }
    )
    for value in ("2021-05-06", pd.Timestamp("2021-05-06")):
        out = run(fill_value, t, column="d", value=value)
        assert out["d"].tolist() == [pd.Timestamp("2020-01-01"), pd.Timestamp("2021-05-06"), pd.Timestamp("2020-03-01")]
        assert out["d"].dtype == t["d"].dtype
    out = run(fill_value, t, column="c", value="v")
    assert out["c"].tolist() == ["u", "v", "v"] and out["c"].dtype == t["c"].dtype
    for column, wrong in (("d", "soon"), ("d", 3), ("d", True), ("c", "w"), ("c", 1)):
        with pytest.raises(ValueError, match="doesn't fit"):
            fill_value(t, column=column, value=wrong)


def test_fill_value_takes_numpy_numbers():
    t = pd.DataFrame({"n": pd.array([1, None, 3], dtype="Int64"), "x": [1.5, NAN, 3.5], "ok": [True, None, False]})
    t["ok"] = t["ok"].astype("boolean")
    assert run(fill_value, t, column="n", value=np.int64(7))["n"].tolist() == [1, 7, 3]
    assert run(fill_value, t, column="n", value=np.float64(7.0))["n"].tolist() == [1, 7, 3]
    assert run(fill_value, t, column="x", value=np.float32(0.5))["x"].tolist() == [1.5, 0.5, 3.5]
    assert run(fill_value, t, column="ok", value=np.bool_(True))["ok"].tolist() == [True, True, False]
    for column, wrong in (("n", np.float64(7.5)), ("n", np.bool_(True)), ("ok", np.int64(1)), ("x", np.bool_(True))):
        with pytest.raises(ValueError, match="doesn't fit"):
            fill_value(t, column=column, value=wrong)


# ── Columns named like a helper (second review of #378) ─────────────────


def test_aggregate_groups_by_a_column_named_like_a_helper():
    t = pd.DataFrame({"__value__": ["a", "a", "b"], "__stat__": ["p", "q", "p"], "v": [1.0, 2.0, 5.0]})
    groups = run(aggregate, t, by="__value__", column="v", statistic="sum", shape="groups")
    same(groups, {"__value__": ["a", "b"], "v_sum": [3.0, 5.0]})
    rows = run(aggregate, t, by=["__value__", "__stat__"], column="v", statistic="sum")
    assert rows["v_sum_by___value_____stat__"].tolist() == [1.0, 2.0, 5.0]
    assert run(aggregate, t, by="__value__", column="v", statistic="mean")["v_mean_by___value__"].tolist() == [
        1.5,
        1.5,
        5.0,
    ]


def test_aggregate_rows_with_a_missing_key_in_one_of_several_by_columns():
    t = pd.DataFrame({"g": ["a", None, "a", "a"], "h": [1, 1, None, 1], "v": [1.0, 2.0, 3.0, 5.0]})
    out = run(aggregate, t, by=["g", "h"], column="v", statistic="mean")["v_mean_by_g_h"].tolist()
    assert out[0] == 3.0 and out[3] == 3.0
    assert math.isnan(out[1]) and math.isnan(out[2])


def test_melt_keeps_a_column_named_like_a_helper():
    t = pd.DataFrame({"__row__": [10, 20], "__col__": ["p", "q"], "x": [1, 2], "y": [3, 4]})
    same(
        run(melt, t, keep=["__row__", "__col__"]),
        {
            "__row__": [10, 10, 20, 20],
            "__col__": ["p", "p", "q", "q"],
            "variable": ["x", "y", "x", "y"],
            "value": [1, 3, 2, 4],
        },
    )


def test_replace_values_a_missing_value_matches_no_key_not_even_none():
    t = pd.DataFrame({"c": ["a", None, NAN, "b"]}, dtype=object)
    out = run(replace_values, t, column="c", replacements={None: "filled", NAN: "filled", "a": "z"})["c"].tolist()
    assert out[0] == "z" and out[3] == "b"
    assert pd.isna(out[1]) and pd.isna(out[2])


def test_one_hot_overwrite_replaces_a_column_where_it_stands():
    t = pd.DataFrame({"s": ["x", "y"], "s_x": [9, 9], "n": [1, 2]})
    with pytest.raises(ValueError, match="overwrite=True"):
        one_hot(t, column="s")
    out = run(one_hot, t, column="s", overwrite=True)
    assert list(out.columns) == ["s_x", "n", "s_y"]
    assert out["s_x"].tolist() == [1, 0] and out["s_y"].tolist() == [0, 1]
