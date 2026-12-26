"""A table's fingerprint, defined once (docs/engineering/DATA.md → "The identity of data").

The fingerprint is over the table's column names, types and values, in row and column order, and nothing
else: not the file it was read from, the library that wrote it, or how pandas happens to hold it. So a
table read from CSV, the same table read back from Parquet, and the same table built in memory have one
fingerprint, and any change to a name, a type, a value or an order gives another.

What "the same" means here:

- **A column's type** is one of ``TYPES``: ``bool``, a sized integer (``int64``, ``uint8``, …), a sized
  float, ``string``, ``datetime`` (``datetime[<zone>]`` with a time zone), ``timedelta``, or
  ``category[<type of its values>]``. How pandas stores it (numpy or nullable, ``object`` or ``str``, which
  unit a date is counted in) isn't part of it.
- **A missing value** is missing whatever marks it (``NaN``, ``None``, ``NA``, ``NaT``). In a float column
  ``NaN`` is a missing value.
- **A date or duration** is the instant it names: seconds, milliseconds, microseconds or nanoseconds,
  whichever is the coarsest that holds every value of the column exactly, so a store that keeps
  milliseconds where pandas held seconds changes nothing.
- **A category** is its value: the set of categories and their order aren't part of it.
- **The index isn't part of a table.** ``as_table`` turns a named index into columns and drops an unnamed
  one, so nothing a step put there is lost without being said.

A column of anything else (Python objects, mixed values) has no fingerprint here: ``TableTypeError`` names
the column. Grids and shapes have identities of their own (``_grid_identity.py``, ``_shapes_identity.py``).
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any

from latris.schema.fingerprint import fingerprint_from_hex

if TYPE_CHECKING:
    import pandas as pd

RULES = b"latris-table/1\n"  # the version of these rules: part of every fingerprint

_UNITS = ("ns", "us", "ms", "s")  # finest first; each is 1000 of the one before


class TableTypeError(TypeError):
    """A value isn't a table, or a column's type isn't one a table's fingerprint covers."""


def as_table(value: Any) -> pd.DataFrame:
    """*value* as a table: a pandas ``DataFrame`` with text column names, each used once, and no index.

    A named index (what ``groupby`` or ``set_index`` leaves) becomes columns, in front; an unnamed one is
    dropped. Anything that isn't a ``DataFrame`` is refused, saying what it was."""
    import pandas as pd

    if not isinstance(value, pd.DataFrame):
        raise TableTypeError(f"it returned {_a(type(value).__name__)}, not a table (a pandas DataFrame)")
    named = [name is not None for name in value.index.names]
    if all(named):
        clash = sorted({str(n) for n in value.index.names} & {str(c) for c in value.columns})
        if clash:
            raise TableTypeError(f"its index and a column are both named {clash[0]!r}: rename one, or reset the index")
        table = value.reset_index()
    elif any(named):
        raise TableTypeError("some levels of its index have names and some don't: reset the index in the step")
    else:
        table = value.reset_index(drop=True)
    names = list(table.columns)
    other = [n for n in names if not isinstance(n, str)]
    if other:
        raise TableTypeError(f"a column is named {other[0]!r}, which isn't text: name every column with text")
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise TableTypeError(f"two columns are named {twice[0]!r}: a table's column names are each used once")
    return table


def _a(word: str) -> str:
    return f"{'an' if word[:1].lower() in 'aeiou' else 'a'} {word}"


def column_type(column: pd.Series) -> str:
    """The column's type as the fingerprint names it; ``TableTypeError`` when it has none."""
    return _typed(column)[0]


def table_fingerprint(table: pd.DataFrame) -> str:
    """The fingerprint (``sha256:<64 hex>``) of a table ``as_table`` gave."""
    digest = hashlib.sha256(RULES)
    digest.update(struct.pack("<QQ", table.shape[1], table.shape[0]))
    for name in table.columns:
        kind, missing, parts = _typed(table[name])
        _text(digest, str(name))
        _text(digest, kind)
        digest.update(missing.astype("uint8").tobytes())
        for part in parts:
            digest.update(part)
    return fingerprint_from_hex(digest.hexdigest())


