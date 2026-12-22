"""Step template: keep a column's values within bounds."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "clip"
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


def clip(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    lower: float | None = None,
    upper: float | None = None,
) -> pd.DataFrame:
    """Raise every value of ``column`` below ``lower`` to ``lower``, and lower every value above ``upper``
    to ``upper``.

    Choices made: give either bound or both, as numbers; a lowest above the highest is refused. The
    column must hold numbers (a value that isn't one is refused, not made missing). A missing value
    stays missing. The column is replaced.

    Settings:

    - ``column`` (required): the column of numbers to keep within bounds.
    - ``lower``: the lowest value allowed; values below it are raised to it. Give this, ``upper`` or both.
    - ``upper``: the highest value allowed; values above it are lowered to it.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    for bound in (lower, upper):
        if bound is not None and (isinstance(bound, bool) or not isinstance(bound, (int, float))):
            raise ValueError("Give lower, upper or both, as numbers.")
    if lower is None and upper is None:
        raise ValueError("Give lower, upper or both, as numbers.")
    if lower is not None and upper is not None and lower > upper:
        raise ValueError(f"lower ({lower}) can't be above upper ({upper}).")
    numbers = _numbers(table, column)
    result = table.copy()
    result[column] = numbers.clip(lower=lower, upper=upper)
    return result
