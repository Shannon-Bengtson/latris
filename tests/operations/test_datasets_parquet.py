"""A Parquet file registered as a table dataset (#494; docs/engineering/DATA.md → "Datasets"): the file is
kept as it is, its columns and rows are read from its schema and metadata and its table's fingerprint a
column of a row group at a time, the one loader reads the same table as the same data registered from CSV,
and what isn't one table is refused, saying why. A step reading one lazily is in ``test_recipes_lazy.py``."""

from __future__ import annotations

import datetime
import json
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from latris.operations import _parquet_tables, data_access
from latris.operations import datasets as ds_ops
from latris.operations._table_identity import as_table, table_fingerprint
from latris.operations._tables import infer_column_specs
from latris.operations.init import init_project
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from tests.properties import PROPERTY

CSV = ("site,year,level,wet,note\n"
       "a,2000,1.5,True,low\nb,2000,2.25,False,\na,2001,,True,high\nb,2001,4.0,False,\"said, twice\"\n")


def _build(base: Path) -> Path:
    root = base / "demo"
    init_project(root, statement="How high does the river get?")
    return root


@pytest.fixture
def project(built_once) -> Path:
    return built_once(_build)


@pytest.fixture
def csv_file(tmp_path: Path) -> Path:
    file = tmp_path / "levels.csv"
    file.write_text(CSV, encoding="utf-8", newline="")
    return file


@pytest.fixture
def parquet_file(tmp_path: Path, csv_file: Path) -> Path:
    """The CSV's table, as pandas reads it, written as Parquet: two row groups."""
    file = tmp_path / "levels.parquet"
    pd.read_csv(csv_file).to_parquet(file, index=False, row_group_size=2)
    return file


def _commits(root: Path) -> int:
    return int(git.run_git(["rev-list", "--count", "HEAD"], cwd=root).stdout.strip())


def _loaded_fingerprint(root: Path, name: str) -> str:
    return table_fingerprint(as_table(data_access.load(name, root).table))


# ── Registering one ─────────────────────────────────────────────────────────────────────────────────


def test_a_parquet_file_is_a_table_dataset_kept_as_the_file_it_was(project: Path, parquet_file: Path) -> None:
    objects = store.status(project).objects
    dataset, sha = ds_ops.add_dataset(parquet_file, root=project)
    assert sha is not None
    assert (dataset.kind, dataset.format, dataset.name) == ("table", "parquet", "levels")
    assert dataset.rows == 4
    assert [(c.name, c.dtype) for c in dataset.columns] == [
        ("site", "string"), ("year", "int64"), ("level", "float64"), ("wet", "bool"), ("note", "string")]
    assert dataset.schema_info == {"columns": ["site", "year", "level", "wet", "note"]}
    # The store holds the file's own bytes and nothing else: no copy of its table was made.
    assert store.path(project, dataset.fingerprint).read_bytes() == parquet_file.read_bytes()
    assert dataset.size == parquet_file.stat().st_size
    assert store.status(project).objects == objects + 1
    # What a lazy step scans is that object, and the table's fingerprint is recorded with it.
    assert dataset.table_stored_as == dataset.fingerprint
    assert dataset.table_fingerprint == _loaded_fingerprint(project, "levels")
    written = ProjectPaths(project).data_datasets_yaml.read_text(encoding="utf-8")
    assert "format: parquet" in written and str(parquet_file.parent) not in written


def test_registering_never_reads_the_table_whole(project: Path, parquet_file: Path, monkeypatch) -> None:
    """Columns from the schema, rows from the metadata, the fingerprint a column of a row group at a time."""
    def whole(*args, **kwargs):
        raise AssertionError("the table was read whole to register it")

    monkeypatch.setattr(pq.ParquetFile, "read", whole)
    monkeypatch.setattr(pq, "read_table", whole)
    monkeypatch.setattr(pd, "read_parquet", whole)
    monkeypatch.setattr(_parquet_tables, "read", whole)
    read: list[tuple[int, int]] = []  # (rows, columns) of each piece that was read
    real = _parquet_tables._as_pandas

    def piece(table):
        read.append((table.num_rows, table.num_columns))
        return real(table)

    monkeypatch.setattr(_parquet_tables, "_as_pandas", piece)
    dataset, _ = ds_ops.add_dataset(parquet_file, root=project)
    assert dataset.rows == 4 and dataset.table_fingerprint is not None
    assert read and set(read) == {(2, 1)}  # one column of one row group (two rows) at a time


