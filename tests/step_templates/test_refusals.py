"""Each step template's refusals (#357): a wrong setting, or data it can't handle as it says, raises
``ValueError`` saying what to give, and changes nothing."""

from __future__ import annotations

import importlib
import inspect

import numpy as np
import pandas as pd
import pytest

NAN = float("nan")

# The order-dependent templates are #356's, tested with the rest of that piece.
ORDER_DEPENDENT = {"lag", "difference", "percent_change", "cumulative_sum", "fill_missing", "rolling"}

T = pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": [0.0, 1.0, 2.0], "s": ["x", "y", "z"], "t": [True, False, True]})
DUP = pd.DataFrame({"k": ["A", "A", "B"], "c": ["j", "j", "j"], "v": [1.0, 2.0, 3.0]})
KEYED = pd.DataFrame(
    {
        "id": ["A", "B", "B"],
        "n": [1, 2, 3],
        "x": [1.0, 2.0, 3.0],
        "s": ["p", "q", "r"],
        "ok": [True, False, True],
        "d": pd.to_datetime(["2020-01-01"] * 3),
        "c": pd.Categorical(["u", "v", "u"]),
    }
)


def edit(key="A", column="n", value=5, rationale="why"):
    return {"key": key, "column": column, "value": value, "rationale": rationale}


