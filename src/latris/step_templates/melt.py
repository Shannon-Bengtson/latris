"""Step template: turn columns into rows (wide to long)."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "melt"
VERSION = 1


def melt(
    table: pd.DataFrame,
    *,
    keep: list[str] | None = None,
    columns: list[str] | None = None,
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
    frame = table[[*keep, *melted]].reset_index(drop=True)
    frame["__row__"] = range(len(frame))
    long = frame.melt(id_vars=[*keep, "__row__"], value_vars=melted, var_name=name_column, value_name=value_column)
    long["__col__"] = long[name_column].map({c: i for i, c in enumerate(melted)})
    long = long.sort_values(["__row__", "__col__"], kind="stable")
    return long.drop(columns=["__row__", "__col__"]).reset_index(drop=True)
