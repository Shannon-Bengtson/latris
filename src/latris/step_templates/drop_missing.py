"""Step template: drop rows with missing values."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "drop_missing"
VERSION = 1


def drop_missing(
    table: pd.DataFrame, *, columns: list[str] | None = None, how: Literal["any", "all"] = "any"
) -> pd.DataFrame:
    """Remove the rows that have missing values, keeping the others in their order.

    ``columns`` limits which columns are looked at (all of them when not given). ``how="any"`` (the
    default) drops a row missing a value in any of those columns; ``how="all"`` only a row missing
    every one. Choices made: a missing value is an empty cell or NaN (pandas' ``isna``); an empty
    text value "" is a value, not missing. The rows kept are numbered from 0 again.
    """
    if how not in ("any", "all"):
        raise ValueError(f"how must be 'any' or 'all', not {how!r}.")
    if columns is not None:
        if isinstance(columns, str) or not columns:
            raise ValueError("Give columns as a list of column names, or leave it out to look at all of them.")
        unknown = [c for c in columns if c not in table.columns]
        if unknown:
            raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")
    return table.dropna(subset=list(columns) if columns else None, how=how).reset_index(drop=True)