# (template, table, settings, a phrase the message must hold)
CASES = [
    ("rename_columns", T, {"names": {}}, "Give names"),
    ("rename_columns", T, {"names": {"zz": "q"}}, "No column named"),
    ("rename_columns", T, {"names": {"a": "b"}}, "more than one column"),
    ("remove_columns", T, {"columns": "a"}, "Give columns"),
    ("remove_columns", T, {"columns": ["zz"]}, "No column named"),
    ("reorder_columns", T, {"columns": []}, "Give columns"),
    ("reorder_columns", T, {"columns": ["a", "a", "b", "zz"]}, "left out"),
    ("remove_missing", T, {"how": "some"}, "how must be"),
    ("remove_missing", T, {"columns": []}, "Give columns"),
    ("remove_missing", T, {"columns": ["zz"]}, "No column named"),
    ("cast_column", T, {"column": "zz", "to": "text"}, "No column named"),
    ("cast_column", T, {"column": "a", "to": "number"}, "to must be"),
    ("cast_column", T, {"column": "a", "to": "text", "invalid": "skip"}, "invalid must be"),
    ("cast_column", T, {"column": "s", "to": "integer"}, "can't become integer"),
    ("cast_column", T, {"column": "s", "to": "boolean"}, "can't become boolean"),
    ("cast_column", T, {"column": "a", "to": "date"}, "plain numbers"),
    ("cast_column", T, {"column": "s", "to": "date"}, "can't become date"),
    (
        "cast_column",
        pd.DataFrame({"d": ["2024-01-01T00:00+01:00", "2024-01-01T00:00+05:00"]}),
        {"column": "d", "to": "date"},
        "can't be read as dates",
    ),
    ("fill_value", T, {"column": "zz", "value": 1}, "No column named"),
    ("fill_value", T, {"column": "a", "value": "x"}, "doesn't fit"),
    ("fill_value", T, {"column": "t", "value": 1}, "doesn't fit"),
    ("fill_value", T, {"column": "s", "value": 1}, "doesn't fit"),
    ("fill_value", pd.DataFrame({"n": [1, 2]}), {"column": "n", "value": 1.5}, "doesn't fit"),
    ("fill_value", KEYED, {"column": "d", "value": "soon"}, "doesn't fit"),
    ("fill_value", KEYED, {"column": "d", "value": 3}, "doesn't fit"),
    ("fill_value", KEYED, {"column": "c", "value": "w"}, "doesn't fit"),
    ("fill_value", KEYED, {"column": "ok", "value": 1}, "doesn't fit"),
    ("fill_value", T, {"column": "a", "value": NAN}, "Give value"),
    ("fill_value", T, {"column": "a", "value": pd.NA}, "Give value"),
    ("filter_rows", T, {"column": "zz", "test": "eq", "value": 1}, "No column named"),
    ("filter_rows", T, {"column": "a", "test": "like", "value": 1}, "test must be"),
    ("filter_rows", T, {"column": "a", "test": "isin", "value": 1}, "list of the values"),
    ("filter_rows", T, {"column": "a", "test": "gt", "value": "x"}, "can't be compared"),
    ("sort_rows", T, {"by": []}, "Give by"),
    ("sort_rows", T, {"by": "zz"}, "No column named"),
    ("sort_rows", T, {"by": "a", "missing": "middle"}, "missing must be"),
    ("sort_rows", T, {"by": "a", "descending": [True, False]}, "descending must be"),
    ("sort_rows", pd.DataFrame({"m": [1, "x"]}), {"by": "m"}, "can't be put in order"),
    ("deduplicate", T, {"keep": "all"}, "keep must be"),
    ("deduplicate", T, {"columns": []}, "Give columns"),
    ("deduplicate", T, {"columns": ["zz"]}, "No column named"),
    ("replace_values", T, {"column": "zz", "replacements": {1: 2}}, "No column named"),
    ("replace_values", T, {"column": "a", "replacements": {}}, "Give replacements"),
    ("trim", T, {"columns": "s"}, "Give columns"),
    ("trim", T, {"columns": ["zz"]}, "No column named"),
    ("change_case", T, {"column": "zz", "case": "lower"}, "No column named"),
    ("change_case", T, {"column": "s", "case": "title"}, "case must be"),
    ("clip", T, {"column": "a"}, "Give lower, upper or both"),
    ("clip", T, {"column": "a", "lower": "1"}, "as numbers"),
    ("clip", T, {"column": "a", "lower": 3, "upper": 1}, "can't be above"),
    ("clip", T, {"column": "zz", "lower": 1}, "No column named"),
    ("clip", T, {"column": "s", "lower": 1}, "aren't numbers"),
    ("clip", T, {"column": "t", "lower": 1}, "true and false"),
    ("remove_outliers", T, {"column": "a", "method": "mad"}, "method must be"),
    ("remove_outliers", T, {"column": "a", "quantile_method": "hazen"}, "quantile_method must be"),
    ("remove_outliers", T, {"column": "a", "factor": -1}, "factor must be"),
    ("remove_outliers", T, {"column": "a", "threshold": True}, "threshold must be"),
    ("remove_outliers", T, {"column": "a", "ddof": 1.5}, "ddof must be"),
    ("log", T, {"column": "a", "base": 1}, "base must be"),
    ("log", T, {"column": "a", "nonpositive": "skip"}, "nonpositive must be"),
    ("log", T, {"column": "b"}, "no logarithm"),
    ("log", T, {"column": "a", "into": "b"}, "exists"),
    ("normalise", T, {"column": "a", "into": "b"}, "exists"),
    ("standardise", T, {"column": "a", "ddof": -1}, "ddof must be"),
    ("standardise", pd.DataFrame({"v": [2.0, 2.0]}), {"column": "v"}, "no spread"),
    ("standardise", pd.DataFrame({"v": [2.0]}), {"column": "v"}, "no spread"),
    ("round_values", T, {"column": "a", "decimals": 1.5}, "decimals must be"),
    ("round_values", T, {"column": "a", "halves": "up"}, "halves must be"),
    ("bin_values", T, {"column": "a", "closed": "both"}, "closed must be"),
    ("bin_values", T, {"column": "a", "bins": "5"}, "bins must be"),
    ("bin_values", T, {"column": "a", "bins": 0}, "at least 1"),
    ("bin_values", pd.DataFrame({"v": [NAN]}), {"column": "v"}, "no values"),
    ("bin_values", pd.DataFrame({"v": [2.0, 2.0]}), {"column": "v"}, "Give edges"),
    ("bin_values", T, {"column": "a", "bins": [1]}, "at least two edges"),
    ("bin_values", T, {"column": "a", "bins": [3, 1]}, "must rise"),
    ("bin_values", T, {"column": "a", "bins": [1, 2]}, "outside the edges"),
    ("bin_values", T, {"column": "a", "bins": 2, "labels": ["one"]}, "one label per bin"),
    ("rank", T, {"column": "a", "method": "ordinal"}, "method must be"),
    ("rank", T, {"column": "a", "descending": "yes"}, "descending must be"),
    ("ratio", T, {"numerator": "a", "denominator": "b", "zero": "skip"}, "zero must be"),
    ("ratio", T, {"numerator": "a", "denominator": "b"}, "is 0 in rows [0]"),
    ("ratio", T, {"numerator": "a", "denominator": "a", "into": "b"}, "exists"),
    ("date_parts", T, {"column": "zz"}, "No column named"),
    ("date_parts", T, {"column": "s", "parts": ["week"]}, "parts must be"),
    ("date_parts", T, {"column": "s", "parts": "year"}, "parts must be"),
    ("date_parts", T, {"column": "s", "invalid": "skip"}, "invalid must be"),
    ("date_parts", T, {"column": "a"}, "plain numbers"),
    ("date_parts", T, {"column": "s"}, "aren't dates"),
    (
        "date_parts",
        pd.DataFrame({"d": ["2024-01-01T00:00+01:00", "2024-01-01T00:00+05:00"]}),
        {"column": "d"},
        "can't be read as dates",
    ),
    ("date_parts", pd.DataFrame({"d": ["2024-01-01"], "d_year": [1]}), {"column": "d"}, "overwrite"),
    ("label_encode", T, {"column": "zz"}, "No column named"),
    ("label_encode", T, {"column": "s", "into": "a"}, "exists"),
    ("label_encode", pd.DataFrame({"m": [1, "x"]}), {"column": "m"}, "Give order"),
    ("label_encode", T, {"column": "s", "order": ["x", "x"]}, "each once"),
    ("label_encode", T, {"column": "s", "order": ["x", "y"]}, "not in order"),
    ("one_hot", T, {"column": "zz"}, "No column named"),
    ("one_hot", pd.DataFrame({"c": ["a"], "c_a": [1]}), {"column": "c"}, "clash"),
    ("split_string", T, {"column": "zz"}, "No column named"),
    ("split_string", T, {"column": "s", "delimiter": ""}, "delimiter must be"),
    ("split_string", T, {"column": "s", "max_splits": 0}, "max_splits must be"),
    ("split_string", T, {"column": "a"}, "aren't text"),
    ("split_string", pd.DataFrame({"s": ["a,b"], "s_1": [1]}), {"column": "s"}, "overwrite"),
    ("aggregate", T, {"by": "zz", "column": "a"}, "by must name"),
    ("aggregate", T, {"by": "s", "column": "a", "statistic": "mode"}, "statistic must be"),
    ("aggregate", T, {"by": "s", "column": "a", "shape": "wide"}, "shape must be"),
    ("aggregate", T, {"by": "s", "column": "a", "ddof": -1}, "ddof must be"),
    ("aggregate", T, {"by": "s", "column": "zz"}, "No column named"),
    ("aggregate", T, {"by": "a", "column": "s"}, "aren't numbers"),
    ("aggregate", T, {"by": "s", "column": "a", "shape": "groups", "into": "s"}, "by columns"),
    ("aggregate", T, {"by": "s", "column": "a", "into": "b"}, "exists"),
    ("melt", T, {"keep": "s"}, "keep must be"),
    ("melt", T, {"keep": ["s"], "columns": []}, "at least one column"),
    ("melt", T, {"keep": ["zz"]}, "No column named"),
    ("melt", T, {"keep": ["s"], "columns": ["s", "a"]}, "in both"),
    ("melt", T, {"keep": ["s"], "name_column": "s"}, "must differ"),
    ("pivot", DUP, {"index": "k", "columns": "c", "values": "zz"}, "not columns"),
    ("pivot", DUP, {"index": "k", "columns": "c", "values": "v", "statistic": "mode"}, "statistic must be"),
    ("pivot", DUP.assign(c=["j", None, "j"]), {"index": "k", "columns": "c", "values": "v"}, "missing values"),
    ("pivot", DUP, {"index": "k", "columns": "c", "values": "v"}, "Rows [0, 1] share"),
    (
        "pivot",
        pd.DataFrame({"k": ["A"], "c": ["k"], "v": [1.0]}),
        {"index": "k", "columns": "c", "values": "v"},
        "clash",
    ),
    ("set_cells", KEYED, {"key": "zz", "edits": [edit()]}, "key must name"),
    ("set_cells", KEYED, {"key": "id", "edits": []}, "Give edits"),
    ("set_cells", KEYED, {"key": "id", "edits": [{"key": "A"}]}, "may have rationale; nothing else"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(rationale=" ")]}, "needs a rationale"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(column="zz")]}, "no column named"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(column="id")]}, "key column"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(key="Z")]}, "matches 0 rows"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(key="B")]}, "matches 2 rows"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(key=None)]}, "can't be missing"),
    ("set_cells", KEYED, {"key": ["id", "n"], "edits": [edit(column="x")]}, "one for each"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(), edit(value=6)]}, "edited twice"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(value=2.5)]}, "doesn't fit"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(value=True)]}, "doesn't fit"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(column="x", value="2")]}, "doesn't fit"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(column="ok", value=1)]}, "doesn't fit"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(column="d", value="soon")]}, "doesn't fit"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(column="d", value=3)]}, "doesn't fit"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(column="s", value=3)]}, "doesn't fit"),
    ("set_cells", KEYED, {"key": "id", "edits": [edit(column="c", value="w")]}, "doesn't fit"),
    ("add_rows", KEYED, {"key": "id", "rows": [{"id": "Z"}], "rationale": ""}, "Give a rationale"),
    ("add_rows", KEYED, {"key": "id", "rows": [], "rationale": "r"}, "Give rows"),
    ("add_rows", KEYED, {"key": "id", "rows": ["Z"], "rationale": "r"}, "must be a mapping"),
    ("add_rows", KEYED, {"key": "id", "rows": [{"id": "Z", "zz": 1}], "rationale": "r"}, "no column named"),
    ("add_rows", KEYED, {"key": "id", "rows": [{"n": 1}], "rationale": "r"}, "must give its key"),
    ("add_rows", KEYED, {"key": "id", "rows": [{"id": None}], "rationale": "r"}, "can't be missing"),
    ("add_rows", KEYED, {"key": "id", "rows": [{"id": "A"}], "rationale": "r"}, "already there"),
    ("add_rows", KEYED, {"key": "id", "rows": [{"id": "Z"}, {"id": "Z"}], "rationale": "r"}, "already there"),
    ("add_rows", KEYED, {"key": "id", "rows": [{"id": "Z", "n": "1"}], "rationale": "r"}, "doesn't fit"),
    ("remove_rows", KEYED, {"key": "id", "keys": ["A"], "rationale": ""}, "Give a rationale"),
    ("remove_rows", KEYED, {"key": "id", "keys": [], "rationale": "r"}, "Give keys"),
    ("remove_rows", KEYED, {"key": "id", "keys": ["B"], "rationale": "r"}, "matches 2 rows"),
    ("remove_rows", KEYED, {"key": "id", "keys": ["Z"], "rationale": "r"}, "matches 0 rows"),
    ("remove_rows", KEYED, {"key": "id", "keys": ["A", "A"], "rationale": "r"}, "given twice"),
]


