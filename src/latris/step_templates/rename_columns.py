"""Step template: rename columns."""

from __future__ import annotations

import pandas as pd

TEMPLATE = "rename_columns"
VERSION = 2


def rename_columns(
    table: pd.DataFrame,
    *,
    names: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Rename columns, each old name to its new one, keeping the columns' order and values.

    ``names`` maps each column's current name to its new name. Choices made:

    - A name in ``names`` that isn't a column is refused (a typo would otherwise rename nothing).
    - A new name that is already a column not being renamed, or that two columns would both take, is
      refused: a table can't hold two columns of one name.
    - A column renamed to its own name is allowed and changes nothing.

    Settings:

    - ``names`` (required): a mapping of each column's current name to its new name.
    """
    if names is None:
        raise ValueError("Give names: a mapping of each column's current name to its new name.")
    if not isinstance(names, dict) or not names:
        raise ValueError("Give names: a mapping of each column's current name to its new name.")
    unknown = [old for old in names if old not in table.columns]
    if unknown:
        raise ValueError(f"No column named {unknown}. The columns are {list(table.columns)}.")
    after = [names.get(c, c) for c in table.columns]
    clashes = sorted({str(n) for n in after if after.count(n) > 1})
    if clashes:
        raise ValueError(f"After renaming, more than one column would be named {clashes}. Choose other names.")
    return table.rename(columns=names)
