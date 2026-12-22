"""The one loader (#363; ``operations/data_access.py``): a dataset or a recipe's output, read from the store
with the fingerprint of what was read; missing bytes stop and say which, changed bytes are refused; what
doesn't need the bytes works without them; a result goes out of date when what it read changes."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from latris.operations import data_access, recipes
from latris.operations import datasets as ds_ops
from latris.operations.init import init_project
from latris.repo import store
from latris.repo.layout import ProjectPaths

RAIN = "station,day,rain\na,1,2.0\na,2,\nb,1,5.5\nb,2,1.0\n"
STEPS = '''
def fill(table, *, value=0.0):
    """Missing rain becomes ``value``."""
    table["rain"] = table["rain"].fillna(value)
    return table
'''


def _base(base: Path) -> Path:
    root = base / "proj"
    init_project(root, statement="How wet is each station?")
    csv = base / "rain.csv"
    csv.write_text(RAIN, encoding="utf-8")
    ds_ops.add_dataset(csv, name="rain", location="https://example.org/rain.csv", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "rain.py").write_text(STEPS, encoding="utf-8")
    recipes.create_recipe("wet", datasets={"rain": "rain"}, outputs=["filled"], root=root, steps=[
        {"name": "filled", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}}])
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _drop_object(root: Path, fingerprint: str) -> None:
    target = store.path(root, fingerprint)
    os.chmod(target, stat.S_IWUSR | stat.S_IRUSR)
    target.unlink()


def _change_object(root: Path, fingerprint: str) -> None:
    target = store.path(root, fingerprint)
    os.chmod(target, stat.S_IWUSR | stat.S_IRUSR)
    target.write_text("station,day,rain\nz,9,9\n", encoding="utf-8")


def test_a_dataset_is_read_from_the_store_with_its_fingerprint(root: Path) -> None:
    dataset = ds_ops.get_dataset("rain", root=root)
    loaded = data_access.load("rain", root)
    assert loaded.ref == dataset.id and loaded.name == "rain" and loaded.fingerprint == dataset.fingerprint
    assert loaded.table["rain"].tolist()[0] == 2.0 and len(loaded.table) == 4
    assert loaded.described() == {"id": dataset.id, "name": "rain", "location": "https://example.org/rain.csv",
                                  "fingerprint": dataset.fingerprint}


def test_missing_bytes_stop_the_reader_and_say_which_and_where_from(root: Path) -> None:
    dataset = ds_ops.get_dataset("rain", root=root)
    _drop_object(root, dataset.fingerprint)
    with pytest.raises(data_access.MissingDataError) as caught:
        data_access.load("rain", root)
    said = str(caught.value)
    assert "rain" in said and dataset.fingerprint in said and "https://example.org/rain.csv" in said
    # What doesn't need the bytes still works: listing, showing, the current fingerprint.
    assert [d.name for d in ds_ops.list_datasets(root)] == ["rain"]
    assert data_access.current_fingerprint(dataset.id, root) == dataset.fingerprint


def test_bytes_that_dont_match_their_fingerprint_are_refused(root: Path) -> None:
    dataset = ds_ops.get_dataset("rain", root=root)
    _change_object(root, dataset.fingerprint)
    with pytest.raises(data_access.CorruptDataError, match="no longer match"):
        data_access.load("rain", root)
    with pytest.raises(data_access.CorruptDataError):
        data_access.preview("rain", root=root)


def test_a_recipe_output_is_named_recipe_slash_output(root: Path) -> None:
    with pytest.raises(ValueError, match="no successful run yet"):
        data_access.load("wet/filled", root)
    outcome, _ = recipes.run("wet", root=root)
    loaded = data_access.load("wet/filled", root)
    recipe = recipes.get_recipe("wet", root)
    assert loaded.ref == f"{recipe.id}/{recipe.steps[0].id}" and loaded.name == "wet/filled"
    assert loaded.fingerprint == outcome.outputs["filled"]
    assert loaded.table["rain"].tolist() == [2.0, 0.0, 5.5, 1.0]
    assert data_access.load(loaded.ref, root).fingerprint == loaded.fingerprint  # its reference reads it too
    assert data_access.current_fingerprint(loaded.ref, root) == loaded.fingerprint


def test_a_name_that_is_neither_is_refused(root: Path) -> None:
    with pytest.raises(ValueError, match="no dataset or recipe output"):
        data_access.load("wet/nope", root)
    with pytest.raises(ValueError, match="not found"):
        data_access.load("nope", root)


def test_a_dataset_whose_name_holds_a_slash_is_found_first(root: Path, tmp_path: Path) -> None:
    csv = tmp_path / "x.csv"
    csv.write_text("a\n1\n", encoding="utf-8")
    ds_ops.add_dataset(csv, name="wet/filled", root=root)
    assert data_access.load("wet/filled", root).dataset is not None


def test_a_result_goes_out_of_date_when_the_dataset_it_read_changes(root: Path, tmp_path: Path) -> None:
    from latris.operations.analysis_results import is_stale, record_result

    loaded = data_access.load("rain", root)
    _, run = record_result(kind="k", key="k", payload={"dataset": loaded.described()}, purpose="other",
                           algorithm="a", library_version="1", summary="s", model_type="", root=root)
    paths = ProjectPaths(root)
    assert run.input_dataset_ids == [loaded.ref] and run.input_fingerprints == {loaded.ref: loaded.fingerprint}
    assert not is_stale(run, paths)
    changed = tmp_path / "rain.csv"
    changed.write_text(RAIN + "c,1,0.5\n", encoding="utf-8")
    ds_ops.add_dataset(changed, name="rain", root=root)
    assert is_stale(run, paths)


@pytest.mark.parametrize("query", ["rain", "wet/filled"])
def test_without_pandas_the_loader_says_how_to_install_it(root: Path, query: str,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    from latris.operations import _tables

    recipes.run("wet", root=root)
    monkeypatch.setattr(_tables, "pd", None)
    with pytest.raises(ImportError, match=r"pip install 'latris\[data\]'"):
        data_access.load(query, root)
