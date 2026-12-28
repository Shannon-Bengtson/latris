"""Datasets in the store (#363; docs/engineering/DATA.md → "No data in git", "Datasets"): registering one puts
its bytes in the store and commits its registration; changed bytes under the same name are a new version; the
bytes never reach git."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from latris.operations import data_access
from latris.operations import datasets as ds_ops
from latris.operations.init import init_project
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from latris.schema.common import Check, HumanActor
from tests.properties import PROPERTY

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

SAMPLE = "name,age,score\nAlice,30,85.5\nBob,,92.0\nCarol,25,\nDave,35,78.0\n"


@pytest.fixture
def project(tmp_path: Path, git_identity):
    root = tmp_path / "demo"
    init_project(root, statement="Q?")
    return root


@pytest.fixture
def sample_csv(tmp_path: Path) -> Path:
    """A small CSV file, outside the project."""
    p = tmp_path / "sample.csv"
    p.write_text(SAMPLE, encoding="utf-8", newline="")
    return p


@pytest.fixture
def sample_tsv(tmp_path: Path) -> Path:
    p = tmp_path / "survey.tsv"
    p.write_text("id\tresponse\tregion\n1\thigh\tnorth\n2\tlow\tsouth\n3\tmedium\tnorth\n", encoding="utf-8",
                 newline="")
    return p


def _commit_count(root: Path) -> int:
    return int(git.run_git(["rev-list", "--count", "HEAD"], cwd=root).stdout.strip())


def _tracked(root: Path) -> list[str]:
    return git.run_git(["ls-files"], cwd=root).stdout.split()


# ---------------------------------------------------------------------------
# Adding one
# ---------------------------------------------------------------------------


class TestAdd:
    def test_the_bytes_go_to_the_store_and_the_registration_is_committed(self, project, sample_csv) -> None:
        before = _commit_count(project)
        dataset, sha = ds_ops.add_dataset(sample_csv, root=project)

        assert dataset.name == "sample" and dataset.kind == "table" and dataset.format == "csv"
        assert dataset.rows == 4 and [c.name for c in dataset.columns] == ["name", "age", "score"]
        assert dataset.fingerprint == "sha256:" + hashlib.sha256(SAMPLE.encode()).hexdigest()
        assert dataset.size == len(SAMPLE.encode()) and dataset.retrieved_at is not None
        assert store.has(project, dataset.fingerprint)
        assert store.path(project, dataset.fingerprint).read_bytes() == sample_csv.read_bytes()
        assert _commit_count(project) == before + 1 and sha is not None and len(sha) == 40
        changed = git.run_git(["show", "--name-only", "--format=", "HEAD"], cwd=project).stdout.split()
        assert changed == ["data/datasets.yaml"]

    def test_nothing_is_written_under_data_but_the_registration(self, project, sample_csv) -> None:
        ds_ops.add_dataset(sample_csv, root=project)
        data = ProjectPaths(project).data_dir
        assert sorted(p.relative_to(data).as_posix() for p in data.rglob("*") if p.is_file()) == ["datasets.yaml"]
        assert not (data / "files").exists()
        assert not any(".graph-tooling/store" in f for f in _tracked(project))

    def test_where_it_came_from(self, project, sample_csv) -> None:
        outside, _ = ds_ops.add_dataset(sample_csv, root=project)
        assert outside.location == "sample.csv"  # outside the project: its name, never this machine's path
        inside = project / "raw" / "inside.csv"
        inside.parent.mkdir()
        inside.write_text("a\n1\n", encoding="utf-8")
        assert ds_ops.add_dataset(inside, root=project)[0].location == "raw/inside.csv"
        given, _ = ds_ops.add_dataset(sample_csv, name="given", location="https://example.org/s.csv", root=project)
        assert given.location == "https://example.org/s.csv"

    def test_tsv(self, project, sample_tsv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_tsv, root=project)
        assert dataset.name == "survey" and dataset.format == "tsv" and dataset.rows == 3
        assert dataset.columns[0].name == "id"

    def test_custom_name_and_description(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, name="pricing data", description="Test data", root=project)
        assert dataset.name == "pricing data" and dataset.description == "Test data"

    def test_unsupported_format_stores_nothing(self, project, tmp_path) -> None:
        bad = tmp_path / "data.xlsx"
        bad.write_text("not a csv", encoding="utf-8")
        with pytest.raises(ValueError, match="Unsupported"):
            ds_ops.add_dataset(bad, root=project)
        assert store.status(project).objects == 0

    def test_empty_name_is_refused(self, project, sample_csv) -> None:
        with pytest.raises(ValueError, match="must not be empty"):
            ds_ops.add_dataset(sample_csv, name=" ", root=project)

    def test_cited_by_a_reference(self, project, sample_csv) -> None:
        from latris.operations.references import add_reference

        ref, _ = add_reference(bibkey="smith2020", title="Survey", root=project)
        dataset, _ = ds_ops.add_dataset(sample_csv, reference="smith2020", root=project)
        assert dataset.reference_id == ref.id


class TestNewVersion:
    def test_the_same_bytes_again_change_nothing(self, project, sample_csv) -> None:
        first, _ = ds_ops.add_dataset(sample_csv, root=project)
        before = _commit_count(project)
        again, sha = ds_ops.add_dataset(sample_csv, root=project)
        assert sha is None and again == first and _commit_count(project) == before

    def test_changed_bytes_under_the_same_name_are_a_new_version(self, project, sample_csv) -> None:
        first, _ = ds_ops.add_dataset(sample_csv, root=project)
        sample_csv.write_text(SAMPLE + "Erin,41,66.0\n", encoding="utf-8", newline="")
        second, sha = ds_ops.add_dataset(sample_csv, root=project)
        assert sha is not None and second.id == first.id
        assert second.fingerprint != first.fingerprint and second.rows == 5
        assert [(h.fingerprint, h.rows, h.location) for h in second.history] == [(first.fingerprint, 4, "sample.csv")]
        assert store.has(project, first.fingerprint)  # the earlier bytes stay
        assert ds_ops.list_datasets(project) == [second]

    def test_a_new_version_clears_a_persons_check(self, project, sample_csv) -> None:
        from latris.repo.yaml_io import dump_model, load_model
        from latris.schema import DatasetLibrary

        ds_ops.add_dataset(sample_csv, root=project)
        paths = ProjectPaths(project)
        library = load_model(DatasetLibrary, paths.data_datasets_yaml)
        library.entries[0].checked = Check(author=HumanActor(name="Ada"))
        dump_model(library, paths.data_datasets_yaml)
        sample_csv.write_text("name\nZed\n", encoding="utf-8")
        changed, _ = ds_ops.add_dataset(sample_csv, root=project)
        assert changed.checked is None


# ---------------------------------------------------------------------------
# List / get / remove
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# The copy of a table, made when it is registered (#438)
# ---------------------------------------------------------------------------


def _csv(tmp_path: Path, name: str, columns: dict) -> Path:
    import pandas as pd

    file = tmp_path / name
    pd.DataFrame(columns).to_csv(file, index=False, sep="\t" if name.endswith(".tsv") else ",")
    return file


def _of_many_types(rows: int = 100) -> dict:
    """Columns of every type a CSV file gives a table, with gaps: text (dates and categories are text in a
    CSV file), whole numbers, decimals with missing values, true and false, a column that is whole numbers
    for its first rows and decimals later, text missing for its first rows, and a column with no value."""
    import numpy as np
    import pandas as pd

    at = np.arange(rows)
    return {
        "site": [f"site {i % 7}" for i in at],
        "day": pd.date_range("2020-01-01", periods=rows).astype(str),
        "grade": [["low", "high", None][i % 3] for i in at],
        "count": at * 3,
        "level": np.where(at % 4 == 0, np.nan, np.sqrt(at)),
        "open": at % 2 == 0,
        "late.decimal": [float(i) if i < 60 else i + 0.5 for i in at],
        "late text": [None if i < 60 else f"note {i}" for i in at],
        "nothing": [None] * rows,
        "big": 2 ** 60 + at,
    }


class TestTableCopy:
    @pytest.fixture(autouse=True)
    def _small_batches(self, monkeypatch) -> None:
        from latris.operations import _table_copy

        monkeypatch.setattr(_table_copy, "BATCH_ROWS", 16)  # several batches in a table this small

    @pytest.mark.parametrize("name", ["many.csv", "many.tsv"])
    def test_the_copy_is_the_table_the_loader_reads(self, project, tmp_path, name) -> None:
        import pandas as pd
        import pyarrow.parquet as pq

        from latris.operations._table_identity import as_table, table_fingerprint
        from latris.operations._tables import infer_column_specs

        dataset, _ = ds_ops.add_dataset(_csv(tmp_path, name, _of_many_types()), root=project)
        assert dataset.table_stored_as is not None and dataset.table_fingerprint is not None
        loaded = as_table(data_access.load(dataset.name, project).table)
        assert dataset.table_fingerprint == table_fingerprint(loaded)
        assert dataset.table_fingerprint != dataset.fingerprint  # the table's, not the file's bytes'
        copy = store.path(project, dataset.table_stored_as)
        assert table_fingerprint(as_table(pd.read_parquet(copy))) == dataset.table_fingerprint
        assert pq.ParquetFile(copy).num_row_groups == -(-100 // 16)  # a row group to a batch
        # What the registration says of the table is what reading it whole says.
        assert dataset.rows == len(loaded) == 100
        assert dataset.columns == infer_column_specs(loaded)
        assert ds_ops.get_dataset(dataset.id, root=project) == dataset  # and the file holds both
        text = ProjectPaths(project).data_datasets_yaml.read_text(encoding="utf-8")
        assert "table_stored_as:" in text and "table_fingerprint:" in text

    def test_registering_never_reads_the_table_whole(self, project, tmp_path, monkeypatch) -> None:
        from latris.operations import _table_copy, _tables

        def whole(*args, **kwargs):
            raise AssertionError("the table was read whole")

        monkeypatch.setattr(_tables, "read_table", whole)
        largest: list[int] = []
        real = _tables.read_table_batches

        def counted(file_path, fmt, rows, **how):
            for batch in real(file_path, fmt, rows, **how):
                largest.append(len(batch))
                yield batch

        monkeypatch.setattr(_tables, "read_table_batches", counted)
        dataset, _ = ds_ops.add_dataset(_csv(tmp_path, "many.csv", _of_many_types(1000)), root=project)
        assert dataset.rows == 1000 and dataset.table_stored_as is not None
        assert max(largest) == _table_copy.BATCH_ROWS  # never more than a batch of rows at once

    def test_a_new_version_has_a_copy_of_its_own(self, project, tmp_path) -> None:
        first, _ = ds_ops.add_dataset(_csv(tmp_path, "a.csv", {"x": [1, 2, 3]}), name="x", root=project)
        was = (first.fingerprint, first.table_stored_as, first.table_fingerprint)
        second, sha = ds_ops.add_dataset(_csv(tmp_path, "b.csv", {"x": [1, 2, 4]}), name="x", root=project)
        assert sha is not None and second.id == first.id
        assert second.table_stored_as not in (None, was[1]) and second.table_fingerprint not in (None, was[2])
        assert [h.fingerprint for h in second.history] == [was[0]]  # the earlier bytes, as before
        assert store.has(project, was[0]) and store.has(project, was[1])  # nothing is taken from the store

    @pytest.mark.parametrize("columns", [
        {"site": [f"site {i % 7}" for i in range(50)], "count": list(range(50))},  # copied a batch at a time
        {"large": [2 ** 60] * 30 + [0.5] * 20},  # copied from the whole table
    ], ids=["in batches", "from the whole table"])
    def test_without_pyarrow_a_table_registers_as_it_did_and_has_no_copy(
            self, project, tmp_path, columns, monkeypatch) -> None:
        """Registering a table never needed pyarrow (pandas alone reads a CSV file). Without it there is no
        copy, and the dataset registers as before; registered again where pyarrow is, it gets one."""
        import builtins

        from latris.operations._tables import infer_column_specs

        file = _csv(tmp_path, "plain.csv", columns)
        before = store.status(project).objects
        real = builtins.__import__
        refused: list[str] = []

        def without_pyarrow(name, globals=None, *args, **kwargs):
            # Latris's own imports of pyarrow fail, as where it isn't installed. (A pandas that was imported
            # with pyarrow there keeps using it, so the module can't simply be taken away under it.)
            if name.split(".")[0] == "pyarrow" and str((globals or {}).get("__name__", "")).startswith("latris"):
                refused.append(name)
                raise ModuleNotFoundError("No module named 'pyarrow'")
            return real(name, globals, *args, **kwargs)

        with monkeypatch.context() as without:
            without.setattr(builtins, "__import__", without_pyarrow)
            dataset, sha = ds_ops.add_dataset(file, root=project)
        assert refused  # registering did ask for it
        assert sha is not None
        assert dataset.table_stored_as is None and dataset.table_fingerprint is None
        assert store.status(project).objects == before + 1  # its bytes alone
        loaded = data_access.load("plain", project).table
        assert dataset.rows == len(loaded) == 50 and dataset.columns == infer_column_specs(loaded)
        assert "table_" not in ProjectPaths(project).data_datasets_yaml.read_text(encoding="utf-8")

        again, sha = ds_ops.add_dataset(file, root=project)
        assert sha is not None and again.table_stored_as is not None and again.history == []

    def test_a_copy_that_holds_another_table_is_replaced_when_the_file_is_registered_again(
            self, project, sample_csv) -> None:
        """A copy made where the file reads as another table (another pandas) is what a run refuses to read
        beside the table read whole; registering the same file again replaces it with the table as it reads
        here, in a commit that isn't a new version."""
        from latris.operations import _table_copy
        from latris.repo.yaml_io import dump_model, load_model
        from latris.schema import DatasetLibrary

        first, _ = ds_ops.add_dataset(sample_csv, root=project)
        table = data_access.load("sample", project).table
        decimals = [name for name in table.columns if table[name].dtype == "float64"]
        elsewhere = _table_copy.from_table(project, table.astype({decimals[0]: "float32"}))
        assert elsewhere is not None and elsewhere[1] != first.table_fingerprint
        file = ProjectPaths(project).data_datasets_yaml
        library = load_model(DatasetLibrary, file)
        library.entries[0].table_stored_as, library.entries[0].table_fingerprint = elsewhere
        library.entries[0].checked = Check(author=HumanActor(name="Ada"))
        dump_model(library, file)
        git.add_all(project)
        git.commit(project, "The copy as made elsewhere, and a person's check")
        before = _commit_count(project)

        again, sha = ds_ops.add_dataset(sample_csv, root=project)
        assert sha is not None and _commit_count(project) == before + 1
        assert (again.table_stored_as, again.table_fingerprint) == (first.table_stored_as, first.table_fingerprint)
        assert again.history == []  # the same bytes: not a new version
        assert again.checked is None  # but the registration names another copy than the one a person checked
        assert ds_ops.add_dataset(sample_csv, root=project) == (again, None)

    def test_a_dataset_registered_before_gets_its_copy_when_registered_again(self, project, sample_csv) -> None:
        from latris.repo.yaml_io import dump_model, load_model
        from latris.schema import DatasetLibrary

        first, _ = ds_ops.add_dataset(sample_csv, root=project)
        copy, table = first.table_stored_as, first.table_fingerprint
        assert copy is not None
        file = ProjectPaths(project).data_datasets_yaml
        library = load_model(DatasetLibrary, file)
        library.entries[0].table_stored_as = library.entries[0].table_fingerprint = None
        library.entries[0].checked = Check(author=HumanActor(name="Ada"))
        dump_model(library, file)  # as an earlier Latris registered it, and a person has checked it
        assert "table_" not in file.read_text(encoding="utf-8")
        git.add_all(project)
        git.commit(project, "As registered before copies, and a person's check")
        before = _commit_count(project)
        assert ds_ops.get_dataset("sample", root=project).table_stored_as is None

        again, sha = ds_ops.add_dataset(sample_csv, root=project)
        assert sha is not None and _commit_count(project) == before + 1
        assert (again.table_stored_as, again.table_fingerprint) == (copy, table)
        assert again.history == []  # the same bytes: not a new version
        assert again.checked is None  # but the registration says more than what a person checked
        assert ds_ops.add_dataset(sample_csv, root=project) == (again, None)  # and a third time changes nothing

    def test_a_sign_off_given_before_copies_existed_stands_until_the_dataset_gets_one(self, project, sample_csv) -> None:
        """A registration with no copy says what it said before the two fields existed (they are left out
        of the file while unset), so a sign-off about the dataset given by an earlier Latris still stands;
        registering the file again gives it the copy, which is a change to the registration, and the
        sign-off then reads as given for an earlier state (PROVENANCE.md → "What a sign-off covers")."""
        from latris.operations import maturity
        from latris.repo.yaml_io import dump_model, load_model
        from latris.schema import DatasetLibrary

        paths = ProjectPaths(project)
        first, _ = ds_ops.add_dataset(sample_csv, root=project)
        library = load_model(DatasetLibrary, paths.data_datasets_yaml)
        library.entries[0].table_stored_as = library.entries[0].table_fingerprint = None
        dump_model(library, paths.data_datasets_yaml)  # as an earlier Latris registered it
        earlier = ds_ops.get_dataset("sample", root=project)
        said = earlier.model_dump(mode="json", exclude=set(maturity._PROVENANCE_FIELDS))
        assert said.pop("table_stored_as") is None and said.pop("table_fingerprint") is None
        assert maturity.fingerprint_of(earlier) == maturity._digest(said)  # as it was hashed before the fields
        signed = maturity.signoff_fingerprint(first.id, paths)

        again, _ = ds_ops.add_dataset(sample_csv, root=project)
        assert again.table_stored_as is not None
        assert maturity.signoff_fingerprint(first.id, paths) != signed
        library = load_model(DatasetLibrary, paths.data_datasets_yaml)
        library.entries[0].table_stored_as = library.entries[0].table_fingerprint = None
        dump_model(library, paths.data_datasets_yaml)
        assert maturity.signoff_fingerprint(first.id, paths) == signed  # put back exactly, it stands again

    @pytest.mark.parametrize("columns", [
        {"code": ["x"] * 30 + ["12"] + ["y"] * 19},        # text, one value of which reads as a number alone
        {"flag": ["x"] * 30 + ["True"] + ["y"] * 19},      # or as true
        {"mixed": [1] * 30 + ["x"] * 20},                  # numbers in some batches, text in others
        {"written": ["007", "1.50", "1e3"] * 10 + ["A17"] + [""] * 19},  # numbers written in ways a number forgets
        {"either": [True] * 20 + [1] * 20 + [None] * 10},  # true and false in some batches, numbers in others
        {"late": [None] * 20 + [3] * 20 + ["x"] * 10},     # nothing, then numbers, then text
        {"padded": ["x"] * 20 + ["0" * 30 + "1"] * 20 + ["y"] * 10},  # a small number written with many digits
        {"zeros": ["x"] * 20 + ["0" * 5000 + "1"] * 20 + ["y"] * 10},  # and with more than Python reads as a number
    ], ids=lambda columns: next(iter(columns)))
    def test_a_column_that_is_text_in_some_batch_is_text_and_is_copied_a_batch_at_a_time(
            self, project, tmp_path, columns, monkeypatch) -> None:
        """Values that don't all read as numbers (or as true and false) in one batch don't in the whole
        column, so the loader gives text, each value as the file writes it, and the copy is made from the
        batches with that column read as text: nothing is read whole (#518)."""
        import pandas as pd

        from latris.operations import _tables
        from latris.operations._table_identity import as_table, table_fingerprint
        from latris.operations._tables import infer_column_specs
        from latris.schema.datasets import ColumnSpec

        [name] = columns
        file = _csv(tmp_path, "odd.csv", {"at": list(range(50)), **columns})
        written = file.read_text(encoding="utf-8").splitlines()[1:]
        real = _tables.read_table
        with monkeypatch.context() as never_whole:
            never_whole.setattr(_tables, "read_table", lambda *a: pytest.fail("the table was read whole"))
            dataset, _ = ds_ops.add_dataset(file, root=project)
        assert dataset.columns == [ColumnSpec(name="at", dtype="int64"), ColumnSpec(name=name, dtype="string")]
        loaded = as_table(real(file, "csv"))
        assert dataset.columns == infer_column_specs(loaded) and dataset.rows == len(loaded) == 50
        values = [None if pd.isna(value) else value for value in loaded[name]]
        assert values == [line.split(",", 1)[1] or None for line in written]  # as the file writes each
        assert dataset.table_fingerprint == table_fingerprint(loaded)
        assert dataset.table_fingerprint == table_fingerprint(as_table(data_access.load("odd", project).table))
        copy = pd.read_parquet(store.path(project, dataset.table_stored_as))
        assert table_fingerprint(as_table(copy)) == dataset.table_fingerprint

    @pytest.mark.parametrize("columns", [
        {"large": [2 ** 60] * 30 + [0.5] * 20},            # whole numbers a decimal can't hold, among decimals
        {"huge": [2 ** 63 + 5] * 50},                      # past the largest whole number a signed type holds
        {"past": ["x"] * 30 + [str(2 ** 64)] + ["y"] * 19},  # the same, written among text
        {"endless": ["x"] * 30 + ["7" * 5000] + ["y"] * 19},  # digits past what Python will read as a number
    ], ids=lambda columns: next(iter(columns)))
    def test_a_table_the_batches_cannot_settle_is_copied_from_the_whole_table(
            self, project, tmp_path, columns, monkeypatch) -> None:
        """Where a batch's own values can't settle the type reading the file whole gives a column, the file is
        read whole, as registering always read it, and the copy is that table: the loader's own."""
        import pandas as pd

        from latris.operations import _tables
        from latris.operations._table_identity import as_table, table_fingerprint
        from latris.operations._tables import infer_column_specs

        whole: list[Path] = []
        real = _tables.read_table
        monkeypatch.setattr(_tables, "read_table", lambda file, fmt: whole.append(file) or real(file, fmt))
        dataset, _ = ds_ops.add_dataset(_csv(tmp_path, "odd.csv", columns), root=project)
        assert len(whole) == 1  # read whole, once, to register it
        loaded = as_table(data_access.load("odd", project).table)
        assert dataset.table_fingerprint == table_fingerprint(loaded)
        copy = pd.read_parquet(store.path(project, dataset.table_stored_as))
        assert table_fingerprint(as_table(copy)) == dataset.table_fingerprint
        assert dataset.rows == len(loaded) == 50 and dataset.columns == infer_column_specs(loaded)

    def test_a_file_with_no_rows_or_more_fields_than_its_header_is_copied_from_the_whole_table(
            self, project, tmp_path) -> None:
        from latris.operations._table_identity import as_table, table_fingerprint

        empty = tmp_path / "empty.csv"
        empty.write_text("a,b\n", encoding="utf-8")
        indexed = tmp_path / "indexed.csv"  # pandas takes the first field of each row as an index, which no table has
        indexed.write_text("a,b\n" + "".join(f"row {i},{i},{i}\n" for i in range(40)), encoding="utf-8")
        for file, rows in ((empty, 0), (indexed, 40)):
            dataset, _ = ds_ops.add_dataset(file, root=project)
            loaded = as_table(data_access.load(dataset.name, project).table)
            assert dataset.rows == len(loaded) == rows
            assert dataset.table_stored_as is not None
            assert dataset.table_fingerprint == table_fingerprint(loaded)

    @pytest.mark.parametrize("columns", [
        {"open": [True] * 30 + [None] * 20},               # true and false with gaps
    ], ids=lambda columns: next(iter(columns)))
    def test_a_table_with_no_fingerprint_has_no_copy_and_is_registered_as_before(
            self, project, tmp_path, columns) -> None:
        """A column pandas reads as mixed values has no type a table's fingerprint covers, whole or in
        batches: no run can read such a dataset as a table today, and it gets no copy. (Numbers among text
        are no longer such a column: the test above.)"""
        from latris.operations._table_identity import TableTypeError, as_table, table_fingerprint
        from latris.operations._tables import infer_column_specs

        before = store.status(project).objects
        dataset, _ = ds_ops.add_dataset(_csv(tmp_path, "odd.csv", columns), root=project)
        loaded = data_access.load("odd", project).table
        with pytest.raises(TableTypeError):
            table_fingerprint(as_table(loaded))
        assert dataset.table_stored_as is None and dataset.table_fingerprint is None
        assert store.status(project).objects == before + 1  # its bytes alone
        assert dataset.rows == len(loaded) == 50 and dataset.columns == infer_column_specs(loaded)
        assert "table_" not in ProjectPaths(project).data_datasets_yaml.read_text(encoding="utf-8")

    def test_a_file_that_is_not_a_table_stores_nothing(self, project, tmp_path) -> None:
        bad = tmp_path / "bad.csv"
        bad.write_text("a,b\n1,2\n" + "3,4,5,6\n" * 3, encoding="utf-8")
        with pytest.raises(ValueError):
            ds_ops.add_dataset(bad, root=project)
        assert store.status(project).objects == 0

    def test_a_grid_or_shapes_has_no_table_copy(self, project, sample_csv) -> None:
        from latris.schema import Dataset

        assert Dataset.model_fields["table_stored_as"].default is None
        assert Dataset.model_fields["table_fingerprint"].default is None
        loaded = Dataset.model_validate(ds_ops.add_dataset(sample_csv, root=project)[0].model_dump(
            exclude={"table_stored_as", "table_fingerprint"}))
        assert loaded.table_stored_as is None and loaded.table_fingerprint is None  # a file written before reads


