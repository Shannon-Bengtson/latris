"""Step template: drop columns."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "drop_columns"
VERSION = 1


def drop_columns(table: pd.DataFrame, *, columns: list[str] | None = None) -> pd.DataFrame:
    """Remove the named columns, keeping the others in their order.

    Choices made: a name that isn't a column is refused rather than ignored, and at least one column
    must be named.
    """
    if columns is None:
        raise ValueError("Give columns: a list of column names.")
    if isinstance(columns, str) or not columns:
        raise ValueError("Give columns: a list of the column names to drop.")
    unknown = [c for c in columns if c not in table.columns]
    if unknown:
        raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")
    return table.drop(columns=list(columns))
