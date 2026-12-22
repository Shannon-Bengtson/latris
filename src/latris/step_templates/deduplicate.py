"""Step template: remove repeated rows."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "deduplicate"
VERSION = 2

Column = str  # a setting that names a column of the table


def deduplicate(
    table: pd.DataFrame,
    *,
    columns: list[Column] | None = None,
    keep: Literal["first", "last", "none"] = "first",
) -> pd.DataFrame:
    """Remove rows that repeat another row.

    Two rows repeat each other when they hold the same values in ``columns`` (every column when not
    given); two missing values count as the same. Choices made:

    - ``keep="first"`` (the default) keeps the first of each set of repeats in the table's order and
      removes the later ones; ``keep="last"`` keeps the last; ``keep="none"`` removes every row that
      has a repeat.
    - The rows kept stay in their order, with their index.

    Settings:

    - ``columns``: the columns two rows must agree in to repeat each other; every column when not given.
    - ``keep``: which of a set of repeats to keep: the ``first``, the ``last``, or ``none`` of them.
    """
    if keep not in ("first", "last", "none"):
        raise ValueError(f"keep must be 'first', 'last' or 'none', not {keep!r}.")
    if columns is not None:
        if isinstance(columns, str) or not columns:
            raise ValueError("Give columns as a list of column names, or leave it out to compare whole rows.")
        unknown = [c for c in columns if c not in table.columns]
        if unknown:
            raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")
    subset = list(columns) if columns else None
    if keep == "none":
        return table.drop_duplicates(subset=subset, keep=False)
    return table.drop_duplicates(subset=subset, keep="first" if keep == "first" else "last")
