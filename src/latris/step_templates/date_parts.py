"""Step template: take parts of a date into columns of their own."""

from __future__ import annotations

from typing import Literal

import pandas as pd

TEMPLATE = "date_parts"
VERSION = 2

Column = str  # a setting that names a column of the table

_PARTS = ("year", "quarter", "month", "day", "dayofweek", "dayofyear", "hour", "minute")
_ACCESSORS = {"dayofweek": "day_of_week", "dayofyear": "day_of_year"}


def date_parts(
    table: pd.DataFrame,
    *,
    column: Column | None = None,
    parts: list[Literal["year", "quarter", "month", "day", "dayofweek", "dayofyear", "hour", "minute"]] | None = None,
    date_format: str | None = None,
    invalid: Literal["refuse", "missing"] = "refuse",
    overwrite: bool = False,
) -> pd.DataFrame:
    """Add a column for each part of the dates in ``column``: ``<column>_<part>``.

    The parts: ``year``, ``quarter`` (1-4), ``month`` (1-12), ``day`` (of the month), ``dayofweek``
    (Monday 0 to Sunday 6), ``dayofyear`` (1-366), ``hour``, ``minute``; year, month and day when
    ``parts`` isn't given. Choices made:

    - The dates are read value by value (pandas' ``format="mixed"``, month before day when it can't
      tell) unless ``date_format`` gives one format for all. A column of plain numbers is refused
      unless ``date_format`` says how to read them (such as '%Y%m%d'; each number is then read
      as its digits): pandas would read them as nanoseconds since 1970. Dates in different time zones are refused.
    - A value that can't be read as a date is refused, naming it, unless ``invalid="missing"``; a
      missing value gives missing parts. The parts are whole numbers.
    - A part's column that already exists is refused unless ``overwrite=True``. The date column
      itself is kept.

    Settings:

    - ``column`` (required): the column of dates.
    - ``parts``: the parts to add, as a list of ``year``, ``quarter``, ``month``, ``day``, ``dayofweek``,
      ``dayofyear``, ``hour`` and ``minute``; year, month and day when not given.
    - ``date_format``: one format every date is written in, such as ``%Y%m%d``; each value is read on its own
      when not given.
    - ``invalid``: what to do with a value that can't be read: ``refuse`` it, naming the rows, or make it
      ``missing``.
    - ``overwrite``: true to write over a column that already has a part's name.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    wanted = ["year", "month", "day"] if parts is None else list(parts)
    unknown = [p for p in wanted if p not in _PARTS]
    if not wanted or unknown or isinstance(parts, str):
        raise ValueError(f"parts must be a list drawn from {list(_PARTS)}.")
    if invalid not in ("refuse", "missing"):
        raise ValueError(f"invalid must be 'refuse' or 'missing', not {invalid!r}.")
    series = table[column]
    if date_format is None and pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
        raise ValueError(
            f"{column!r} holds plain numbers, not dates. Give date_format (such as '%Y%m%d') to read them."
        )
    try:
        readable = series
        if date_format is not None and pd.api.types.is_numeric_dtype(series):
            readable = series.map(lambda v: v if pd.isna(v) else str(int(v)) if float(v).is_integer() else str(v))
        dates = pd.to_datetime(readable, errors="coerce", format=date_format or "mixed")
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{column!r} can't be read as dates: {exc}") from exc
    if not pd.api.types.is_datetime64_any_dtype(dates):
        raise ValueError(f"{column!r} can't be read as dates: its values are in different time zones.")
    failed = series.notna() & dates.isna()
    if failed.any() and invalid == "refuse":
        values = list(series[failed].head(5))
        raise ValueError(f"{column!r} holds values that aren't dates: {values}. Pass invalid='missing' to allow them.")
    names = [f"{column}_{p}" for p in wanted]
    clashes = [n for n in names if n in table.columns]
    if not isinstance(overwrite, bool):
        raise ValueError(f"overwrite must be True or False, not {overwrite!r}.")
    if clashes and not overwrite:
        raise ValueError(f"Columns {clashes} exist. Pass overwrite=True to replace them.")
    result = table.copy()
    for part, name in zip(wanted, names, strict=True):
        result[name] = getattr(dates.dt, _ACCESSORS.get(part, part)).astype("Int64")
    return result
