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


def _never_whole(patch) -> list[int]:
    """Replace the reader of a whole table with one that fails, and return the list that the size of every
    batch read from then on is added to."""
    from latris.operations import _tables

    def whole(*args, **kwargs):
        raise AssertionError("the table was read whole")

    sizes: list[int] = []
    real = _tables.read_table_batches

    def counted(file_path, fmt, rows, **how):
        for batch in real(file_path, fmt, rows, **how):
            sizes.append(len(batch))
            yield batch

    patch.setattr(_tables, "read_table", whole)
    patch.setattr(_tables, "read_table_batches", counted)
    return sizes


def _lines(header: str, lines: list[str]) -> str:
    return header + "\n" + "".join(line + "\n" for line in lines)


# Tables that were read whole to be registered until #535, by what makes each unusual: the file's text,
# and whether the table it reads as has a fingerprint (and so a copy).
_UNUSUAL = {
    "whole numbers a decimal can't hold, among decimals": (
        _lines("v", [str(2 ** 60 + 1)] * 30 + ["0.5"] * 20), True),
    "whole numbers a decimal can't hold, with gaps": (
        _lines("at,v", [f"{i},{2 ** 60 + i if i % 7 else ''}" for i in range(50)]), True),
    "whole numbers a decimal can't hold, then none": (
        _lines("at,v", [f"{i},{2 ** 60 + i if i < 16 else ''}" for i in range(50)]), True),
    "a decimal that large": (
        _lines("v", [f"{2 ** 60 + 1}.5"] * 20 + ["3"] * 20 + ["1e300", "-inf"] * 5), True),
    "a decimal that large among text": (
        _lines("v", ["1e300"] * 20 + [f"{2 ** 62}.5"] * 10 + ["x"] * 20), True),
    "whole numbers past the signed range": (
        _lines("v", [str(2 ** 63 + 5)] * 50), True),
    "whole numbers past the signed range in some batches": (
        _lines("v", ["7"] * 20 + [str(2 ** 64 - 1)] + [str(2 ** 60), "+0"] * 14 + ["3"]), True),
    "true and false with gaps": (
        _lines("at,v", [f"{i},{['True', '', 'False'][i % 3]}" for i in range(50)]), False),
    "true and false, then none": (
        _lines("at,v", [f"{i},{'true' if i < 32 else ''}" for i in range(50)]), False),
    "a field more than the header": (
        _lines("a,b", [f"row {i},{i},{i + 0.5 if i > 20 else i}" for i in range(50)]), True),
    "a numbered field more than the header": (
        _lines("a,b", [f"{i},{i},site {i}" for i in range(50)]), True),
    "two fields more than the header": (
        _lines("a,b", [f"p,q{i},{i},{i % 2 == 0}" for i in range(50)]), True),
    "no rows": ("a,b\n", True),
}


