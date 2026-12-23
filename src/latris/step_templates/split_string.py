"""Step template: split text into parts, one column each."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "split_string"
VERSION = 2

_Column = str  # a setting that names a column of the table


def split_string(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    delimiter: str = ",",
    max_splits: int | None = None,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Split each text value of ``column`` at ``delimiter`` and put the parts in new columns
    ``<column>_0``, ``<column>_1`` and so on, added at the end of the table.

    Choices made:

    - ``delimiter`` is matched as written (not as a pattern), and can't be empty.
    - ``max_splits`` limits the splits, counted from the left, so the last part keeps the rest
      (``"a,b,c"`` split once gives "a" and "b,c"); every split is made when it isn't given.
    - There are as many new columns as the most parts any value has; a value with fewer parts has
      missing values in the rest. Parts aren't trimmed of spaces (that is ``trim``).
    - A missing value gives missing parts. A value that isn't text is refused (cast it first).
    - ``column`` is kept. A new column that already exists is refused unless ``overwrite=True``.

    Settings:

    - ``column`` (required): the column of text to split.
    - ``delimiter``: the text to split at, matched as written.
    - ``max_splits``: the most splits to make, counted from the left; every split when not given.
    - ``overwrite``: true to write over a column that already has a new column's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    if not isinstance(delimiter, str) or delimiter == "":
        raise ValueError("delimiter must be a text of at least one character.")
    if max_splits is not None and (isinstance(max_splits, bool) or not isinstance(max_splits, int) or max_splits < 1):
        raise ValueError("max_splits must be a whole number, 1 or more, or left out.")
    series = table[column]
    not_text = series.notna() & ~series.map(lambda v: isinstance(v, str))
    if not_text.any():
        raise ValueError(f"{column!r} holds values that aren't text: {list(series[not_text].head(5))}. Cast it first.")
    limit = -1 if max_splits is None else max_splits
    pieces = series.map(lambda v: v.split(delimiter, limit) if isinstance(v, str) else [])
    width = max((len(p) for p in pieces), default=0)
    names = [f"{column}_{i}" for i in range(width)]
    clashes = [n for n in names if n in table.columns]
    if not isinstance(overwrite, bool):
        raise ValueError(f"overwrite must be True or False, not {overwrite!r}.")
    if clashes and not overwrite:
        raise ValueError(f"Columns {clashes} exist. Pass overwrite=True to replace them.")
    result = table.copy()
    for i, name in enumerate(names):
        result[name] = pieces.map(lambda p, i=i: p[i] if i < len(p) else pd.NA).astype(object)
    return result
