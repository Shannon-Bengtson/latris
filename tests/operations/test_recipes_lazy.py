"""Large tables handed to a step lazily (#396; docs/engineering/DATA.md → "Running a recipe").

A step asks by annotating a data input as a pyarrow dataset. It is handed a scan over the input's object
in the store, so only the columns and row groups it uses are read; what the run records is unchanged.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as pads
import pytest

from latris.operations import _table_copy, _tables, data_access, data_kinds, datasets, recipes
from latris.operations.commit import auto_commit
from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import Dataset, DatasetLibrary, StepRun
from tests.store_objects import remove_object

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


def one_year_lazily_quoted(table: "ds.Dataset", *, year):
    return one_year_lazily(table, year=year)


def all_of_it_lazily(table: Dataset):
    return table.to_table().to_pandas()


def opens_the_stored_copy(table, *, place):
    """Handed the readings whole, opens a stored object it was told of, as a step reaching past its input."""
    with open(place, "rb") as handle:
        handle.read(4)
    return table


def opens_its_scan(table: ds.Dataset):
    """Opens the file its scan reads, as Python sees it (pyarrow's own reads raise no event)."""
    for place in table.files:
        with open(place, "rb") as handle:
            handle.read(4)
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

# In quotes, in a file whose annotations are text already: text twice over.
QUOTED_AS_TEXT = AS_TEXT.replace("table: ds.Dataset", 'table: "ds.Dataset"')

# In quotes and in full, where the name means nothing while the file runs.
QUOTED_IN_FULL = '''
from __future__ import annotations


def one_year_lazily(table: "pyarrow.dataset.Dataset", *, year):
    import pyarrow.dataset as ds

    assert isinstance(table, ds.Dataset), type(table)
    return table.to_table(columns=["year", "site", "level"], filter=ds.field("year") == year).to_pandas()


def text_that_names_itself(table: "'table'", *, year):
    """Text that only ever stands for more text asks for nothing."""
    import pandas as pd

    assert isinstance(table, pd.DataFrame), type(table)
    return table.loc[table["year"] == year, ["year", "site", "level"]]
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
    datasets.add_dataset(csv, name="readings", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "river.py").write_text(STEPS, encoding="utf-8")
    (steps / "as_text.py").write_text(AS_TEXT, encoding="utf-8")
    (steps / "in_full.py").write_text(NAMED_IN_FULL, encoding="utf-8")
    (steps / "quoted_as_text.py").write_text(QUOTED_AS_TEXT, encoding="utf-8")
    (steps / "quoted_in_full.py").write_text(QUOTED_IN_FULL, encoding="utf-8")
    return root


@pytest.fixture
def root(built_once, monkeypatch) -> Path:
    monkeypatch.setattr(data_kinds, "ROW_GROUP_ROWS", PER_YEAR)  # a row group per year, in a table this small
    monkeypatch.setattr(_table_copy, "BATCH_ROWS", PER_YEAR)  # and in the copy registering the dataset makes
    return built_once(_base)


def _registered_before_the_copy(root: Path) -> str:
    """Leave the dataset registered as it was before a table had a copy in the store (#438): neither field,
    committed. Returns the copy's object, which stays in the store, named by nothing."""
    file = ProjectPaths(root).data_datasets_yaml
    library = load_model(DatasetLibrary, file)
    [dataset] = library.entries
    copy = dataset.table_stored_as
    assert copy is not None
    dataset.table_stored_as = dataset.table_fingerprint = None
    dump_model(library, file)
    assert "table_stored_as" not in file.read_text(encoding="utf-8")  # the file as an earlier Latris wrote it
    auto_commit(root, subject="The dataset as registered before its table had a copy", paths=[file])
    return copy


_PROCESS_IO = Path("/proc/self/io")
counts_reads = pytest.mark.skipif(not _PROCESS_IO.is_file(), reason="needs the system's count of bytes this process read")


def _bytes_read(counter: int) -> int:
    """The bytes this process has read from files so far, as the system counts them (Linux), read again from
    *counter*, the count's file opened before the run: a step is stopped for opening a file while it runs
    (#395), and this is read while it runs. Reading an open file raises no event."""
    text = os.pread(counter, 4096, 0).decode("ascii")
    for line in text.splitlines():
        if line.startswith("rchar:"):
            return int(line.split()[1])
    raise AssertionError("the system gave no count of bytes read")


@pytest.fixture
def read_by(monkeypatch) -> Iterator[dict[str, int]]:
    """By step name, the bytes the process read while that step's function ran: what the step itself read,
    and none of the runner's own reading before it (loading the dataset, re-hashing the stored object)."""
    read: dict[str, int] = {}
    real = recipes._call
    counter = os.open(_PROCESS_IO, os.O_RDONLY)

    def call(function, step, tables):
        before = _bytes_read(counter)
        try:
            return real(function, step, tables)
        finally:
            read[step.name] = _bytes_read(counter) - before

    monkeypatch.setattr(recipes, "_call", call)
    try:
        yield read
    finally:
        os.close(counter)


@pytest.fixture
def scanned(monkeypatch) -> list[pads.Dataset]:
    """Each scan the runner handed a step, in order."""
    handed: list[pads.Dataset] = []
    real = recipes._scan

    def scan(project: Path, stored_as: str):
        handed.append(real(project, stored_as))
        return handed[-1]

    monkeypatch.setattr(data_kinds, "_scan", scan)
    return handed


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


@counts_reads
def test_a_step_that_keeps_one_year_reads_less_than_the_whole_object(root: Path, read_by: dict[str, int]) -> None:
    kept = {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}}
    _recipe(root, "part", [kept, {"name": "year", "run": "steps/river.py:one_year_lazily",
                                  "inputs": {"table": "kept"}, "params": {"year": 2007}}], ["year"])
    _recipe(root, "whole", [kept, {"name": "all", "run": "steps/river.py:all_of_it_lazily",
                                   "inputs": {"table": "kept"}}], ["all"])

    runs = _run(root, "part")
    size = store.size(root, runs["kept"].stored_as)
    assert runs["year"].rows == PER_YEAR
    # One year of twenty and three columns of five, with the file's footer: about a seventh of the file
    # as measured (pyarrow reads a little around what it needs), where everything would be all of it.
    assert 0 < read_by["year"] < size / 3

    _run(root, "whole")
    # The measure itself is sound: a step that asks for everything reads (about) everything.
    assert read_by["all"] > size * 0.9


def test_a_filter_on_the_year_rules_out_every_other_row_group(root: Path, scanned: list[pads.Dataset]) -> None:
    """The same saving counted in row groups, which every system can count: of the stored table's twenty,
    the step's filter leaves one to read."""
    kept = {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}}
    _recipe(root, "part", [kept, {"name": "year", "run": "steps/river.py:one_year_lazily",
                                  "inputs": {"table": "kept"}, "params": {"year": 2007}}], ["year"])
    runs = _run(root, "part")
    [handed] = scanned
    [file] = handed.files  # that one object, and nothing else
    assert Path(file).resolve() == store.path(root, runs["kept"].stored_as).resolve()
    [fragment] = handed.get_fragments()
    assert len(fragment.split_by_row_group()) == len(YEARS)
    assert len(fragment.split_by_row_group(pads.field("year") == 2007)) == 1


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
    # The step's fingerprint covers which function runs (``one_year_lazily`` or ``one_year``), so it differs,
    # and so does the project's commit in its code identity, since each run commits; the code's files don't.
    differ = {"id", "recipe_id", "recipe", "recipe_commit", "step_id", "started_at", "duration_seconds",
              "fingerprint", "code"}
    assert lazily["year"].model_dump(exclude=differ) == eagerly["year"].model_dump(exclude=differ)
    assert lazily["year"].code is not None and eagerly["year"].code is not None
    assert lazily["year"].code.files == eagerly["year"].code.files
    assert lazily["year"].fingerprint != eagerly["year"].fingerprint


def test_a_lazy_step_is_reused_like_any_other(root: Path, scanned: list[pads.Dataset]) -> None:
    """Its fingerprint is the whole input's, so a second run with nothing changed reuses it and opens no scan."""
    kept = {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}}
    _recipe(root, "part", [kept, {"name": "year", "run": "steps/river.py:one_year_lazily",
                                  "inputs": {"table": "kept"}, "params": {"year": 2007}}], ["year"])
    first = _run(root, "part")
    assert len(scanned) == 1
    outcome, _ = recipes.run("part", root=root)
    assert outcome.succeeded and set(outcome.reused) == {"kept", "year"}
    assert {r.step: r.output for r in outcome.runs}["year"] == first["year"].output
    assert len(scanned) == 1  # nothing was read again
    again, _ = recipes.run("part", root=root, fresh=True)
    assert again.succeeded and again.reused == [] and len(scanned) == 2


def test_a_step_that_does_not_ask_still_gets_pandas(root: Path, scanned: list[pads.Dataset]) -> None:
    # ``same`` and ``one_year`` both assert that what they were handed is a pandas DataFrame.
    _recipe(root, "plain", [
        {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}},
        {"name": "year", "run": "steps/river.py:one_year", "inputs": {"table": "kept"}, "params": {"year": 2007}},
    ], ["year"])
    assert _run(root, "plain")["year"].rows == PER_YEAR
    assert scanned == []  # and no scan was opened for it


def test_an_annotation_on_a_setting_asks_for_nothing(root: Path) -> None:
    _recipe(root, "setting", [{"name": "few", "run": "steps/river.py:setting_named_like_one",
                               "inputs": {"table": "readings"}}], ["few"])
    assert _run(root, "setting")["few"].rows == 3


@pytest.mark.parametrize("run", [
    "steps/as_text.py:one_year_lazily",  # from __future__ import annotations
    "steps/river.py:one_year_lazily_quoted",  # in quotes
    "steps/quoted_as_text.py:one_year_lazily",  # both: text twice over
    "steps/in_full.py:one_year_lazily",  # in full, the import under TYPE_CHECKING
    "steps/quoted_in_full.py:one_year_lazily",  # in full and in quotes, pyarrow not imported by the file
])
def test_the_annotation_written_as_text(root: Path, run: str) -> None:
    lazily, eagerly = _pair(root, lazily=run)  # each function asserts it was handed a dataset
    assert lazily["year"].output == eagerly["year"].output


@pytest.mark.parametrize("run", ["steps/in_full.py:something_else", "steps/quoted_in_full.py:text_that_names_itself"])
def test_an_annotation_that_names_nothing_asks_for_nothing(root: Path, run: str) -> None:
    _recipe(root, "unnamed", [{"name": "year", "run": run, "inputs": {"table": "readings"},
                               "params": {"year": 2007}}], ["year"])
    assert _run(root, "unnamed")["year"].rows == PER_YEAR


def _directly(root: Path) -> None:
    """One year kept straight from the dataset, by a step that asks lazily and by one that doesn't."""
    _recipe(root, "direct", [{"name": "year", "run": "steps/river.py:one_year_lazily",
                              "inputs": {"table": "readings"}, "params": {"year": 2007}}], ["year"])
    _recipe(root, "direct-eagerly", [{"name": "year", "run": "steps/river.py:one_year",
                                      "inputs": {"table": "readings"}, "params": {"year": 2007}}], ["year"])


def test_a_dataset_is_handed_lazily_from_the_copy_it_was_registered_with(
        root: Path, scanned: list[pads.Dataset], monkeypatch) -> None:
    """A dataset's object is its registered bytes, not Parquet; registering it put a Parquet copy of its table
    in the store and recorded the table's fingerprint (#438). A step that asks lazily scans that copy, and
    its input's fingerprint is the registration's: the runner reads no table, and puts none in the store."""
    _directly(root)
    registered = datasets.get_dataset("readings", root=root)
    assert registered.table_stored_as is not None and registered.table_fingerprint is not None
    eagerly = _run(root, "direct-eagerly")
    objects = store.status(root).objects

    def no_table(*args, **kwargs):
        raise AssertionError("the runner read the dataset's table to hand it over lazily")

    monkeypatch.setattr(data_access, "load_source", no_table)
    monkeypatch.setattr(_tables, "read_table", no_table)
    lazily = _run(root, "direct")
    assert lazily["year"].output == eagerly["year"].output
    assert lazily["year"].inputs == eagerly["year"].inputs == {"table": registered.table_fingerprint}
    assert lazily["year"].stored_as == eagerly["year"].stored_as and store.status(root).objects == objects
    [handed] = scanned
    [file] = handed.files  # that one object, and nothing else
    assert Path(file).resolve() == store.path(root, registered.table_stored_as).resolve()
    [fragment] = handed.get_fragments()
    assert len(fragment.split_by_row_group()) == len(YEARS)
    assert len(fragment.split_by_row_group(pads.field("year") == 2007)) == 1


@counts_reads
def test_a_step_that_keeps_one_year_of_a_dataset_reads_less_than_its_whole_copy(
        root: Path, read_by: dict[str, int], monkeypatch) -> None:
    """The saving for a dataset, as for a step's output: while it runs, a step that keeps one year reads a
    fraction of the copy. Before it runs the runner reads no table at all (the test above); what it does
    read of the copy is the store's own check of its bytes, hashed a block at a time and never held."""
    _directly(root)
    _recipe(root, "whole", [{"name": "all", "run": "steps/river.py:all_of_it_lazily",
                             "inputs": {"table": "readings"}}], ["all"])
    size = store.size(root, datasets.get_dataset("readings", root=root).table_stored_as)
    monkeypatch.setattr(data_access, "load_source", lambda *a, **k: pytest.fail("the dataset's table was read"))
    runs = _run(root, "direct")
    assert runs["year"].rows == PER_YEAR
    assert 0 < read_by["year"] < size / 3
    _run(root, "whole")
    assert read_by["all"] > size * 0.9  # the measure is sound: asking for everything reads (about) everything


def _from_parquet(root: Path, tmp_path: Path) -> Dataset:
    """The readings registered a second time, from a Parquet file with a row group per year (#494), and the
    same two recipes over that dataset."""
    file = tmp_path / "readings.parquet"
    data_access.load("readings", root).table.to_parquet(file, index=False, row_group_size=PER_YEAR)
    registered, _ = datasets.add_dataset(file, name="readings-parquet", root=root)
    for name, run in (("parquet", "one_year_lazily"), ("parquet-eagerly", "one_year"), ("parquet-whole", "all_of_it_lazily")):
        step = {"name": "year", "run": f"steps/river.py:{run}", "inputs": {"table": "readings"}}
        if run != "all_of_it_lazily":
            step["params"] = {"year": 2007}
        recipes.create_recipe(name, datasets={"readings": "readings-parquet"}, outputs=["year"], root=root,
                              steps=[step])
    return registered


def test_a_parquet_dataset_is_handed_lazily_as_a_scan_over_its_own_object(
        root: Path, tmp_path: Path, scanned: list[pads.Dataset], monkeypatch) -> None:
    """A table registered from a Parquet file is kept as that file (#494): a step that asks lazily scans the
    dataset's own object, no copy is made at registration or by the run, no table is read to prepare it, and
    its input and output fingerprints are the ones the same step has eagerly, and the CSV dataset's."""
    from_csv = datasets.get_dataset("readings", root=root)
    objects = store.status(root).objects
    registered = _from_parquet(root, tmp_path)
    assert store.status(root).objects == objects + 1  # the file itself, and nothing beside it
    assert registered.table_stored_as == registered.fingerprint
    assert registered.table_fingerprint == from_csv.table_fingerprint
    eagerly = _run(root, "parquet-eagerly")
    objects = store.status(root).objects

    def no_table(*args, **kwargs):
        raise AssertionError("the runner read the dataset's table to hand it over lazily")

    monkeypatch.setattr(data_access, "load_source", no_table)
    lazily = _run(root, "parquet")
    assert lazily["year"].output == eagerly["year"].output
    assert lazily["year"].inputs == eagerly["year"].inputs == {"table": registered.table_fingerprint}
    assert lazily["year"].stored_as == eagerly["year"].stored_as and store.status(root).objects == objects
    assert lazily["year"].rows == PER_YEAR
    [handed] = scanned
    [file] = handed.files  # that one object, and nothing else
    assert Path(file).resolve() == store.path(root, registered.fingerprint).resolve()
    [fragment] = handed.get_fragments()
    assert len(fragment.split_by_row_group()) == len(YEARS)
    assert len(fragment.split_by_row_group(pads.field("year") == 2007)) == 1


@counts_reads
def test_a_step_that_keeps_one_year_of_a_parquet_dataset_reads_less_than_the_whole_object(
        root: Path, tmp_path: Path, read_by: dict[str, int], monkeypatch) -> None:
    size = _from_parquet(root, tmp_path).size
    monkeypatch.setattr(data_access, "load_source", lambda *a, **k: pytest.fail("the dataset's table was read"))
    runs = _run(root, "parquet")
    assert runs["year"].rows == PER_YEAR
    assert 0 < read_by["year"] < size / 3  # one year of twenty and three columns of five
    _run(root, "parquet-whole")
    assert read_by["year"] > size * 0.9  # the measure is sound: asking for everything reads (about) everything


def test_a_parquet_dataset_read_whole_and_lazily_in_one_run_has_one_fingerprint(root: Path, tmp_path: Path) -> None:
    registered = _from_parquet(root, tmp_path)
    recipes.create_recipe("both", datasets={"readings": "readings-parquet"}, outputs=["whole", "part"], root=root,
                          steps=[{"name": "whole", "run": "steps/river.py:same", "inputs": {"table": "readings"}},
                                 {"name": "part", "run": "steps/river.py:one_year_lazily",
                                  "inputs": {"table": "readings"}, "params": {"year": 2001}}])
    runs = _run(root, "both")
    assert runs["whole"].inputs == runs["part"].inputs == {"table": registered.table_fingerprint}
    assert runs["whole"].output == registered.table_fingerprint  # the table itself, handed on as it was read


def test_a_dataset_registered_before_the_copy_is_handed_lazily_as_it_was(
        root: Path, scanned: list[pads.Dataset]) -> None:
    """A dataset with neither field (registered before #438) is read whole through the loader, its table put
    in the store once a run and scanned there: the scan is over a store object, never the project's file,
    and the record is the same as a dataset with the copy gives."""
    _directly(root)
    with_the_copy = _run(root, "direct")
    registered = datasets.get_dataset("readings", root=root)
    _registered_before_the_copy(root)
    stored: list[str] = []
    real = data_kinds._to_store
    lazily = None
    try:
        data_kinds._to_store = lambda *a: stored.append(real(*a)) or stored[-1]
        lazily = _run(root, "direct", fresh=True)
    finally:
        data_kinds._to_store = real
    eagerly = _run(root, "direct-eagerly")
    assert lazily["year"].output == eagerly["year"].output == with_the_copy["year"].output
    assert lazily["year"].inputs == eagerly["year"].inputs == with_the_copy["year"].inputs
    assert len(stored) == 2  # the dataset's table, to scan, and the step's output
    handed = scanned[-1]
    [file] = handed.files
    assert Path(file).resolve() == store.path(root, stored[0]).resolve()
    assert Path(file).resolve() != store.path(root, registered.fingerprint).resolve()
    [fragment] = handed.get_fragments()
    assert len(fragment.split_by_row_group(pads.field("year") == 2007)) == 1


def _copy_made_elsewhere(root: Path) -> str:
    """Leave the dataset registered with a copy of its table as another pandas would have read the file (its
    decimals in single precision), committed: the registration a project brings from a machine whose pandas
    reads the file's types differently. Returns that copy's fingerprint."""
    file = ProjectPaths(root).data_datasets_yaml
    library = load_model(DatasetLibrary, file)
    [dataset] = library.entries
    read_here = dataset.table_fingerprint
    table = data_access.load("readings", root).table
    made = _table_copy.from_table(root, table.astype({"level": "float32"}))
    assert made is not None and made[1] != read_here
    dataset.table_stored_as, dataset.table_fingerprint = made
    dump_model(library, file)
    auto_commit(root, subject="The dataset as registered where its file reads otherwise", paths=[file])
    return made[1]


_WHOLE = {"name": "sites", "run": "steps/river.py:site_names", "inputs": {"table": "readings"}}
_LAZILY = {"name": "year", "run": "steps/river.py:one_year_lazily", "inputs": {"table": "readings"},
           "params": {"year": 2007}}


@pytest.mark.parametrize("order", [("sites", "year"), ("year", "sites")])
def test_one_run_never_gives_a_dataset_two_fingerprints(root: Path, tmp_path: Path, order: tuple[str, str]) -> None:
    """A step handed the dataset whole records the fingerprint of the table read here; a lazy step records
    the registration's. Where the two differ (the copy was made under a pandas that reads the file's types
    another way), the second of the two steps fails, whichever comes first, rather than one run recording
    both; and doing what it says (registering the same file again, here) replaces the copy, after which the
    run succeeds with one fingerprint."""
    here = datasets.get_dataset("readings", root=root).table_fingerprint
    elsewhere = _copy_made_elsewhere(root)
    steps = {"sites": _WHOLE, "year": _LAZILY}
    _recipe(root, "both", [steps[name] for name in order], ["sites", "year"])
    outcome, _ = recipes.run("both", root=root)
    first, second = outcome.runs
    assert (first.step, second.step) == order
    assert first.succeeded, first.error
    assert first.inputs["table"] == (here if order[0] == "sites" else elsewhere)
    error = second.error or ""
    assert not second.succeeded and "another fingerprint" in error
    assert "register its file again, here (latris data add <the file> --name readings)" in error

    file = tmp_path / "readings.csv"
    _readings().to_csv(file, index=False)  # the same bytes
    before = datasets.get_dataset("readings", root=root)
    again, sha = datasets.add_dataset(file, name="readings", root=root)
    assert sha is not None and again.table_fingerprint == here != elsewhere
    assert again.table_stored_as != before.table_stored_as
    assert (again.fingerprint, again.history) == (before.fingerprint, [])  # the same bytes: not a new version
    assert datasets.add_dataset(file, name="readings", root=root) == (again, None)  # once more changes nothing

    runs = _run(root, "both")
    assert runs["sites"].inputs["table"] == runs["year"].inputs["table"] == here


def test_a_dataset_whose_copy_is_not_here_is_handed_lazily_from_its_bytes(root: Path) -> None:
    """The copy can be missing where the bytes are (a store that was trimmed, a remote that never had it):
    the step is served as a dataset without one is, with the same record."""
    _directly(root)
    first = _run(root, "direct")
    remove_object(root, datasets.get_dataset("readings", root=root).table_stored_as)
    again = _run(root, "direct", fresh=True)
    assert again["year"].inputs == first["year"].inputs and again["year"].output == first["year"].output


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
    # the dataset's registered bytes, the Parquet copy of its table the two scans share, and the two outputs
    assert store.status(root).objects == 4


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

    monkeypatch.setattr(data_kinds, "_scan", changed_first)
    outcome, _ = recipes.run("changed", root=root)
    assert [r.step for r in outcome.runs] == ["kept", "year"]
    assert outcome.runs[0].succeeded and not outcome.runs[1].succeeded
    assert "failed verification" in (outcome.runs[1].error or "")


def test_a_dataset_the_store_does_not_keep_fails_the_step_that_asked_lazily(root: Path, monkeypatch) -> None:
    """A dataset's table is stored to be scanned; one that doesn't read back as it was fails that step, and
    says which column, like an output that doesn't."""
    _registered_before_the_copy(root)  # a dataset with the copy is scanned from it, and nothing is stored
    real = recipes._dataset_table

    def with_a_category(paths, dataset_id):
        table = real(paths, dataset_id)
        table["site"] = table["site"].astype("category")
        return table

    monkeypatch.setattr(data_kinds, "_dataset_table", with_a_category)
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
    # More rows than one group holds, so the boundary is where it is compared (#396's second review).
    table = pd.DataFrame({"n": np.arange(recipes.ROW_GROUP_ROWS + 5, dtype="int32")})
    before, now = io.BytesIO(), io.BytesIO()
    table.to_parquet(before, engine="pyarrow", index=False)
    table.to_parquet(now, engine="pyarrow", index=False, row_group_size=recipes.ROW_GROUP_ROWS)
    assert before.getvalue() == now.getvalue()
    import pyarrow.parquet as pq

    groups = [pq.ParquetFile(io.BytesIO(b.getvalue())).metadata.num_row_groups for b in (before, now)]
    assert groups == [2, 2]


# How a lazy input meets the step's checks (#362) and what the runner observes while the step runs.

def _with_checks(root: Path, name: str, run: str, checks: list[dict], params: dict | None = None) -> None:
    _recipe(root, name, [
        {"name": "kept", "run": "steps/river.py:same", "inputs": {"table": "readings"}},
        {"name": "year", "run": run, "inputs": {"table": "kept"}, "params": {"year": 2007} if params is None else params,
         "checks": checks},
    ], ["year"])


def test_a_comparing_check_sees_the_whole_lazy_input_as_it_would_an_eager_one(root: Path) -> None:
    """``rows-unchanged`` compares the output with the input's rows: the whole table's, whether the step was
    handed it lazily or not, so both fail the same way."""
    checks = [{"check": "rows-unchanged"}]
    _with_checks(root, "lazily", "steps/river.py:one_year_lazily", checks)
    _with_checks(root, "eagerly", "steps/river.py:one_year", checks)
    lazily, _ = recipes.run("lazily", root=root)
    eagerly, _ = recipes.run("eagerly", root=root)
    assert not lazily.succeeded and not eagerly.succeeded
    [lazy_result] = lazily.runs[-1].checks
    [eager_result] = eagerly.runs[-1].checks
    assert lazy_result.problems == eager_result.problems
    assert f"the input 'table' had {len(YEARS) * PER_YEAR}" in lazy_result.problems[0]


def test_a_comparing_check_passes_on_a_lazy_input_when_the_output_keeps_to_it(root: Path) -> None:
    _with_checks(root, "whole", "steps/river.py:all_of_it_lazily",
                 [{"check": "rows-unchanged"}, {"check": "no-new-missing"}], params={})
    runs = _run(root, "whole")
    assert [c.passed for c in runs["year"].checks] == [True, True]


def test_missing_values_are_counted_from_a_scan_as_pandas_counts_them() -> None:
    import pyarrow as pa

    from latris.operations import step_checks

    table = pd.DataFrame({
        "level": [1.0, float("nan"), None, 4.0],
        "site": ["a", None, "c", "d"],
        "count": pd.array([1, None, 3, None], dtype="Int64"),
        "when": pd.to_datetime(["2020-01-01", None, "2020-01-03", "2020-01-04"]),
    })
    arrow = pa.Table.from_pandas(table, preserve_index=False)
    # Two batches, so the counts are summed across them.
    dataset = pads.dataset(pa.Table.from_batches(arrow.to_batches(max_chunksize=2)))
    assert step_checks.facts_of_scan(dataset) == step_checks.facts_of(table)
    # A NaN that Arrow keeps as a value, not as a null, still counts as missing.
    kept_nan = pads.dataset(pa.table({"level": pa.array([1.0, float("nan")], from_pandas=False)}))
    assert step_checks.facts_of_scan(kept_nan).missing == {"level": 1}


def test_a_lazy_input_no_check_compares_with_is_not_counted(root: Path, monkeypatch) -> None:
    """A step that asked for one year of a large table doesn't have the whole of it read for a check that
    doesn't compare with it."""
    from latris.operations import step_checks

    counted: list[object] = []
    real = step_checks.facts_of_scan
    monkeypatch.setattr(step_checks, "facts_of_scan", lambda dataset: counted.append(dataset) or real(dataset))
    _with_checks(root, "uncompared", "steps/river.py:one_year_lazily", [{"check": "columns-present",
                                                                         "params": {"columns": ["level"]}}])
    _run(root, "uncompared")
    assert counted == []
    _with_checks(root, "compared", "steps/river.py:one_year_lazily", [{"check": "no-new-missing"}])
    _run(root, "compared")
    assert len(counted) == 1


def test_the_runner_does_not_see_a_lazy_step_reading_what_it_was_handed(root: Path) -> None:
    """The scan reads the stored object while the step runs; that is what the step was handed, not a read
    beyond it, and the record lists nothing for it."""
    lazily, eagerly = _pair(root)
    assert lazily["year"].observed is not None
    assert lazily["year"].observed == eagerly["year"].observed
    assert all(store.path(root, lazily["kept"].stored_as).name not in seen.what
               for seen in lazily["year"].observed.seen)


def test_a_step_handed_a_dataset_lazily_may_not_open_the_store_copy_its_scan_reads(root: Path) -> None:
    """#395's rule as written (DATA.md: a dataset's own file is its registered file) meets this piece: a
    dataset handed lazily is scanned from a copy the run put in the store, and pyarrow's scan of it raises no
    event, so a step that only scans runs; a step that opens that copy itself is stopped like any other
    store object (#396's second review: allowing it would widen the rule, which isn't the piece's to do)."""
    _recipe(root, "own", [
        {"name": "year", "run": "steps/river.py:one_year_lazily", "inputs": {"table": "readings"},
         "params": {"year": 2001}},
        {"name": "mine", "run": "steps/river.py:opens_its_scan", "inputs": {"table": "readings"}},
    ], ["year", "mine"])
    outcome, _ = recipes.run("own", root=root)
    year, mine = outcome.runs
    assert year.succeeded, year.error
    assert not mine.succeeded
    assert mine.error.startswith("Step `mine` opened a stored table that isn't one of its own inputs.")


def test_a_step_handed_a_dataset_whole_may_not_open_the_copy_an_earlier_lazy_step_was_scanned_from(
        root: Path) -> None:
    """#396's second review: the store copy a lazy step was scanned from is no later step's input either. A
    step handed the same dataset as a table is stopped if it opens that copy."""
    lazy = {"name": "first", "run": "steps/river.py:one_year_lazily", "inputs": {"table": "readings"},
            "params": {"year": 2001}}
    _recipe(root, "before", [lazy], ["first"])
    first = _run(root, "before")["first"]
    objects = root / ".graph-tooling" / "store" / "objects"
    registered = store.path(root, datasets.get_dataset("readings", root=root).fingerprint)
    [copy] = [p for p in objects.rglob("*")
              if p.is_file() and p not in (store.path(root, first.stored_as), registered)]
    _recipe(root, "after", [lazy, {"name": "eager", "run": "steps/river.py:opens_the_stored_copy",
                                   "inputs": {"table": "readings"}, "params": {"place": str(copy)}}],
            ["first", "eager"])
    outcome, _ = recipes.run("after", root=root, fresh=True)  # fresh: the lazy step runs, and scans the copy
    first, eager = outcome.runs
    assert first.succeeded, first.error
    assert not eager.succeeded
    assert eager.error.startswith("Step `eager` opened a stored table that isn't one of its own inputs.")
