"""Step template: remove columns."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "remove_columns"
VERSION = 2

_Column = str  # a setting that names a column of the table


def remove_columns(
    table: pd.DataFrame,
    *,
    columns: list[_Column] | None = None,
) -> pd.DataFrame:
    """Remove the named columns, keeping the others in their order.

    Choices made: a name that isn't a column is refused rather than ignored, so a typo can't leave a
    column in place unnoticed, and at least one column must be named. The rows, their order and their
    index are unchanged.

    Settings:

    - ``columns`` (required): the columns to remove, as a list.
    """
    if columns is None:
        raise ValueError("Give columns: a list of column names.")
    if isinstance(columns, str) or not columns:
        raise ValueError("Give columns: a list of the column names to remove.")
    unknown = [c for c in columns if c not in table.columns]
    if unknown:
        raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")
    return table.drop(columns=list(columns))
