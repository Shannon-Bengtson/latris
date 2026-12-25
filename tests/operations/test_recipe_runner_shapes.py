"""A recipe run handed to a host's runner, with shapes (#371 on #397): a shapes dataset is handed over as the
one object it is in the store, and a shapes output is taken back only once its bytes hold and are the shapes
its record names and describes, as a run here would have recorded them."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import _shapes, datasets, recipe_runner, recipes
from latris.operations._shapes_identity import as_shapes, shapes_fingerprint
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl
from latris.schema import StepRun
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("geopandas")
pytest.importorskip("pyogrio")

from tests.operations.test_shapes import STEPS, regions, write  # noqa: E402 - only once the libraries are there


def _base(base: Path) -> Path:
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="Who lives where?")
    datasets.add_dataset(write(regions(), base, "gpkg"), name="regions", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "shapes.py").write_text(STEPS, encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=root)
    git.run_git(["commit", "-m", "steps"], cwd=root)
    recipes.create_recipe("who", datasets={"regions": "regions"}, outputs=["larger", "areas"], root=root, steps=[
        {"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"},
         "params": {"least": 100.0}, "key": ["id"]},
        {"name": "areas", "run": "steps/shapes.py:areas", "inputs": {"regions": "larger"}},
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


def _refused_whole(runner: FakeRunner, root: Path, match: str) -> None:
    """The run is failed saying *match*, and nothing of it is kept: no record, no commit, no object."""
    paths = ProjectPaths(root)
    run = recipe_runner.start_run(runner, "who", root=root)
    head, objects = git.head_sha(root), store.status(root).objects
    recorded = len(list(iter_jsonl(StepRun, paths.data_runs_jsonl))) if paths.data_runs_jsonl.exists() else 0
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and done.settled and done.steps == [] and done.outputs == {}
    assert done.error is not None and done.error.startswith("the runner's results were refused:")
    assert match in done.error, done.error
    assert git.head_sha(root) == head and store.status(root).objects == objects
    after = len(list(iter_jsonl(StepRun, paths.data_runs_jsonl))) if paths.data_runs_jsonl.exists() else 0
    assert after == recorded


def test_shapes_are_handed_over_as_the_one_object_they_were_registered_as(root: Path) -> None:
    request, files = recipe_runner.request_for_run("who", root=root)
    item = request.inputs["regions"]
    dataset = datasets.get_dataset("regions", root=root)
    assert (item.kind, item.format, item.fingerprint, item.objects) == ("shapes", "gpkg", dataset.fingerprint, [])
    assert list(files) == [dataset.fingerprint]


def test_a_shapes_run_is_recorded_as_a_run_here_records_it(root: Path, runner: FakeRunner) -> None:
    run = recipe_runner.start_run(runner, "who", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and done.error is None, done.error
    larger, areas = done.steps
    registered = datasets.get_dataset("regions", root=root)
    # What the step was handed is the dataset as its registration fingerprints it, read again in the runner.
    assert registered.shapes is not None and larger.inputs == {"regions": registered.shapes.fingerprint}
    assert larger.output_type == "shapes" and larger.stored_as is not None and larger.shapes is not None
    assert store.has(root, larger.stored_as) and areas.inputs == {"regions": larger.output}
    back = _shapes.from_store(root, larger.stored_as)
    assert shapes_fingerprint(back) == larger.output and back["id"].tolist() == ["north", "south"]
    assert larger.shapes.coordinate_system == "EPSG:4326" and larger.shapes.features == 2
    assert all(r.isolated for r in done.steps)
    # The same as a run here gives: the outputs, and the whole of what each record says of its output.
    here, _ = recipes.run("who", fresh=True, root=root)
    assert {r.step: r.output for r in here.runs} == {r.step: r.output for r in done.steps}
    assert here.runs[0].shapes == larger.shapes and here.runs[0].stored_as == larger.stored_as


def test_shapes_whose_bytes_do_not_match_are_refused_whole(root: Path, runner: FakeRunner) -> None:
    run = recipe_runner.start_run(runner, "who", root=root)
    runner.start(run.run_id)
    runner.finish(run.run_id)
    larger = runner.made[run.run_id].steps[0]
    assert larger.stored_as is not None
    runner.corrupt.add(larger.stored_as)
    objects_before = store.status(root).objects
    done = recipe_runner.settle(runner, run.run_id, root)
    assert done.state == "failed" and done.steps == []
    assert done.error is not None and f"bytes don't match their fingerprint ({larger.stored_as})" in done.error
    assert store.status(root).objects == objects_before


def _larger(change):
    def changed(results):
        larger, *rest = results.steps
        return results.model_copy(update={"steps": [change(larger), *rest]})
    return changed


@pytest.mark.parametrize(("change", "match"), [
    # The bytes hold and are shapes, but not the shapes the record names.
    # The bytes and the fingerprint agree; only the record's account of the layer is wrong.
    (lambda r: r.model_copy(update={"shapes": r.shapes.model_copy(update={"features": 3})}),
     "aren't those its record gives"),
    (lambda r: r.model_copy(update={"shapes": r.shapes.model_copy(update={"coordinate_system": "EPSG:3857"})}),
     "aren't those its record gives"),
    (lambda r: r.model_copy(update={"shapes": r.shapes.model_copy(update={"extent": [0.0, 0.0, 1.0, 1.0]})}),
     "aren't those its record gives"),
    (lambda r: r.model_copy(update={"shapes": r.shapes.model_copy(update={"geometry_types": {"Point": 2}})}),
     "aren't those its record gives"),
    (lambda r: r.model_copy(update={"shapes": r.shapes.model_copy(update={"crosses_antimeridian": True})}),
     "aren't those its record gives"),
    (lambda r: r.model_copy(update={"shapes": r.shapes.model_copy(update={"columns": r.shapes.columns[:-1]})}),
     "aren't those its record gives"),
    # A record is one kind's, whole: shapes with a table's fields, or a table's name on shapes, is neither.
    (lambda r: r.model_copy(update={"rows": 2}),
     "describes shapes with what only another kind's record has (rows)"),
    (lambda r: r.model_copy(update={"output_type": "table"}),
     "describes a table with what only another kind's record has (shapes)"),
    (lambda r: r.model_copy(update={"shapes": None}), "doesn't describe shapes"),
])
def test_a_shapes_record_that_is_not_one_a_run_here_writes_is_refused(root: Path, runner: FakeRunner, change,
                                                                     match: str) -> None:
    runner.change = _larger(change)
    _refused_whole(runner, root, match)


def test_shapes_that_are_not_the_ones_their_record_names_are_refused(root: Path, runner: FakeRunner) -> None:
    # The bytes hold and are shapes, but not the shapes the record names (the last step's, so that nothing
    # after it is what catches it).
    recipes.create_recipe("last", datasets={"regions": "regions"}, outputs=["larger"], root=root, steps=[
        {"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"}}])
    other = shapes_fingerprint(as_shapes(regions()))
    runner.change = _larger(lambda r: r.model_copy(update={"output": other}))
    run = recipe_runner.start_run(runner, "last", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and done.steps == [] and done.error is not None
    assert "isn't the shapes its record names" in done.error


def test_shapes_are_stored_as_described_here_whatever_rounding_the_runner_made(root: Path, runner: FakeRunner) -> None:
    def nudge(record):
        columns = [c.model_copy(update={"mean": c.mean * (1 + 1e-13)}) if c.mean else c for c in record.shapes.columns]
        return record.model_copy(update={"shapes": record.shapes.model_copy(update={"columns": columns})})

    runner.change = _larger(nudge)
    run = recipe_runner.start_run(runner, "who", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    honest, sent = runner.made[run.run_id].steps[0], runner.results(run.run_id).steps[0]
    assert sent.shapes != honest.shapes and done.steps[0].shapes == honest.shapes
