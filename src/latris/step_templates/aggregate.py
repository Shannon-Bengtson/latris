"""Step template: a statistic of a column within each group."""

from __future__ import annotations

import typing

import pandas as pd

TEMPLATE = "aggregate"
VERSION = 2

_Column = str  # a setting that names a column of the table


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


_STATISTICS = ("mean", "sum", "min", "max", "median", "count", "std", "var")


def aggregate(
    table: pd.DataFrame,
    *,
    by: _Column | list[_Column] | None = None,
    column: _Column | None = None,
    statistic: typing.Literal["mean", "sum", "min", "max", "median", "count", "std", "var"] = "mean",
    shape: typing.Literal["rows", "groups"] = "rows",
    ddof: int = 1,
    into: str | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Work out ``statistic`` of ``column`` within each group of rows sharing the values of ``by``.

    ``shape="rows"`` (the default) adds the group's result to every row of the group, keeping every
    row; ``shape="groups"`` returns one row per group: the ``by`` columns and the result, the groups
    in sorted order. Choices made:

    - The statistic is of the values that aren't missing: ``count`` counts them, and a group with
      none has a missing ``mean``, ``sum`` (not 0), ``min`` and so on.
    - ``std`` and ``var`` divide by n - ``ddof``; ``ddof=1`` (the default) is the sample one.
    - A row whose group is missing (a missing value in ``by``) belongs to no group: its result is
      missing under "rows", and it is left out under "groups".
    - ``column`` must hold numbers, except for ``count``.
    - The result's column is ``into``, ``<column>_<statistic>_by_<by>`` (by joined with _) under "rows"
      and ``<column>_<statistic>`` under "groups" when not given; under "rows", writing over an existing
      column is refused unless ``overwrite=True``.

    Settings:

    - ``by`` (required): the column, or columns, whose values name each group.
    - ``column`` (required): the column to summarise.
    - ``statistic``: the summary to work out for each group.
    - ``shape``: ``rows`` adds the group's result to every row; ``groups`` returns one row per group.
    - ``ddof``: ``std`` and ``var`` divide by n minus this: 1 for a sample, 0 for a population.
    - ``into``: the name of the column the result goes in; a name made from the column, the statistic and the
      groups when not given.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    if by is None:
        raise ValueError("Give by: the column (or list of columns) to use.")
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    keys = [by] if isinstance(by, str) else list(by)
    unknown = [c for c in keys if c not in table.columns]
    if not keys or unknown:
        raise ValueError(f"by must name columns of the table; not columns: {unknown}.")
    if statistic not in _STATISTICS:
        raise ValueError(f"statistic must be one of {list(_STATISTICS)}, not {statistic!r}.")
    if not isinstance(overwrite, bool):
        raise ValueError(f"overwrite must be True or False, not {overwrite!r}.")
    if shape not in ("rows", "groups"):
        raise ValueError(f"shape must be 'rows' or 'groups', not {shape!r}.")
    if isinstance(ddof, bool) or not isinstance(ddof, int) or ddof < 0:
        raise ValueError("ddof must be a whole number, 0 or more.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    values = table[column] if statistic == "count" else _numbers(table, column).astype("float64")
    # Grouped by the key columns themselves, with no helper column added to the table, so a column
    # of any name (even one a helper would have used) is grouped as itself.
    grouped = values.groupby([table[k] for k in keys], dropna=True, sort=True)
    if statistic in ("std", "var"):
        stat = getattr(grouped, statistic)(ddof=ddof)
    elif statistic == "sum":
        stat = grouped.sum(min_count=1)
    else:
        stat = getattr(grouped, statistic)()
    if shape == "groups":
        name = into or f"{column}_{statistic}"
        if name in keys:
            raise ValueError(f"into {name!r} is one of the by columns. Give another name.")
        return stat.rename(name).reset_index()
    name = into or f"{column}_{statistic}_by_{'_'.join(keys)}"
    if name in table.columns and not overwrite:
        raise ValueError(f"A column named {name!r} exists. Give another name as into, or pass overwrite=True.")
    rows = pd.MultiIndex.from_frame(table[keys]) if len(keys) > 1 else pd.Index(table[keys[0]])
    result = table.copy()
    result[name] = stat.reindex(rows).to_numpy()
    return result
