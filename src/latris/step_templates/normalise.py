"""Step template: scale a column to run from 0 to 1."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "normalise"
VERSION = 2

_Column = str  # a setting that names a column of the table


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


def normalise(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    into: str | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Scale ``column`` so its lowest value is 0 and its highest is 1: (x - min) / (max - min).

    Choices made: the result replaces the column unless ``into`` names a new one (writing over
    another existing column is refused unless ``overwrite=True``). The lowest and highest are of the
    values that aren't missing, and a missing value stays missing. A column whose values are all the
    same has no range: every value becomes 0. The column must hold numbers.

    Settings:

    - ``column`` (required): the column of numbers to scale to between 0 and 1.
    - ``into``: the name of the column the result goes in; the column itself is replaced when not given.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    numbers = _numbers(table, column).astype("float64")
    name = into or column
    _check_into(table, name, column, overwrite)
    low, high = numbers.min(), numbers.max()
    scaled = (numbers - low) / (high - low) if high != low else numbers.where(numbers.isna(), 0.0)
    result = table.copy()
    result[name] = scaled
    return result
