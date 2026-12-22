"""Step template: one column of 0 and 1 for each value of a column."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "one_hot"
VERSION = 2

_Column = str  # a setting that names a column of the table


def one_hot(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    prefix: str | None = None,
    keep_column: bool = False,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Replace ``column`` with one column per value it holds, 1 in the rows holding that value and 0
    elsewhere: ``<prefix>_<value>``, the prefix being the column's name when not given.

    Choices made: the new columns go at the end of the table, in sorted order of the values (sorted
    as text when the values are of mixed types). A row whose value is missing has 0 in every new
    column. ``column`` itself is removed unless ``keep_column=True``. A new column whose name already
    exists is refused unless ``overwrite=True``, which replaces it where it stands; two new columns
    with one name are always refused.

    Settings:

    - ``column`` (required): the column to replace with one column per value.
    - ``prefix``: what each new column's name starts with; the column's name when not given.
    - ``keep_column``: true to keep ``column`` beside the new columns.
    - ``overwrite``: true to write over a column that already has a new column's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    series = table[column]
    values = list(series.dropna().unique())
    try:
        values = sorted(values)
    except TypeError:
        values = sorted(values, key=str)
    stem = column if prefix is None else prefix
    names = [f"{stem}_{v}" for v in values]
    if not isinstance(keep_column, bool):
        raise ValueError(f"keep_column must be True or False, not {keep_column!r}.")
    kept = [c for c in table.columns if keep_column or c != column]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        raise ValueError(f"The new columns {repeated} would have one name. Give another prefix.")
    clashes = sorted({n for n in names if n in kept})
    if not isinstance(overwrite, bool):
        raise ValueError(f"overwrite must be True or False, not {overwrite!r}.")
    if clashes and not overwrite:
        raise ValueError(
            f"The new columns {clashes} would clash with columns that exist. "
            "Give another prefix, or pass overwrite=True."
        )
    result = table[kept].copy()
    for value, name in zip(values, names, strict=True):
        result[name] = (series == value).fillna(False).astype(int)
    return result
