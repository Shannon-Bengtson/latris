"""Step template: fill a column's missing values with one value."""

from __future__ import annotations

import numbers

import pandas as pd

TEMPLATE = "fill_value"
VERSION = 2

_Column = str  # a setting that names a column of the table


def _missing(value: object) -> bool:
    """Whether *value* is a missing one: ``None``, NaN, ``pd.NA`` or ``pd.NaT``."""
    return value is None or (pd.api.types.is_scalar(value) and bool(pd.isna(value)))


def _fits(series: pd.Series, value: object) -> bool:
    """Whether *value* can go in *series* without changing its type (missing fits anything)."""
    if _missing(value):
        return True
    dtype = series.dtype
    # pandas' own tests of a single value, so that NumPy's numbers and true/false count as Python's do.
    whole, decimal = pd.api.types.is_integer(value), pd.api.types.is_float(value)
    if pd.api.types.is_bool_dtype(dtype):
        return pd.api.types.is_bool(value)
    if pd.api.types.is_integer_dtype(dtype):
        return whole or (decimal and isinstance(value, numbers.Real) and float(value).is_integer())
    if pd.api.types.is_float_dtype(dtype):
        return whole or decimal
    if pd.api.types.is_datetime64_any_dtype(dtype):
        if whole or decimal or pd.api.types.is_bool(value):
            return False
        try:
            pd.Timestamp(value)
        except (ValueError, TypeError):
            return False
        return True
    if isinstance(dtype, pd.CategoricalDtype):
        return value in list(dtype.categories)
    present = series.dropna()
    if len(present) and all(isinstance(v, str) for v in present):
        return isinstance(value, str)
    return True


def fill_value(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    value: object = None,
) -> pd.DataFrame:
    """Put ``value`` in every cell of ``column`` that is missing, and leave the other cells alone.

    Choices made:

    - Missing means an empty cell or NaN (pandas' ``isna``); an empty text "" is a value and isn't
      filled.
    - ``value`` must fit the column: a number for a number column (a whole number for a column of
      whole numbers), true or false for a true/false column, a date (or text that reads as one) for
      a date column, one of the categories for a category column, text for a column of text.
      Anything else is refused rather than changing the column's type; so is a missing value,
      which would fill nothing.
    - Filling from neighbouring rows (forward or back) depends on the rows' order and is
      ``fill_missing``; this fills with one value, so row order doesn't matter.
    - The rows, their order and their index are unchanged.

    Settings:

    - ``column`` (required): the column whose missing cells to fill.
    - ``value`` (required): what to put in the missing cells; it must fit the column's type.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to fill.")
    if _missing(value):
        raise ValueError("Give value: what to put in the missing cells.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    series = table[column]
    if not _fits(series, value):
        raise ValueError(f"{value!r} doesn't fit {column!r}, a column of {series.dtype}. Give a value of its type.")
    if pd.api.types.is_datetime64_any_dtype(series.dtype):
        value = pd.Timestamp(value)
    result = table.copy()
    try:
        result[column] = series.fillna(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{value!r} doesn't fit {column!r}, a column of {series.dtype}: {exc}") from exc
    return result
