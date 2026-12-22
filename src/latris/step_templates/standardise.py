"""Step template: a column's z-scores."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "standardise"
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


def standardise(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    ddof: int = 1,
    into: str | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Replace each value of ``column`` with its z-score: (x - mean) / standard deviation.

    Choices made:

    - The standard deviation divides by n - ``ddof``; ``ddof=1`` (the default) is the sample
      standard deviation, ``ddof=0`` the population one.
    - The mean and standard deviation are of the values that aren't missing; a missing value stays
      missing.
    - A column with no spread (every value the same), or too few values to measure one (n ≤
      ``ddof``), is refused: its z-scores don't exist.
    - The result replaces the column unless ``into`` names a new one (writing over another
      existing column is refused unless ``overwrite=True``). The column must hold numbers.

    Settings:

    - ``column`` (required): the column of numbers to turn into z-scores.
    - ``ddof``: the standard deviation divides by n minus this: 1 for a sample, 0 for a population.
    - ``into``: the name of the column the result goes in; the column itself is replaced when not given.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if isinstance(ddof, bool) or not isinstance(ddof, int) or ddof < 0:
        raise ValueError("ddof must be a whole number, 0 or more.")
    numbers = _numbers(table, column).astype("float64")
    name = into or column
    _check_into(table, name, column, overwrite)
    sd = numbers.std(ddof=ddof)
    if pd.isna(sd) or sd == 0:
        raise ValueError(f"{column!r} has no spread to standardise by (its standard deviation is {sd}).")
    result = table.copy()
    result[name] = (numbers - numbers.mean()) / sd
    return result
