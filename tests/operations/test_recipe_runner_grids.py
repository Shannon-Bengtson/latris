"""A recipe run handed to a host's runner, with grids (#397 on #370 and #465): a grid dataset is handed over as
every object it is in the store (a Zarr folder's manifest and each file it lists; a NetCDF file's one), a lazy
grid a step hands on is read by the next step in the runner and recorded as its run's fingerprint, and a grid
output is taken back only once every object of its tree holds and the whole is the grid its record names."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import _grid_identity, _grids, datasets, recipe_runner, recipes
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl
from latris.schema import StepRun
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("xarray")
pytest.importorskip("zarr")
pytest.importorskip("pyarrow")

from tests.operations.test_grids import STEPS, field  # noqa: E402 - only once the grid libraries are there


def _base(base: Path) -> Path:
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How warm is it?")
    field().to_netcdf(base / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(base / "tas.nc", name="tas", root=root)
    folder = base / "tas.zarr"
    field().chunk({"time": 2}).to_zarr(folder, zarr_format=3, consolidated=False)
    datasets.add_dataset(folder, name="tas-zarr", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "grid.py").write_text(STEPS, encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=root)
    git.run_git(["commit", "-m", "steps"], cwd=root)
    # warm: a lazy grid, for nothing; zonal: a table made from it; hotter: a grid output made from it.
    for name, dataset in (("zarr", "tas-zarr"), ("netcdf", "tas")):
        recipes.create_recipe(name, datasets={"tas": dataset}, outputs=["zonal", "hotter"], root=root, steps=[
            {"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}, "params": {"by": 2.0}},
            {"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "warm"}},
            {"name": "hotter", "run": "steps/grid.py:warmer", "inputs": {"field": "warm"}, "params": {"by": 1.0}},
        ])
    return root


@pytest.fixture
def root(built_once, git_identity) -> Path:
    return built_once(_base)


@pytest.fixture
def runner(tmp_path: Path) -> FakeRunner:
    return FakeRunner(tmp_path / "sandbox")


def _finished(runner: FakeRunner, root: Path, run_id: str):
    runner.start(run_id)
    runner.finish(run_id)
    assert runner.states[run_id].state == "finished", runner.states[run_id].error
    return recipe_runner.settle(runner, run_id, root)


def test_a_zarr_grid_is_handed_over_as_its_manifest_and_every_file(root: Path) -> None:
    request, files = recipe_runner.request_for_run("zarr", root=root)
    item = request.inputs["tas"]
    dataset = datasets.get_dataset("tas-zarr", root=root)
    listed = {f.fingerprint for f in store.tree_files(root, dataset.fingerprint)}
    assert (item.kind, item.format, item.fingerprint) == ("grid", "zarr", dataset.fingerprint)
    assert set(item.objects) == listed and len(item.objects) == len(listed)
    assert set(files) == {dataset.fingerprint, *listed}


def test_a_netcdf_grid_is_one_object(root: Path) -> None:
    request, files = recipe_runner.request_for_run("netcdf", root=root)
    item = request.inputs["tas"]
    assert (item.kind, item.format, item.objects) == ("grid", "netcdf", [])
    assert list(files) == [item.fingerprint]


@pytest.mark.parametrize("recipe", ["zarr", "netcdf"])
def test_a_grid_run_is_recorded_as_a_run_here_records_it(root: Path, runner: FakeRunner, recipe: str) -> None:
    run = recipe_runner.start_run(runner, recipe, root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and done.error is None, done.error
    warm, zonal, hotter = done.steps
    # The lazy grid was handed on in the runner: nothing of it is stored, and the steps that read it record
    # the fingerprint of the run that made it.
    assert (warm.lazy, warm.stored_as, warm.output) == (True, None, None) and warm.fingerprint
    assert zonal.inputs == {"field": warm.fingerprint} == hotter.inputs
    assert all(r.isolated for r in done.steps)
    # The grid output is in the project's store, every file of its tree, and is the grid its record names.
    assert hotter.output_type == "grid" and hotter.stored_as is not None
    store.verify_tree(root, hotter.stored_as)
    with _grids.from_store(root, hotter.stored_as) as (back, _):
        assert _grid_identity.grid_fingerprint(back) == hotter.output
    expected = field()
    expected["tas"] = expected["tas"] + 3.0
    expected["tas"].attrs = {"units": "K", "standard_name": "air_temperature"}
    assert hotter.output == _grid_identity.grid_fingerprint(expected)
    # The same as a run here gives.
    here, _ = recipes.run(recipe, fresh=True, root=root)
    assert {r.step: r.output for r in here.runs} == {r.step: r.output for r in done.steps}
    recorded = list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))
    assert [r.step for r in recorded[:3]] == ["warm", "zonal", "hotter"]


def test_a_grid_output_with_a_file_that_does_not_match_is_refused_whole(root: Path, runner: FakeRunner) -> None:
    run = recipe_runner.start_run(runner, "zarr", root=root)
    runner.start(run.run_id)
    runner.finish(run.run_id)
    hotter = runner.made[run.run_id].steps[-1]
    workdir = runner.folder / run.run_id
    assert hotter.stored_as is not None
    a_file = store.tree_files(workdir, hotter.stored_as)[0].fingerprint
    runner.corrupt.add(a_file)
    objects_before = store.status(root).objects
    done = recipe_runner.settle(runner, run.run_id, root)
    assert done.state == "failed" and done.steps == []
    assert done.error is not None and f"bytes don't match their fingerprint ({a_file})" in done.error
    assert store.status(root).objects == objects_before


def test_a_grid_output_that_is_not_the_grid_its_record_names_is_refused(root: Path, runner: FakeRunner) -> None:
    other = _grid_identity.grid_fingerprint(field(times=2))

    def change(results):
        *rest, last = results.steps
        return results.model_copy(update={"steps": [*rest, last.model_copy(update={"output": other})]})

    runner.change = change
    run = recipe_runner.start_run(runner, "zarr", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and done.error is not None
    assert "isn't the grid its record names" in done.error


def test_a_grid_output_whose_record_describes_another_grid_is_refused(root: Path, runner: FakeRunner) -> None:
    # The bytes and the fingerprint agree; only the record's description of the grid is wrong.
    def change(results):
        *rest, last = results.steps
        assert last.grid is not None and last.grid.variables
        wrong = last.grid.model_copy(deep=True)
        wrong.variables[0].mean = (wrong.variables[0].mean or 0.0) + 100.0
        return results.model_copy(update={"steps": [*rest, last.model_copy(update={"grid": wrong})]})

    runner.change = change
    run = recipe_runner.start_run(runner, "zarr", root=root)
    objects_before = store.status(root).objects
    runs_before = len(list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl)))
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and done.steps == [] and done.error is not None
    assert "aren't those its record gives" in done.error
    assert store.status(root).objects == objects_before
    assert len(list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))) == runs_before


@pytest.mark.parametrize("wrong", [
    lambda g: g.model_copy(update={"dimensions": {**g.dimensions, "time": g.dimensions["time"] + 1}}),
    lambda g: g.model_copy(update={"coordinates": [*g.coordinates, "elsewhere"]}),
    lambda g: g.model_copy(update={"variables": []}),
])
def test_a_grid_record_with_wrong_dimensions_coordinates_or_variables_is_refused(
    root: Path, runner: FakeRunner, wrong,
) -> None:
    def change(results):
        *rest, last = results.steps
        assert last.grid is not None
        return results.model_copy(update={"steps": [*rest, last.model_copy(update={"grid": wrong(last.grid)})]})

    runner.change = change
    run = recipe_runner.start_run(runner, "zarr", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and done.error is not None
    assert "aren't those its record gives" in done.error


def test_a_lazy_record_that_names_a_stored_object_is_refused(root: Path, runner: FakeRunner) -> None:
    def change(results):
        warm, *rest = results.steps
        return results.model_copy(update={"steps": [warm.model_copy(update={"stored_as": rest[-1].stored_as}),
                                                    *rest]})

    runner.change = change
    run = recipe_runner.start_run(runner, "zarr", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and done.error is not None
    assert "doesn't describe a grid" in done.error
