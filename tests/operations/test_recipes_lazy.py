"""Large tables handed to a step lazily (#396; docs/engineering/DATA.md → "Running a recipe").

A step asks by annotating a data input as a pyarrow dataset. It is handed a scan over the input's object
in the store, so only the columns and row groups it uses are read; what the run records is unchanged.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.dataset as pads
import pyarrow.fs as pafs
import pytest

from latris.operations import recipes
from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.schema import StepRun

YEARS = list(range(2000, 2020))
PER_YEAR = 2000  # the rows of one year; the tests store one row group per year

STEPS = '''
"""Steps for the yearly readings. Plain functions: nothing here knows about Latris."""
import pandas as pd
import pyarrow.dataset as ds
from pyarrow.dataset import Dataset


def same(table):
    assert isinstance(table, pd.DataFrame), type(table)
    return table


def one_year(table, *, year):
    assert isinstance(table, pd.DataFrame), type(table)
    return table.loc[table["year"] == year, ["year", "site", "level"]]


def one_year_lazily(table: ds.Dataset, *, year):
    assert isinstance(table, ds.Dataset), type(table)
    return table.to_table(columns=["year", "site", "level"], filter=ds.field("year") == year).to_pandas()


def all_of_it_lazily(table: Dataset):
    return table.to_table().to_pandas()


def against_sites(table: ds.Dataset, sites, *, year):
    """One lazy input and one ordinary one."""
    assert isinstance(sites, pd.DataFrame), type(sites)
    part = table.to_table(columns=["year", "site", "level"], filter=ds.field("year") == year).to_pandas()
    return part.merge(sites, on="site", how="left")


def site_names(table):
    return table[["site"]].drop_duplicates().assign(name=lambda t: "site " + t["site"].astype(str))


def setting_named_like_one(table, *, year: ds.Dataset = None):
    """An annotation on a setting asks for nothing: only data inputs can be lazy."""
    assert isinstance(table, pd.DataFrame), type(table)
    return table.head(3)


def graded(table):
    """A table the store's file format doesn't keep: a category of numbers."""
    table["site"] = table["site"].astype("category")
    return table
'''

# The same request written three other ways: as text, in the file's own names; in quotes; and in full where
# the file imports pyarrow only for a type checker.
AS_TEXT = '''
from __future__ import annotations

import pyarrow.dataset as ds


def one_year_lazily(table: ds.Dataset, *, year):
    assert isinstance(table, ds.Dataset), type(table)
    return table.to_table(columns=["year", "site", "level"], filter=ds.field("year") == year).to_pandas()
'''

NAMED_IN_FULL = '''
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pyarrow.dataset


def one_year_lazily(table: pyarrow.dataset.Dataset, *, year):
    import pyarrow.dataset as ds

    assert isinstance(table, ds.Dataset), type(table)
    return table.to_table(columns=["year", "site", "level"], filter=ds.field("year") == year).to_pandas()


def something_else(table: Dataset, *, year):
    """An annotation that names nothing in the file, and isn't the one written in full, asks for nothing."""
    import pandas as pd

    assert isinstance(table, pd.DataFrame), type(table)
    return table.loc[table["year"] == year, ["year", "site", "level"]]
