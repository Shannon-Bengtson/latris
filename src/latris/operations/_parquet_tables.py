"""A Parquet file as a table dataset (docs/engineering/DATA.md → "Datasets", "A large table, lazily").

A table that is already a Parquet file is registered as the file it is: its bytes go to the store unchanged,
and no copy of its table is made, because the file can itself be read in part. Its registration names the
file's own object as the one a lazy step scans (``Dataset.table_stored_as`` is its ``fingerprint``) and
records the table's fingerprint, worked out a column of a row group at a time, so registering never holds
the whole table.

**One reading, whole or in part.** ``read`` is how the one loader reads such a file, and ``describe`` how
registering fingerprints it; both turn Arrow's values into pandas' through ``_as_pandas``, so the table read
whole and the row groups read one at a time are the same table:

- the columns are the file's, in the file's order. What pandas wrote beside the schema (which columns were
  an index, the types it held them in) is not read: an index pandas wrote is a column like any other, as it
  is to a step that scans the file;
- whole numbers and true/false stay what they are where a value is missing (pandas' nullable types), and
  never become decimals or Python objects because one row group has a gap and another doesn't;
- a date is a datetime at midnight; a dictionary column is a category.

**What is refused**, at registration and saying why: a file pyarrow can't open as Parquet; a column that is
nested (a list, a struct, a map), since a table has one value in each cell; a column of a type a table's
fingerprint doesn't cover (a decimal, a time of day, bytes), since no step could be handed it; two columns
of one name. A folder of Parquet parts isn't one table's file and is refused by ``refuse_folder``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations._table_identity import TableTypeError, table_fingerprint_batched
from latris.schema.datasets import ColumnSpec

if TYPE_CHECKING:
    import pandas as pd

SUFFIX = ".parquet"
FORMAT = "parquet"

_LIBRARY_MISSING = ("pyarrow is required to read a Parquet file. Install it with:\n"
                    "  pip install 'latris[data]'\n"
                    "or:\n"
                    "  pip install pyarrow")


@dataclass(frozen=True)
class Described:
    """What registering reads from a Parquet file, without reading its table whole."""

    rows: int  # from the file's metadata
    columns: list[ColumnSpec]  # from the file's schema
    fingerprint: str  # the table's fingerprint (``_table_identity``), as the loader's table has it


def is_file(path: Path) -> bool:
    """Whether *path* is a file named as a Parquet file (``.parquet``). A file of that name that says it
    holds geometry is GeoParquet, and ``_shapes.format_of`` claims it first."""
    return path.is_file() and path.suffix.lower() == SUFFIX


def refuse_folder(path: Path) -> None:
    """``ValueError`` when the folder *path* is Parquet in parts (it is named ``.parquet``, or holds such
    files): a dataset is one file."""
    if path.suffix.lower() == SUFFIX or any(part.suffix.lower() == SUFFIX for part in path.rglob("*")):
        raise ValueError(f"{path.name} is a folder of Parquet files, and a table dataset is one Parquet file: "
                         "write the table to a single file and register that")


def _pyarrow() -> Any:
    try:
        import pyarrow as pa
        import pyarrow.parquet  # noqa: F401 - makes ``pa.parquet`` available
    except ImportError:
        raise ImportError(_LIBRARY_MISSING) from None
    return pa


def _open(path: Path, name: str) -> Any:
    pa = _pyarrow()
    try:
        return pa.parquet.ParquetFile(path)
    except (pa.ArrowException, OSError) as exc:
        raise ValueError(f"{name} can't be read as a Parquet file ({exc})") from None


def _refusal(pa: Any, field: Any) -> str | None:
    """Why a column of this type can't be a table's, or None when it can."""
    kind, t = field.type, pa.types
    if t.is_dictionary(kind):
        kind = kind.value_type
        if t.is_dictionary(kind):
            return f"column {field.name!r} is a dictionary of dictionaries ({field.type})"
    if t.is_nested(kind):
        return (f"column {field.name!r} is nested ({field.type}), and a table has one value in each cell: "
                "write each part as a column of its own")
    plain = (t.is_integer(kind) or t.is_floating(kind) or t.is_boolean(kind) or t.is_string(kind)
             or t.is_large_string(kind) or t.is_timestamp(kind) or t.is_date(kind) or t.is_duration(kind)
             or getattr(t, "is_string_view", lambda _: False)(kind))
    if not plain:
        return (f"column {field.name!r} is of type {field.type}, which a table's fingerprint doesn't cover: "
                "write it as a number, text, true/false or a date")
    return None


def _checked_schema(file: Any, name: str) -> Any:
    """The file's schema, held to being a table's; ``ValueError`` saying why not."""
    pa = _pyarrow()
    schema = file.schema_arrow
    twice = sorted({n for n in schema.names if schema.names.count(n) > 1})
    problems = [f"two columns are named {twice[0]!r}"] if twice else []
    problems += [why for why in (_refusal(pa, field) for field in schema) if why is not None]
    if problems:
        raise ValueError(f"{name} can't be registered as a table: {'; '.join(problems)}")
    return schema


def _column_dtype(pa: Any, kind: Any) -> str:
    t = pa.types
    if t.is_dictionary(kind):
        return "category"
    if t.is_integer(kind):
        return "int64"
    if t.is_floating(kind):
        return "float64"
    if t.is_boolean(kind):
        return "bool"
    if t.is_timestamp(kind) or t.is_date(kind):
        return "datetime"
    return "string"


def _nullable() -> dict[Any, Any]:
    """Arrow's whole-number and true/false types → the pandas type that holds a missing value of them."""
    import pandas as pd

    pa = _pyarrow()
    return {pa.int8(): pd.Int8Dtype(), pa.int16(): pd.Int16Dtype(), pa.int32(): pd.Int32Dtype(),
            pa.int64(): pd.Int64Dtype(), pa.uint8(): pd.UInt8Dtype(), pa.uint16(): pd.UInt16Dtype(),
            pa.uint32(): pd.UInt32Dtype(), pa.uint64(): pd.UInt64Dtype(), pa.bool_(): pd.BooleanDtype()}


