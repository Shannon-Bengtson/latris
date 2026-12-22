"""Step template: rank a column's values."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "rank"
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


_METHODS = ("average", "min", "max", "first", "dense")


def rank(
    table: pd.DataFrame,
    *,
    column: Column | None = None,
    method: Literal["average", "min", "max", "first", "dense"] = "average",
    descending: bool = False,
    into: str | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Replace each value of ``column`` with its rank, 1 for the lowest (the highest when
    ``descending``).

    Tied values are ranked by ``method``: ``average`` (the default; two tied for 2nd and 3rd both
    get 2.5), ``min`` (both 2), ``max`` (both 3), ``first`` (in the table's row order: 2 then 3) or
    ``dense`` (both 2, and the next value 3). Choices made: a missing value has no rank and stays
    missing; ``average`` gives decimals, the others whole numbers. The result replaces the column
    unless ``into`` names a new one (writing over another existing column is refused unless
    ``overwrite=True``). The column must hold numbers (rank text after encoding it).

    Settings:

    - ``column`` (required): the column of numbers to rank.
    - ``method``: the rank tied values get.
    - ``descending``: true to give rank 1 to the highest value, not the lowest.
    - ``into``: the name of the column the result goes in; the column itself is replaced when not given.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if method not in _METHODS:
        raise ValueError(f"method must be one of {list(_METHODS)}, not {method!r}.")
    if not isinstance(descending, bool):
        raise ValueError("descending must be true or false.")
    numbers = _numbers(table, column).astype("float64")
    name = into or column
    _check_into(table, name, column, overwrite)
    ranks = numbers.rank(method=method, ascending=not descending, na_option="keep")
    result = table.copy()
    result[name] = ranks if method == "average" else ranks.astype("Int64")
    return result
