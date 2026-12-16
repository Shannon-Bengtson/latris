"""Step template: trim spaces from the ends of text values."""

from __future__ import annotations

from typing import Any

import pandas as pd

TEMPLATE = "trim"
VERSION = 1


def trim(table: pd.DataFrame, *, columns: list[str] | None = None) -> pd.DataFrame:
    """Remove spaces, tabs and line breaks from the start and end of each text value in ``columns``.

    Choices made: only text values change; a number, a date or a missing value is left as it is (it
    is never turned into text). Spaces inside a value are kept.
    """
    if columns is None:
        raise ValueError("Give columns: a list of column names.")
    if isinstance(columns, str) or not columns:
        raise ValueError("Give columns: a list of the column names to trim.")
    unknown = [c for c in columns if c not in table.columns]
    if unknown:
        raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")

    def strip(value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    result = table.copy()
    for column in columns:
        result[column] = table[column].map(strip)
    return result