@pytest.mark.parametrize(
    ("name", "table", "settings", "phrase"), CASES, ids=[f"{c[0]}-{i}" for i, c in enumerate(CASES)]
)
def test_a_template_refuses(name, table, settings, phrase):
    function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
    before = table.copy(deep=True)
    with pytest.raises(ValueError, match=None) as caught:
        function(table, **settings)
    assert phrase in str(caught.value), str(caught.value)
    pd.testing.assert_frame_equal(table, before)


def test_every_table_template_has_a_refusal():
    """The order-dependent templates (``order`` and ``every``) and the grid templates have their own tests;
    the rest have refusals here."""
    import inspect

    from ._inputs import is_grid_template
    from .test_convention import NAMES

    def elsewhere(name: str) -> bool:
        function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
        return {"order", "every"} <= set(inspect.signature(function).parameters) or is_grid_template(function)

    assert sorted({c[0] for c in CASES}) == [n for n in NAMES if not elsewhere(n)]


# A template stands alone, so the few helpers several of them need are copied into each. Every copy is
# held to the same answers.


def _modules_with(helper: str):
    from .test_convention import NAMES

    found = [importlib.import_module(f"latris.step_templates.{n}") for n in NAMES]
    return [pytest.param(m, id=m.TEMPLATE) for m in found if hasattr(m, helper)]


