"""Step template: fill a column's missing values with one value."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "fill_value"
VERSION = 1


def fill_value(table: pd.DataFrame, *, column: str | None = None, value: object = None) -> pd.DataFrame:
    """Put ``value`` in every cell of ``column`` that is missing, and leave the other cells alone.

    Choices made:

    - Missing means an empty cell or NaN (pandas' ``isna``); an empty text "" is a value and isn't
      filled.
    - ``value`` must fit the column: a number for a number column (a whole number for a column of
      whole numbers), true or false for a true/false column, text for a column of text. Anything
      else is refused rather than changing the column's type.
    - Filling from neighbouring rows (forward or back) depends on the rows' order and is
      ``fill_missing``; this fills with one value, so row order doesn't matter.
    - The rows, their order and their index are unchanged.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to fill.")
    if value is None:
        raise ValueError("Give value: what to put in the missing cells.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    series = table[column]
    dtype = series.dtype
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if pd.api.types.is_bool_dtype(dtype):
        fits = isinstance(value, bool)
    elif pd.api.types.is_integer_dtype(dtype):
        fits = isinstance(value, int) and not isinstance(value, bool) or isinstance(value, float) and value.is_integer()
    elif pd.api.types.is_numeric_dtype(dtype):
        fits = is_number
    else:
        present = series.dropna()
        fits = not (len(present) and all(isinstance(v, str) for v in present)) or isinstance(value, str)
    if not fits:
        raise ValueError(f"{value!r} doesn't fit {column!r}, a column of {dtype}. Give a value of its type.")
    result = table.copy()
    result[column] = series.fillna(value)
    return result
