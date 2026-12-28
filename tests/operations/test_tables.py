"""The helpers that read a dataset's bytes into a table and describe it: reading, column types, one
column's statistics, correlations and paging. Tested directly against DataFrames (no project, no git)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from latris.operations import _tables as engine
from latris.operations._tables import (
    compute_column_stats,
    compute_correlations,
    dataframe_to_page,
    format_of,
    infer_column_specs,
    read_table,
)


def _vals(series: pd.Series) -> list:
    """Series values with NaN/NA as None, for easy comparison."""
    return [None if pd.isna(v) else v for v in series.tolist()]


@pytest.fixture
def df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "x": [1.0, 2.0, np.nan, 4.0, 100.0],
            "g": ["a", "a", "b", "b", None],
            "s": ["a,b", "c", None, "d,e,f", "g"],
        }
    )


@pytest.fixture
def empty() -> pd.DataFrame:
    return pd.DataFrame({"x": pd.Series([], dtype=float), "g": pd.Series([], dtype=object)})


class TestFiles:
    @pytest.mark.parametrize(("name", "fmt"), [("f.csv", "csv"), ("f.tsv", "tsv"), ("f.tab", "tsv"), ("f.CSV", "csv")])
    def test_read(self, tmp_path: Path, name, fmt):
        sep = "\t" if fmt == "tsv" else ","
        path = tmp_path / name
        path.write_text(f'a{sep}b{sep}c\n1{sep}"x, y"{sep}1.5\n2{sep}{sep}\n', encoding="utf-8")
        assert format_of(name) == fmt
        back = read_table(path, format_of(name))
        assert back["a"].tolist() == [1, 2]
        assert _vals(back["b"]) == ["x, y", None]
        assert _vals(back["c"]) == [1.5, None]

    @pytest.mark.parametrize("name", ["f.xlsx", "f", "f.feather"])
    def test_a_format_latris_doesnt_read_is_refused(self, name):
        with pytest.raises(ValueError, match="Use .csv, .tsv or .parquet for a table"):
            format_of(name)

    def test_a_parquet_file_is_a_table_read_with_the_types_it_has(self, tmp_path):
        """#494: it used to be refused. ``tests/operations/test_datasets_parquet.py`` holds how it is read."""
        frame = pd.DataFrame({"a": [1, 2], "b": ["x, y", None], "c": [1.5, None]})
        frame.to_parquet(tmp_path / "f.parquet", index=False)
        assert format_of("f.PARQUET") == format_of("f.parquet") == "parquet"
        back = read_table(tmp_path / "f.parquet", "parquet")
        assert back["a"].tolist() == [1, 2] and back["a"].dtype == "int64"
        assert _vals(back["b"]) == ["x, y", None]
        assert _vals(back["c"]) == [1.5, None]

    def test_infer_column_specs(self):
        frame = pd.DataFrame(
            {
                "i": [1],
                "f": [1.5],
                "b": [True],
                "t": ["x"],
                "d": pd.to_datetime(["2024-01-01"]),
                "z": pd.to_datetime(["2024-01-01"]).tz_localize("UTC"),
                "c": pd.Series(["x"], dtype="category"),
                "n": pd.array([1], dtype="Int64"),
            }
        )
        dtypes = {spec.name: spec.dtype for spec in infer_column_specs(frame)}
        assert dtypes == {
            "i": "int64",
            "f": "float64",
            "b": "bool",
            "t": "string",
            "d": "datetime",
            "z": "datetime",
            "c": "category",
            "n": "int64",
        }

    @pytest.mark.parametrize(
        "name", ["datetime64[ns]", "datetime64[us]", "datetime64[ns, UTC]", "datetime64[us, Europe/Paris]"]
    )
    def test_every_datetime_resolution_and_zone_is_datetime(self, name):
        # Regression: pandas 3's datetime64[us] was reported as "string".
        assert engine._map_dtype(name) == "datetime"

    def test_unknown_dtype_maps_to_string(self):
        assert engine._map_dtype("complex128") == "string"


class TestColumnStats:
    def test_numeric(self, df):
        stats = compute_column_stats(df, "x")
        assert stats["count"] == 4 and stats["nulls"] == 1 and stats["total"] == 5 and stats["unique"] == 4
        assert stats["min"] == 1.0 and stats["max"] == 100.0 and stats["mean"] == pytest.approx(26.75)

    def test_text_has_no_numeric_stats(self, df):
        stats = compute_column_stats(df, "g")
        assert stats["dtype"] == "string" and stats["unique"] == 2
        assert "mean" not in stats

    def test_empty_numeric_column(self, empty):
        stats = compute_column_stats(empty, "x")
        assert stats["total"] == 0 and stats["min"] is None and stats["mean"] is None

    def test_missing_column(self, df):
        with pytest.raises(ValueError, match="Column 'nope' not found"):
            compute_column_stats(df, "nope")


class TestCorrelations:
    @pytest.fixture
    def frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "a": [1.0, 2.0, 3.0, 4.0, 5.0],
                "b": [2.0, 4.1, 6.0, 8.2, 9.9],
                "c": [5.0, 3.0, 4.0, 1.0, 2.0],
                "t": ["x"] * 5,
            }
        )

    @pytest.mark.parametrize("method", ["pearson", "spearman", "kendall"])
    def test_methods(self, frame, method):
        results = compute_correlations(frame, method=method, threshold=0.0)
        assert {(r["col_a"], r["col_b"]) for r in results} == {("a", "b"), ("a", "c"), ("b", "c")}
        assert all(r["method"] == method for r in results)
        coefs = [abs(r["coefficient"]) for r in results]
        assert coefs == sorted(coefs, reverse=True)

    def test_column_subset_ignores_unknown_and_text(self, frame):
        results = compute_correlations(frame, columns=["a", "b", "t", "nope"], threshold=0.0)
        assert [(r["col_a"], r["col_b"]) for r in results] == [("a", "b")]

    def test_fewer_than_two_numeric_columns(self, frame):
        assert compute_correlations(frame, columns=["a"]) == []

    def test_fewer_than_three_shared_rows_is_skipped(self):
        frame = pd.DataFrame({"a": [1.0, 2.0, np.nan, np.nan], "b": [np.nan, 1.0, 2.0, 3.0]})
        assert compute_correlations(frame, threshold=0.0) == []


class TestPage:
    def test_slice_and_missing_as_none(self, df):
        page = dataframe_to_page(df, offset=1, limit=2)
        assert page["columns"] == ["x", "g", "s"]
        assert page["rows"] == [[2.0, "a", "c"], [None, "b", None]]
        assert (page["total_rows"], page["offset"], page["limit"]) == (5, 1, 2)

    def test_offset_past_the_end(self, df):
        page = dataframe_to_page(df, offset=10)
        assert page["rows"] == [] and page["total_rows"] == 5


def test_missing_pandas_is_explained(monkeypatch):
    monkeypatch.setattr(engine, "pd", None)
    with pytest.raises(ImportError, match="pip install 'latris\\[data\\]'"):
        engine.require_pandas()


def test_stats_summarise_finite_values_and_count_infinite():
    stats = compute_column_stats(pd.DataFrame({"a": [1.0, np.inf, 1.0]}), "a")
    assert stats["infinite"] == 1
    assert stats["min"] == 1.0 and stats["max"] == 1.0 and stats["mean"] == 1.0


def test_stats_with_no_infinite_values_say_zero():
    assert compute_column_stats(pd.DataFrame({"x": [1, 2]}), "x")["infinite"] == 0
