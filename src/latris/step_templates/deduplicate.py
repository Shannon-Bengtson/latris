"""Step template: remove repeated rows."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "deduplicate"
VERSION = 1


def deduplicate(
    table: pd.DataFrame,
    *,
    columns: list[str] | None = None,
    keep: Literal["first", "last", "none"] = "first",
) -> pd.DataFrame:
    """Remove rows that repeat another row.

    Two rows repeat each other when they hold the same values in ``columns`` (every column when not
    given); two missing values count as the same. Choices made:

    - ``keep="first"`` (the default) keeps the first of each set of repeats in the table's order and
      removes the later ones; ``keep="last"`` keeps the last; ``keep="none"`` removes every row that
      has a repeat.
    - The rows kept stay in their order and are numbered from 0 again.
    """
    if keep not in ("first", "last", "none"):
        raise ValueError(f"keep must be 'first', 'last' or 'none', not {keep!r}.")
    if columns is not None:
        if isinstance(columns, str) or not columns:
            raise ValueError("Give columns as a list of column names, or leave it out to compare whole rows.")
        unknown = [c for c in columns if c not in table.columns]
        if unknown:
            raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")
    pandas_keep: Literal["first", "last", False] = False if keep == "none" else keep
    return table.drop_duplicates(subset=list(columns) if columns else None, keep=pandas_keep).reset_index(drop=True)