class TestListGetRemove:
    def test_list_empty(self, project) -> None:
        assert ds_ops.list_datasets(project) == []

    def test_list_empty_when_dataset_library_missing(self, project) -> None:
        (project / "data" / "datasets.yaml").unlink()
        assert ds_ops.list_datasets(project) == []

    def test_get_by_name_and_id(self, project, sample_csv) -> None:
        added, _ = ds_ops.add_dataset(sample_csv, root=project)
        assert ds_ops.get_dataset("SAMPLE", root=project).id == added.id
        assert ds_ops.get_dataset(added.id, root=project).name == "sample"

    def test_get_not_found(self, project) -> None:
        with pytest.raises(ValueError, match="not found"):
            ds_ops.get_dataset("nonexistent", root=project)

    def test_remove_takes_the_registration_and_leaves_the_bytes(self, project, sample_csv) -> None:
        added, _ = ds_ops.add_dataset(sample_csv, root=project)
        removed, sha = ds_ops.remove_dataset(added.id, root=project)
        assert removed.id == added.id and ds_ops.list_datasets(project) == [] and len(sha) == 40
        assert store.has(project, added.fingerprint)

    def test_remove_not_found(self, project) -> None:
        with pytest.raises(ValueError, match="not found"):
            ds_ops.remove_dataset("nonexistent", root=project)


