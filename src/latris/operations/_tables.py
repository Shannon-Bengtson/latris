"""Tables read from a dataset's bytes: reading them, the columns they have, one column's statistics, the
correlations between columns, and a page of rows.

Internal module — never imported above the operations layer. It reads bytes it is handed and writes
nothing: where the bytes come from is ``operations/data_access.py``'s business (the store), and nothing
here changes a dataset (docs/engineering/DATA.md → "What this replaced").
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

try:
    import pandas as pd
except ImportError:  # pragma: no cover
    pd = None  # type: ignore[assignment]

from latris.schema.datasets import ColumnSpec, DatasetFormat

_PANDAS_MISSING_MSG = (
    "pandas is required to read a dataset.  Install it with:\n"
    "  pip install 'latris[data]'\n"
    "or:\n"
    "  pip install pandas"
)

# A file's suffix → format. A Parquet file is read by ``_parquet_tables.py``, which says how.
FORMATS: dict[str, DatasetFormat] = {".csv": "csv", ".tsv": "tsv", ".tab": "tsv", ".parquet": "parquet"}


def require_pandas() -> None:
    """Raise ImportError, saying how to install it, if pandas is not installed."""
    if pd is None:
        raise ImportError(_PANDAS_MISSING_MSG)


def format_of(name: str) -> DatasetFormat:
    """The format a file name's suffix says its bytes are in; ``ValueError`` for one Latris doesn't read."""
    suffix = Path(name).suffix.lower()
    if suffix not in FORMATS:
        raise ValueError(f"Unsupported file type {suffix or name!r}. Use .csv, .tsv or .parquet for a table, .nc or a "
                         "Zarr folder for a grid, or .gpkg, .geojson, .geoparquet or a zipped shapefile for shapes")
    return FORMATS[suffix]


def read_table(file_path: Path, fmt: DatasetFormat) -> pd.DataFrame:
    """Read bytes in *fmt* into a DataFrame: pandas infers each column's type of ``csv`` and ``tsv``, from
    all of the column's values (``_reading``), so a column has one type whatever the file's size; a
    ``parquet`` file's columns have the types the file gives them (``_parquet_tables.read``)."""
    require_pandas()
    if fmt == "parquet":
        from latris.operations import _parquet_tables

        return _parquet_tables.read(Path(file_path))
    return pd.read_csv(file_path, **_reading(fmt))


def read_table_batches(file_path: Path, fmt: DatasetFormat, rows: int, text: Sequence[str] = (),
                       types: Mapping[str, str] | None = None) -> Iterator[pd.DataFrame]:
    """The same bytes read *rows* rows at a time, as ``read_table`` would read each run of rows alone. A
    column's type is inferred from each batch's own values, so it can differ between batches and from the
    type ``read_table`` gives the whole column: ``_table_copy.py`` says when the two are sure to agree.
    The columns named in *text* aren't inferred: each value is the text the file holds (a missing value is
    still missing), which is what ``read_table`` gives a column it settles as text. The columns named in
    *types* are read as the type each names (``float64``, ``uint64``), each value from the file's own text
    by the reader ``read_table`` reads a column of that type with, so it is the value ``read_table`` gives."""
    require_pandas()
    given: dict[str, Any] = {**dict.fromkeys(text, str), **(types or {})}
    as_given: dict[str, Any] = {"dtype": given} if given else {}
    with pd.read_csv(file_path, chunksize=rows, **_reading(fmt), **as_given) as batches:
        yield from batches


def _reading(fmt: DatasetFormat) -> dict[str, Any]:
    """How a table's bytes are read, whole or a batch at a time. ``low_memory`` is off so that pandas
    settles a column's type from every value it is reading at once. Left on, it reads a large file in parts
    of its own choosing and joins them, and a column that is numbers in one part and text in another comes
    back as mixed Python values, which no table's fingerprint covers: whether a file could be used then
    depended on its size (docs/engineering/DATA.md → "Datasets")."""
    return {"sep": "\t" if fmt == "tsv" else ",", "keep_default_na": True, "low_memory": False}


# ---------------------------------------------------------------------------
# Column inference
# ---------------------------------------------------------------------------

_DTYPE_MAP: dict[str, str] = {
    "object": "string",
    "string": "string",
    "str": "string",
    "int64": "int64",
    "int32": "int64",
    "Int64": "int64",
    "Int32": "int64",
    "float64": "float64",
    "float32": "float64",
    "Float64": "float64",
    "Float32": "float64",
    "bool": "bool",
    "boolean": "bool",
    "category": "category",
}


