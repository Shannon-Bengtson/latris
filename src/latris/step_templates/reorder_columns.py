"""Step template: put the columns in a given order."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "reorder_columns"
VERSION = 2

_Column = str  # a setting that names a column of the table


def reorder_columns(
    table: pd.DataFrame,
    *,
    columns: list[_Column] | None = None,
) -> pd.DataFrame:
    """Return the table with its columns in the order ``columns`` gives.

    Choices made: ``columns`` must name every column exactly once. A column left out is refused rather
    than removed (removing is ``remove_columns``), and a name that isn't a column, or named twice, is
    refused. The rows and their values are unchanged.

    Settings:

    - ``columns`` (required): every column's name, as a list in the order wanted.
    """
    if columns is None:
        raise ValueError("Give columns: a list of column names.")
    if isinstance(columns, str) or not columns:
        raise ValueError("Give columns: every column's name, in the order wanted.")
    unknown = [c for c in columns if c not in table.columns]
    twice = sorted({str(c) for c in columns if list(columns).count(c) > 1})
    left_out = [c for c in table.columns if c not in columns]
    if unknown or twice or left_out:
        problems = []
        if unknown:
            problems.append(f"not columns: {unknown}")
        if twice:
            problems.append(f"named twice: {twice}")
        if left_out:
            problems.append(f"left out: {left_out}")
        raise ValueError("Name every column exactly once (" + "; ".join(problems) + ").")
    return table[list(columns)].copy()