def test_the_loader_reads_the_same_table_as_the_same_data_from_csv(
        project: Path, csv_file: Path, parquet_file: Path) -> None:
    from_csv, _ = ds_ops.add_dataset(csv_file, name="from-csv", root=project)
    from_parquet, _ = ds_ops.add_dataset(parquet_file, name="from-parquet", root=project)
    one, other = data_access.load("from-csv", project), data_access.load("from-parquet", project)
    pd.testing.assert_frame_equal(other.table, one.table)  # values, types and order
    assert other.fingerprint == from_parquet.fingerprint  # what was read: the dataset's bytes
    assert from_parquet.table_fingerprint == from_csv.table_fingerprint is not None
    assert [(c.name, c.dtype) for c in from_parquet.columns] == [(c.name, c.dtype) for c in from_csv.columns]
    assert from_parquet.rows == from_csv.rows
    page = data_access.preview("from-parquet", root=project)
    assert page == data_access.preview("from-csv", root=project) and page["total_rows"] == 4
    assert data_access.column_stats("from-parquet", "level", root=project) \
        == data_access.column_stats("from-csv", "level", root=project)


def _typed() -> pd.DataFrame:
    """Types a CSV doesn't keep, with gaps that fall in some row groups and not others."""
    return pd.DataFrame({
        "count": pd.array([1, 2, None, 4, 5, 6], dtype="Int64"),
        "small": np.array([1, 2, 3, 4, 5, 6], dtype="int16"),
        "seen": pd.array([True, None, False, True, True, False], dtype="boolean"),
        "when": pd.to_datetime(["2020-01-01 00:00", None, "2020-03-01 12:30", "2021-01-01 00:00", "2021-06-01 00:00", None]),
        "day": [datetime.date(2020, 1, d) for d in range(1, 7)],
        "zoned": pd.to_datetime(["2020-01-01"] * 6).tz_localize("Australia/Sydney"),
        "grade": pd.Categorical(["a", "b", None, "a", "c", "c"]),
        "level": [0.5, float("nan"), 1.5, 2.5, float("nan"), 3.5],
        "note": ["x", None, "z", "x", "", None],
        "took": pd.to_timedelta([1, 2, None, 4, 5, 6], unit="s"),
    })


def test_types_and_gaps_are_one_table_whole_and_a_row_group_at_a_time(project: Path, tmp_path: Path) -> None:
    file = tmp_path / "typed.parquet"
    _typed().to_parquet(file, index=False, row_group_size=2)
    dataset, _ = ds_ops.add_dataset(file, root=project)
    assert [(c.name, c.dtype) for c in dataset.columns] == [
        ("count", "int64"), ("small", "int64"), ("seen", "bool"), ("when", "datetime"), ("day", "datetime"),
        ("zoned", "datetime"), ("grade", "category"), ("level", "float64"), ("note", "string"),
        # A duration is none of a column's listed types, so it is described as any such column is.
        ("took", "string")]
    assert [c.dtype for c in infer_column_specs(pd.DataFrame({"took": pd.to_timedelta([1], unit="s")}))] == ["string"]
    table = data_access.load("typed", project).table
    assert dataset.table_fingerprint == table_fingerprint(as_table(table))
    # A whole number or true/false stays one where a value is missing; with none missing it is the plain type.
    assert str(table["count"].dtype) == "Int64" and table["count"].isna().sum() == 1
    assert str(table["seen"].dtype) == "boolean" and table["small"].dtype == np.dtype("int16")
    assert table["day"].iloc[5] == pd.Timestamp("2020-01-06")
    assert table["took"].iloc[1] == pd.Timedelta(seconds=2) and pd.isna(table["took"].iloc[2])
    assert list(table["grade"].astype(object).where(table["grade"].notna(), None)) == ["a", "b", None, "a", "c", "c"]
    # However the same rows are divided into row groups, it is the same table.
    again = tmp_path / "again" / "typed.parquet"
    again.parent.mkdir()
    _typed().to_parquet(again, index=False, row_group_size=4)
    assert _parquet_tables.describe(again).fingerprint == dataset.table_fingerprint


