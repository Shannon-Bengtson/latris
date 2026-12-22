"""Step template: the logarithm of a column."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "log"
VERSION = 2

Column = str  # a setting that names a column of the table


def _numbers(table: pd.DataFrame, column: str) -> pd.Series:
    """The column as numbers; refused if it isn't a column or holds a value that isn't a number."""
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    series = table[column]
    if pd.api.types.is_bool_dtype(series):
        raise ValueError(f"{column!r} holds true and false values, not numbers.")
    numbers = pd.to_numeric(series, errors="coerce")
    bad = series.notna() & numbers.isna()
    if bad.any():
        values = list(series[bad].head(5))
        raise ValueError(f"{column!r} holds values that aren't numbers: {values}. Fix or cast them first.")
    return numbers


def _check_into(table: pd.DataFrame, into: str, column: str, overwrite: bool) -> None:
    """Refuse to write over a column other than the one read, unless asked to."""
    if not isinstance(overwrite, bool):
        raise ValueError(f"overwrite must be True or False, not {overwrite!r}.")
    if into != column and into in table.columns and not overwrite:
        raise ValueError(f"A column named {into!r} exists. Give another name as into, or pass overwrite=True.")


def log(
    table: pd.DataFrame,
    *,
    column: Column | None = None,
    base: str | float = "e",
    into: str | None = None,
    nonpositive: Literal["refuse", "missing"] = "refuse",
    overwrite: bool = False,
) -> pd.DataFrame:
    """Add a column holding the logarithm of each value of ``column``.

    Choices made:

    - ``base`` is ``"e"`` (the natural logarithm, the default) or a number above 0 other than 1,
      such as 10 or 2.
    - The new column is ``into``, ``<column>_log`` when not given; writing over another existing
      column is refused unless ``overwrite=True``. ``into=column`` replaces the column.
    - A value of 0 or below has no logarithm: it is refused, naming the values, unless
      ``nonpositive="missing"``, which makes its result missing. A missing value stays missing.
    - The column must hold numbers.

    Settings:

    - ``column`` (required): the column of numbers.
    - ``base``: ``e`` for the natural logarithm, or a number above 0 other than 1, such as 10 or 2.
    - ``into``: the name of the column the result goes in; ``<column>_log`` when not given.
    - ``nonpositive``: what to do with a value of 0 or below, which has no logarithm: ``refuse`` it, or make its
      result ``missing``.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if base != "e" and (isinstance(base, bool) or not isinstance(base, (int, float)) or base <= 0 or base == 1):
        raise ValueError("base must be 'e' or a number above 0 other than 1.")
    if nonpositive not in ("refuse", "missing"):
        raise ValueError(f"nonpositive must be 'refuse' or 'missing', not {nonpositive!r}.")
    numbers = _numbers(table, column).astype("float64")
    name = into or f"{column}_log"
    _check_into(table, name, column, overwrite)
    bad = numbers <= 0
    if bad.any() and nonpositive == "refuse":
        values = list(numbers[bad].head(5))
        raise ValueError(
            f"{column!r} holds values of 0 or below, which have no logarithm: {values}. "
            "Pass nonpositive='missing' to make their results missing."
        )
    positive = numbers.where(~bad)
    logged = positive.transform("log")  # numpy's natural logarithm, through pandas
    if base != "e":
        logged = logged / pd.Series([float(base)]).transform("log").iloc[0]
    result = table.copy()
    result[name] = logged
    return result
