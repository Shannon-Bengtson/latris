"""Step template: change text to lower or upper case."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "change_case"
VERSION = 2

Column = str  # a setting that names a column of the table


def change_case(
    table: pd.DataFrame,
    *,
    column: Column | None = None,
    case: Literal["lower", "upper"] | None = None,
) -> pd.DataFrame:
    """Write each text value of ``column`` in lower or upper case.

    Choices made: only text values change; a number, a date or a missing value is left as it is (it
    is never turned into text). Case follows Python's ``str.lower`` and ``str.upper``, so "ß" in
    upper case is "SS".

    Settings:

    - ``column`` (required): the column of text to change.
    - ``case`` (required): the case to write each text value in.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if case is None:
        raise ValueError("Give case: 'lower' or 'upper'.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    if case not in ("lower", "upper"):
        raise ValueError(f"case must be 'lower' or 'upper', not {case!r}.")

    def change(value: object) -> object:
        if not isinstance(value, str):
            return value
        return value.lower() if case == "lower" else value.upper()

    result = table.copy()
    result[column] = table[column].map(change)
    return result