# ---------------------------------------------------------------------------
# A column has one type, whatever the file's size (#518)
# ---------------------------------------------------------------------------

# pandas, left to itself, reads a file of one column in parts of this many rows and joins them (its
# ``low_memory``: 2**20 values to a part, rounded down to a power of two below it), so a file must be
# longer than this for a column to come back as numbers in one part and text in another.
_PANDAS_PART = 2 ** 19

SAME = '''
def same(table):
    """The table as it is."""
    return table
'''


def _as_pandas_read_it_before(file: Path) -> Any:
    """*file* as the loader read it before #518: pandas dividing a large file as it chooses."""
    import warnings

    import pandas as pd

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", pd.errors.DtypeWarning)
        return pd.read_csv(file, sep=",", keep_default_na=True)


class TestOneTypeWhateverTheSize:
    def test_a_large_column_of_numbers_with_some_text_is_text_and_a_step_reads_it(self, project, tmp_path) -> None:
        import pandas as pd

        from latris.operations import recipes
        from latris.operations._table_identity import as_table, table_fingerprint
        from latris.operations._tables import read_table
        from latris.schema.datasets import ColumnSpec

        codes = [str(i) for i in range(_PANDAS_PART + 1000)] + ["A17"]
        file = tmp_path / "codes.csv"
        file.write_text("code\n" + "\n".join(codes) + "\n", encoding="utf-8")
        # The file is one that pandas, dividing it, reads as mixed values: what no step could be handed.
        assert {type(value) for value in _as_pandas_read_it_before(file)["code"]} == {int, str}

        in_memory = table_fingerprint(as_table(pd.DataFrame({"code": pd.Series(codes, dtype=read_table(
            _csv(tmp_path, "small.csv", {"code": ["1", "2", "A17"]}), "csv")["code"].dtype)})))
        dataset, _ = ds_ops.add_dataset(file, root=project)
        assert dataset.columns == [ColumnSpec(name="code", dtype="string")]
        assert dataset.rows == len(codes)
        assert dataset.table_stored_as is not None and dataset.table_fingerprint == in_memory  # its copy (#438)
        assert table_fingerprint(as_table(data_access.load("codes", project).table)) == in_memory

        steps = ProjectPaths(project).data_steps_dir
        steps.mkdir(parents=True, exist_ok=True)
        (steps / "same.py").write_text(SAME, encoding="utf-8")
        recipes.create_recipe("kept", datasets={"codes": "codes"}, outputs=["kept"], root=project, steps=[
            {"name": "kept", "run": "steps/same.py:same", "inputs": {"table": "codes"}}])
        outcome, _ = recipes.run("kept", root=project)
        assert outcome.succeeded, [run.error for run in outcome.runs]
        [run] = outcome.runs
        assert run.inputs == {"table": in_memory} and run.output == in_memory
        assert [(column.name, column.type) for column in run.columns] == [("code", "string")]
        assert run.rows == len(codes)

    def test_a_small_file_and_a_large_one_give_the_column_the_same_type(self, tmp_path) -> None:
        from latris.operations._tables import infer_column_specs, read_table

        small = _csv(tmp_path, "small.csv", {"code": ["1017", "1018", "A17"]})
        large = tmp_path / "large.csv"
        large.write_text("code\n" + "1017\n" * (_PANDAS_PART + 1000) + "A17\n", encoding="utf-8")
        assert infer_column_specs(read_table(small, "csv")) == infer_column_specs(read_table(large, "csv"))
        assert set(read_table(large, "csv")["code"]) == {"1017", "A17"}

    def test_columns_that_each_read_as_one_type_are_the_table_they_were(self, tmp_path) -> None:
        """Whole numbers, decimals with gaps, true and false, and text, in a file long enough for pandas to
        have divided it: the same table, with the same fingerprint, as before the loader settled a column's
        type from all of its values."""
        import numpy as np
        import pandas as pd

        from latris.operations._table_identity import as_table, table_fingerprint
        from latris.operations._tables import infer_column_specs, read_table

        rows = _PANDAS_PART // 4 + 5000  # four columns: a part is a quarter as many rows
        at = np.arange(rows)
        file = tmp_path / "plain.csv"
        pd.DataFrame({
            "count": at * 3,
            "level": np.where(at % 4 == 0, np.nan, np.sqrt(at)),
            "open": at % 2 == 0,
            "site": [f"site {i % 7}" for i in at],
        }).to_csv(file, index=False)
        before, now = _as_pandas_read_it_before(file), read_table(file, "csv")
        pd.testing.assert_frame_equal(now, before, check_exact=True)
        assert [str(dtype) for dtype in now.dtypes] == [str(dtype) for dtype in before.dtypes]
        assert table_fingerprint(as_table(now)) == table_fingerprint(as_table(before))
        assert [spec.dtype for spec in infer_column_specs(now)] == ["int64", "float64", "bool", "string"]

    @pytest.mark.parametrize("columns", [_of_many_types(), {"x": [1, 2, 3]}, {"name": ["a", None, "c"]}],
                             ids=["many types", "whole numbers", "text"])
    def test_a_small_file_is_the_table_it_was(self, tmp_path, columns) -> None:
        import pandas as pd

        from latris.operations._tables import read_table

        file = _csv(tmp_path, "small.csv", columns)
        pd.testing.assert_frame_equal(read_table(file, "csv"), _as_pandas_read_it_before(file), check_exact=True)


