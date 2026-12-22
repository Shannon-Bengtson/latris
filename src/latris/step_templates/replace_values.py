"""Step template: replace values in a column."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "replace_values"
VERSION = 2

_Column = str  # a setting that names a column of the table


def replace_values(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    replacements: dict[object, object] | None = None,
) -> pd.DataFrame:
    """In ``column``, replace each value that equals a key of ``replacements`` with that key's value.

    Choices made:

    - Only whole values are replaced, never part of a text: {"N/A": None} replaces the value "N/A" and
      leaves "N/A today" alone. A replacement of ``None`` makes the value missing.
    - Equality is exact and keeps types apart: the number 1 doesn't match the text "1"; the
      number 1 and the decimal 1.0 do match, as in Python.
    - Every replacement is made against the values as they were, so {"a": "b", "b": "c"} turns "a"
      into "b" and "b" into "c", never "a" into "c".
    - A key that matches no value is allowed and changes nothing. A missing value matches no key
      (filling missing values is ``fill_missing``).

    Settings:

    - ``column`` (required): the column whose values to replace.
    - ``replacements`` (required): a mapping of each value to replace to its replacement.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if replacements is None:
        raise ValueError("Give replacements: a mapping of each value to replace to its replacement.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    if not isinstance(replacements, dict) or not replacements:
        raise ValueError("Give replacements: a mapping of each value to replace to its replacement.")
    keys = list(replacements)

    def swap(value: object) -> object:
        if pd.api.types.is_scalar(value) and pd.isna(value):
            return value  # a missing value (None, NaN, NaT, pd.NA) matches no key, not even None
        for key in keys:
            if isinstance(key, str) != isinstance(value, str):
                continue
            try:
                same = bool(value == key)
            except (TypeError, ValueError):
                same = False
            if same:
                new = replacements[key]
                return pd.NA if new is None else new
        return value

    result = table.copy()
    result[column] = table[column].map(swap)
    return result