class TestTableCopy:
    @pytest.fixture(autouse=True)
    def _small_batches(self, monkeypatch) -> None:
        from latris.operations import _table_copy

        monkeypatch.setattr(_table_copy, "BATCH_ROWS", 16)  # several batches in a table this small

    @pytest.mark.parametrize("kind", list(_UNUSUAL))
    @pytest.mark.parametrize("name", ["odd.csv", "odd.tsv"])
    def test_an_unusual_table_is_registered_a_batch_at_a_time(self, project, tmp_path, kind, name, monkeypatch) -> None:
        """Each of these was read whole to be registered (#438 left them; #535): now none is, no batch is
        larger than the batch size, and what is registered is what reading the file whole gives: the same
        rows and columns, and a copy with the fingerprint of the table the one loader reads, or no copy
        where that table has no fingerprint."""
        import pandas as pd

        from latris.operations import _table_copy, _tables
        from latris.operations._table_identity import TableTypeError, as_table, table_fingerprint
        from latris.operations._tables import infer_column_specs

        text, has_fingerprint = _UNUSUAL[kind]
        file = tmp_path / name
        file.write_text(text.replace(",", "\t") if name.endswith(".tsv") else text, encoding="utf-8")
        before = store.status(project).objects
        with monkeypatch.context() as patch:
            sizes = _never_whole(patch)
            dataset, sha = ds_ops.add_dataset(file, root=project)
        assert sha is not None and sizes and max(sizes) <= _table_copy.BATCH_ROWS
        whole = _tables.read_table(file, _tables.format_of(name))
        loaded = as_table(data_access.load("odd", project).table)
        pd.testing.assert_frame_equal(loaded, as_table(whole), check_exact=True)
        assert dataset.rows == len(loaded) and dataset.columns == infer_column_specs(loaded)
        if not has_fingerprint:
            with pytest.raises(TableTypeError):
                table_fingerprint(loaded)
            assert dataset.table_stored_as is None and dataset.table_fingerprint is None
            assert store.status(project).objects == before + 1  # its bytes alone
            return
        assert dataset.table_fingerprint == table_fingerprint(loaded)
        copy = as_table(pd.read_parquet(store.path(project, dataset.table_stored_as)))
        assert table_fingerprint(copy) == dataset.table_fingerprint
        assert [str(dtype) for dtype in copy.dtypes] == [str(dtype) for dtype in loaded.dtypes] or not len(loaded)
        if len(loaded):  # each value the bytes the loader reads it as, not a nearby one
            for column in loaded.columns:
                assert copy[column].isna().tolist() == loaded[column].isna().tolist()
                if loaded[column].dtype.kind in "fiu":
                    assert copy[column].to_numpy().tobytes() == loaded[column].to_numpy().tobytes()

    @pytest.mark.parametrize(("lines", "minus"), [
        (["-0"] * 16 + [""] * 16 + ["7"] * 18, False),          # whole numbers with gaps: read as whole numbers
        (["-0", ""] * 16 + ["7"] * 18, False),                  # the gaps in the zeros' own batches
        (["-0"] * 16 + ["7", ""] * 8 + ["1.5"] * 18, True),     # decimals: each read from the file's text
        (["-0"] * 16 + ["3.0", ""] * 8 + ["7"] * 18, True),     # decimals, though every value is whole
        (["-0"] * 16 + [str(2 ** 53 + 1), ""] * 8 + ["7.00"] * 18, True),
    ], ids=["with gaps", "gaps beside it", "among decimals", "among whole decimals", "among large whole decimals"])
    def test_a_zero_written_with_a_minus_sign_is_the_zero_the_loader_reads(
            self, project, tmp_path, lines, minus, monkeypatch) -> None:
        """pandas reads a column of whole numbers with gaps as whole numbers and then holds them as decimals,
        so ``-0`` is 0.0; among decimals it reads each value from its text, so ``-0`` is -0.0. A batch of
        whole numbers holds 0 either way, and the copy has to hold the one the loader reads: the two have
        different bytes, and so different fingerprints."""
        import numpy as np
        import pandas as pd

        from latris.operations import _table_copy
        from latris.operations._table_identity import as_table, table_fingerprint

        file = tmp_path / "zero.csv"
        file.write_text(_lines("at,v", [f"{at},{value}" for at, value in enumerate(lines)]), encoding="utf-8")
        with monkeypatch.context() as patch:
            sizes = _never_whole(patch)
            dataset, _ = ds_ops.add_dataset(file, root=project)
        assert max(sizes) <= _table_copy.BATCH_ROWS
        loaded = as_table(data_access.load("zero", project).table)
        assert bool(np.signbit(loaded["v"].to_numpy()[0])) is minus
        copy = pd.read_parquet(store.path(project, dataset.table_stored_as))
        assert copy["v"].to_numpy().tobytes() == loaded["v"].to_numpy().tobytes()
        assert dataset.table_fingerprint == table_fingerprint(loaded) == table_fingerprint(as_table(copy))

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

    @pytest.mark.parametrize(("columns", "in_batches"), [
        ({"site": [f"site {i % 7}" for i in range(50)], "count": list(range(50))}, True),
        ({"large": [2 ** 60] * 30 + [0.5] * 20, "id": [2 ** 63 + 5] * 50}, True),
        ({"past": ["x"] * 30 + [str(2 ** 64)] + ["y"] * 19}, False),  # one the batches can't settle
    ], ids=["an ordinary table", "an unusual one", "from the whole table"])
    def test_without_pyarrow_a_table_registers_as_it_did_and_has_no_copy(
            self, project, tmp_path, columns, in_batches, monkeypatch) -> None:
        """Registering a table never needed pyarrow (pandas alone reads a CSV file). Without it there is no
        copy, and the dataset registers as before, its rows and columns counted from the batches: the table
        isn't read whole (#535), except one the batches can't settle. Registered again where pyarrow is, it
        gets its copy."""
        import builtins

        from latris.operations import _table_copy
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
            sizes = _never_whole(without) if in_batches else []
            without.setattr(builtins, "__import__", without_pyarrow)
            dataset, sha = ds_ops.add_dataset(file, root=project)
        assert refused  # registering did ask for it
        assert not in_batches or max(sizes) <= _table_copy.BATCH_ROWS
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

    @pytest.mark.parametrize(("lines", "has_fingerprint"), [
        (["x"] * 30 + [str(2 ** 64)] + ["y"] * 19, True),      # past the signed range, written among text
        (["x"] * 30 + ["7" * 5000] + ["y"] * 19, True),        # digits past what Python will read as a number
        ([str(2 ** 63 + 5)] * 30 + [""] * 20, True),           # past the signed range, with gaps
        ([""] * 20 + [str(2 ** 63 + 5)] * 30, True),           # the same, the gaps first
        ([str(2 ** 63 + 5)] * 30 + ["-3"] * 20, True),         # among numbers below zero
        ([str(2 ** 63 + 5)] * 30 + ["-0"] * 20, True),         # and a zero written as one
        ([str(2 ** 63 + 5)] * 30 + ["0.5"] * 20, True),        # among decimals
        (["0.5", str(2 ** 64)] * 25, True),                    # held as a decimal in every batch
        (["1e300"] * 20 + [str(2 ** 64)] + ["x"] * 29, True),  # among decimals and text
        ([str(2 ** 64)] * 30 + ["3"] * 20, False),             # past what an unsigned type holds
        ([str(-2 ** 63 - 1)] * 50, False),                     # and past the signed range below zero
    ], ids=["among text", "endless", "with gaps", "after gaps", "among negatives", "minus zero", "among decimals",
            "as a decimal", "among decimals and text", "past unsigned", "past signed below zero"])
    def test_a_whole_number_past_the_signed_range_is_left_to_the_whole_read(
            self, project, tmp_path, lines, has_fingerprint, monkeypatch) -> None:
        """What pandas makes of a column holding a whole number its whole-number type can't hold depends on
        what else the column holds and in what order, so no batch's own values settle it. Unless the column
        is unsigned throughout, the file is read whole, as registering always read it, and the copy is that
        table: the loader's own (DATA.md → "Datasets" says so; whether these may stay read whole is #553)."""
        import pandas as pd

        from latris.operations import _tables
        from latris.operations._table_identity import TableTypeError, as_table, table_fingerprint
        from latris.operations._tables import infer_column_specs

        file = tmp_path / "odd.csv"
        file.write_text(_lines("at,v", [f"{at},{value}" for at, value in enumerate(lines)]), encoding="utf-8")
        whole: list[Path] = []
        real = _tables.read_table
        monkeypatch.setattr(_tables, "read_table", lambda file, fmt: whole.append(file) or real(file, fmt))
        dataset, _ = ds_ops.add_dataset(file, root=project)
        assert len(whole) == 1  # read whole, once, to register it
        loaded = as_table(data_access.load("odd", project).table)
        assert dataset.rows == len(loaded) == 50 and dataset.columns == infer_column_specs(loaded)
        if not has_fingerprint:
            with pytest.raises(TableTypeError):
                table_fingerprint(loaded)
            assert dataset.table_stored_as is None and dataset.table_fingerprint is None
            return
        assert dataset.table_fingerprint == table_fingerprint(loaded)
        copy = pd.read_parquet(store.path(project, dataset.table_stored_as))
        assert table_fingerprint(as_table(copy)) == dataset.table_fingerprint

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
    "1152921504606846977", "1152921504606846977.5", "4611686018427387905", "4611686018427387904.5", "1e300",
    "9223372036854775813", "-0", "+0", "9223372036854775808.5", "-9223372036854775809.0",
    "7" * 5000, "-" + "7" * 5000, "0" * 30 + "1", "-" + "0" * 5000 + "1", "0000000000000000001",  # long, and padded
    "True", "false", "TRUE", "yes", "t",  # true and false, or nearly
    "", "NA", "nan", "NaN", "null", "N/A", "None", " ",  # missing, or nearly
    "x", "A17", " 1", "1 ", "-", "1-2",  # text
])