def _as_pandas(table: Any) -> pd.DataFrame:
    """Arrow's table as pandas', the one way a Parquet dataset's values are read (the module's text says
    how): the same for the whole table and for one column of one row group."""
    plain = table.replace_schema_metadata(None)  # not what pandas wrote beside the schema
    frame: pd.DataFrame = plain.to_pandas(types_mapper=_nullable().get, date_as_object=False,
                                          ignore_metadata=True)
    return frame


def describe(file_path: Path) -> Described:
    """What a registration says of the Parquet file at *file_path*: its rows from the file's metadata, its
    columns from the file's schema, and its table's fingerprint, read a column of a row group at a time.
    ``ValueError`` for a file that isn't one table (the module's text says which)."""
    pa = _pyarrow()
    name = file_path.name
    with _open(file_path, name) as file:
        schema = _checked_schema(file, name)
        names, rows, groups = list(schema.names), file.metadata.num_rows, file.num_row_groups
        place = {column: at for at, column in enumerate(names)}

        def batches(column: str) -> Any:
            if rows == 0:  # no row to read: the column's type alone
                yield _as_pandas(schema.empty_table().select([column]))[column]
                return
            for group in range(groups):
                yield _as_pandas(file.reader.read_row_group(group, column_indices=[place[column]]))[column]

        try:
            fingerprint = table_fingerprint_batched(names, rows, batches)
        except TableTypeError as exc:
            raise ValueError(f"{name} can't be registered as a table: {exc}") from None
        except pa.ArrowException as exc:
            raise ValueError(f"{name} can't be read as a Parquet file ({exc})") from None
        columns = [ColumnSpec(name=field.name, dtype=_column_dtype(pa, field.type)) for field in schema]  # type: ignore[arg-type]
    return Described(rows, columns, fingerprint)


def read(path: Path, name: str | None = None) -> pd.DataFrame:
    """The table a Parquet dataset's bytes hold, whole: how the one loader reads it. A whole-number or
    true/false column with no value missing comes as pandas' plain type, as the same table read from CSV
    does; the fingerprint is the same either way."""
    import pandas as pd

    with _open(path, name or path.name) as file:
        _checked_schema(file, name or path.name)
        frame = _as_pandas(file.read())
    for column in frame.columns:
        dtype = frame[column].dtype
        masked = isinstance(dtype, (pd.BooleanDtype, pd.Int8Dtype, pd.Int16Dtype, pd.Int32Dtype, pd.Int64Dtype,
                                    pd.UInt8Dtype, pd.UInt16Dtype, pd.UInt32Dtype, pd.UInt64Dtype))
        if masked and not frame[column].isna().any():
            frame[column] = frame[column].astype(dtype.numpy_dtype)
    return frame
