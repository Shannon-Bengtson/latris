"""A table's fingerprint is over its column names, types and values, in row and column order (#358).

The first test builds the bytes by hand, from the rules in ``operations/_table_identity.py``'s docstring, and
hashes them without it: the definition is pinned, so a change to it is seen as one.
"""

from __future__ import annotations

import hashlib
import io
import struct

import numpy as np
import pandas as pd
import pytest

from latris.operations._table_identity import (
    TableTypeError,
    as_table,
    column_type,
    table_fingerprint,
    table_fingerprint_batched,
)


def _text(value: str) -> bytes:
    raw = value.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def test_the_definition_worked_by_hand() -> None:
    table = pd.DataFrame({"station": ["a", None, "é"], "n": [1, 2, -3], "rain": [0.5, np.nan, 2.0],
                          "wet": [True, False, True]})
    expected = b"latris-table/1\n" + struct.pack("<QQ", 4, 3)
    # text: which rows are missing, then each value that is there as its length and its UTF-8 bytes
    expected += _text("station") + _text("string") + bytes([0, 1, 0]) + _text("a") + _text("é")
    # numbers: the mask, then every row little-endian at the type's width, a missing one as zero
    expected += _text("n") + _text("int64") + bytes([0, 0, 0]) + struct.pack("<qqq", 1, 2, -3)
    expected += _text("rain") + _text("float64") + bytes([0, 1, 0]) + struct.pack("<ddd", 0.5, 0.0, 2.0)
    expected += _text("wet") + _text("bool") + bytes([0, 0, 0]) + bytes([1, 0, 1])
    assert table_fingerprint(table) == "sha256:" + hashlib.sha256(expected).hexdigest()


def test_a_date_is_its_instant_in_the_coarsest_unit_that_holds_the_column() -> None:
    days = pd.to_datetime(["2020-01-01", None, "2020-01-03"])
    expected = b"latris-table/1\n" + struct.pack("<QQ", 1, 3) + _text("day") + _text("datetime") + bytes([0, 1, 0])
    expected += b"s\n" + struct.pack("<qqq", 1577836800, 0, 1578009600)
    by_hand = "sha256:" + hashlib.sha256(expected).hexdigest()
    for unit in ("s", "ms", "us", "ns"):
        assert table_fingerprint(pd.DataFrame({"day": days.astype(f"datetime64[{unit}]")})) == by_hand
    finer = pd.DataFrame({"day": pd.to_datetime(["2020-01-01T00:00:00.5", None, "2020-01-03"], format="ISO8601")})
    assert table_fingerprint(finer) != by_hand


def _mixed() -> pd.DataFrame:
    return pd.DataFrame({
        "text": ["a", None, "c"],
        "objects": pd.Series(["a", None, "c"], dtype=object),
        "whole": [1, 2, 3],
        "small": np.array([1, 2, 3], dtype="int32"),
        "nullable": pd.array([1, None, 3], dtype="Int64"),
        "real": [1.5, np.nan, 3.0],
        "flag": [True, False, True],
        "maybe": pd.array([True, None, False], dtype="boolean"),
        "when": pd.to_datetime(["2020-01-01", "2020-01-02", None]).astype("datetime64[s]"),
        "there": pd.to_datetime(["2020-01-01", "2020-01-02", None]).tz_localize("Australia/Sydney"),
        "took": pd.to_timedelta([1, 2, None], unit="D"),
        "group": pd.Categorical(["x", "y", "x"]),
        "nothing": pd.Series([None, None, None], dtype=object),
    })


def test_each_type_has_a_name() -> None:
    table = _mixed()
    assert {c: column_type(table[c]) for c in table} == {
        "text": "string", "objects": "string", "whole": "int64", "small": "int32", "nullable": "int64",
        "real": "float64", "flag": "bool", "maybe": "bool", "when": "datetime",
        "there": "datetime[Australia/Sydney]", "took": "timedelta", "group": "category[string]",
        "nothing": "string",
    }