_VALUES = st.sampled_from([
    "0", "7", "007", "-3", "+5", "1.5", "1.50", "1e3", ".5", "inf", "-inf", "1.5e400", "0x10", "1_000",  # numbers, or nearly
    "9007199254740993", "9223372036854775807", "9223372036854775808", "-9223372036854775809",  # at the edges
    "18446744073709551615", "18446744073709551616", " 18446744073709551616", "18446744073709551616.0",
    "7" * 5000, "-" + "7" * 5000, "0" * 30 + "1", "-" + "0" * 5000 + "1", "0000000000000000001",  # long, and padded
    "True", "false", "TRUE", "yes", "t",  # true and false, or nearly
    "", "NA", "nan", "NaN", "null", "N/A", "None", " ",  # missing, or nearly
    "x", "A17", " 1", "1 ", "-", "1-2",  # text
])


@PROPERTY
@example(values=["18446744073709551616", "", "1.5"], batch_rows=3)  # pandas keeps the empty value as text
@example(values=["9223372036854775808", "1.5", "", "x"], batch_rows=2)  # the same, across two batches
@example(values=["0x10", "0" * 30 + "1"], batch_rows=1)  # a batch that is one small number, written long
@given(st.lists(_VALUES, min_size=1, max_size=24), st.integers(1, 6))
def test_a_copy_made_from_batches_is_the_table_read_whole(values: list[str], batch_rows: int) -> None:
    """Whatever a column holds and wherever the batches divide it: where the batches settle its type, the
    batches joined are the table the loader reads whole, with its fingerprint. (Where they don't, the copy
    is made from the whole table, which needs no settling.)"""
    import io

    import pandas as pd

    from latris.operations import _table_copy
    from latris.operations._table_identity import TableTypeError, as_table, table_fingerprint
    from latris.operations._tables import read_table, read_table_batches

    text = "at,v\n" + "".join(f"{at},{value}\n" for at, value in enumerate(values))
    seen: set[str] = set()
    for batch in read_table_batches(io.StringIO(text), "csv", batch_rows):
        seen.add(_table_copy._seen(batch["v"]))
    kind = _table_copy._settle(seen)
    if kind is None:
        return
    settled = {"at": "whole", "v": kind}
    as_text = ["v"] if kind == "text" else []
    parts = [_table_copy._as_settled(batch, settled)
             for batch in read_table_batches(io.StringIO(text), "csv", batch_rows, text=as_text)]
    assert all(part is not None for part in parts)
    joined, whole = pd.concat(parts), read_table(io.StringIO(text), "csv")
    assert str(joined["v"].dtype) == str(whole["v"].dtype), (seen, kind)
    try:
        expected = table_fingerprint(as_table(whole))
    except TableTypeError:
        pytest.fail(f"the batches settled {kind} for a column with no fingerprint read whole: {seen}")
    assert table_fingerprint(as_table(joined)) == expected, (seen, kind)


