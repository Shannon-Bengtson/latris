"""Step template: keep the rows that meet a condition."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "filter_rows"
VERSION = 2

Column = str  # a setting that names a column of the table

_TESTS = ("eq", "ne", "gt", "lt", "ge", "le", "contains", "isin")


def filter_rows(
    table: pd.DataFrame,
    *,
    column: Column | None = None,
    test: Literal["eq", "ne", "gt", "lt", "ge", "le", "contains", "isin"] | None = None,
    value: object | None = None,
) -> pd.DataFrame:
    """Keep the rows whose ``column`` passes ``test`` against ``value``; drop the rest.

    The tests: ``eq`` equal, ``ne`` not equal, ``gt`` / ``lt`` greater / less than, ``ge`` / ``le``
    greater / less than or equal, ``contains`` (the value, written as text, contains ``value`` as
    text, case-sensitive, no patterns), ``isin`` (equal to one of the list ``value``).

    Choices made:

    - A row whose ``column`` is missing is never kept, under any test, ``ne`` included.
    - Comparisons are pandas', so a number column compared with text is refused by pandas (or, for
      ``eq``, matches nothing).
    - The rows kept stay in their order, with their index.

    Settings:

    - ``column`` (required): the column to test.
    - ``test`` (required): the test a row must pass to be kept: equal, not equal, greater, less, greater or
      equal, less or equal, contains the text, or is one of a list.
    - ``value`` (required): what to test against: one value, or a list of them for ``isin``.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if test is None:
        raise ValueError("Give test: the test to apply.")
    if value is None:
        raise ValueError("Give value: the value to test against.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    if test not in _TESTS:
        raise ValueError(f"test must be one of {list(_TESTS)}, not {test!r}.")
    choices: list[object] = []
    if test == "isin":
        if isinstance(value, str) or not isinstance(value, (list, tuple, set)):
            raise ValueError("For isin, give value as a list of the values to keep.")
        choices = list(value)
    series = table[column]
    present = series.notna()
    try:
        if test == "contains":
            mask = series.map(lambda v: str(value) in str(v))
        elif test == "isin":
            mask = series.isin(choices)
        else:
            compare = {"eq": "__eq__", "ne": "__ne__", "gt": "__gt__", "lt": "__lt__", "ge": "__ge__", "le": "__le__"}
            mask = getattr(series, compare[test])(value)
    except TypeError as exc:
        raise ValueError(f"{column!r} can't be compared with {value!r}: {exc}") from exc
    keep = (mask.fillna(False).astype(bool)) & present
    return table[keep].copy()
