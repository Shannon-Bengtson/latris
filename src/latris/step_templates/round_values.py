"""Step template: round a column's values."""

from __future__ import annotations

import math
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

import pandas as pd

TEMPLATE = "round_values"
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


def round_values(
    table: pd.DataFrame,
    *,
    column: str | None = None,
    decimals: int = 2,
    halves: Literal["even", "away"] = "even",
    target: str | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Round each value of ``column`` to ``decimals`` places (a negative number rounds to tens,
    hundreds and so on).

    Choices made:

    - A value exactly half-way is rounded to the even digit (``halves="even"``, the default, as
      Python and NumPy do: 0.125 → 0.12, 2.5 → 2) or away from zero (``halves="away"``: 0.125 →
      0.13, 2.5 → 3, -2.5 → -3).
    - The value rounded is the number as Python writes it (``repr``), not its binary approximation,
      so 2.675 is half-way and rounds to 2.68 under "even" (NumPy's own rounding gives 2.67).
    - The result is a decimal column; a missing value stays missing, and infinity stays infinity.
    - The result replaces the column unless ``target`` names a new one (writing over another
      existing column is refused unless ``overwrite=True``). The column must hold numbers.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if isinstance(decimals, bool) or not isinstance(decimals, int):
        raise ValueError("decimals must be a whole number.")
    if halves not in ("even", "away"):
        raise ValueError(f"halves must be 'even' or 'away', not {halves!r}.")
    numbers = _numbers(table, column).astype("float64")
    name = target or column
    _target(table, name, column, overwrite)
    step = Decimal(1).scaleb(-decimals)
    mode = ROUND_HALF_EVEN if halves == "even" else ROUND_HALF_UP

    def one(value: float) -> float:
        if math.isnan(value) or math.isinf(value):
            return value
        try:
            return float(Decimal(repr(value)).quantize(step, rounding=mode))
        except InvalidOperation:  # pragma: no cover - a value too large for the places asked
            return value

    result = table.copy()
    result[name] = numbers.map(one)
    return result
