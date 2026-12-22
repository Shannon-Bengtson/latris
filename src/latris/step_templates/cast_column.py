"""Step template: change a column's type."""

from __future__ import annotations

import typing

import pandas as pd

TEMPLATE = "cast_column"
VERSION = 2

_Column = str  # a setting that names a column of the table

_TRUE = {"true", "yes", "1"}
_FALSE = {"false", "no", "0"}


def _as_boolean(value: object) -> object:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    return pd.NA


def _convert(series: pd.Series, to: str, date_format: str | None) -> pd.Series:
    if to == "text":
        return series.map(lambda v: v if pd.isna(v) else str(v)).astype(object)
    if to in ("integer", "decimal"):
        numbers = pd.to_numeric(series, errors="coerce")
        if to == "decimal":
            return numbers.astype("float64")
        whole = numbers.where(numbers.isna() | (numbers % 1 == 0))
        return whole.astype("Int64")
    if to == "boolean":
        return series.map(lambda v: pd.NA if pd.isna(v) else _as_boolean(v)).astype("boolean")
    if to == "date":
        if date_format is None and pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            raise ValueError(
                "The column holds plain numbers, not dates. Give date_format (such as '%Y%m%d') to read them."
            )
        readable = series
        if date_format is not None and pd.api.types.is_numeric_dtype(series):
            readable = series.map(lambda v: v if pd.isna(v) else str(int(v)) if float(v).is_integer() else str(v))
        try:
            dates = pd.to_datetime(readable, errors="coerce", format=date_format or "mixed")
        except (ValueError, TypeError) as exc:  # values in different time zones
            raise ValueError(f"The column can't be read as dates: {exc}") from exc
        if not pd.api.types.is_datetime64_any_dtype(dates):
            raise ValueError("The column can't be read as dates: its values are in different time zones.")
        return dates
    return series.astype("category")


def cast_column(
    table: pd.DataFrame,
    *,
    column: _Column | None = None,
    to: typing.Literal["text", "integer", "decimal", "boolean", "date", "category"] | None = None,
    invalid: typing.Literal["refuse", "missing"] = "refuse",
    date_format: str | None = None,
) -> pd.DataFrame:
    """Change the type of ``column`` to ``to``, value by value, in place of the old column.

    The types: ``text``; ``integer`` (whole numbers, which may be missing); ``decimal`` (floating
    point); ``boolean`` (true, false or missing); ``date`` (date and time); ``category``.

    Choices made:

    - A missing value stays missing, whatever the type.
    - A value that can't become the type (text that isn't a number, 2.5 as an integer, "maybe" as a
      boolean, text that isn't a date) is refused, naming the rows, unless ``invalid="missing"``, which
      makes it missing instead.
    - ``text`` writes each value as Python's ``str`` does, so the decimal 1.0 becomes "1.0".
    - ``boolean`` reads true/false, yes/no and 1/0, in any case and with spaces around, as well as
      true and false values and the numbers 0 and 1.
    - ``date`` reads each value on its own (pandas' ``format="mixed"``, month before day when it
      can't tell) unless ``date_format`` gives one format for all. A column of plain numbers is
      refused unless ``date_format`` says how to read them (each number is then read as its
      digits), since pandas would read them as nanoseconds since 1970.

    Settings:

    - ``column`` (required): the column whose type to change.
    - ``to`` (required): the type to change it to.
    - ``invalid``: what to do with a value that can't become the type: ``refuse`` it, naming the rows, or make
      it ``missing``.
    - ``date_format``: one format every date is written in, such as ``%Y%m%d``; each value is read on its own
      when not given.
    """
    if column is None:
        raise ValueError("Give column: the name of the column to work on.")
    if to is None:
        raise ValueError("Give to: the type to change to.")
    if column not in table.columns:
        raise ValueError(f"No column named {column!r}. The columns are {list(table.columns)}.")
    if to not in ("text", "integer", "decimal", "boolean", "date", "category"):
        raise ValueError(f"to must be text, integer, decimal, boolean, date or category, not {to!r}.")
    if invalid not in ("refuse", "missing"):
        raise ValueError(f"invalid must be 'refuse' or 'missing', not {invalid!r}.")
    before = table[column]
    after = _convert(before, to, date_format)
    failed = before.notna() & after.isna()
    if invalid == "refuse" and failed.any():
        rows = [int(i) for i in failed.to_numpy().nonzero()[0][:5]]
        values = [before.iloc[i] for i in rows]
        raise ValueError(
            f"{int(failed.sum())} value(s) of {column!r} can't become {to}: {values} (rows {rows}). "
            "Fix them first, or pass invalid='missing' to make them missing."
        )
    result = table.copy()
    result[column] = after
    return result