def test_the_same_table_has_the_same_fingerprint_whatever_wrote_it() -> None:
    table = _mixed()
    buffer = io.BytesIO()
    table.to_parquet(buffer, index=False)
    back = pd.read_parquet(io.BytesIO(buffer.getvalue()))
    assert str(back["when"].dtype) != str(table["when"].dtype)  # Parquet keeps milliseconds, not seconds
    assert table_fingerprint(back) == table_fingerprint(table)

    plain = pd.DataFrame({"k": ["a", "b"], "n": [1, 2], "x": [0.25, None]})
    from_csv = pd.read_csv(io.StringIO(plain.to_csv(index=False)))
    assert table_fingerprint(from_csv) == table_fingerprint(plain)
    # How pandas holds it isn't part of it: nullable or numpy, object or str, NA or NaN.
    held_otherwise = pd.DataFrame({"k": pd.Series(["a", "b"], dtype=object), "n": pd.array([1, 2], dtype="Int64"),
                                   "x": pd.array([0.25, None], dtype="Float64")})
    assert table_fingerprint(held_otherwise) == table_fingerprint(plain)


@pytest.mark.parametrize("change", [
    lambda t: t.rename(columns={"whole": "Whole"}),  # a name
    lambda t: t.assign(whole=t["whole"].astype("int32")),  # a type
    lambda t: t.assign(whole=[1, 2, 4]),  # a value
    lambda t: t.assign(text=["a", "", "c"]),  # empty text is not missing
    lambda t: t.assign(real=[1.5, 0.0, 3.0]),  # zero is not missing
    lambda t: t.iloc[::-1].reset_index(drop=True),  # row order
    lambda t: t[list(t.columns[::-1])],  # column order
    lambda t: t.drop(columns=["nothing"]),
    lambda t: t.iloc[:2],
    lambda t: t.assign(there=t["there"].dt.tz_convert("UTC")),  # the same instants, said in another zone
    lambda t: t.assign(group=t["group"].astype("str")),  # a category is a type
])
def test_any_change_gives_another_fingerprint(change) -> None:
    table = _mixed()
    assert table_fingerprint(change(table)) != table_fingerprint(table)


def test_text_boundaries_cannot_be_moved() -> None:
    assert table_fingerprint(pd.DataFrame({"a": ["ab", "c"]})) != table_fingerprint(pd.DataFrame({"a": ["a", "bc"]}))
    assert table_fingerprint(pd.DataFrame({"ab": [1], "c": [1]})) != table_fingerprint(pd.DataFrame({"a": [1], "bc": [1]}))


def test_a_category_is_its_value() -> None:
    one = pd.DataFrame({"g": pd.Categorical(["x", "y"], categories=["x", "y", "z"])})
    other = pd.DataFrame({"g": pd.Categorical(["x", "y"], categories=["y", "x"])})
    assert table_fingerprint(one) == table_fingerprint(other)