def test_an_index_pandas_wrote_is_a_column_in_the_files_order(project: Path, tmp_path: Path, csv_file: Path) -> None:
    """What pandas wrote beside the schema isn't read: the table is the file's columns, as a scan gives them."""
    file = tmp_path / "indexed.parquet"
    pd.read_csv(csv_file).set_index("site").to_parquet(file)
    dataset, _ = ds_ops.add_dataset(file, root=project)
    assert [c.name for c in dataset.columns] == pq.read_schema(file).names == ["year", "level", "wet", "note", "site"]
    table = data_access.load("indexed", project).table
    assert list(table.columns) == [c.name for c in dataset.columns] and isinstance(table.index, pd.RangeIndex)
    assert dataset.table_fingerprint == table_fingerprint(as_table(table))


def test_a_file_with_no_rows_registers(project: Path, tmp_path: Path, csv_file: Path) -> None:
    file = tmp_path / "none.parquet"
    pd.read_csv(csv_file).iloc[:0].to_parquet(file, index=False)
    dataset, _ = ds_ops.add_dataset(file, root=project)
    assert dataset.rows == 0 and len(dataset.columns) == 5
    assert dataset.table_fingerprint == _loaded_fingerprint(project, "none")


@PROPERTY
@given(
    whole=st.lists(st.one_of(st.none(), st.integers(-2 ** 40, 2 ** 40)), min_size=0, max_size=12),
    group=st.integers(1, 5),
    data=st.data(),
)
def test_the_fingerprint_read_in_parts_is_the_whole_tables(whole: list[int | None], group: int, data) -> None:
    """For any values, gaps and division into row groups: what registering records is the fingerprint of
    the table the loader reads."""
    rows = len(whole)
    column = st.lists(st.one_of(st.none(), st.floats(allow_nan=False, width=32)), min_size=rows, max_size=rows)
    words = st.lists(st.one_of(st.none(), st.text(max_size=3)), min_size=rows, max_size=rows)
    truths = st.lists(st.one_of(st.none(), st.booleans()), min_size=rows, max_size=rows)
    table = pa.table({"whole": pa.array(whole, pa.int64()), "decimal": pa.array(data.draw(column), pa.float64()),
                      "text": pa.array(data.draw(words), pa.string()), "truth": pa.array(data.draw(truths), pa.bool_())})
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "any.parquet"
        pq.write_table(table, file, row_group_size=group)
        described = _parquet_tables.describe(file)
        assert described.rows == rows
        assert described.fingerprint == table_fingerprint(as_table(_parquet_tables.read(file)))


# ── Versions ────────────────────────────────────────────────────────────────────────────────────────


def test_the_same_file_again_changes_nothing_and_a_changed_one_is_a_new_version(
        project: Path, tmp_path: Path, csv_file: Path, parquet_file: Path) -> None:
    first, _ = ds_ops.add_dataset(parquet_file, root=project)
    was, commits = first.fingerprint, _commits(project)
    same, sha = ds_ops.add_dataset(parquet_file, root=project)
    assert sha is None and _commits(project) == commits and same.fingerprint == was

    pd.read_csv(csv_file).assign(level=lambda t: t["level"] + 1).to_parquet(parquet_file, index=False)
    newer, sha = ds_ops.add_dataset(parquet_file, root=project)
    assert sha is not None and newer.fingerprint != was
    assert [h.fingerprint for h in newer.history] == [was]
    assert newer.table_stored_as == newer.fingerprint
    assert newer.table_fingerprint == _loaded_fingerprint(project, "levels") != first.table_fingerprint

    # The same name registered from CSV afterwards is a version like any other, with a copy of its own.
    as_csv, sha = ds_ops.add_dataset(csv_file, root=project)
    assert sha is not None and as_csv.format == "csv" and len(as_csv.history) == 2
    assert as_csv.table_stored_as not in (None, as_csv.fingerprint)


# ── What is refused ─────────────────────────────────────────────────────────────────────────────────


def _refused(project: Path, file: Path) -> str:
    objects, commits = store.status(project).objects, _commits(project)
    with pytest.raises(ValueError) as refused:
        ds_ops.add_dataset(file, root=project)
    assert store.status(project).objects == objects and _commits(project) == commits  # nothing stored
    assert ds_ops.list_datasets(project) == []
    return str(refused.value)


