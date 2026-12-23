"""Step template: add rows by hand."""

from __future__ import annotations

import numbers

import pandas as pd

TEMPLATE = "add_rows"
VERSION = 2

_Column = str  # a setting that names a column of the table


def _key_columns(table: pd.DataFrame, key: str | list[str]) -> list[str]:
    columns = [key] if isinstance(key, str) else list(key)
    unknown = [c for c in columns if c not in table.columns]
    if not columns or unknown:
        raise ValueError(f"key must name the column (or columns) that tell rows apart; not columns: {unknown}.")
    return columns


def _key_values(columns: list[str], value: object) -> list[object]:
    values = list(value) if isinstance(value, (list, tuple)) else [value]
    if len(values) != len(columns):
        raise ValueError(f"A key here is {len(columns)} value(s), one for each of {columns}; got {value!r}.")
    if any(v is None or (not isinstance(v, str) and pd.isna(v)) for v in values):
        raise ValueError(f"A key can't be missing: {value!r}.")
    return values


def _matches(table: pd.DataFrame, columns: list[str], value: object) -> list[int]:
    """The positions of the rows whose key is *value*."""
    values = _key_values(columns, value)
    mask = pd.Series(True, index=table.index)
    for column, wanted in zip(columns, values, strict=True):
        mask &= table[column].map(lambda v, w=wanted: _same(v, w)).astype(bool)
    return [int(i) for i in mask.to_numpy().nonzero()[0]]


def _same(a: object, b: object) -> bool:
    if isinstance(a, str) != isinstance(b, str):
        return False
    try:
        return bool(a == b)
    except (TypeError, ValueError):
        return False


def _missing(value: object) -> bool:
    """Whether *value* is a missing one: ``None``, NaN, ``pd.NA`` or ``pd.NaT``."""
    return value is None or (pd.api.types.is_scalar(value) and bool(pd.isna(value)))


def _fits(series: pd.Series, value: object) -> bool:
    """Whether *value* can go in *series* without changing its type (missing fits anything)."""
    if _missing(value):
        return True
    dtype = series.dtype
    # pandas' own tests of a single value, so that NumPy's numbers and true/false count as Python's do.
    whole, decimal = pd.api.types.is_integer(value), pd.api.types.is_float(value)
    if pd.api.types.is_bool_dtype(dtype):
        return pd.api.types.is_bool(value)
    if pd.api.types.is_integer_dtype(dtype):
        return whole or (decimal and isinstance(value, numbers.Real) and float(value).is_integer())
    if pd.api.types.is_float_dtype(dtype):
        return whole or decimal
    if pd.api.types.is_datetime64_any_dtype(dtype):
        if whole or decimal or pd.api.types.is_bool(value):
            return False
        try:
            pd.Timestamp(value)
        except (ValueError, TypeError):
            return False
        return True
    if isinstance(dtype, pd.CategoricalDtype):
        return value in list(dtype.categories)
    present = series.dropna()
    if len(present) and all(isinstance(v, str) for v in present):
        return isinstance(value, str)
    return True


def _holding_missing(table: pd.DataFrame, column: object) -> pd.DataFrame:
    """*table* with *column* able to hold a missing value (whole numbers and true/false become nullable)."""
    dtype = table[column].dtype
    if pd.api.types.is_bool_dtype(dtype) and not isinstance(dtype, pd.BooleanDtype):
        table[column] = table[column].astype("boolean")
    elif pd.api.types.is_integer_dtype(dtype) and not isinstance(dtype, pd.Int64Dtype):
        table[column] = table[column].astype("Int64")
    return table


def _as_stored(series: pd.Series, value: object) -> object:
    if _missing(value):
        return pd.NA if not pd.api.types.is_float_dtype(series.dtype) else float("nan")
    if pd.api.types.is_datetime64_any_dtype(series.dtype):
        return pd.Timestamp(value)
    return value


def add_rows(
    table: pd.DataFrame,
    *,
    key: _Column | list[_Column] | None = None,
    rows: list[dict[str, object]] | None = None,
    rationale: str | None = None,
) -> pd.DataFrame:
    """Add ``rows`` at the end of the table, in the order given. Each row is a mapping of column name
    to value, and must give its ``key`` (the column, or list of columns, that tells rows apart).

    Choices made:

    - A row whose key is missing, matches a row already in the table, or repeats another new row's
      is refused, so every key still finds one row.
    - A column not given, or given a missing value (``None``, NaN, ``pd.NA`` or ``pd.NaT``), is
      missing in that row (a whole-number or true/false column then becomes one that can hold
      missing values). An unknown column is refused.
    - A value that doesn't fit its column's type is refused (the same test as ``set_cells``).
    - ``rationale``, a text that isn't empty, says why the rows were added; the recipe keeps it.
    - The rows already there keep their index. When it is whole numbers, the new rows continue it
      from its highest; otherwise the whole table is numbered from 0 again.

    Settings:

    - ``key`` (required): the column, or columns, that tell rows apart.
    - ``rows`` (required): the rows to add: a list of mappings of column name to value, each giving its key.
    - ``rationale`` (required): why the rows were added, as text; the recipe keeps it.
    """
    if key is None:
        raise ValueError("Give key: the column (or list of columns) that tells rows apart.")
    if rows is None:
        raise ValueError("Give rows: a list of mappings of column name to value.")
    if rationale is None:
        raise ValueError("Give rationale: why, as text.")
    columns = _key_columns(table, key)
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("Give a rationale for adding the rows.")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Give rows: a list of mappings of column name to value.")
    new_keys: list[list[object]] = []
    for n, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"Row {n} must be a mapping of column name to value.")
        unknown = [c for c in row if c not in table.columns]
        if unknown:
            raise ValueError(f"Row {n}: no column named {unknown}. The columns are {list(table.columns)}.")
        given = [c for c in columns if c in row]
        if len(given) != len(columns):
            raise ValueError(f"Row {n} must give its key: {columns}.")
        values = _key_values(columns, [row[c] for c in columns])
        if _matches(table, columns, values) or values in new_keys:
            raise ValueError(f"Row {n}: a row with the key {values} is already there.")
        new_keys.append(values)
        for column, value in row.items():
            if not _fits(table[column], value):
                raise ValueError(f"Row {n}: {value!r} doesn't fit {column!r}, a column of {table[column].dtype}.")
    if len(table) == 0 or pd.api.types.is_integer_dtype(table.index.dtype):
        result = table.copy()
        start = int(table.index.max()) + 1 if len(table) else 0
    else:
        result = table.reset_index(drop=True)
        start = len(table)
    added = pd.DataFrame(
        [{c: _as_stored(table[c], row.get(c)) for c in table.columns} for row in rows],
        columns=table.columns,
        index=range(start, start + len(rows)),
    )
    for column in table.columns:
        if added[column].isna().any():
            result = _holding_missing(result, column)
        added[column] = added[column].astype(result[column].dtype)
    result = pd.concat([result, added])
    return result
