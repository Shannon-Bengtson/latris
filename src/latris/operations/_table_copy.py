"""The Parquet copy of a table dataset, made when it is registered (docs/engineering/DATA.md → "Datasets",
"A large table, lazily").

A table dataset registered from a CSV or TSV file has bytes that can't be read in part (one registered
from a Parquet file can, and has no copy: ``_parquet_tables.py``). So registering one also puts
its table in the store as Parquet and records the table's fingerprint, and a step that asks for the dataset
lazily scans that copy: the runner reads no table to prepare it. The copy is made a batch of rows at a
time, and its fingerprint is worked out from the copy itself, a column of a row group at a time
(``_table_identity.table_fingerprint_batched``), so registering never holds the whole table.

**The copy is the table the one loader reads, or it isn't made.** The loader reads the file whole
(``_tables.read_table``), and pandas settles a column's type from all of its values: whole numbers when
every value reads as one, otherwise decimals when every value reads as a number, otherwise true and false
when every value is one of the two, otherwise text, each value as the file writes it. A batch's type comes
from that batch's values alone. So the file is read twice. The first pass only looks: what each column is
in each batch. ``_settle`` then gives each column the type the whole read gives it, and only where that is
certain:

- whole numbers in every batch: whole numbers;
- whole numbers and batches with no value at all: whole numbers with gaps, which pandas reads as whole
  numbers and then holds as decimals (so ``-0`` is 0.0, and a number past 2**53 is the decimal nearest
  it). Each batch is read and converted the same way;
- whole numbers, decimals and batches with no value at all: decimals, each value read from the file's own
  text (so ``-0`` is -0.0, whatever its batch held). The second pass reads such a column as decimals, by
  the reader the whole read uses, however many digits a value is written with. A batch of decimals that
  are all whole (``3.0``, or whole numbers with a gap) doesn't say which of the two the column is. Both
  give the same values unless the column holds a zero or a number of 2**53 or more; where it does, the
  pass between the two (below) reads the column as text and asks pandas whether every value is a whole
  number;
- whole numbers in every batch, none below zero and some past the largest a signed 64-bit type holds:
  unsigned whole numbers, which the second pass reads the column as;
- true and false in every batch: true and false;
- true and false with values missing (in a batch, or in a batch of their own): the mixed values pandas
  reads such a column as, which no table's fingerprint covers. Such a table is registered with no copy,
  as it always was, with its rows and columns counted from the batches;
- text in any batch: text, whatever the other batches read as (numbers, true and false, no value at all),
  since values that don't all read as one of the other types in a batch don't in the whole column either.
  The same goes for a column that is true and false in one batch and numbers in another.

**Whole numbers past the signed 64-bit range are the one thing that is not certain.** pandas, meeting a
whole number its whole-number type can't hold, reads the column by another path, and what that path gives
depends on what else the column holds and in what order (a missing value kept as the text the file writes
it with, or not; Python numbers, text or decimals), differently from one pandas to the next. A column of
them that is unsigned throughout is settled above. Any other column that holds one is left to the whole
read: one among text, among missing values, among numbers below zero or among decimals, or one too large
for an unsigned 64-bit type. A batch doesn't always show one (a batch of decimals may hold it as a
decimal, a batch of whole numbers may hold ``-0``), so where a batch reads as decimals of 2**62 or more,
or a column would settle as unsigned, a pass between the two reads that column as text and looks
(``_confirm``; the file is read a third time only for the columns that need it). For such a table
``make`` returns None.

The rows of a file may have a field more than its header: pandas then takes the first field of every row
as an index, which is no part of a table (``_table_identity.as_table`` drops it), so each batch's is
dropped too. A file with no rows is its header: the one batch it reads as, empty, is the loader's table.

The second pass reads the batches again, the columns settled as text read as text without inferring
anything (so a batch that read as numbers alone gives each value as the file writes it, ``007`` and
``1.50`` included, as the whole read does), gives each other column its settled type and writes the copy.
It needs pyarrow; without it there is no copy, and the rows and columns the first pass counted are what
is registered.

**A table the batches can't settle is copied from the whole table.** Registering then reads the file whole
through the loader's reader, as it always did, and ``from_table`` stores that table as the copy, with its
fingerprint: the loader's table itself, so nothing has to be settled. Only a table with no fingerprint at
all, or one Parquet doesn't give back as it was, has no copy; a step that asks for such a dataset lazily
is served as it was before copies were made, which fails on the same table.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations._table_identity import (
    TableTypeError,
    as_table,
    table_fingerprint,
    table_fingerprint_batched,
)
from latris.repo import store
from latris.schema.datasets import ColumnSpec, DatasetFormat

if TYPE_CHECKING:
    import pandas as pd

# Rows read, and written as one row group, at a time. A lazy read skips whole row groups, so this is also
# the finest a filter on the copy can cut.
BATCH_ROWS = 128 * 1024

_EXACT = 2 ** 53  # the largest whole number below which every whole number is a float64 exactly
_HIDES = 2 ** 62  # a decimal this large may be a whole number past the table's whole-number type, read as one
_WHOLE = 2 ** 63  # a table's whole numbers are from -_WHOLE up to, not including, _WHOLE
_TRUTHS = ("True", "TRUE", "true", "False", "FALSE", "false")  # what pandas reads as true or false


@dataclass(frozen=True)
class TableCopy:
    """What registering a table a batch at a time gives: its rows and columns, and its copy in the store.
    A table with no copy (it has no fingerprint, or pyarrow isn't installed) has neither of the first two."""

    stored_as: str | None  # the copy's object in the store
    fingerprint: str | None  # the table's fingerprint (``_table_identity``), as the loader's table has it
    rows: int
    columns: list[ColumnSpec]


def make(root: Path, file_path: Path, fmt: DatasetFormat) -> TableCopy | None:
    """Read the table in *file_path* a batch at a time, put it in the store as Parquet and say what it is.
    A table with no fingerprint, and any table where pyarrow isn't installed, gets no copy: what is
    returned then names none, and nothing is stored. None when the batches can't be sure of being the
    table the loader reads (the module's text says when), with nothing stored: the caller then reads the
    table whole and makes the copy from that (``from_table``). Bytes that can't be read as a table raise
    as they do when read whole."""
    from latris.operations._tables import _map_dtype, infer_column_specs, read_table_batches

    seen: dict[str, set[str]] = {}
    names: list[str] | None = None
    header: pd.DataFrame | None = None
    rows = 0
    for batch in read_table_batches(file_path, fmt, BATCH_ROWS):
        if names is None:
            names, header = [str(name) for name in batch.columns], batch.head(0)
        if not _plain(batch, names):
            return None
        for name in names:
            seen.setdefault(name, set()).update(_seen(batch[name]))
        rows += len(batch)
    if names is None or header is None:
        return None
    if rows == 0:  # the header alone: the one batch, empty, is the table the loader reads
        stored_as, fingerprint = from_table(root, header) or (None, None)
        return TableCopy(stored_as, fingerprint, 0, infer_column_specs(header))
    _confirm(file_path, fmt, names, seen)
    settled: dict[str, str] = {}
    for name in names:
        kind = _settle(seen[name])
        if kind is None:
            return None
        settled[name] = kind
    columns = [ColumnSpec(name=name, dtype=_map_dtype(_HELD_AS[kind])) for name, kind in settled.items()]
    if "mixed" in settled.values():  # a column with no fingerprint: no copy, as when it is read whole
        return TableCopy(None, None, rows, columns)

    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:  # no pyarrow: no copy, and the table is registered from what the batches counted
        return TableCopy(None, None, rows, columns)

    schema = pa.schema([pa.field(name, pa.from_numpy_dtype(_HELD_AS[kind]) if kind != "text" else pa.string())
                        for name, kind in settled.items()])
    with store.scratch_folder(root) as scratch:
        target = scratch / "table.parquet"
        writer, written = None, 0
        try:
            for batch in read_table_batches(file_path, fmt, BATCH_ROWS, **_read_as(settled)):
                table = _as_settled(batch, settled) if _plain(batch, names) else None
                if table is None:
                    break  # not what the first pass read
                rows_of = pa.Table.from_pandas(table, schema=schema, preserve_index=False)
                if writer is None:
                    writer = pq.ParquetWriter(target, rows_of.schema)  # with what pandas reads its types from
                writer.write_table(rows_of)
                written += len(table)
        finally:
            if writer is not None:
                writer.close()
        if written != rows:
            raise ValueError(f"{file_path.name} changed while it was being registered: register it again")
        try:
            fingerprint = _fingerprint(target, names, rows)
        except TableTypeError:
            return None
        return TableCopy(store.put_file(root, target), fingerprint, rows, columns)


def from_table(root: Path, read: pd.DataFrame) -> tuple[str, str] | None:
    """Put a table read whole (as the loader's reader gave it) in the store as Parquet, and return the
    copy's object and the table's fingerprint; None, with nothing stored, when the table has no fingerprint
    or doesn't read back from Parquet as the table it was, and without pyarrow (which a registration never
    needed: no copy, and the dataset registers as it did)."""
    import io

    import pandas as pd

    try:
        import pyarrow as pa
    except ImportError:
        return None

    try:
        table = as_table(read)
        fingerprint = table_fingerprint(table)
        buffer = io.BytesIO()
        table.to_parquet(buffer, engine="pyarrow", index=False, row_group_size=BATCH_ROWS)
        back = as_table(pd.read_parquet(io.BytesIO(buffer.getvalue()), engine="pyarrow"))
        if table_fingerprint(back) != fingerprint:
            return None
    except (TableTypeError, pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError):
        return None
    return store.put_bytes(root, buffer.getvalue()), fingerprint


def _plain(batch: pd.DataFrame, names: list[str]) -> bool:
    """Whether *batch* is rows of the same columns. Its index is no part of it: pandas numbers the rows,
    or, when they have a field more than the header, makes an index of the first field of each, which no
    table has (``as_table`` drops an index without a name, and so does ``_as_settled``)."""
    return [str(name) for name in batch.columns] == names and all(name is None for name in batch.index.names)


def _seen(column: pd.Series) -> set[str]:
    """What a column is in one batch. One of: ``whole``, ``decimal`` (a value that isn't whole, or is
    infinite, among them), ``round`` (decimals that are all whole: written so, or whole numbers with a
    gap), ``truth``, ``text`` or ``empty`` (no value); ``unsigned`` for whole numbers past the table's
    whole-number type that an unsigned one holds; ``gapped-truth`` for true and false with values missing;
    ``number-like`` for text among which a value would read as a number or as true or false on its own;
    and ``other`` for anything else (text holding a whole number too large for the table's type among it).
    With it, of its numbers: ``zero`` when one is zero, ``large`` when one is past what a decimal holds a
    whole number exactly with, and ``huge`` for a decimal so large that it may be a whole number past the
    table's whole-number type, read as one."""
    import numpy as np
    import pandas as pd
    from pandas.api import types as t

    dtype = column.dtype
    if t.is_bool_dtype(dtype) and not isinstance(dtype, pd.api.extensions.ExtensionDtype):
        return {"truth"}
    if dtype == np.dtype("int64"):
        if not len(column):
            return {"whole"}
        large = int(column.max()) >= _EXACT or int(column.min()) <= -_EXACT
        return {"whole"} | ({"large"} if large else set()) | ({"zero"} if (column == 0).any() else set())
    if dtype == np.dtype("uint64"):
        return {"unsigned"}
    if dtype == np.dtype("float64"):
        values = column.to_numpy()
        values = values[~np.isnan(values)]
        if not values.size:
            return {"empty"}
        finite = values[np.isfinite(values)]
        whole = finite.size == values.size and bool((finite == np.trunc(finite)).all())
        largest = float(np.abs(values).max())  # an infinite value is the largest there is
        return ({"round" if whole else "decimal"} | ({"zero"} if (values == 0).any() else set())
                | ({"large"} if largest >= _EXACT else set()) | ({"huge"} if largest >= _HIDES else set()))
    if t.is_string_dtype(dtype) or t.is_object_dtype(dtype):
        present = column[column.notna()]
        values = present.tolist()
        if values and all(isinstance(value, (bool, np.bool_)) for value in values):
            return {"gapped-truth"}
        if not all(isinstance(value, str) for value in values):
            return {"other"}
        if _past_whole(present):
            return {"other"}
        if present.isin(_TRUTHS).any() or pd.to_numeric(present.astype(object), errors="coerce").notna().any():
            return {"number-like"}
        return {"text"}
    return {"other"}


def _confirm(file_path: Path, fmt: DatasetFormat, names: list[str], seen: dict[str, set[str]]) -> None:
    """Look, in the file's own text, at the columns a batch's type doesn't say enough about, and correct
    *seen*; columns that need none of this aren't read again, and a file with none isn't.

    - A batch of ``huge`` decimals may hold a whole number past the table's whole-number type (read among
      decimals, it is one): where no value of the column is written as such a number, ``huge`` is taken off.
    - A column that is ``unsigned`` in some batch is unsigned when read whole only if no value is written
      with a minus sign (``-0`` reads as 0 in a batch of small numbers).
    - A column of whole numbers and ``round`` decimals is whole numbers with gaps when every value is
      written as a whole number, and decimals otherwise, and the two differ in a zero and in a number past
      2**53: where it holds either, pandas itself is asked whether each batch's values, the missing ones
      left out, are whole numbers. ``round`` then becomes ``decimal``, or ``whole`` beside ``empty``.

    A column that fails either of the first two is ``other``, which nothing settles."""
    from latris.operations._tables import read_table_batches

    unsure = {name for name in names if "round" in seen[name] and seen[name] & {"zero", "large"}
              and seen[name] <= _GAPPED | _SIZES}
    doubted = [name for name in names if name in unsure or seen[name] & {"huge", "unsigned"}]
    if not doubted:
        return
    decimals: set[str] = set()
    for batch in read_table_batches(file_path, fmt, BATCH_ROWS, text=doubted):
        for name in doubted:
            present = batch[name][batch[name].notna()].astype(object)
            if _unsettling(present, seen[name]):
                seen[name].add("other")
            elif name in unsure and name not in decimals and len(present) and not _all_whole(present):
                decimals.add(name)
    for name in doubted:
        seen[name].discard("huge")
        if name in unsure:
            # Whole numbers with a gap among them (a batch with no gap reads as whole numbers, not ``round``).
            seen[name] = (seen[name] - {"round"}) | ({"decimal"} if name in decimals else {"whole", "empty"})


def _unsettling(present: pd.Series, seen: set[str]) -> bool:
    """Whether a column's text in one batch, nothing missing, shows that no batch's type settles it: a
    minus sign in a column that looks unsigned, or a whole number past the table's whole-number type
    behind a ``huge`` decimal (or values that aren't text at all: the file changed)."""
    if not all(isinstance(value, str) for value in present.tolist()):
        return True
    if "unsigned" in seen and present.str.contains("-", regex=False).any():
        return True
    return "huge" in seen and _past_whole(present)


def _all_whole(present: pd.Series) -> bool:
    """Whether pandas reads these values, a column's text with nothing missing, as whole numbers: asked of
    pandas' own reader, which is what settles it when the file is read whole."""
    import csv
    import io

    import numpy as np
    import pandas as pd

    values = present.tolist()
    if any("\n" in value or "\r" in value for value in values):
        return False
    read = pd.read_csv(io.StringIO("".join(value + "\n" for value in values)), header=None, names=["v"],
                       sep="\x1f", na_filter=False, skip_blank_lines=False, quoting=csv.QUOTE_NONE, low_memory=False)
    return len(read) == len(values) and read["v"].dtype == np.dtype("int64")


def _past_whole(present: pd.Series) -> bool:
    """Whether a value among this text is a whole number past what the table's whole-number type holds.
    pandas, meeting one while it settles a column's type, can leave the column's missing values as the text
    the file writes them with (an empty value as ``""``), which reading the column as text doesn't: such a
    column is left to the whole read."""
    written = present.astype(object).str.strip()
    long = written[written.str.len() >= 19]  # the shortest such number has 19 digits
    for value in long[long.str.fullmatch(r"[+-]?[0-9]+")].tolist():
        # Its digits are counted before any are read as a number: Python refuses to read a few thousand.
        digits = value.lstrip("+-").lstrip("0")
        if len(digits) > 19 or not -_WHOLE <= int(value[:1].strip("0123456789") + (digits or "0")) < _WHOLE:
            return True
    return False


# What a column may be in every batch, by the type it has when the file is read whole; the first that fits.
# A column with no value anywhere is decimals, as pandas reads it.
_SIZES = {"zero", "large", "huge"}  # said of a batch's numbers, beside what the batch is
_GAPPED = {"whole", "round", "empty"}
_NUMBERS = {"whole", "round", "decimal"}
_TRUTH = {"truth", "gapped-truth"}
_MAY_BE = {"whole": {"whole"}, "gapped-whole": _GAPPED, "decimal": _NUMBERS | {"empty"}, "truth": {"truth"},
           "unsigned": {"whole", "unsigned"}, "mixed": _TRUTH | {"empty"}}
_TEXT = {"text", "number-like"}  # a batch whose values don't all read as one other type
_AMONG_TEXT = _TEXT | _NUMBERS | _TRUTH | {"empty"}  # what the other batches of a column of text may be
# The pandas type each is held as, which is what a registration's columns are named from.
_HELD_AS = {"whole": "int64", "gapped-whole": "float64", "decimal": "float64", "truth": "bool",
            "unsigned": "uint64", "text": "object", "mixed": "object"}


def _settle(seen: set[str]) -> str | None:
    """The type a column has when the file is read whole, from what it is in each batch (after
    ``_confirm``); None when the batches don't settle it. The first of ``_MAY_BE`` that fits.
    ``gapped-whole`` is whole numbers with gaps, held as decimals: with no batch of ``decimal`` values, and
    with ``round`` ones only where it makes no difference (``_confirm`` has settled the rest). ``mixed`` is
    true and false with values missing, which has no fingerprint. Text is settled by one batch of text, or
    by true and false in one batch and numbers in another: values that don't all read as whole numbers, as
    decimals or as true and false in part of a column don't in the whole of it. Nothing settles a column
    with a batch that is ``other``, or ``huge`` and not looked at, and ``unsigned`` settles only among whole
    numbers."""
    if "huge" in seen:
        return None
    what = seen - _SIZES
    for kind, may_be in _MAY_BE.items():
        if what <= may_be:
            return kind
    if what <= _AMONG_TEXT and (what & _TEXT or (what & _TRUTH and what & _NUMBERS)):
        return "text"
    return None


def _read_as(settled: dict[str, str]) -> dict[str, Any]:
    """How the second pass reads the columns (``read_table_batches``): those settled as text as text, and
    those settled as decimals or as unsigned whole numbers as that, each value from the file's text."""
    return {"text": [name for name, kind in settled.items() if kind == "text"],
            "types": {name: _HELD_AS[kind] for name, kind in settled.items() if kind in ("decimal", "unsigned")}}


def _as_settled(batch: pd.DataFrame, settled: dict[str, str]) -> pd.DataFrame | None:
    """*batch*, read as ``_read_as`` says, with each column in its settled type and no index of its own;
    None when a column isn't what the first pass saw (the file changed between the two)."""
    import pandas as pd

    columns: dict[str, Any] = {}
    text_type = _text_type() if "text" in settled.values() else None
    for name, kind in settled.items():
        column = batch[name]
        if kind == "text":  # read as text: nothing was inferred, so there is nothing to see again
            if column.dtype != text_type or not all(isinstance(value, str) for value in column.dropna().tolist()):
                return None
        elif kind in ("decimal", "unsigned"):  # read as its type: the same
            if str(column.dtype) != _HELD_AS[kind]:
                return None
        elif not _seen(column) - _SIZES <= _MAY_BE[kind]:
            return None
        elif kind == "gapped-whole":  # whole numbers, converted as pandas converts them when one is missing
            column = column.astype("float64")
        columns[name] = column.reset_index(drop=True)
    return pd.DataFrame(columns)


def _text_type() -> Any:
    """The type pandas gives a column of text it reads from a file (``str`` from pandas 3, ``object`` before)."""
    import io

    import pandas as pd

    return pd.read_csv(io.StringIO("a\nb\n"))["a"].dtype


def _fingerprint(target: Path, names: list[str], rows: int) -> str:
    """The fingerprint of the table a Parquet file holds, read a column of a row group at a time, as
    ``pandas.read_parquet`` would give each."""
    import pyarrow.parquet as pq

    with pq.ParquetFile(target) as file:
        if file.metadata.num_rows != rows or list(file.schema_arrow.names) != names:
            raise TableTypeError("the copy doesn't hold the rows and columns that were written")
        place = {name: at for at, name in enumerate(names)}

        def batches(name: str) -> Any:
            for group in range(file.num_row_groups):
                column = file.reader.read_row_group(group, column_indices=[place[name]])
                yield column.to_pandas()[name]

        return table_fingerprint_batched(names, rows, batches)
