"""Step template: number the values of a column."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "label_encode"
VERSION = 2

_Column = str  # a setting that names a column of the table


def label_encode(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    order: list | None = None,
    into: str | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Replace each value of ``column`` with a whole number standing for it: 0 for the first value,
    1 for the next, and so on.

    Choices made: the values are numbered in the order ``order`` lists them, or else in sorted order
    (values of mixed types are refused then: give ``order``). A value not in ``order`` is refused. A
    missing value stays missing (it is not given -1). The result replaces the column unless
    ``into`` names a new one (writing over another existing column is refused unless
    ``overwrite=True``).

    Settings:

    - ``column`` (required): the column to encode.
    - ``order``: the values in the order to number them, as a list; sorted order when not given.
    - ``into``: the name of the column the result goes in; the column itself is replaced when not given.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    name = into or column
    if not isinstance(overwrite, bool):
        raise ValueError(f"overwrite must be True or False, not {overwrite!r}.")
    if name != column and name in table.columns and not overwrite:
        raise ValueError(f"A column named {name!r} exists. Give another name as into, or pass overwrite=True.")
    series = table[column]
    present = list(series.dropna().unique())
    if order is None:
        try:
            levels = sorted(present)
        except TypeError as exc:
            raise ValueError(f"{column!r} holds values of mixed types that can't be sorted. Give order.") from exc
    else:
        if isinstance(order, str) or not isinstance(order, list) or len(set(order)) != len(order):
            raise ValueError("order must be a list of the values, each once.")
        levels = list(order)
        missing = [v for v in present if v not in levels]
        if missing:
            raise ValueError(f"{column!r} holds values not in order: {missing[:5]}.")
    codes = {v: i for i, v in enumerate(levels)}
    result = table.copy()
    result[name] = series.map(lambda v: pd.NA if pd.isna(v) else codes[v]).astype("Int64")
    return result