@PROPERTY
@example(values=["18446744073709551616", "", "1.5"], batch_rows=3)  # pandas keeps the empty value as text
@example(values=["9223372036854775808", "1.5", "", "x"], batch_rows=2)  # the same, across two batches
@example(values=["0x10", "0" * 30 + "1"], batch_rows=1)  # a batch that is one small number, written long
@example(values=["1152921504606846977", "", "0.5"], batch_rows=1)  # a whole number a decimal can't hold, among decimals
@example(values=["9223372036854775813", "-0", "7"], batch_rows=1)  # unsigned in one batch, a minus sign in another
@example(values=["1.5", "18446744073709551616", "", "x"], batch_rows=2)  # past the range, held as a decimal in its batch
@example(values=["-0", ""], batch_rows=1)  # whole numbers with a gap: read as whole numbers, so 0.0
@example(values=["-0", "7", "", "1.5"], batch_rows=2)  # among decimals: read as decimals, so -0.0
@example(values=["-0", "", "1.50", "7"], batch_rows=1)  # and where no batch shows a decimal that isn't whole
@example(values=["9007199254740993", "", "3"], batch_rows=1)  # past 2**53, with a gap in a batch of its own
@example(values=["True", "", "false"], batch_rows=1)  # true and false with gaps: no fingerprint
@example(values=["True", "", "7"], batch_rows=2)  # and among numbers: text
@given(st.lists(_VALUES, min_size=1, max_size=24), st.integers(1, 6))
def test_a_copy_made_from_batches_is_the_table_read_whole(values: list[str], batch_rows: int) -> None:
    """Whatever a column holds and wherever the batches divide it: where the batches settle its type, the
    batches joined are the table the loader reads whole, with its fingerprint, each number the same bytes;
    where they settle that it has none, it has none. (Where they don't settle it, the copy is made from the
    whole table, which needs no settling.)"""
    import tempfile

    import pandas as pd

    from latris.operations import _table_copy
    from latris.operations._table_identity import TableTypeError, as_table, table_fingerprint
    from latris.operations._tables import read_table, read_table_batches

    with tempfile.TemporaryDirectory() as folder, pytest.MonkeyPatch.context() as patch:
        patch.setattr(_table_copy, "BATCH_ROWS", batch_rows)
        file = Path(folder) / "values.csv"
        file.write_text("at,v\n" + "".join(f"{at},{value}\n" for at, value in enumerate(values)), encoding="utf-8")
        seen: dict[str, set[str]] = {"v": set()}
        for batch in read_table_batches(file, "csv", batch_rows):
            seen["v"] |= _table_copy._seen(batch["v"])
        _table_copy._confirm(file, "csv", ["v"], seen)
        kind = _table_copy._settle(seen["v"])
        if kind is None:
            return
        whole = read_table(file, "csv")
        if kind == "mixed":
            with pytest.raises(TableTypeError):
                table_fingerprint(as_table(whole))
            return
        settled = {"at": "whole", "v": kind}
        parts = [_table_copy._as_settled(batch, settled)
                 for batch in read_table_batches(file, "csv", batch_rows, **_table_copy._read_as(settled))]
    assert all(part is not None for part in parts)
    joined = pd.concat(parts, ignore_index=True)
    assert str(joined["v"].dtype) == str(whole["v"].dtype), (seen, kind)
    try:
        expected = table_fingerprint(as_table(whole))
    except TableTypeError:
        pytest.fail(f"the batches settled {kind} for a column with no fingerprint read whole: {seen}")
    assert table_fingerprint(as_table(joined)) == expected, (seen, kind)
    if kind != "text":
        assert joined["v"].to_numpy().tobytes() == whole["v"].to_numpy().tobytes(), (seen, kind)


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
