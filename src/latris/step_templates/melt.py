"""Step template: turn columns into rows (wide to long)."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "melt"
VERSION = 2

_Column = str  # a setting that names a column of the table


def melt(
    table: pd.DataFrame,
    *,
    keep: list[_Column] | None = None,
    columns: list[_Column] | None = None,
    name_column: str = "variable",
    value_column: str = "value",
) -> pd.DataFrame:
    """Turn each of ``columns`` into rows: for every row of the table, one row per column, holding
    the ``keep`` columns, the column's name (in ``name_column``) and its value (in ``value_column``).

    Choices made: ``columns`` is every column not in ``keep`` when not given. The rows come in the
    table's row order, and within a row in the order of ``columns`` (pandas' ``melt`` gives all of
    one column first; this keeps each row's values together). Missing values are kept as rows. The
    rows are numbered from 0 (a reshaped table's rows aren't the input's). A ``name_column`` or
    ``value_column`` that is also a ``keep`` column is refused.

    Settings:

    - ``keep`` (required): the columns to keep on every row, as a list (it may be empty).
    - ``columns``: the columns to turn into rows; every column not in ``keep`` when not given.
    - ``name_column``: the name of the new column holding each value's old column name.
    - ``value_column``: the name of the new column holding the values.
    """
    if keep is None:
        raise ValueError("Give keep: a list of the columns to keep on every row (it may be empty).")
    if isinstance(keep, str) or not isinstance(keep, list):
        raise ValueError("keep must be a list of the columns to keep on every row (it may be empty).")
    melted = list(columns) if columns is not None else [c for c in table.columns if c not in keep]
    if isinstance(columns, str) or not melted:
        raise ValueError("columns must be a list of at least one column to turn into rows.")
    unknown = [c for c in [*keep, *melted] if c not in table.columns]
    if unknown:
        raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")
    both = [c for c in melted if c in keep]
    if both:
        raise ValueError(f"Columns {both} are in both keep and columns.")
    if name_column == value_column or name_column in keep or value_column in keep:
        raise ValueError("name_column and value_column must differ from each other and from the keep columns.")
    # No helper columns: the row each value came from is carried in the index, so a column of any
    # name (even "__row__") is kept as itself.
    frame = table[[*keep, *melted]].reset_index(drop=True)
    long = frame.melt(
        id_vars=keep, value_vars=melted, var_name=name_column, value_name=value_column, ignore_index=False
    )
    # pandas gives every row's value of the first column, then of the next; a stable sort on the
    # row keeps each row's values together in the order of ``columns``.
    return long.sort_index(kind="stable").reset_index(drop=True)