@pytest.mark.parametrize("module", _modules_with("_numbers"))
def test_each_copy_of_numbers(module):
    assert module._numbers(T, "a").tolist() == [1.0, 2.0, 3.0]
    for column, phrase in (("zz", "No column named"), ("t", "true and false"), ("s", "aren't numbers")):
        with pytest.raises(ValueError, match=phrase):
            module._numbers(T, column)


@pytest.mark.parametrize("module", _modules_with("_check_into"))
def test_each_copy_of_check_into(module):
    module._check_into(T, "a", "a", False)  # the column itself
    module._check_into(T, "new", "a", False)
    module._check_into(T, "b", "a", True)
    with pytest.raises(ValueError, match="overwrite=True"):
        module._check_into(T, "b", "a", False)
    for wrong in ("no", "yes", 1, 0, None):
        with pytest.raises(ValueError, match="overwrite must be True or False"):
            module._check_into(T, "b", "a", wrong)


@pytest.mark.parametrize("module", _modules_with("_fits"))
def test_each_copy_of_fits(module):
    fits = module._fits
    assert fits(KEYED["n"], None) and fits(KEYED["n"], 4) and fits(KEYED["n"], 4.0)
    assert not fits(KEYED["n"], 4.5) and not fits(KEYED["n"], True) and not fits(KEYED["n"], "4")
    assert fits(KEYED["x"], 4) and fits(KEYED["x"], 4.5) and not fits(KEYED["x"], False)
    assert fits(KEYED["ok"], False) and not fits(KEYED["ok"], 0)
    assert fits(KEYED["d"], "2021-03-04") and fits(KEYED["d"], pd.Timestamp("2021-03-04"))
    assert not fits(KEYED["d"], "soon") and not fits(KEYED["d"], 3)
    assert fits(KEYED["c"], "v") and not fits(KEYED["c"], "w")
    assert fits(KEYED["s"], "t") and not fits(KEYED["s"], 1)
    assert fits(pd.Series([1, "a"], dtype=object), 2.5)  # a column of mixed values takes any value
    for column in KEYED.columns:  # a missing value fits any column, however it is written
        for missing in (None, NAN, pd.NA, pd.NaT):
            assert fits(KEYED[column], missing), (column, missing)
    assert not fits(KEYED["n"], [NAN])  # a list isn't a missing value
    # NumPy's numbers and true/false fit as Python's do (pandas hands them out of every table)
    assert fits(KEYED["n"], np.int64(4)) and fits(KEYED["n"], np.float64(4.0)) and fits(KEYED["x"], np.int32(4))
    assert fits(KEYED["x"], np.float32(4.5)) and fits(KEYED["ok"], np.bool_(True))
    assert not fits(KEYED["n"], np.float64(4.5)) and not fits(KEYED["n"], np.bool_(True))
    assert not fits(KEYED["x"], np.bool_(False)) and not fits(KEYED["ok"], np.int64(1))
    assert not fits(KEYED["d"], np.int64(3)) and not fits(KEYED["d"], np.bool_(True))
    assert not fits(KEYED["n"], 1 + 0j) and not fits(KEYED["x"], 1 + 0j)


