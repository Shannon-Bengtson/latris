"""Step template: remove rows by hand, each found by its key."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "remove_rows"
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


def remove_rows(
    table: pd.DataFrame,
    *,
    key: _Column | list[_Column] | None = None,
    keys: list[object] | None = None,
    rationale: str | None = None,
) -> pd.DataFrame:
    """Remove the rows whose ``key`` columns hold one of ``keys``, keeping the rest in their order.

    ``key`` names the column that tells rows apart (or a list of them; then each of ``keys`` is a
    list of values, one per column). A row is found by its key, never by its position. Choices made:

    - A key that matches no row, or more than one, is refused, and so is a key given twice.
    - ``rationale``, a text that isn't empty, says why the rows were removed; the recipe keeps it.
    - The rows kept stay in their order, with their index.

    Settings:

    - ``key`` (required): the column, or columns, that tell rows apart.
    - ``keys`` (required): the keys of the rows to remove, as a list.
    - ``rationale`` (required): why the rows were removed, as text; the recipe keeps it.
    """
    if key is None:
        raise ValueError("Give key: the column (or list of columns) that tells rows apart.")
    if keys is None:
        raise ValueError("Give keys: a list of the keys of the rows to remove.")
    if rationale is None:
        raise ValueError("Give rationale: why, as text.")
    columns = _key_columns(table, key)
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("Give a rationale for removing the rows.")
    if not isinstance(keys, list) or not keys:
        raise ValueError("Give keys: a list of the keys of the rows to remove.")
    drop: list[int] = []
    for value in keys:
        rows = _matches(table, columns, value)
        if len(rows) != 1:
            raise ValueError(f"The key {value!r} matches {len(rows)} rows; it must match exactly one.")
        if rows[0] in drop:
            raise ValueError(f"The key {value!r} is given twice.")
        drop.append(rows[0])
    keep = [i for i in range(len(table)) if i not in set(drop)]
    return table.iloc[keep].copy()