def _map_dtype(pd_dtype: str) -> str:
    """Map a pandas dtype string to our ColumnSpec dtype literal."""
    name = str(pd_dtype)
    # Any resolution, any time zone: pandas 3 reads datetimes as
    # ``datetime64[us]``, and zoned ones carry their zone in the name.
    if name.startswith("datetime64"):
        return "datetime"
    return _DTYPE_MAP.get(name, "string")


def infer_column_specs(df: pd.DataFrame) -> list[ColumnSpec]:
    """Derive a ColumnSpec list from a DataFrame's columns and dtypes."""
    require_pandas()
    return [ColumnSpec(name=str(col), dtype=_map_dtype(str(df[col].dtype))) for col in df.columns]


# ---------------------------------------------------------------------------
# Stats & pagination
# ---------------------------------------------------------------------------


def compute_column_stats(df: pd.DataFrame, column: str) -> dict[str, Any]:
    """Compute summary statistics for a single column."""
    require_pandas()
    if column not in df.columns:
        raise ValueError(f"Column {column!r} not found. Available: {list(df.columns)}")

    series = df[column]
    stats: dict[str, Any] = {
        "name": column,
        "dtype": _map_dtype(str(series.dtype)),
        "count": int(series.count()),
        "nulls": int(series.isna().sum()),
        "total": len(series),
        "unique": int(series.nunique()),
    }

    if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
        import numpy as np

        # A ratio or percentage change divided by zero gives ±inf, which
        # serialises as null: summarise the finite values and say how many
        # were infinite, rather than reporting a null max or mean.
        values = pd.to_numeric(series, errors="coerce").astype(float)
        infinite = np.isinf(values)
        finite = values[~infinite].dropna()
        stats["infinite"] = int(infinite.sum())
        stats["min"] = float(finite.min()) if not finite.empty else None
        stats["max"] = float(finite.max()) if not finite.empty else None
        stats["mean"] = float(finite.mean()) if not finite.empty else None
        std = finite.std() if len(finite) > 1 else None
        stats["std"] = None if std is None or pd.isna(std) else float(std)

    return stats


def compute_correlations(
    df: pd.DataFrame,
    columns: list[str] | None = None,
    method: str = "pearson",
    threshold: float = 0.3,
) -> list[dict[str, Any]]:
    """Compute pairwise correlations between numeric columns.

    Parameters
    ----------
    df:
        DataFrame to analyse.
    columns:
        Subset of columns to include.  ``None`` means all numeric columns.
    method:
        Correlation method: ``"pearson"``, ``"spearman"``, or ``"kendall"``.
    threshold:
        Minimum absolute correlation to include in results.

    Returns a list of ``{col_a, col_b, coefficient, p_value, method}`` dicts,
    sorted by descending absolute coefficient.
    """
    require_pandas()
    from scipy import stats as sp_stats

    numeric = df.select_dtypes(include="number")
    if columns is not None:
        valid = [c for c in columns if c in numeric.columns]
        numeric = numeric[valid]

    if numeric.shape[1] < 2:
        return []

    col_names = list(numeric.columns)
    results: list[dict[str, Any]] = []

    for i in range(len(col_names)):
        for j in range(i + 1, len(col_names)):
            a = numeric[col_names[i]].dropna()
            b = numeric[col_names[j]].dropna()
            # Align on shared non-null indices.
            shared = a.index.intersection(b.index)
            if len(shared) < 3:
                continue
            a_shared = a.loc[shared]
            b_shared = b.loc[shared]

            if method == "spearman":
                r, p = sp_stats.spearmanr(a_shared, b_shared)
            elif method == "kendall":
                r, p = sp_stats.kendalltau(a_shared, b_shared)
            else:
                r, p = sp_stats.pearsonr(a_shared, b_shared)

            if abs(r) >= threshold:
                results.append(
                    {
                        "col_a": col_names[i],
                        "col_b": col_names[j],
                        "coefficient": round(float(r), 4),
                        "p_value": round(float(p), 6),
                        "method": method,
                    }
                )

    results.sort(key=lambda x: abs(x["coefficient"]), reverse=True)
    return results


def dataframe_to_page(
    df: pd.DataFrame,
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    """Slice a DataFrame for JSON-safe transmission to the GUI."""
    require_pandas()
    total = len(df)
    page = df.iloc[offset : offset + limit]

    # Convert to Python-native types for JSON serialisation.
    rows: list[list[Any]] = []
    for _, row in page.iterrows():
        rows.append([None if pd.isna(v) else v for v in row.tolist()])

    return {
        "columns": [str(c) for c in df.columns],
        "rows": rows,
        "total_rows": total,
        "offset": offset,
        "limit": limit,
    }