@pytest.mark.parametrize("module", _modules_with("_matches"))
def test_each_copy_of_matches(module):
    assert module._matches(KEYED, ["id"], "B") == [1, 2]
    assert module._matches(KEYED, ["id", "n"], ("B", 3)) == [2]
    assert module._matches(KEYED, ["n"], "1") == []  # text never matches a number
    assert module._matches(pd.DataFrame({"k": [[1], 2]}), ["k"], 2) == [1]
    with pytest.raises(ValueError, match="key must name"):
        module._key_columns(KEYED, [])


# Every template that takes ``overwrite``, with a table that already holds the column it would write
# and the settings that write it (the second review of batch #389, finding 2: ``overwrite="no"`` is
# truthy, and replaced the column it was told to leave).
_DATES = pd.DataFrame({"d": pd.to_datetime(["2024-01-01", "2024-02-01"]), "d_year": [1, 2]})
OVERWRITES = [
    ("aggregate", {"by": "s", "column": "a", "statistic": "sum", "shape": "rows", "into": "b"}, T, "b"),
    ("bin_values", {"column": "a", "bins": 2, "into": "b"}, T, "b"),
    ("date_parts", {"column": "d", "parts": ["year"]}, _DATES, "d_year"),
    ("label_encode", {"column": "s", "into": "b"}, T, "b"),
    ("log", {"column": "a", "into": "b"}, T, "b"),
    ("normalise", {"column": "a", "into": "b"}, T, "b"),
    ("one_hot", {"column": "s"}, T.assign(s_x=[9, 9, 9]), "s_x"),
    ("rank", {"column": "a", "into": "b"}, T, "b"),
    ("ratio", {"numerator": "a", "denominator": "a", "into": "b"}, T, "b"),
    ("round_values", {"column": "a", "into": "b"}, T, "b"),
    ("split_string", {"column": "s"}, T.assign(s_0=[9, 9, 9]), "s_0"),
    ("standardise", {"column": "a", "into": "b"}, T, "b"),
]