'''


def _readings() -> pd.DataFrame:
    rng = np.random.default_rng(396)
    rows = len(YEARS) * PER_YEAR
    return pd.DataFrame({
        "year": np.repeat(YEARS, PER_YEAR).astype("int64"),
        "site": np.tile(np.arange(PER_YEAR // 10), len(YEARS) * 10).astype("int64"),
        "level": rng.normal(size=rows),
        "flow": rng.normal(size=rows),
        "note": [f"reading {i}" for i in range(rows)],
    })


def _base(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How high does the river get?")
    csv = base / "readings.csv"
    _readings().to_csv(csv, index=False)
    datasets.upload_dataset(csv, name="readings", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "river.py").write_text(STEPS, encoding="utf-8")
    (steps / "as_text.py").write_text(AS_TEXT, encoding="utf-8")
    (steps / "in_full.py").write_text(NAMED_IN_FULL, encoding="utf-8")
    return root


@pytest.fixture
def root(built_once, monkeypatch) -> Path:
    monkeypatch.setattr(recipes, "ROW_GROUP_ROWS", PER_YEAR)  # a row group per year, in a table this small
    return built_once(_base)


class _CountedFile:
    """A file that adds what is read from it to its filesystem's count."""

    def __init__(self, path: str, counter: _Counting) -> None:
        self._file = open(path, "rb")  # noqa: SIM115 - closed by pyarrow, through close()
        self._counter = counter

    def read(self, size: int = -1) -> bytes:
        data = self._file.read(size)
        self._counter.read += len(data)
        return data

    def __getattr__(self, name: str):
        return getattr(self._file, name)


class _Counting(pafs.FileSystemHandler):
    """The local filesystem, counting the bytes read through it."""

    def __init__(self) -> None:
        self.local = pafs.LocalFileSystem()
        self.read = 0

    def get_type_name(self) -> str:
        return "counting"

    def normalize_path(self, path: str) -> str:
        return path

    def get_file_info(self, paths):
        return self.local.get_file_info(paths)

    def get_file_info_selector(self, selector):
        return self.local.get_file_info(selector)

    def open_input_file(self, path: str):
        return pa.PythonFile(_CountedFile(path, self), mode="r")

    def open_input_stream(self, path: str):
        return pa.PythonFile(_CountedFile(path, self), mode="r")

    def _read_only(self, *args, **kwargs):
        raise NotImplementedError("the counting filesystem only reads")

    create_dir = delete_dir = delete_dir_contents = delete_root_dir_contents = delete_file = _read_only
    move = copy_file = open_output_stream = open_append_stream = _read_only


@pytest.fixture
def counted(monkeypatch) -> _Counting:
    """Every scan the runner opens reads through a filesystem that counts the bytes; nothing else changes."""
    counter = _Counting()
    real = pads.dataset

    def dataset(source, *args, **kwargs):
        kwargs.setdefault("filesystem", pafs.PyFileSystem(counter))
        return real(source, *args, **kwargs)

    monkeypatch.setattr(pads, "dataset", dataset)
    return counter


def _recipe(root: Path, name: str, steps: list[dict], outputs: list[str]) -> None:
    recipes.create_recipe(name, datasets={"readings": "readings"}, outputs=outputs, root=root, steps=steps)


def _run(root: Path, name: str, **kwargs) -> dict[str, StepRun]:
    outcome, _ = recipes.run(name, root=root, **kwargs)
    assert outcome.succeeded, [r.error for r in outcome.runs]
    return {r.step: r for r in outcome.runs}


def _pair(root: Path, lazily: str = "steps/river.py:one_year_lazily") -> tuple[dict[str, StepRun], dict[str, StepRun]]:
    """The same work twice over one stored table: one year kept by a step that asks lazily, and by one that
    doesn't."""
    kept = {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}}
    _recipe(root, "lazily", [kept, {"name": "year", "run": lazily, "inputs": {"table": "kept"},
                                    "params": {"year": 2007}}], ["year"])
    _recipe(root, "eagerly", [kept, {"name": "year", "run": "steps/river.py:one_year", "inputs": {"table": "kept"},
                                     "params": {"year": 2007}}], ["year"])
    return _run(root, "lazily"), _run(root, "eagerly")


def test_a_step_that_keeps_one_year_reads_less_than_the_whole_object(root: Path, counted: _Counting) -> None:
    kept = {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}}
    _recipe(root, "part", [kept, {"name": "year", "run": "steps/river.py:one_year_lazily",
                                  "inputs": {"table": "kept"}, "params": {"year": 2007}}], ["year"])
    _recipe(root, "whole", [kept, {"name": "all", "run": "steps/river.py:all_of_it_lazily",
                                   "inputs": {"table": "kept"}}], ["all"])

    runs = _run(root, "part")
    part, counted.read = counted.read, 0
    size = store.size(root, runs["kept"].stored_as)
    assert runs["year"].rows == PER_YEAR
    # One year of twenty and three columns of five, with the file's footer: well under a fifth of it.
    assert 0 < part < size / 5

    _run(root, "whole")
    # The measure itself is sound: a step that asks for everything reads (about) everything.
    assert counted.read > size * 0.9


def test_the_same_output_fingerprint_lazily_and_eagerly(root: Path) -> None:
    lazily, eagerly = _pair(root)
    assert lazily["year"].output == eagerly["year"].output
    assert lazily["year"].rows == eagerly["year"].rows == PER_YEAR
    assert lazily["year"].columns == eagerly["year"].columns
    # The output is stored as any other, so the object is the same too.
    assert lazily["year"].stored_as == eagerly["year"].stored_as


def test_the_record_is_unchanged_by_laziness(root: Path) -> None:
    lazily, eagerly = _pair(root)
    # An input's fingerprint is the whole table's, however little of it the step read.
    assert lazily["year"].inputs == eagerly["year"].inputs == {"table": lazily["kept"].output}
    differ = {"id", "recipe_id", "recipe", "recipe_commit", "step_id", "started_at", "duration_seconds"}
    assert lazily["year"].model_dump(exclude=differ) == eagerly["year"].model_dump(exclude=differ)


def test_a_step_that_does_not_ask_still_gets_pandas(root: Path, counted: _Counting) -> None:
    # ``same`` and ``one_year`` both assert that what they were handed is a pandas DataFrame.
    _recipe(root, "plain", [
        {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}},
        {"name": "year", "run": "steps/river.py:one_year", "inputs": {"table": "kept"}, "params": {"year": 2007}},
    ], ["year"])
    assert _run(root, "plain")["year"].rows == PER_YEAR
    assert counted.read == 0  # and no scan was opened for it


def test_an_annotation_on_a_setting_asks_for_nothing(root: Path) -> None:
    _recipe(root, "setting", [{"name": "few", "run": "steps/river.py:setting_named_like_one",
                               "inputs": {"table": "readings"}}], ["few"])
    assert _run(root, "setting")["few"].rows == 3


@pytest.mark.parametrize("run", ["steps/as_text.py:one_year_lazily", "steps/in_full.py:one_year_lazily"])
def test_the_annotation_written_as_text(root: Path, run: str) -> None:
    lazily, eagerly = _pair(root, lazily=run)  # each function asserts it was handed a dataset
    assert lazily["year"].output == eagerly["year"].output


def test_an_annotation_that_names_nothing_asks_for_nothing(root: Path) -> None:
    _recipe(root, "unnamed", [{"name": "year", "run": "steps/in_full.py:something_else",
                               "inputs": {"table": "readings"}, "params": {"year": 2007}}], ["year"])
    assert _run(root, "unnamed")["year"].rows == PER_YEAR


def test_a_dataset_is_handed_lazily_from_the_store(root: Path, counted: _Counting, monkeypatch) -> None:
    """A dataset is still read from its committed file, so its table is put in the store and scanned there:
    the scan is over a store object, never over the project's file."""
    _recipe(root, "direct", [{"name": "year", "run": "steps/river.py:one_year_lazily",
                              "inputs": {"table": "readings"}, "params": {"year": 2007}}], ["year"])
    _recipe(root, "direct-eagerly", [{"name": "year", "run": "steps/river.py:one_year",
                                      "inputs": {"table": "readings"}, "params": {"year": 2007}}], ["year"])
    opened: list[Path] = []
    real = recipes._scan

    def scan(project: Path, stored_as: str):
        opened.append(store.path(project, stored_as))
        return real(project, stored_as)

    monkeypatch.setattr(recipes, "_scan", scan)
    lazily = _run(root, "direct")
    eagerly = _run(root, "direct-eagerly")
    assert lazily["year"].output == eagerly["year"].output
    assert lazily["year"].inputs == eagerly["year"].inputs
    objects = ProjectPaths(root).store_objects_dir.resolve()
    assert len(opened) == 1 and opened[0].resolve().is_relative_to(objects)
    assert 0 < counted.read < opened[0].stat().st_size / 5


def test_a_lazy_input_beside_an_ordinary_one(root: Path) -> None:
    _recipe(root, "joined", [
        {"name": "sites", "run": "steps/river.py:site_names", "inputs": {"table": "readings"}},
        {"name": "year", "run": "steps/river.py:against_sites", "inputs": {"table": "readings", "sites": "sites"},
         "params": {"year": 2007}},
    ], ["year"])
    runs = _run(root, "joined")
    assert runs["year"].rows == PER_YEAR
    assert [c.name for c in runs["year"].columns] == ["year", "site", "level", "name"]
    assert runs["year"].inputs == {"table": runs["sites"].inputs["table"], "sites": runs["sites"].output}


def test_one_dataset_read_lazily_by_two_steps_is_stored_once(root: Path) -> None:
    _recipe(root, "twice", [
        {"name": "early", "run": "steps/river.py:one_year_lazily", "inputs": {"table": "readings"},
         "params": {"year": 2001}},
        {"name": "late", "run": "steps/river.py:one_year_lazily", "inputs": {"table": "readings"},
         "params": {"year": 2018}},
    ], ["early", "late"])
    runs = _run(root, "twice")
    assert runs["early"].inputs == runs["late"].inputs
    assert runs["early"].output != runs["late"].output
    assert store.status(root).objects == 3  # the dataset's table, and the two outputs


def test_changed_bytes_in_the_store_are_never_scanned(root: Path, monkeypatch) -> None:
    """The object is re-hashed before a scan is opened over it, like any read from the store."""
    kept = {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}}
    _recipe(root, "changed", [kept, {"name": "year", "run": "steps/river.py:one_year_lazily",
                                     "inputs": {"table": "kept"}, "params": {"year": 2007}}], ["year"])
    real = recipes._scan

    def changed_first(project: Path, stored_as: str):
        # The bytes change between the step that wrote them and the step that asks for them lazily.
        target = store.path(project, stored_as)
        target.chmod(0o644)
        data = bytearray(target.read_bytes())
        data[len(data) // 2] ^= 0xFF
        target.write_bytes(bytes(data))
        return real(project, stored_as)

    monkeypatch.setattr(recipes, "_scan", changed_first)
    outcome, _ = recipes.run("changed", root=root)
    assert [r.step for r in outcome.runs] == ["kept", "year"]
    assert outcome.runs[0].succeeded and not outcome.runs[1].succeeded
    assert "failed verification" in (outcome.runs[1].error or "")


def test_a_dataset_the_store_does_not_keep_fails_the_step_that_asked_lazily(root: Path, monkeypatch) -> None:
    """A dataset's table is stored to be scanned; one that doesn't read back as it was fails that step, and
    says which column, like an output that doesn't."""
    real = recipes._dataset_table

    def with_a_category(paths, dataset_id):
        table = real(paths, dataset_id)
        table["site"] = table["site"].astype("category")
        return table

    monkeypatch.setattr(recipes, "_dataset_table", with_a_category)
    _recipe(root, "unkept", [{"name": "year", "run": "steps/river.py:one_year_lazily",
                              "inputs": {"table": "readings"}, "params": {"year": 2007}}], ["year"])
    outcome, _ = recipes.run("unkept", root=root)
    assert not outcome.succeeded
    assert "site" in (outcome.runs[-1].error or "")


def test_stored_tables_keep_the_row_groups_they_had() -> None:
    """The row group size is written out, and is what pyarrow used when none was given: a table stored
    before this was written has the same bytes."""
    import io

    assert recipes.ROW_GROUP_ROWS == 1024 * 1024
    table = _readings()
    before, now = io.BytesIO(), io.BytesIO()
    table.to_parquet(before, engine="pyarrow", index=False)
    table.to_parquet(now, engine="pyarrow", index=False, row_group_size=recipes.ROW_GROUP_ROWS)
    assert before.getvalue() == now.getvalue()
