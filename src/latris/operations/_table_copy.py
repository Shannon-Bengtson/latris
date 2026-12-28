"""The Parquet copy of a table dataset, made when it is registered (docs/engineering/DATA.md → "Datasets",
"A large table, lazily").

A table dataset registered from a CSV or TSV file has bytes that can't be read in part (one registered
from a Parquet file can, and has no copy: ``_parquet_tables.py``). So registering one also puts
its table in the store as Parquet and records the table's fingerprint, and a step that asks for the dataset
lazily scans that copy: the runner reads no table to prepare it. The copy is made a batch of rows at a
time, and its fingerprint is worked out from the copy itself, a column of a row group at a time
(``_table_identity.table_fingerprint_batched``), so registering never holds the whole table.

**The copy is the table the one loader reads, or it isn't made.** The loader reads the file whole
(``_tables.read_table``), and pandas settles a column's type from all of its values; a batch's type comes
from that batch's values alone. So the file is read twice. The first pass only looks: what each column is
in each batch. ``_settle`` then gives each column the type the whole read gives it, and only where that is
certain however pandas itself divides the file while reading:

- whole numbers in every batch: whole numbers;
- whole numbers, decimals and batches with no value at all: decimals (unless a value is too large for a
  decimal to hold a whole number exactly, where reading it as text and converting it could differ);
- true and false in every batch: true and false;
- text in every batch, besides batches with no value at all: text, unless some value would read as a number
  or as true or false on its own (pandas, reading the file whole, can then give a column of mixed values,
  which has no fingerprint at all).

Anything else (a column that is numbers in one batch and text in another, unsigned or oversized integers,
rows with more fields than the header, a file with no rows) and ``make`` returns None. The second pass
reads the batches again, gives each column its settled type and writes the copy.

**A table the batches can't settle is copied from the whole table.** Registering then reads the file whole
through the loader's reader, as it always did, and ``from_table`` stores that table as the copy, with its
fingerprint: the loader's table itself, so nothing has to be settled. Only a table with no fingerprint at
all (a column of mixed values), or one Parquet doesn't give back as it was, has no copy; a step that asks
for such a dataset lazily is served as it was before copies were made, which fails on the same table.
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
_TRUTHS = ("True", "TRUE", "true", "False", "FALSE", "false")  # what pandas reads as true or false


@dataclass(frozen=True)
class TableCopy:
    """A table dataset's copy in the store, and what registering reads from it."""

    stored_as: str  # the copy's object in the store
    fingerprint: str  # the table's fingerprint (``_table_identity``), as the loader's table has it
    rows: int
    columns: list[ColumnSpec]


def make(root: Path, file_path: Path, fmt: DatasetFormat) -> TableCopy | None:
    """Put the table in *file_path* in the store as Parquet, a batch at a time, and say what it is; None
    when the batches can't be sure of being the table the loader reads (the module's text says when), with
    nothing stored: the caller then reads the table whole and makes the copy from that (``from_table``).
    Bytes that can't be read as a table raise as they do when read whole."""
    from latris.operations._tables import infer_column_specs, read_table_batches

    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:  # no pyarrow: no copy, and registering reads the table whole as it did
        return None

    seen: dict[str, set[str]] = {}
    names: list[str] | None = None
    rows = 0
    for batch in read_table_batches(file_path, fmt, BATCH_ROWS):
        if names is None:
            names = [str(name) for name in batch.columns]
        if not _plain(batch, names, rows):
            return None
        for name in names:
            seen.setdefault(name, set()).add(_seen(batch[name]))
        rows += len(batch)
    if names is None or rows == 0:
        return None
    settled = {name: _settle(seen[name]) for name in names}
    if None in settled.values():
        return None

    kinds = {"whole": pa.int64(), "decimal": pa.float64(), "truth": pa.bool_(), "text": pa.string()}
    schema = pa.schema([pa.field(name, kinds[str(settled[name])]) for name in names])
    with store.scratch_folder(root) as scratch:
        target = scratch / "table.parquet"
        writer, specs, written = None, None, 0
        try:
            for batch in read_table_batches(file_path, fmt, BATCH_ROWS):
                table = _as_settled(batch, settled) if _plain(batch, names, written) else None
                if table is None:
                    break  # not what the first pass read
                rows_of = pa.Table.from_pandas(table, schema=schema, preserve_index=False)
                if writer is None:
                    specs = infer_column_specs(table)
                    writer = pq.ParquetWriter(target, rows_of.schema)  # with what pandas reads its types from
                writer.write_table(rows_of)
                written += len(table)
        finally:
            if writer is not None:
                writer.close()
        if written != rows or specs is None:
            raise ValueError(f"{file_path.name} changed while it was being registered: register it again")
        try:
            fingerprint = _fingerprint(target, names, rows)
        except TableTypeError:
            return None
        return TableCopy(store.put_file(root, target), fingerprint, rows, specs)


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


