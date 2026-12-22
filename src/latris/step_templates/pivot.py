"""Step template: turn rows into columns (long to wide)."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "pivot"
VERSION = 2

Column = str  # a setting that names a column of the table


_STATISTICS = ("mean", "sum", "min", "max", "first", "last", "count")


def pivot(
    table: pd.DataFrame,
    *,
    index: Column | list[Column] | None = None,
    columns: Column | None = None,
    values: Column | list[Column] | None = None,
    statistic: Literal["mean", "sum", "min", "max", "first", "last", "count"] | None = None,
) -> pd.DataFrame:
    """Turn rows into columns: one row per value of ``index``, and one column per value of
    ``columns`` holding ``values`` from the row that had it.

    Choices made:

    - Two rows with the same ``index`` and ``columns`` values are refused, unless ``statistic`` says
      how to combine them (pandas' ``pivot_table`` takes the mean without saying so, and today's
      engine took the first).
    - A combination no row had is missing.
    - With ``statistic``, missing values are left out of each cell's combination, and a cell whose
      values are all missing stays missing: ``sum`` of no values is missing, not 0 (a cell that sums
      to 0 had values that did), ``first`` and ``last`` are the first and last values present, and
      ``count`` counts the values present, so all missing counts 0.
    - The rows come in the order their ``index`` value first appears, and the new columns in the
      order their ``columns`` value first appears, rather than sorted.
    - A new column is named by its ``columns`` value, as text; with several ``values`` columns,
      ``<value>_<columns value>``. A name that clashes with an ``index`` column is refused.
    - A missing value in ``index`` or ``columns`` is refused: it names no row or column.

    Settings:

    - ``index`` (required): the column, or columns, whose values become the rows.
    - ``columns`` (required): the column whose values become the new columns.
    - ``values`` (required): the column, or columns, whose values fill the new columns.
    - ``statistic``: how to combine several rows that land in one cell; they are refused when not given.
    """
    if index is None:
        raise ValueError("Give index: the column (or columns) whose values become the rows.")
    if columns is None:
        raise ValueError("Give columns: the column whose values become the new columns.")
    if values is None:
        raise ValueError("Give values: the column (or columns) whose values fill the new columns.")
    keys = [index] if isinstance(index, str) else list(index)
    measured = [values] if isinstance(values, str) else list(values)
    unknown = [c for c in [*keys, columns, *measured] if c not in table.columns]
    if not keys or not measured or unknown:
        raise ValueError(f"index, columns and values must name columns; not columns: {unknown}.")
    if statistic is not None and statistic not in _STATISTICS:
        raise ValueError(f"statistic must be one of {list(_STATISTICS)}, or left out.")
    if table[[*keys, columns]].isna().any().any():
        raise ValueError(f"{[*keys, columns]} hold missing values; fill or remove those rows first.")
    repeated = table.duplicated(subset=[*keys, columns], keep=False)
    if repeated.any() and statistic is None:
        rows = [int(i) for i in repeated.to_numpy().nonzero()[0][:5]]
        raise ValueError(
            f"Rows {rows} share their index and columns values. Pass statistic to say how to combine them."
        )
    grouped = table.groupby([*keys, columns], sort=False, dropna=False)[measured]
    combined = grouped.sum(min_count=1) if statistic == "sum" else getattr(grouped, statistic or "first")()
    wide = combined.unstack(columns)
    row_order = table[keys].drop_duplicates()
    wide = wide.reindex(pd.MultiIndex.from_frame(row_order) if len(keys) > 1 else row_order[keys[0]])
    col_values = list(table[columns].drop_duplicates())
    names = []
    for measure in measured:
        for value in col_values:
            names.append(str(value) if len(measured) == 1 else f"{measure}_{value}")
    wide = wide.reindex(columns=pd.MultiIndex.from_product([measured, col_values]))
    clashes = sorted({n for n in names if n in keys or names.count(n) > 1})
    if clashes:
        raise ValueError(f"New columns {clashes} would clash with the index columns or each other.")
    wide.columns = names
    return wide.reset_index()
