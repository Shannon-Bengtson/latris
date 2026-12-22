"""Step template: sort a column's values into bins."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "bin_values"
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


def bin_values(
    table: pd.DataFrame,
    *,
    column: Column | None = None,
    bins: int | list[float] = 5,
    labels: list[str] | None = None,
    closed: Literal["right", "left"] = "right",
    into: str | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Add a column saying which bin each value of ``column`` falls in.

    ``bins`` is a number of bins of equal width from the lowest value to the highest, or a list of
    the edges (rising), n + 1 edges for n bins. Choices made:

    - ``closed="right"`` (the default): a bin holds the values above its lower edge up to and
      including its upper edge, and the first bin also holds its lower edge. ``closed="left"``: from
      and including its lower edge up to its upper, and the last bin also holds its upper edge. So
      every value from the first edge to the last falls in exactly one bin.
    - Equal-width bins run exactly from the lowest value to the highest (pandas' ``cut`` widens the
      range by 0.1%; this doesn't). A column whose values are all the same can't be split that way
      and is refused; give edges.
    - With edges given, a value outside them is refused rather than left out silently.
    - The bin is named by ``labels`` (one per bin) or else numbered from 0. A missing value stays
      missing.
    - The new column is ``into``, ``<column>_bin`` when not given; writing over another existing
      column is refused unless ``overwrite=True``. The column must hold numbers.

    Settings:

    - ``column`` (required): the column of numbers to put in bins.
    - ``bins``: a number of bins of equal width, or a list of the bins' edges, rising.
    - ``labels``: a name for each bin, as a list; the bins are numbered from 0 when not given.
    - ``closed``: which edge a bin includes: its upper one (``right``) or its lower one (``left``).
    - ``into``: the name of the column the result goes in; ``<column>_bin`` when not given.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if closed not in ("right", "left"):
        raise ValueError(f"closed must be 'right' or 'left', not {closed!r}.")
    numbers = _numbers(table, column).astype("float64")
    name = into or f"{column}_bin"
    _check_into(table, name, column, overwrite)
    if isinstance(bins, bool) or not isinstance(bins, (int, list)):
        raise ValueError("bins must be a number of bins, or a list of edges.")
    if isinstance(bins, int):
        if bins < 1:
            raise ValueError("bins must be at least 1.")
        low, high = numbers.min(), numbers.max()
        if pd.isna(low):
            raise ValueError(f"{column!r} has no values to bin.")
        if low == high:
            raise ValueError(f"Every value of {column!r} is {low}: equal-width bins need a range. Give edges.")
        edges = pd.Series([low + (high - low) * i / bins for i in range(bins)] + [high], dtype="float64")
    else:
        if len(bins) < 2 or any(isinstance(e, bool) or not isinstance(e, (int, float)) for e in bins):
            raise ValueError("Give at least two edges, as numbers.")
        edges = pd.Series(bins, dtype="float64")
        if (edges.diff().iloc[1:] <= 0).any():
            raise ValueError("The edges must rise, each above the one before.")
        outside = (numbers < edges.iloc[0]) | (numbers > edges.iloc[-1])
        if outside.any():
            values = list(numbers[outside].head(5))
            raise ValueError(f"Values of {column!r} fall outside the edges: {values}. Widen the edges.")
    count = len(edges) - 1
    if labels is not None and (not isinstance(labels, list) or len(labels) != count):
        raise ValueError(f"Give one label per bin: {count} of them.")
    values = numbers.to_numpy()
    side = "left" if closed == "right" else "right"
    found = pd.Series(edges.searchsorted(values, side=side) - 1, index=numbers.index).clip(0, count - 1)
    numbered = found.where(numbers.notna()).astype("Int64")
    result = table.copy()
    if labels is None:
        result[name] = numbered
    else:
        result[name] = numbered.map(lambda i: pd.NA if pd.isna(i) else labels[int(i)]).astype(object)
    return result