def test_a_category_with_missing_values() -> None:
    """A category of whole numbers or of true and false with a row that has none: the same fingerprint as
    a category made from the nullable column, and another from the plain column (a category is a type)."""
    cases = {
        "int64": (pd.Categorical([1, None, 3]), pd.array([1, None, 3], dtype="Int64")),
        "bool": (pd.Categorical([True, None, False]), pd.array([True, None, False], dtype="boolean")),
        "float64": (pd.Categorical([1.5, None, 2.5]), pd.array([1.5, None, 2.5], dtype="Float64")),
        "string": (pd.Categorical(["a", None, "c"]), pd.array(["a", None, "c"], dtype="string")),
        "uint8": (pd.Categorical(np.array([1, 2, 1], dtype="uint8")), np.array([1, 2, 1], dtype="uint8")),
        "datetime": (pd.Categorical(pd.to_datetime(["2020-01-01", None, "2020-01-03"])),
                     pd.to_datetime(["2020-01-01", None, "2020-01-03"])),
    }
    for inner, (category, plain) in cases.items():
        as_category, as_plain = pd.DataFrame({"c": category}), pd.DataFrame({"c": plain})
        assert column_type(as_category["c"]) == f"category[{inner}]", inner
        assert table_fingerprint(as_category) == table_fingerprint(as_plain.astype("category")), inner
        assert table_fingerprint(as_category) != table_fingerprint(as_plain), inner
    # Worked by hand for the whole numbers: the mask, then each row at the type's width, the missing one as zero.
    expected = (b"latris-table/1\n" + struct.pack("<QQ", 1, 3) + _text("c") + _text("category[int64]")
                + bytes([0, 1, 0]) + struct.pack("<qqq", 1, 0, 3))
    assert table_fingerprint(pd.DataFrame({"c": pd.Categorical([1, None, 3])})) == \
        "sha256:" + hashlib.sha256(expected).hexdigest()
    nothing = pd.DataFrame({"c": pd.Categorical([None, None])})
    assert table_fingerprint(nothing) == table_fingerprint(nothing.copy())


def test_which_categories_parquet_keeps() -> None:
    """A category of text comes back from Parquet as it went in. One of numbers or of true and false comes
    back as another type, so its fingerprint changes: the runner reads every table back and refuses the
    step that made one (``tests/operations/test_recipes.py``)."""
    def back(table: pd.DataFrame) -> pd.DataFrame:
        buffer = io.BytesIO()
        table.to_parquet(buffer, index=False)
        return pd.read_parquet(io.BytesIO(buffer.getvalue()))

    text = pd.DataFrame({"c": pd.Categorical(["a", None, "c"])})
    assert table_fingerprint(back(text)) == table_fingerprint(text)
    numbers = pd.DataFrame({"c": pd.Categorical([1, None, 3])})
    assert column_type(back(numbers)["c"]) == "float64" != column_type(numbers["c"])
    assert table_fingerprint(back(numbers)) != table_fingerprint(numbers)
    flags = pd.DataFrame({"c": pd.Categorical([True, None, False])})
    with pytest.raises(TableTypeError, match="column 'c' holds a bool"):  # it comes back as Python objects
        table_fingerprint(back(flags))


def test_as_table_keeps_a_named_index_and_drops_an_unnamed_one() -> None:
    table = pd.DataFrame({"station": ["a", "a", "b"], "rain": [1.0, 2.0, 5.0]})
    totals = as_table(table.groupby("station")["rain"].sum().to_frame("total"))
    assert list(totals.columns) == ["station", "total"] and totals["total"].tolist() == [3.0, 5.0]
    filtered = as_table(table[table["rain"] > 1.5])
    assert list(filtered.index) == [0, 1] and list(filtered.columns) == ["station", "rain"]
    assert table_fingerprint(filtered) == table_fingerprint(pd.DataFrame({"station": ["a", "b"], "rain": [2.0, 5.0]}))


@pytest.mark.parametrize(("value", "says"), [
    (pd.Series([1, 2]), "it returned a Series, not a table"),
    (None, "it returned a NoneType, not a table"),
    ({"a": [1]}, "it returned a dict, not a table"),
    (pd.DataFrame({0: [1]}), "isn't text"),
    (pd.DataFrame([[1, 2]], columns=["a", "a"]), "two columns are named 'a'"),
    (pd.DataFrame({"a": [1]}, index=pd.Index([5], name="a")), "its index and a column are both named 'a'"),
])
def test_what_is_not_a_table_is_refused(value, says: str) -> None:
    with pytest.raises(TableTypeError, match=says):
        as_table(value)


def test_a_column_of_python_objects_has_no_fingerprint() -> None:
    with pytest.raises(TableTypeError, match="column 'x' holds an int"):
        table_fingerprint(pd.DataFrame({"x": pd.Series([1, "a"], dtype=object)}))
    with pytest.raises(TableTypeError, match="column 'z'"):
        table_fingerprint(pd.DataFrame({"z": pd.Series([1 + 2j])}))