# ---------------------------------------------------------------------------
# Column metadata
# ---------------------------------------------------------------------------


class TestColumnMetadata:
    def test_update_role_and_description(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, root=project)
        updated, _ = ds_ops.update_column_metadata(dataset.id, "name", role="id", root=project)
        assert [c.role for c in updated.columns if c.name == "name"] == ["id"]
        updated, _ = ds_ops.update_column_metadata(dataset.id, "score", description="0-100", root=project)
        assert [c.description for c in updated.columns if c.name == "score"] == ["0-100"]
        assert updated.fingerprint == dataset.fingerprint  # the bytes are never changed

    def test_update_nonexistent_column_fails(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, root=project)
        with pytest.raises(ValueError, match="not found"):
            ds_ops.update_column_metadata(dataset.id, "bogus", role="feature", root=project)


# ---------------------------------------------------------------------------
# Preview and stats, from the store
# ---------------------------------------------------------------------------


class TestPreviewAndStats:  # through the one loader
    def test_preview(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, root=project)
        preview = data_access.preview(dataset.id, root=project)
        assert preview["total_rows"] == 4 and preview["columns"] == ["name", "age", "score"]
        assert len(preview["rows"]) == 4
        page = data_access.preview(dataset.id, offset=1, limit=2, root=project)
        assert len(page["rows"]) == 2 and page["offset"] == 1 and page["total_rows"] == 4

    def test_column_stats(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, root=project)
        stats = data_access.column_stats(dataset.id, "score", root=project)
        assert (stats["name"], stats["count"], stats["nulls"], stats["total"]) == ("score", 3, 1, 4)
        assert stats["mean"] == pytest.approx((85.5 + 92.0 + 78.0) / 3)
