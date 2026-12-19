"""Hand edits (#357): rows are found by their key, never by their position."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from latris.step_templates.add_rows import add_rows
from latris.step_templates.remove_rows import remove_rows
from latris.step_templates.set_cells import set_cells
from latris.step_templates.sort_rows import sort_rows

from .test_table_templates import run


@pytest.fixture
def table() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "site": ["A", "B", "C"],
            "year": [2020, 2020, 2021],
            "count": [1, 2, 3],
            "depth": [1.5, 2.5, 3.5],
            "ok": [True, False, True],
            "when": pd.to_datetime(["2020-01-01", "2020-06-01", "2021-01-01"]),
            "note": ["x", "y", "z"],
        }
    )


def test_set_cells_finds_rows_by_key(table):
    edits = [
        {"key": "B", "column": "count", "value": 20, "rationale": "recount"},
        {"key": "C", "column": "note", "value": "fixed", "rationale": "typo"},
        {"key": "A", "column": "when", "value": "2020-02-01", "rationale": "wrong month"},
        {"key": "A", "column": "depth", "value": 4, "rationale": "a whole number fits a decimal column"},
    ]
    out = run(set_cells, table, key="site", edits=edits)
    assert out["count"].tolist() == [1, 20, 3]
    assert out["note"].tolist() == ["x", "y", "fixed"]
    assert out.loc[0, "when"] == pd.Timestamp("2020-02-01") and out.loc[0, "depth"] == 4.0
    # The same edit finds the same row after the rows are put in another order.
    shuffled = run(set_cells, sort_rows(table, by="site", descending=True), key="site", edits=edits[:1])
    assert shuffled.set_index("site").loc["B", "count"] == 20


def test_set_cells_by_a_two_column_key_and_to_missing(table):
    out = run(
        set_cells,
        table,
        key=["site", "year"],
        edits=[
            {"key": ["A", 2020], "column": "count", "value": None, "rationale": "unreadable"},
            {"key": ("C", 2021), "column": "ok", "value": None, "rationale": "unknown"},
        ],
    )
    assert out["count"].isna().tolist() == [True, False, False]
    assert str(out["count"].dtype) == "Int64" and out["count"].tolist()[1:] == [2, 3]
    assert out["ok"].isna().tolist() == [False, False, True] and str(out["ok"].dtype) == "boolean"


def test_add_rows(table):
    out = run(add_rows, table, key="site", rows=[{"site": "D", "count": 4, "note": "new"}], rationale="late return")
    assert out["site"].tolist() == ["A", "B", "C", "D"]
    assert out.loc[3, "count"] == 4 and out.loc[3, "note"] == "new"
    assert pd.isna(out.loc[3, "depth"]) and pd.isna(out.loc[3, "ok"]) and pd.isna(out.loc[3, "when"])
    assert out["count"].tolist()[:3] == [1, 2, 3]
    two = run(
        add_rows,
        table,
        key=["site", "year"],
        rows=[{"site": "A", "year": 2021}, {"site": "A", "year": 2022}],
        rationale="new years",
    )
    assert two[["site", "year"]].values.tolist()[3:] == [["A", 2021], ["A", 2022]]


def test_remove_rows(table):
    out = run(remove_rows, table, key="site", keys=["C", "A"], rationale="duplicates of another survey")
    assert out["site"].tolist() == ["B"] and out.index.tolist() == [1]  # it keeps its index
    pairs = run(remove_rows, table, key=["site", "year"], keys=[["B", 2020]], rationale="test")
    assert pairs["site"].tolist() == ["A", "C"]


def test_add_rows_continues_a_whole_number_index(table):
    numbered = table.set_axis([5, 9, 12])
    out = run(add_rows, numbered, key="site", rows=[{"site": "D"}, {"site": "E"}], rationale="new sites")
    assert out.index.tolist() == [5, 9, 12, 13, 14] and out["count"].dtype == "Int64"
    labelled = table.set_index("site", drop=False)
    assert run(add_rows, labelled, key="site", rows=[{"site": "D"}], rationale="r").index.tolist() == [0, 1, 2, 3]
    whole = run(add_rows, table, key="site", rows=[{**table.iloc[0].to_dict(), "site": "D"}], rationale="a copy of A")
    assert whole["count"].dtype == "int64" and whole["ok"].dtype == "bool"


def test_set_cells_takes_one_rationale_for_all_its_edits(table):
    out = run(
        set_cells,
        table,
        key="site",
        rationale="recounted on the second visit",
        edits=[
            {"key": "A", "column": "count", "value": 10},
            {"key": "B", "column": "count", "value": 20, "rationale": "its own reason"},
        ],
    )
    assert out["count"].tolist() == [10, 20, 3]
    with pytest.raises(ValueError, match="needs a rationale"):
        set_cells(table, key="site", edits=[{"key": "A", "column": "count", "value": 10}])
    with pytest.raises(ValueError, match="rationale, when given"):
        set_cells(table, key="site", rationale=" ", edits=[{"key": "A", "column": "count", "value": 10}])


MISSING = [None, float("nan"), pd.NA, pd.NaT]


@pytest.mark.parametrize("missing", MISSING, ids=["None", "nan", "NA", "NaT"])
def test_add_rows_takes_a_missing_value_however_it_is_written(table, missing):
    """The second review of batch #389, finding 3: ``nan`` and ``pd.NA`` were refused on a
    whole-number column though ``None`` was taken. Each gives the row ``None`` gives."""
    row = {"site": "D", "year": 2022, "count": missing, "depth": missing, "ok": missing, "when": missing}
    out = run(add_rows, table, key="site", rows=[row | {"note": missing}], rationale="found later")
    expected = run(add_rows, table, key="site", rows=[{"site": "D", "year": 2022}], rationale="found later")
    pd.testing.assert_frame_equal(out, expected)
    assert out["count"].tolist()[:3] == [1, 2, 3] and str(out["count"].dtype) == "Int64"
    assert str(out["ok"].dtype) == "boolean" and str(out["depth"].dtype) == "float64"
    assert out.iloc[3][["count", "depth", "ok", "when", "note"]].isna().all()
    assert out.iloc[3]["site"] == "D" and out.iloc[3]["year"] == 2022


@pytest.mark.parametrize("missing", MISSING, ids=["None", "nan", "NA", "NaT"])
def test_set_cells_takes_a_missing_value_however_it_is_written(table, missing):
    columns = ["count", "depth", "ok", "when", "note"]
    edits = [{"key": "B", "column": c, "value": missing} for c in columns]
    out = run(set_cells, table, key="site", edits=edits, rationale="unreadable")
    expected = run(set_cells, table, key="site", edits=[e | {"value": None} for e in edits], rationale="unreadable")
    pd.testing.assert_frame_equal(out, expected)
    assert out.loc[1, columns].isna().all()
    assert out["count"].tolist()[::2] == [1, 3] and str(out["count"].dtype) == "Int64"
    assert not out.loc[[0, 2], columns].isna().any().any()


@pytest.mark.parametrize("missing", MISSING[1:], ids=["nan", "NA", "NaT"])
def test_a_key_is_never_a_missing_value(table, missing):
    with pytest.raises(ValueError, match="key can't be missing"):
        add_rows(table, key="site", rows=[{"site": missing}], rationale="w")
    with pytest.raises(ValueError, match="key can't be missing"):
        set_cells(table, key="site", edits=[{"key": missing, "column": "count", "value": 1}], rationale="w")


def test_hand_edits_take_numpy_numbers(table):
    """The second review of the piece, round 1, finding 3: a value read out of another table is NumPy's."""
    row = {"site": "D", "year": np.int64(2022), "count": np.int64(4), "depth": np.float64(2.5), "ok": np.bool_(True)}
    out = run(add_rows, table, key="site", rows=[row], rationale="found later")
    assert out.iloc[3][["year", "count", "depth", "ok"]].tolist() == [2022, 4, 2.5, True]
    assert [str(out[c].dtype) for c in ("year", "count", "depth", "ok")] == ["int64", "int64", "float64", "bool"]
    edits = [
        {"key": "B", "column": "count", "value": np.int64(20)},
        {"key": "B", "column": "depth", "value": np.int64(3)},
        {"key": "B", "column": "ok", "value": np.bool_(True)},
    ]
    out = run(set_cells, table, key="site", edits=edits, rationale="recount")
    assert out.loc[1, ["count", "depth", "ok"]].tolist() == [20, 3.0, True]
    assert [str(out[c].dtype) for c in ("count", "depth", "ok")] == ["int64", "float64", "bool"]
    for column, wrong in (("count", np.float64(2.5)), ("count", np.bool_(True)), ("ok", np.int64(1))):
        with pytest.raises(ValueError, match="doesn't fit"):
            set_cells(table, key="site", edits=[{"key": "B", "column": column, "value": wrong}], rationale="w")
        with pytest.raises(ValueError, match="doesn't fit"):
            add_rows(table, key="site", rows=[{"site": "E", column: wrong}], rationale="w")
    # a key given as NumPy's number finds the row a Python number does
    out = run(
        set_cells, table, key="year", edits=[{"key": np.int64(2021), "column": "count", "value": 9}], rationale="w"
    )
    assert out["count"].tolist() == [1, 2, 9]