@pytest.mark.parametrize(("column", "said"), [
    (pa.array([[1, 2], [3]], pa.list_(pa.int64())), "column 'odd' is nested (list<"),
    (pa.array([{"a": 1}, {"a": 2}], pa.struct([("a", pa.int64())])), "column 'odd' is nested (struct<"),
    (pa.array([b"\x00", b"\x01"], pa.binary()), "column 'odd' is of type binary, which a table's fingerprint"),
    (pa.array([datetime.time(1), datetime.time(2)], pa.time64("us")), "column 'odd' is of type time64[us]"),
])
def test_a_column_that_is_not_a_tables_is_refused_saying_why(project: Path, tmp_path: Path, column, said: str) -> None:
    file = tmp_path / "odd.parquet"
    pq.write_table(pa.table({"fine": pa.array([1, 2]), "odd": column}), file)
    message = _refused(project, file)
    assert message.startswith("odd.parquet can't be registered as a table: ") and said in message


def test_a_folder_of_parts_is_refused_saying_why(project: Path, tmp_path: Path, parquet_file: Path) -> None:
    for name in ("levels-parts.parquet", "by-year"):
        folder = tmp_path / name
        (folder / "year=2000").mkdir(parents=True)
        (folder / "year=2000" / "part-0.parquet").write_bytes(parquet_file.read_bytes())
        message = _refused(project, folder)
        assert message.startswith(f"{name} is a folder of Parquet files, and a table dataset is one Parquet file")


def test_a_file_that_is_not_parquet_is_refused_saying_why(project: Path, tmp_path: Path) -> None:
    file = tmp_path / "not.parquet"
    file.write_text("site,year\na,2000\n", encoding="utf-8")
    assert _refused(project, file).startswith("not.parquet can't be read as a Parquet file (")


def test_two_columns_of_one_name_are_refused(project: Path, tmp_path: Path) -> None:
    file = tmp_path / "twice.parquet"
    pq.write_table(pa.Table.from_arrays([pa.array([1]), pa.array([2])], names=["a", "a"]), file)
    assert "two columns are named 'a'" in _refused(project, file)


def test_without_pyarrow_it_says_what_to_install(project: Path, parquet_file: Path, monkeypatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "pyarrow", None)
    with pytest.raises(ImportError, match=r"pip install 'latris\[data\]'"):
        ds_ops.add_dataset(parquet_file, root=project)


# ── The command and the route ───────────────────────────────────────────────────────────────────────


def test_data_add_registers_a_parquet_file(project: Path, parquet_file: Path, monkeypatch) -> None:
    from latris.cli.app import app

    monkeypatch.chdir(project)
    result = CliRunner().invoke(app, ["--json", "data", "add", str(parquet_file)])
    assert result.exit_code == 0, result.output
    added = json.loads(result.output)
    dataset = added.get("result", added)
    assert dataset["format"] == "parquet" and dataset["rows"] == 4 and dataset["kind"] == "table"
    shown = CliRunner().invoke(app, ["data", "show", "levels"])
    assert shown.exit_code == 0 and "parquet" in shown.output, shown.output


def test_an_uploaded_parquet_file_is_registered(project: Path, parquet_file: Path) -> None:
    from latris.server.app import create_app

    client = TestClient(create_app(project_root=project))
    answer = client.post("/api/datasets/upload",
                         files={"file": ("levels.parquet", parquet_file.read_bytes(), "application/octet-stream")})
    assert answer.status_code == 201, answer.text
    dataset = answer.json()["result"]
    assert (dataset["name"], dataset["format"], dataset["rows"]) == ("levels", "parquet", 4)
    assert dataset["location"] == "levels.parquet"
    nested = pa.table({"odd": pa.array([[1], [2]], pa.list_(pa.int64()))})
    sink = pa.BufferOutputStream()
    pq.write_table(nested, sink)
    refused = client.post("/api/datasets/upload",
                          files={"file": ("odd.parquet", sink.getvalue().to_pybytes(), "application/octet-stream")})
    assert refused.status_code == 422 and "nested" in refused.text


# ── Types pyarrow's defaults read otherwise, in a lazy step ─────────────────────────────────────────

