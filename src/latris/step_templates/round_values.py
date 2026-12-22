"""Step template: round a column's values."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "round_values"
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


def _as_written(value: float) -> tuple[int, int, int]:
    """*value* as Python writes it: (sign, digits, exponent), with value = sign × digits × 10^exponent."""
    text = repr(value)
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("-")
    mantissa, _, power = text.partition("e")
    whole, _, fraction = mantissa.partition(".")
    return sign, int(whole + fraction), (int(power) if power else 0) - len(fraction)


def _round(value: float, decimals: int, halves: str) -> float:
    """*value* rounded to *decimals* places as it is written, halves to even or away from zero."""
    if value != value or value in (float("inf"), float("-inf")):  # missing, or infinite
        return value
    sign, digits, exponent = _as_written(value)
    cut = -decimals - exponent  # how many of the digits fall after the place kept
    if cut <= 0:
        return value
    kept, rest = divmod(digits, 10**cut)
    half = 5 * 10 ** (cut - 1)
    if rest > half or (rest == half and (halves == "away" or kept % 2 == 1)):
        kept += 1
    return sign * float(f"{kept}e{-decimals}")


def round_values(
    table: pd.DataFrame,
    *,
    column: Column | None = None,
    decimals: int = 2,
    halves: Literal["even", "away"] = "even",
    into: str | None = None,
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
    - The result replaces the column unless ``into`` names a new one (writing over another
      existing column is refused unless ``overwrite=True``). The column must hold numbers.

    Settings:

    - ``column`` (required): the column of numbers to round.
    - ``decimals``: how many decimal places to keep; a negative number rounds to tens, hundreds and so on.
    - ``halves``: where a value exactly half-way goes: to the ``even`` digit, or ``away`` from zero.
    - ``into``: the name of the column the result goes in; the column itself is replaced when not given.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if isinstance(decimals, bool) or not isinstance(decimals, int):
        raise ValueError("decimals must be a whole number.")
    if halves not in ("even", "away"):
        raise ValueError(f"halves must be 'even' or 'away', not {halves!r}.")
    numbers = _numbers(table, column).astype("float64")
    name = into or column
    _check_into(table, name, column, overwrite)
    result = table.copy()
    result[name] = numbers.map(lambda v: _round(v, decimals, halves))
    return result