def _plain(batch: pd.DataFrame, names: list[str], start: int) -> bool:
    """Whether *batch* is rows of the same columns with no index of its own (pandas makes the first column
    an index when the rows have a field more than the header)."""
    import pandas as pd

    return [str(name) for name in batch.columns] == names and isinstance(batch.index, pd.RangeIndex) \
        and batch.index.start == start


def _seen(column: pd.Series) -> str:
    """What a column is in one batch: ``whole``, ``decimal``, ``truth``, ``text`` or ``empty`` (no value);
    ``large-whole`` and ``large`` for whole numbers and decimals past what a decimal holds exactly,
    ``number-like`` for text among which a value would read as a number or as true or false on its own, and
    ``other`` for anything else."""
    import numpy as np
    import pandas as pd
    from pandas.api import types as t

    dtype = column.dtype
    if t.is_bool_dtype(dtype) and not isinstance(dtype, pd.api.extensions.ExtensionDtype):
        return "truth"
    if dtype == np.dtype("int64"):
        large = len(column) and (int(column.max()) >= _EXACT or int(column.min()) <= -_EXACT)
        return "large-whole" if large else "whole"
    if dtype == np.dtype("float64"):
        values = column.to_numpy()
        finite = values[np.isfinite(values)]
        if np.isnan(values).all():
            return "empty"
        return "large" if finite.size and float(np.abs(finite).max()) >= _EXACT else "decimal"
    if t.is_string_dtype(dtype) or t.is_object_dtype(dtype):
        present = column[column.notna()]
        if not all(isinstance(value, str) for value in present.tolist()):
            return "other"
        if present.isin(_TRUTHS).any() or pd.to_numeric(present.astype(object), errors="coerce").notna().any():
            return "number-like"
        return "text"
    return "other"


# What a column may be in a batch, by the type it has when the file is read whole.
_MAY_BE = {"whole": {"whole", "large-whole"}, "decimal": {"whole", "decimal", "empty"}, "truth": {"truth"},
           "text": {"text", "empty"}}


def _settle(seen: set[str]) -> str | None:
    """The type a column has when the file is read whole, from what it is in each batch; None when the
    batches don't settle it. The first that fits: a column with no value anywhere is decimals, as pandas
    reads it."""
    return next((kind for kind, may_be in _MAY_BE.items() if seen <= may_be), None)


def _as_settled(batch: pd.DataFrame, settled: dict[str, Any]) -> pd.DataFrame | None:
    """*batch* with each column in its settled type; None when a column isn't what the first pass saw (the
    file changed between the two)."""
    import pandas as pd

    columns: dict[str, Any] = {}
    for name, kind in settled.items():
        column = batch[name]
        seen = _seen(column)
        if seen not in _MAY_BE[kind]:
            return None
        if kind == "decimal":
            column = column.astype("float64")
        elif kind == "text" and seen == "empty":  # no value in this batch: text with every row missing
            column = column.astype(object).where(column.notna(), None).astype(_text_type())
        columns[name] = column
    return pd.DataFrame(columns, index=batch.index)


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