# ── A batch at a time (#438) ───────────────────────────────────────────────────────────────────────────


def _of_every_type(rows: int = 240) -> pd.DataFrame:
    rng = np.random.default_rng(438)
    at = np.arange(rows)
    table = pd.DataFrame({
        "text": [None if i % 7 == 0 else f"reading {i} ü" for i in at],
        "whole": at.astype("int64"),
        "small": (at % 200).astype("uint8"),
        "decimal": np.where(at % 5 == 0, np.nan, rng.normal(size=rows)),
        "truth": at % 2 == 0,
        "nullable": pd.array([None if i % 3 == 0 else i for i in at], dtype="Int64"),
        "day": pd.Timestamp("2020-01-01") + pd.to_timedelta(at, unit="D"),
        "instant": (pd.Timestamp("2020-01-01") + pd.to_timedelta(at * 1500, unit="ms")).tz_localize("Europe/Paris"),
        "waited": pd.to_timedelta(at, unit="s"),
        "group": pd.Categorical([["a", "b", None][i % 3] for i in at]),
        "never": pd.Series([pd.NaT] * rows),
    })
    table.loc[:99, "day"] = pd.NaT  # a first batch with no date in it at all
    return table


def _in_batches(table: pd.DataFrame, size: int):
    return lambda name: (table[name].iloc[start:start + size] for start in range(0, len(table), size))


@pytest.mark.parametrize("size", [1, 7, 100, 240, 1000])
def test_a_table_fingerprinted_a_batch_at_a_time_has_the_fingerprint_of_the_whole(size: int) -> None:
    table = _of_every_type()
    whole = table_fingerprint(table)
    assert table_fingerprint_batched(list(table.columns), len(table), _in_batches(table, size)) == whole


def test_a_dates_unit_is_the_whole_columns_however_it_is_batched() -> None:
    """The coarsest unit that holds every value is the column's, not a batch's: one value at a millisecond
    in the last batch means every batch is counted in milliseconds."""
    table = pd.DataFrame({"at": pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04 00:00:00.250"],
                                               format="ISO8601")})
    assert table_fingerprint_batched(["at"], 4, _in_batches(table, 2)) == table_fingerprint(table)
    seconds = table.iloc[:2]
    assert table_fingerprint_batched(["at"], 2, _in_batches(seconds, 1)) == table_fingerprint(seconds)


def test_a_change_in_any_batch_gives_another_fingerprint() -> None:
    table = _of_every_type()
    whole = table_fingerprint(table)
    for name, row, value in [("whole", 239, -1), ("text", 101, "other"), ("truth", 0, False), ("decimal", 121, 0.5)]:
        changed = table.copy()
        changed.loc[row, name] = value
        assert table_fingerprint_batched(list(changed.columns), len(changed), _in_batches(changed, 50)) != whole


def test_batches_that_are_not_one_table_are_refused() -> None:
    table = _of_every_type()
    names = list(table.columns)
    with pytest.raises(TableTypeError, match="has 240 rows where the table has 241"):
        table_fingerprint_batched(names, 241, _in_batches(table, 50))
    with pytest.raises(TableTypeError, match="given in no batch"):
        table_fingerprint_batched(names, 0, lambda name: iter(()))

    def a_type_that_changes(name: str):
        yield table[name].iloc[:100]
        yield table[name].iloc[100:].astype("float64") if name == "whole" else table[name].iloc[100:]

    with pytest.raises(TableTypeError, match="'whole' is int64 in some of its rows and float64 in others"):
        table_fingerprint_batched(names, 240, a_type_that_changes)
    objects = pd.DataFrame({"mixed": ["a", 1, "b", 2]})
    with pytest.raises(TableTypeError, match="among Python objects"):
        table_fingerprint_batched(["mixed"], 4, _in_batches(objects, 2))
