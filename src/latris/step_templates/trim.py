"""Step template: trim spaces from the ends of text values."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "trim"
VERSION = 2

_Column = str  # a setting that names a column of the table


def trim(
    table: pd.DataFrame,
    *,
    columns: list[_Column] | None = None,
) -> pd.DataFrame:
    """Remove spaces, tabs and line breaks from the start and end of each text value in ``columns``.

    Choices made: only text values change; a number, a date or a missing value is left as it is (it
    is never turned into text). Spaces inside a value are kept.

    Settings:

    - ``columns`` (required): the columns to trim, as a list.
    """
    if columns is None:
        raise ValueError("Give columns: a list of column names.")
    if isinstance(columns, str) or not columns:
        raise ValueError("Give columns: a list of the column names to trim.")
    unknown = [c for c in columns if c not in table.columns]
    if unknown:
        raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")

    def strip(value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    result = table.copy()
    for column in columns:
        result[column] = table[column].map(strip)
    return result
