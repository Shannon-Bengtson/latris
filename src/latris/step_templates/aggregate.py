"""Step template: a statistic of a column within each group."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "aggregate"
VERSION = 1


def _numbers(table: pd.DataFrame, column: str) -> pd.Series:
    """The column as numbers; refused if it isn't a column or holds a value that isn't a number."""
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    series = table[column]
    if pd.api.types.is_bool_dtype(series):
        raise ValueError(f"{column!r} holds true and false values, not numbers.")
    numbers = pd.to_numeric(series, errors="coerce")
    bad = series.notna() & numbers.isna()
    if bad.any():
        values = list(series[bad].head(5))
        raise ValueError(f"{column!r} holds values that aren't numbers: {values}. Fix or cast them first.")
    return numbers


_FUNCS = ("mean", "sum", "min", "max", "median", "count", "std", "var")


def aggregate(
    table: pd.DataFrame,
    *,
    by: str | list[str] | None = None,
    column: str | None = None,
    func: Literal["mean", "sum", "min", "max", "median", "count", "std", "var"] = "mean",
    shape: Literal["rows", "groups"] = "rows",
    ddof: int = 1,
    target: str | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Work out ``func`` of ``column`` within each group of rows sharing the values of ``by``.

    ``shape="rows"`` (the default) adds the group's result to every row of the group, keeping every
    row; ``shape="groups"`` returns one row per group: the ``by`` columns and the result, the groups
    in sorted order. Choices made:

    - The statistic is of the values that aren't missing: ``count`` counts them, and a group with
      none has a missing ``mean``, ``sum`` (not 0), ``min`` and so on.
    - ``std`` and ``var`` divide by n - ``ddof``; ``ddof=1`` (the default) is the sample one.
    - A row whose group is missing (a missing value in ``by``) belongs to no group: its result is
      missing under "rows", and it is left out under "groups".
    - ``column`` must hold numbers, except for ``count``.
    - The result's column is ``target``, ``<column>_<func>_by_<by>`` (by joined with _) under "rows"
      and ``<column>_<func>`` under "groups" when not given; under "rows", writing over an existing
      column is refused unless ``overwrite=True``.
    """
    if by is None:
        raise ValueError("Give by: the column (or list of columns) to use.")
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    keys = [by] if isinstance(by, str) else list(by)
    unknown = [c for c in keys if c not in table.columns]
    if not keys or unknown:
        raise ValueError(f"by must name columns of the table; not columns: {unknown}.")
    if func not in _FUNCS:
        raise ValueError(f"func must be one of {list(_FUNCS)}, not {func!r}.")
    if shape not in ("rows", "groups"):
        raise ValueError(f"shape must be 'rows' or 'groups', not {shape!r}.")
    if isinstance(ddof, bool) or not isinstance(ddof, int) or ddof < 0:
        raise ValueError("ddof must be a whole number, 0 or more.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    values = table[column] if func == "count" else _numbers(table, column).astype("float64")
    frame = table[keys].copy()
    frame["__value__"] = values
    grouped = frame.groupby(keys, dropna=True, sort=True)["__value__"]
    if func in ("std", "var"):
        stat = getattr(grouped, func)(ddof=ddof)
    elif func in ("sum",):
        stat = grouped.sum(min_count=1)
    else:
        stat = getattr(grouped, func)()
    if shape == "groups":
        name = target or f"{column}_{func}"
        if name in keys:
            raise ValueError(f"target {name!r} is one of the by columns. Choose another.")
        return stat.rename(name).reset_index()
    name = target or f"{column}_{func}_by_{'_'.join(keys)}"
    if name in table.columns and not overwrite:
        raise ValueError(f"A column named {name!r} exists. Choose another target, or pass overwrite=True.")
    looked_up = frame[keys].merge(stat.rename("__stat__").reset_index(), on=keys, how="left")["__stat__"]
    result = table.copy()
    result[name] = looked_up.to_numpy()
    return result
