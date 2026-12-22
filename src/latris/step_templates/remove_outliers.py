"""Step template: remove rows whose value is an outlier."""

from __future__ import annotations

import typing

import pandas as pd

TEMPLATE = "remove_outliers"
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


_QUANTILE_METHODS = ("linear", "lower", "higher", "midpoint", "nearest")


def remove_outliers(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    method: typing.Literal["iqr", "zscore"] = "iqr",
    factor: float = 1.5,
    quantile_method: typing.Literal["linear", "lower", "higher", "midpoint", "nearest"] = "linear",
    threshold: float = 3.0,
    ddof: int = 1,
) -> pd.DataFrame:
    """Remove the rows whose ``column`` is an outlier, keeping the others in their order.

    Two ways to say what an outlier is:

    - ``method="iqr"`` (the default): below Q1 - factor × IQR or above Q3 + factor × IQR, where Q1
      and Q3 are the 25th and 75th percentiles of the column's values and IQR = Q3 - Q1. ``factor``
      is 1.5 by default (Tukey's fences). A value on a fence is kept. The percentiles are worked out
      by ``quantile_method``, which is how a percentile falling between two values is read (pandas'
      ``interpolation``): ``linear`` (the default; Hyndman and Fan's type 7, as in R and NumPy),
      ``lower``, ``higher``, ``midpoint`` or ``nearest``.
    - ``method="zscore"``: further than ``threshold`` (3 by default) standard deviations from the
      mean. The standard deviation divides by n - ``ddof``; ``ddof=1``, the default, is the sample
      standard deviation. A column with no spread, or too few values to measure one, has no outliers.

    Choices made: the mean, percentiles and standard deviation are of the values that aren't
    missing; a row whose value is missing is kept. The column must hold numbers. The rows kept stay
    in their order, with their index.

    Settings:

    - ``column`` (required): the column of numbers to look for outliers in.
    - ``method``: what an outlier is: beyond the quartile fences (``iqr``), or far from the mean in standard
      deviations (``zscore``).
    - ``factor``: for ``iqr``: how many interquartile ranges beyond a quartile the fence stands.
    - ``quantile_method``: for ``iqr``: how a percentile falling between two values is read.
    - ``threshold``: for ``zscore``: how many standard deviations from the mean an outlier is.
    - ``ddof``: for ``zscore``: the standard deviation divides by n minus this: 1 for a sample, 0 for a
      population.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if method not in ("iqr", "zscore"):
        raise ValueError(f"method must be 'iqr' or 'zscore', not {method!r}.")
    if quantile_method not in _QUANTILE_METHODS:
        raise ValueError(f"quantile_method must be one of {list(_QUANTILE_METHODS)}, not {quantile_method!r}.")
    if isinstance(factor, bool) or not isinstance(factor, (int, float)) or factor < 0:
        raise ValueError("factor must be a number, 0 or more.")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or threshold < 0:
        raise ValueError("threshold must be a number, 0 or more.")
    if isinstance(ddof, bool) or not isinstance(ddof, int) or ddof < 0:
        raise ValueError("ddof must be a whole number, 0 or more.")
    numbers = _numbers(table, column).astype("float64")
    if method == "iqr":
        q1 = numbers.quantile(0.25, interpolation=quantile_method)
        q3 = numbers.quantile(0.75, interpolation=quantile_method)
        spread = q3 - q1
        outlier = (numbers < q1 - factor * spread) | (numbers > q3 + factor * spread)
    else:
        sd = numbers.std(ddof=ddof)
        if pd.isna(sd) or sd == 0:
            outlier = pd.Series(False, index=numbers.index)
        else:
            outlier = ((numbers - numbers.mean()) / sd).abs() > threshold
    return table[~outlier.fillna(False).astype(bool)].copy()