def test_every_template_with_overwrite_is_tried():
    from .test_convention import NAMES

    takes = set()
    for name in NAMES:
        function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
        if "overwrite" in inspect.signature(function).parameters and name not in ORDER_DEPENDENT:
            takes.add(name)
    assert takes == {name for name, *_ in OVERWRITES}


@pytest.mark.parametrize(("name", "settings", "table", "written"), OVERWRITES, ids=[c[0] for c in OVERWRITES])
def test_overwrite_must_be_true_or_false(name, settings, table, written):
    function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
    before = table.copy(deep=True)
    with pytest.raises(ValueError, match="overwrite=True"):  # the column is there, so the default refuses
        function(table, **settings)
    for wrong in ("no", "yes", "false", 1, 0, None, [True]):
        with pytest.raises(ValueError, match="overwrite must be True or False"):
            function(table, **settings, overwrite=wrong)
        # ... and whether or not a column is in the way
        clear = table.drop(columns=[written])
        with pytest.raises(ValueError, match="overwrite must be True or False"):
            function(clear, **settings, overwrite=wrong)
    pd.testing.assert_frame_equal(table, before)
    replaced = function(table, **settings, overwrite=True)
    assert written in replaced.columns
    assert not replaced[written].equals(table[written])
    unchanged = function(table.drop(columns=[written]), **settings, overwrite=False)
    assert written in unchanged.columns


def test_one_hot_keep_column_must_be_true_or_false():
    one_hot = importlib.import_module("latris.step_templates.one_hot").one_hot
    for wrong in ("no", 1, None):
        with pytest.raises(ValueError, match="keep_column must be True or False"):
            one_hot(T, column="s", keep_column=wrong)
    assert "s" in one_hot(T, column="s", keep_column=True).columns
    assert "s" not in one_hot(T, column="s", keep_column=False).columns


def test_aggregate_checks_overwrite_whatever_the_shape():
    """The second review of the piece, round 1, finding 1: ``shape="groups"`` returned before the check."""
    aggregate = importlib.import_module("latris.step_templates.aggregate").aggregate
    for shape in ("rows", "groups"):
        for wrong in ("no", 1, None):
            with pytest.raises(ValueError, match="overwrite must be True or False"):
                aggregate(T, by="s", column="a", statistic="sum", shape=shape, overwrite=wrong)
        assert len(aggregate(T, by="s", column="a", statistic="sum", shape=shape, overwrite=False)) == 3
