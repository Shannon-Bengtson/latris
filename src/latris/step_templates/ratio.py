"""Step template: one column divided by another."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd

TEMPLATE = "ratio"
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


def ratio(
    table: pd.DataFrame,
    *,
    numerator: str | None = None,
    denominator: str | None = None,
    target: str | None = None,
    zero: Literal["refuse", "missing", "infinite"] = "refuse",
    overwrite: bool = False,
) -> pd.DataFrame:
    """Add a column holding ``numerator`` divided by ``denominator``, row by row.

    Choices made:

    - Division by zero is refused, naming the rows, unless ``zero`` says otherwise: ``"missing"``
      makes the result missing, ``"infinite"`` gives plus or minus infinity (and 0 / 0 missing), as
      floating point does.
    - A row missing either value has a missing result.
    - The new column is ``target``, ``<numerator>_over_<denominator>`` when not given; writing over
      an existing column is refused unless ``overwrite=True``. Both columns must hold numbers.
    """
    if numerator is None:
        raise ValueError("Give numerator: the column to divide.")
    if denominator is None:
        raise ValueError("Give denominator: the column to divide by.")
    if zero not in ("refuse", "missing", "infinite"):
        raise ValueError(f"zero must be 'refuse', 'missing' or 'infinite', not {zero!r}.")
    top = _numbers(table, numerator).astype("float64")
    bottom = _numbers(table, denominator).astype("float64")
    name = target or f"{numerator}_over_{denominator}"
    if name in table.columns and not overwrite:
        raise ValueError(f"A column named {name!r} exists. Choose another target, or pass overwrite=True.")
    by_zero = bottom == 0
    if by_zero.any() and zero == "refuse":
        rows = [int(i) for i in by_zero.to_numpy().nonzero()[0][:5]]
        raise ValueError(
            f"{denominator!r} is 0 in rows {rows}. Pass zero='missing' or zero='infinite' to say what those give."
        )
    with np.errstate(divide="ignore", invalid="ignore"):
        quotient = top / bottom
    quotient = quotient.where(~by_zero) if zero == "missing" else quotient.where(~(by_zero & (top == 0)))
    result = table.copy()
    result[name] = quotient
    return result