TYPED_STEPS = '''
import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds

KEPT = {pa.int64(): pd.Int64Dtype(), pa.int16(): pd.Int16Dtype(), pa.bool_(): pd.BooleanDtype()}


def whole(table):
    return table


def as_handed_whole(table: ds.Dataset):
    """The scan turned into pandas as the table is handed whole: the step says so in its conversion."""
    return table.to_table().to_pandas(types_mapper=KEPT.get, date_as_object=False, ignore_metadata=True)


def by_default(table: ds.Dataset):
    return table.to_table().to_pandas()
'''


def test_a_lazy_step_over_types_with_gaps_records_the_same_input_and_can_return_the_same_table(
        project: Path, tmp_path: Path) -> None:
    """A lazy step is handed the file as it is, and turning it into pandas is the step's own code. Its
    input's fingerprint is the eager step's whatever it does; its output's is too when it converts as the
    table is handed whole. pyarrow's defaults give another table for these types (a whole number with a gap
    becomes a decimal), and the record says so: a different output fingerprint, never a silent match."""
    from latris.operations import recipes

    file = tmp_path / "typed.parquet"
    _typed().set_index("small").to_parquet(file, row_group_size=2)  # an index pandas wrote, too
    registered, _ = ds_ops.add_dataset(file, root=project)
    steps = ProjectPaths(project).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "typed.py").write_text(TYPED_STEPS, encoding="utf-8")
    recipes.create_recipe("typed", datasets={"typed": "typed"}, outputs=["eager", "lazy", "default"], root=project,
                          steps=[{"name": name, "run": f"steps/typed.py:{run}", "inputs": {"table": "typed"}}
                                 for name, run in (("eager", "whole"), ("lazy", "as_handed_whole"))]
                          + [{"name": "default", "run": "steps/typed.py:by_default", "inputs": {"table": "typed"},
                              "params": {}}])
    outcome, _ = recipes.run("typed", root=project)
    runs = {r.step: r for r in outcome.runs}
    eager, lazy, default = runs["eager"], runs["lazy"], runs["default"]
    assert eager.succeeded and lazy.succeeded, (eager.error, lazy.error)
    assert eager.inputs == lazy.inputs == default.inputs == {"table": registered.table_fingerprint}
    assert lazy.output == eager.output == registered.table_fingerprint
    # By default the dates come back as Python dates, which no table holds: the step fails, saying which column.
    assert not default.succeeded and "day" in (default.error or "")


# ── A run on a host's runner ────────────────────────────────────────────────────────────────────────


def test_a_hosted_run_reads_a_parquet_dataset_as_a_run_here_does(project: Path, parquet_file: Path, tmp_path: Path) -> None:
    """The request carries the dataset's file and its format, and the runner's folder reads it by that
    format: the record it sends back is the one a run here writes."""
    from latris.operations import recipe_edit, recipe_runner, recipes
    from tests.testing.fake_runner import FakeRunner

    registered, _ = ds_ops.add_dataset(parquet_file, root=project)
    steps = ProjectPaths(project).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "river.py").write_text("def wet(table):\n    return table[table['wet']]\n", encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=project)
    git.run_git(["commit", "-m", "steps"], cwd=project)
    recipe_edit.new_recipe("wet-years", root=project)
    recipe_edit.add_dataset("wet-years", "levels", root=project)
    recipe_edit.add_step("wet-years", "wet", run="steps/river.py:wet", inputs={"table": "levels"}, root=project)
    recipe_edit.set_output("wet-years", "wet", root=project)

    request, files = recipe_runner.request_for_run("wet-years", root=project)
    [(name, item)] = request.inputs.items()
    assert (name, item.format, item.kind) == ("levels", "parquet", "table") and list(files) == [registered.fingerprint]
    runner = FakeRunner(tmp_path / "sandbox")
    run = recipe_runner.start_run(runner, "wet-years", root=project)
    runner.start(run.run_id)
    runner.finish(run.run_id)
    assert recipe_runner.follow(runner, run.run_id, project).state == "finished"
    done = recipe_runner.settle(runner, run.run_id, project)
    assert done.settled, done
    [hosted] = recipes.list_runs(root=project)
    assert hosted.succeeded and hosted.isolated and hosted.rows == 2
    assert hosted.inputs == {"table": registered.table_fingerprint}
    outcome, _ = recipes.run("wet-years", root=project, fresh=True)
    [here] = outcome.runs
    assert (here.output, here.inputs, here.stored_as) == (hosted.output, hosted.inputs, hosted.stored_as)
