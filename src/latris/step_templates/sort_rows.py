"""Step template: put the rows in order."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "sort_rows"
VERSION = 2

Column = str  # a setting that names a column of the table


def sort_rows(
    table: pd.DataFrame,
    *,
    by: Column | list[Column] | None = None,
    descending: bool | list[bool] = False,
    missing: Literal["first", "last"] = "last",
) -> pd.DataFrame:
    """Put the rows in order of ``by`` (one column, or several, the first deciding first).

    ``descending`` is one flag for every column, or one per column. Choices made:

    - Rows that tie keep the order they had (a stable sort), so sorting twice gives the same table.
    - Missing values go last unless ``missing="first"``.
    - Each row keeps its index, so the index shows where it was.

    Settings:

    - ``by`` (required): the column to sort by, or several, the first deciding first.
    - ``descending``: true to sort from the highest value down; one true or false for every column, or a list of
      one per column.
    - ``missing``: where the rows with no value go.
    """
    if by is None:
        raise ValueError("Give by: the column (or list of columns) to use.")
    columns = [by] if isinstance(by, str) else list(by)
    if not columns:
        raise ValueError("Give by: the column to sort by, or a list of them.")
    unknown = [c for c in columns if c not in table.columns]
    if unknown:
        raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")
    if missing not in ("first", "last"):
        raise ValueError(f"missing must be 'first' or 'last', not {missing!r}.")
    if isinstance(descending, bool):
        ascending: bool | list[bool] = not descending
    elif (
        isinstance(descending, list)
        and len(descending) == len(columns)
        and all(isinstance(d, bool) for d in descending)
    ):
        ascending = [not d for d in descending]
    else:
        raise ValueError("descending must be true or false, or a list of one true or false per column in by.")
    try:
        ordered = table.sort_values(by=columns, ascending=ascending, kind="stable", na_position=missing)
    except TypeError as exc:
        raise ValueError(f"The values of {columns} can't be put in order: {exc}") from exc
    return ordered