def table_fingerprint_batched(names: Sequence[str], rows: int,
                              batches: Callable[[str], Iterable[pd.Series]]) -> str:
    """``table_fingerprint`` of a table that is never held whole: the same rules, and so the same fingerprint.

    *names* are its columns in order and *rows* its number of rows; ``batches(name)`` gives one column as
    consecutive runs of its rows, and is asked for each column twice (which rows are missing, then the
    values), since the fingerprint takes a column's missing rows before its values. So one run of one
    column is held at a time. A column must have the same type in every run, and at least one run:
    ``TableTypeError`` otherwise, as for a type the fingerprint doesn't cover."""
    digest = hashlib.sha256(RULES)
    digest.update(struct.pack("<QQ", len(names), rows))
    for name in names:
        kind, levels, counted = None, [], 0
        for column in batches(name):
            found, missing, values, inner = _split(column)
            if kind is None:
                kind = found
                _text(digest, str(name))
                _text(digest, kind)
            elif found != kind:
                raise TableTypeError(f"column {name!r} is {kind} in some of its rows and {found} in others")
            digest.update(missing.astype("uint8").tobytes())
            counted += len(missing)
            if _is_instant(inner):
                levels.append(_coarsest(*_counts(values, missing), missing))
        if kind is None:
            raise TableTypeError(f"column {name!r} was given in no batch, so it has no type to fingerprint")
        if counted != rows:
            raise TableTypeError(f"column {name!r} has {counted} rows where the table has {rows}")
        unit = None
        if levels:  # an instant's unit is the coarsest that holds every value of the whole column
            units = {base for base, _ in levels}
            if len(units) != 1:
                raise TableTypeError(f"column {name!r} counts time in different units in different rows")
            held = [level for _, level in levels if level is not None]
            unit = _UNITS[min(held)] if held else "s"
            digest.update(unit.encode("ascii") + b"\n")
        for column in batches(name):
            _, missing, values, inner = _split(column)
            if unit is not None:
                counts, base = _counts(values, missing)
                digest.update((counts // 1000 ** (_UNITS.index(unit) - _UNITS.index(base))).tobytes())
            else:
                for part in _written(values, missing, inner):
                    digest.update(part)
    return fingerprint_from_hex(digest.hexdigest())


def _text(digest: Any, text: str) -> None:
    raw = text.encode("utf-8")
    digest.update(struct.pack("<Q", len(raw)))
    digest.update(raw)


def _typed(column: pd.Series) -> tuple[str, Any, list[bytes]]:
    """(type, which rows are missing, the values as bytes) of a column."""
    kind, missing, values, inner = _split(column)
    return kind, missing, _written(values, missing, inner)


def _is_instant(inner: str) -> bool:
    return inner.startswith("datetime") or inner == "timedelta"


def _written(values: pd.Series, missing: Any, inner: str) -> list[bytes]:
    """The values of a column ``_split`` gave, as the bytes the fingerprint takes."""
    if _is_instant(inner):
        return _instants(values, missing)
    if inner == "string":
        return _strings(values, missing)
    return [_numbers(values, missing, inner)]


def _split(column: pd.Series) -> tuple[str, Any, pd.Series, str]:
    """(type, which rows are missing, the column its values are written from, the type they are written
    as: the column's own, or for a category its values')."""
    import pandas as pd
    from pandas.api import types as t

    dtype = column.dtype
    if isinstance(dtype, pd.CategoricalDtype):
        kind, missing, values, inner = _split(_category_values(column))
        return f"category[{kind}]", missing, values, inner
    missing = column.isna().to_numpy(dtype=bool)
    if t.is_bool_dtype(dtype):
        return "bool", missing, column, "bool"
    if t.is_integer_dtype(dtype) or t.is_float_dtype(dtype):
        kind = _number_type(dtype)
        if t.is_float_dtype(dtype):  # NaN is a missing value, however the column marks one
            import numpy as np

            missing = missing | np.isnan(column.to_numpy(dtype="float64", na_value=np.nan))
        return kind, missing, column, kind
    if t.is_datetime64_any_dtype(dtype):
        zone = getattr(dtype, "tz", None)
        instants = column.dt.tz_convert("UTC").dt.tz_localize(None) if zone is not None else column
        kind = "datetime" if zone is None else f"datetime[{zone}]"
        return kind, missing, instants, kind
    if t.is_timedelta64_dtype(dtype):
        return "timedelta", missing, column, "timedelta"
    if t.is_string_dtype(dtype) or t.is_object_dtype(dtype):
        return "string", missing, column, "string"
    raise TableTypeError(f"column {column.name!r} has type {dtype}, which a table's fingerprint doesn't cover")


def _category_values(column: pd.Series) -> pd.Series:
    """A categorical column as a column of its values' own type, a row with no category missing.

    A plain integer or true/false type can't hold a missing value, so those are taken as their nullable
    kind; the type's name is the same either way."""
    import pandas as pd
    from pandas.api import types as t

    categories = column.cat.categories
    values: Any = categories.array
    if isinstance(categories.dtype, pd.api.extensions.ExtensionDtype):
        pass  # already holds a missing value of its own
    elif t.is_bool_dtype(categories.dtype):
        values = pd.array(categories, dtype="boolean")
    elif t.is_integer_dtype(categories.dtype) or t.is_float_dtype(categories.dtype):
        values = pd.array(categories, dtype=categories.dtype.name.replace("uint", "UInt").replace("int", "Int")
                          .replace("float", "Float"))
    elif t.is_object_dtype(categories.dtype):
        inferred = pd.api.types.infer_dtype(categories, skipna=True)
        if inferred in ("boolean", "integer"):  # Python values in an object index: [True, False], [1, 2]
            values = pd.array(list(categories), dtype="boolean" if inferred == "boolean" else "Int64")
    taken = pd.api.extensions.take(values, column.cat.codes.to_numpy(), allow_fill=True)
    return pd.Series(taken, name=column.name)


def _number_type(dtype: Any) -> str:
    """``int64``, ``uint8``, ``float32``…: the numpy name, whether pandas holds it as numpy or nullable."""
    import numpy as np

    numpy_dtype = getattr(dtype, "numpy_dtype", dtype)
    try:
        return np.dtype(numpy_dtype).name
    except TypeError:  # an Arrow-backed type: its name is the numpy one with a suffix
        return str(dtype).split("[")[0]


def _numbers(column: pd.Series, missing: Any, kind: str) -> bytes:
    """The values little-endian at the type's own width; a missing one is written as zero (the mask says so)."""
    import numpy as np

    target = np.dtype(kind).newbyteorder("<")
    present = column[~missing].to_numpy(dtype=target)
    out = np.zeros(len(column), dtype=target)
    out[~missing] = present
    return out.tobytes()


def _counts(column: pd.Series, missing: Any) -> tuple[Any, str]:
    """The column's instants as whole counts of the unit it is held in (a missing one as zero), and that unit."""
    import numpy as np

    values = column.to_numpy()
    unit = np.datetime_data(values.dtype)[0]
    if unit not in _UNITS:
        raise TableTypeError(f"column {column.name!r} counts time in {unit!r}; use seconds or finer")
    counts = np.zeros(len(values), dtype="<i8")
    counts[~missing] = values[~missing].astype("int64")
    return counts, unit


def _coarsest(counts: Any, unit: str, missing: Any) -> tuple[str, int | None]:
    """The unit the counts are in, and the place in ``_UNITS`` of the coarsest unit that holds every one of
    them exactly; None for that when no value is there to hold."""
    if not (~missing).any():
        return unit, None
    level = _UNITS.index(unit)
    while level + 1 < len(_UNITS) and not (counts % 1000).any():
        counts, level = counts // 1000, level + 1
    return unit, level


def _instants(column: pd.Series, missing: Any) -> list[bytes]:
    """The column's instants as whole counts of the coarsest unit that holds them all, and that unit."""
    counts, base = _counts(column, missing)
    _, level = _coarsest(counts, base, missing)
    unit = "s" if level is None else _UNITS[level]
    counts = counts // 1000 ** (_UNITS.index(unit) - _UNITS.index(base))
    return [unit.encode("ascii") + b"\n", counts.tobytes()]


def _strings(column: pd.Series, missing: Any) -> list[bytes]:
    values = column[~missing].tolist()
    other = next((v for v in values if not isinstance(v, str)), None)
    if other is not None:
        raise TableTypeError(
            f"column {column.name!r} holds {_a(type(other).__name__)} ({other!r}) among Python objects: "
            "give the column one type (text, a number, a date) in the step"
        )
    parts: list[bytes] = []
    for value in values:
        raw = value.encode("utf-8")
        parts.append(struct.pack("<Q", len(raw)))
        parts.append(raw)
    return parts
