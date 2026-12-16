"""Step template: sort a column's values into bins."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd

TEMPLATE = "bin_values"
VERSION = 1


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


def _target(table: pd.DataFrame, target: str, column: str, overwrite: bool) -> None:
    """Refuse to write over a column other than the one read, unless asked to."""
    if target != column and target in table.columns and not overwrite:
        raise ValueError(f"A column named {target!r} exists. Choose another target, or pass overwrite=True.")


def bin_values(
    table: pd.DataFrame,
    *,
    column: str | None = None,
    bins: int | list[float] = 5,
    labels: list[str] | None = None,
    closed: Literal["right", "left"] = "right",
    target: str | None = None,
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
    - The new column is ``target``, ``<column>_bin`` when not given; writing over another existing
      column is refused unless ``overwrite=True``. The column must hold numbers.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if closed not in ("right", "left"):
        raise ValueError(f"closed must be 'right' or 'left', not {closed!r}.")
    numbers = _numbers(table, column).astype("float64")
    name = target or f"{column}_bin"
    _target(table, name, column, overwrite)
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
        edges = np.linspace(low, high, bins + 1)
    else:
        if len(bins) < 2 or any(isinstance(e, bool) or not isinstance(e, (int, float)) for e in bins):
            raise ValueError("Give at least two edges, as numbers.")
        edges = np.asarray(bins, dtype="float64")
        if (np.diff(edges) <= 0).any():
            raise ValueError("The edges must rise, each above the one before.")
        outside = (numbers < edges[0]) | (numbers > edges[-1])
        if outside.any():
            values = list(numbers[outside].head(5))
            raise ValueError(f"Values of {column!r} fall outside the edges: {values}. Widen the edges.")
    count = len(edges) - 1
    if labels is not None and (not isinstance(labels, list) or len(labels) != count):
        raise ValueError(f"Give one label per bin: {count} of them.")
    values = numbers.to_numpy()
    if closed == "right":
        index = np.searchsorted(edges, values, side="left") - 1
    else:
        index = np.searchsorted(edges, values, side="right") - 1
    index = np.clip(index, 0, count - 1)
    numbered = pd.Series(index, index=numbers.index).where(numbers.notna()).astype("Int64")
    result = table.copy()
    if labels is None:
        result[name] = numbered
    else:
        result[name] = numbered.map(lambda i: pd.NA if pd.isna(i) else labels[int(i)]).astype(object)
    return result
