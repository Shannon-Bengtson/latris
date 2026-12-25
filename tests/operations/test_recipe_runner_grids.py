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
    # both: `warm` is an output of the recipe too, so a run of `zonal` alone computes it and isn't asked for it.
    recipes.create_recipe("both", datasets={"tas": "tas-zarr"}, outputs=["warm", "zonal"], root=root, steps=[
        {"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}, "params": {"by": 2.0}},
        {"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "warm"}},
    ])
    # held: `warm` is held to a check, so it is computed for it though nothing asks for it.
    recipes.create_recipe("held", datasets={"tas": "tas-zarr"}, outputs=["zonal"], root=root, steps=[
        {"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}, "params": {"by": 2.0},
         "checks": [{"run": "steps/grid.py:positive"}]},
        {"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "warm"}},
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



# ── An output the run was to compute can't be left uncomputed ──────────────────────────────────────────


def _uncomputed(record: StepRun, lazy: StepRun) -> StepRun:
    """*record* as its step would be recorded had its grid been handed on uncomputed, as *lazy* was: no
    output, nothing stored, the grid's structure without its statistics."""
    assert record.grid is not None and lazy.grid is not None and lazy.lazy
    structure = lazy.grid.model_copy(update={"variables": [
        v.model_copy(update={"cells": None, "missing": None, "minimum": None, "maximum": None, "mean": None,
                             "std": None, "area_weighted": False}) for v in record.grid.variables]})
    return record.model_copy(update={"lazy": True, "output": None, "stored_as": None, "grid": structure})


def _refused_whole(runner: FakeRunner, root: Path, recipe: str, match: str, **options) -> None:
    """The run is failed saying *match*, and nothing of it is kept: no record, no commit, no object."""
    paths = ProjectPaths(root)
    run = recipe_runner.start_run(runner, recipe, root=root, **options)
    head, objects = git.head_sha(root), store.status(root).objects
    recorded = len(list(iter_jsonl(StepRun, paths.data_runs_jsonl))) if paths.data_runs_jsonl.exists() else 0
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and done.settled and done.steps == [] and done.outputs == {}
    assert done.error is not None and done.error.startswith("the runner's results were refused:")
    assert match in done.error, done.error
    assert git.head_sha(root) == head and store.status(root).objects == objects
    assert git.run_git(["status", "--porcelain", "--untracked-files=all"], cwd=root).stdout == ""
    after = len(list(iter_jsonl(StepRun, paths.data_runs_jsonl))) if paths.data_runs_jsonl.exists() else 0
    assert after == recorded


@pytest.mark.parametrize("offered", [False, True])
def test_a_grid_output_asked_for_and_left_uncomputed_is_refused_whole(root: Path, runner: FakeRunner, offered) -> None:
    # The record says the step succeeded and handed its grid on uncomputed: nothing came back for an output
    # the run was asked for. Whether or not the results still offer an object for it.
    def change(results):
        warm, zonal, hotter = results.steps
        outputs = results.outputs if offered else {k: v for k, v in results.outputs.items() if k != "hotter"}
        return results.model_copy(update={"steps": [warm, zonal, _uncomputed(hotter, warm)], "outputs": outputs})

    runner.change = change
    _refused_whole(runner, root, "zarr", "step 'hotter': its record leaves its output uncomputed, and the run was "
                                         "to compute and store it")


def test_a_grid_the_recipe_keeps_or_checks_cannot_be_left_uncomputed_either(root: Path, runner: FakeRunner) -> None:
    def lazy_warm(results):
        warm, *rest = results.steps
        assert not warm.lazy and warm.grid is not None  # the runner computed it: the recipe says to
        lazy = warm.model_copy(update={"lazy": True, "grid": warm.grid.model_copy(update={"computed": False})})
        # The steps after it then name the run that made it, as they do of a lazy grid.
        after = [r.model_copy(update={"inputs": {"field": warm.fingerprint}}) for r in rest]
        return results.model_copy(update={"steps": [_uncomputed(warm, lazy), *after]})

    runner.change = lazy_warm
    # An output of the recipe that this run wasn't asked for (it asked for `zonal` alone).
    _refused_whole(runner, root, "both", "step 'warm': its record leaves its output uncomputed", output="zonal")
    # A step held to a check: it is computed for the check.
    _refused_whole(runner, root, "held", "step 'warm': its record leaves its output uncomputed")


def test_an_output_of_the_recipe_that_was_not_asked_for_is_recorded_and_not_stored(root: Path, runner: FakeRunner) -> None:
    run = recipe_runner.start_run(runner, "both", output="zonal", root=root)
    assert run.request.outputs == ["zonal"]
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    warm, zonal = done.steps
    # The runner computed `warm` (the recipe says to); nobody asked for it, so it was never read.
    assert (warm.lazy, warm.stored_as) == (False, None) and warm.output is not None
    assert zonal.stored_as is not None and store.has(root, zonal.stored_as) and zonal.inputs == {"field": warm.output}
    assert runner.asked_for == [zonal.stored_as]


def test_the_outputs_asked_for_are_taken_or_the_results_refused_whatever_let_the_record_by(
    root: Path, runner: FakeRunner, tmp_path: Path,
) -> None:
    # The last lock, on its own: a record of a step the request asked for that succeeded and stores nothing.
    run = recipe_runner.start_run(runner, "zarr", root=root)
    runner.start(run.run_id)
    runner.finish(run.run_id)
    results = runner.made[run.run_id]
    warm, zonal, hotter = results.steps
    needed = {step.name: step for step in recipes.needed(run.request.to_run, run.request.outputs)}
    read = lambda fingerprint: runner.output(run.run_id, fingerprint)  # noqa: E731
    # Whether the results still offer an object for it or not.
    for position, outputs in enumerate((results.outputs, {"zonal": results.outputs["zonal"]})):
        changed = results.model_copy(update={"steps": [warm, zonal, _uncomputed(hotter, warm)], "outputs": outputs})
        (tmp_path / f"a{position}").mkdir()
        with pytest.raises(recipe_runner.ResultsRefused, match="'hotter': the results don't hold its output"):
            recipe_runner._outputs_asked_for(run.request, needed, changed, tmp_path / f"a{position}", read)
    # As the runner gave them, both are taken: by step, where each is stored and what holds it.
    (tmp_path / "b").mkdir()
    found = recipe_runner._outputs_asked_for(run.request, needed, results, tmp_path / "b", read)
    assert set(found) == {"zonal", "hotter"} and found["hotter"][0]["stored_as"] == hotter.stored_as
    assert found["hotter"][0]["grid"] == hotter.grid and len(found["hotter"][1]) > 1


@pytest.mark.parametrize(("change", "match"), [
    # A grid handed on uncomputed names the run that made it and nothing stored, and has no statistics.
    (lambda warm: warm.model_copy(update={"output": "sha256:" + "3" * 64}), "doesn't describe a grid"),
    (lambda warm: warm.model_copy(update={"grid": None}), "doesn't describe a grid"),
    (lambda warm: warm.model_copy(update={"grid": warm.grid.model_copy(update={"computed": True})}),
     "doesn't describe a grid"),
    (lambda warm: warm.model_copy(update={"grid": warm.grid.model_copy(update={"variables": [
        v.model_copy(update={"mean": 1.0}) for v in warm.grid.variables]})}), "doesn't describe a grid"),
    (lambda warm: warm.model_copy(update={"rows": 3}),
     "describes a grid with what only another kind's record has (rows)"),
    (lambda warm: warm.model_copy(update={"output_type": "table"}),
     "describes a table with what only another kind's record has (grid, lazy)"),
    (lambda warm: warm.model_copy(update={"output_type": None}), "describes an output of no kind"),
    # Its fingerprint is what the steps after it record: it is the one its own step, data and code give.
    (lambda warm: warm.model_copy(update={"fingerprint": "sha256:" + "4" * 64}),
     "fingerprint isn't the one its data, settings, code and environment give"),
    (lambda warm: warm.model_copy(update={"fingerprint": None}),
     "fingerprint isn't the one its data, settings, code and environment give"),
])
def test_a_lazy_record_that_is_not_one_a_run_here_writes_is_refused(root: Path, runner: FakeRunner, change, match) -> None:
    def changed(results):
        warm, *rest = results.steps
        return results.model_copy(update={"steps": [change(warm), *rest]})

    runner.change = changed
    _refused_whole(runner, root, "zarr", match)


def test_a_failed_record_cannot_leave_a_grid_uncomputed(root: Path, runner: FakeRunner) -> None:
    def change(results):
        warm, *_ = results.steps
        return results.model_copy(update={"outputs": {}, "steps": [
            warm.model_copy(update={"succeeded": False, "error": "x"})]})

    runner.change = change
    _refused_whole(runner, root, "zarr", "says it failed and leaves its output uncomputed")


def test_a_grid_record_that_is_not_computed_and_not_lazy_is_refused(root: Path, runner: FakeRunner) -> None:
    def change(results):
        *rest, hotter = results.steps
        return results.model_copy(update={"steps": [*rest, hotter.model_copy(update={
            "grid": hotter.grid.model_copy(update={"computed": False})})]})

    runner.change = change
    _refused_whole(runner, root, "zarr", "step 'hotter': its record says it succeeded and doesn't describe a grid")


def test_a_grid_is_stored_as_described_here_whatever_rounding_the_runner_made(root: Path, runner: FakeRunner) -> None:
    # A mean added up in another order differs in its last digits, and dimensions can be listed in any order.
    def nudge(results):
        *rest, hotter = results.steps
        grid = hotter.grid
        variables = [v.model_copy(update={"mean": v.mean * (1 + 1e-13), "std": v.std * (1 - 1e-13)})
                     for v in grid.variables]
        return results.model_copy(update={"steps": [*rest, hotter.model_copy(update={"grid": grid.model_copy(update={
            "variables": variables, "dimensions": dict(reversed(grid.dimensions.items()))})})]})

    runner.change = nudge
    run = recipe_runner.start_run(runner, "zarr", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    honest, sent = runner.made[run.run_id].steps[-1], runner.results(run.run_id).steps[-1]
    assert sent.grid != honest.grid and done.steps[-1].grid == honest.grid


def test_a_grid_step_whose_check_fails_keeps_its_grid_as_a_run_here_does(root: Path, runner: FakeRunner) -> None:
    # `positive` holds on the field as it is; one made colder fails it.
    recipes.create_recipe("cold", datasets={"tas": "tas-zarr"}, outputs=["cold"], root=root, steps=[
        {"name": "cold", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}, "params": {"by": -400.0},
         "checks": [{"run": "steps/grid.py:positive"}]}])
    run = recipe_runner.start_run(runner, "cold", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    [cold] = done.steps
    assert not cold.succeeded and [c.passed for c in cold.checks] == [False] and not cold.lazy
    assert cold.stored_as is not None
    store.verify_tree(root, cold.stored_as)

