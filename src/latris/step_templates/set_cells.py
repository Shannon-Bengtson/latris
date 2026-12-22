"""Step template: change cells by hand, each found by its row's key."""

from __future__ import annotations

import numbers

import pandas as pd

TEMPLATE = "set_cells"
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


_REQUIRED = {"key", "column", "value"}


def set_cells(
    table: pd.DataFrame,
    *,
    key: _Column | list[_Column] | None = None,
    edits: list[dict[str, object]] | None = None,
    rationale: str | None = None,
) -> pd.DataFrame:
    """Change cells by hand. Each edit is ``{"key": ..., "column": ..., "value": ..., "rationale": ...}``:
    in the row whose ``key`` columns hold ``key``, set ``column`` to ``value``, for ``rationale``.

    ``key`` names the column that tells rows apart (or a list of them; then an edit's key is a list
    of values, one per column). A row is found by its key, never by its position, so an edit still
    finds its row after rows are added, removed or sorted before it. Choices made:

    - An edit whose key matches no row, or more than one, is refused.
    - A value that doesn't fit the column's type is refused: a whole number for a whole-number
      column, a number for a decimal one, true or false for a true/false one, a date (or text that
      reads as one) for a date one, one of the categories for a category one, and text for a column
      of text. A missing value (``None``, NaN, ``pd.NA`` or ``pd.NaT``) fits any column and makes the
      cell missing; a whole-number or true/false column then becomes one that can hold missing
      values.
    - Every edit needs a rationale, a text that isn't empty: the recipe keeps it with the edit. An
      edit may leave its own out when ``rationale`` gives one for all the edits; an edit's own
      rationale is kept in place of that one.
    - A key column can't be edited (its value is how the edit finds the row), and two edits of one
      cell are refused. An unknown column is refused.

    Settings:

    - ``key`` (required): the column, or columns, that tell rows apart.
    - ``edits`` (required): the edits, as a list of mappings, each with ``key``, ``column``, ``value`` and its
      own ``rationale`` if it has one.
    - ``rationale``: why, as text, for every edit that gives no rationale of its own.
    """
    if key is None:
        raise ValueError("Give key: the column (or list of columns) that tells rows apart.")
    if edits is None:
        raise ValueError("Give edits: a list of {key, column, value, rationale}.")
    if rationale is not None and (not isinstance(rationale, str) or not rationale.strip()):
        raise ValueError("rationale, when given, must be a text that isn't empty.")
    columns = _key_columns(table, key)
    if not isinstance(edits, list) or not edits:
        raise ValueError("Give edits: a list of {key, column, value, rationale}.")
    result = table.copy()
    seen: set[tuple[int, object]] = set()
    for n, edit in enumerate(edits):
        fields = set(edit) if isinstance(edit, dict) else set()
        if not isinstance(edit, dict) or not _REQUIRED <= fields <= {*_REQUIRED, "rationale"}:
            raise ValueError(f"Edit {n} must have key, column and value, and may have rationale; nothing else.")
        column, value = edit["column"], edit["value"]
        why = edit.get("rationale", rationale)
        if not isinstance(why, str) or not why.strip():
            raise ValueError(f"Edit {n} needs a rationale: give it on the edit, or give rationale for all the edits.")
        if column not in table.columns:
            raise ValueError(f"Edit {n}: no column named {column!r}. The columns are {list(table.columns)}.")
        if column in columns:
            raise ValueError(f"Edit {n}: {column!r} is a key column and can't be edited here.")
        rows = _matches(table, columns, edit["key"])
        if len(rows) != 1:
            raise ValueError(f"Edit {n}: the key {edit['key']!r} matches {len(rows)} rows; it must match exactly one.")
        if (rows[0], column) in seen:
            raise ValueError(f"Edit {n}: the cell {edit['key']!r}, {column!r} is edited twice.")
        seen.add((rows[0], column))
        if not _fits(table[column], value):
            raise ValueError(f"Edit {n}: {value!r} doesn't fit {column!r}, a column of {table[column].dtype}.")
        if _missing(value):
            result = _holding_missing(result, column)
        result.iat[rows[0], result.columns.get_loc(column)] = _as_stored(result[column], value)
    return result
