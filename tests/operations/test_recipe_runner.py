"""A recipe run handed to a runner a host supplies (#397): the request is whole and runs in an empty folder
with no project; what comes back is checked before any of it is stored; a recipe's run is recorded as
`data run` records one and a try as `data step try` does."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from latris.operations import recipe_drafts, recipe_edit, recipe_runner, recipes
from latris.operations.errors import NotFoundError
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from latris.schema.hosted_runs import RunRequest, RunResults
from latris.schema.recipes import CheckResult
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

MINE = (
    "from helper import limit\n\n\n"
    "def keep(table, *, above=0):\n    return table[table['hours'] > above]\n\n\n"
    "def capped(table, *, most):\n    table['hours'] = table['hours'].clip(upper=limit(most))\n    return table\n\n\n"
    "def boom(table):\n    raise RuntimeError('no')\n\n\n"
    "def peek(table):\n    open('/etc/hostname').read()\n    return table\n"
)


def build(tmp_path: Path) -> Path:
    """A project whose recipe ``weekly`` runs ``long`` (kept by nothing) and then its output ``capped``."""
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = tmp_path / "proj"
    init_project(root, statement="Who works longest?")
    csv = tmp_path / "roster.csv"
    csv.write_text("id,team,hours\n1,red,40\n2,red,55\n3,blue,60\n", encoding="utf-8")
    datasets.add_dataset(csv, name="roster", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "mine.py").write_text(MINE, encoding="utf-8")
    (steps / "helper.py").write_text("def limit(most):\n    return most\n", encoding="utf-8")
    (steps / "unused.py").write_text("SECRET = 1\n", encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=root)
    git.run_git(["commit", "-m", "steps"], cwd=root)
    recipe_edit.new_recipe("weekly", root=root)
    recipe_edit.add_dataset("weekly", "roster", root=root)
    recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"},
                         params={"above": 45}, key=["id"], root=root)
    recipe_edit.add_step("weekly", "capped", run="steps/mine.py:capped", inputs={"table": "long"},
                         params={"most": 58}, key=["id"], root=root)
    recipe_edit.set_output("weekly", "capped", root=root)
    return root


def tables_stored(root: Path) -> int:
    """How many objects the store holds beyond what registering the datasets put there (each one's bytes, and
    the Parquet copy of a table): the tables runs stored."""
    from latris.operations import datasets

    registered = {fp for d in datasets.list_datasets(root=root) for fp in (d.fingerprint, d.table_stored_as) if fp}
    return store.status(root).objects - len(registered)


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    return build(tmp_path)


@pytest.fixture
def runner(tmp_path: Path) -> FakeRunner:
    return FakeRunner(tmp_path / "sandbox")


def _rewrite(root: Path, change) -> None:
    """Write the recipe with each step as *change* gives it, as a hand edit of its file would."""
    from latris.repo.yaml_io import dump_model

    recipe = recipes.get_recipe("weekly", root)
    dump_model(recipe.model_copy(update={"steps": [change(step) for step in recipe.steps]}),
               ProjectPaths(root).data_recipe("weekly"))


def _status(root: Path) -> str:
    return git.run_git(["status", "--porcelain", "--untracked-files=all"], cwd=root).stdout


def _finished(runner: FakeRunner, root: Path, run_id: str):
    runner.start(run_id)
    runner.finish(run_id)
    run = recipe_runner.follow(runner, run_id, root)
    assert run.state == "finished" and not run.settled
    return recipe_runner.settle(runner, run_id, root)


# ── The request ────────────────────────────────────────────────────────────────────────────────────────


def test_a_request_is_whole_and_names_no_place(root: Path) -> None:
    request, files = recipe_runner.request_for_run("weekly", root=root)
    assert request.outputs == ["capped"] and request.draft is None
    # The code the steps use, and what it imports; not a file no step uses.
    assert sorted(request.code) == ["steps/helper.py", "steps/mine.py"] and request.code["steps/mine.py"] == MINE
    assert request.uncommitted == [] and request.recipe_commit == git.head_sha(root)
    [(name, item)] = request.inputs.items()
    assert name == "roster" and item.format == "csv" and list(files) == [item.fingerprint]
    assert b"".join(recipe_runner._reader(files)(item.fingerprint)).startswith(b"id,team,hours")
    text = request.model_dump_json()
    assert str(root) not in text and str(root.parent) not in text
    assert RunRequest.model_validate_json(text) == request


def test_a_request_says_which_code_was_uncommitted(root: Path) -> None:
    helper = ProjectPaths(root).data_steps_dir / "helper.py"
    helper.write_text("def limit(most):\n    return most - 1\n", encoding="utf-8")
    request, _ = recipe_runner.request_for_run("weekly", root=root)
    assert request.uncommitted == ["steps/helper.py"]


def test_a_recipe_that_cannot_run_is_refused_before_anything_is_handed_over(root: Path, runner: FakeRunner) -> None:
    with pytest.raises(ValueError, match="isn't an output"):
        recipe_runner.start_run(runner, "weekly", output="long", root=root)
    _rewrite(root, lambda step: step.model_copy(update={"params": {"below": 1}}) if step.name == "capped" else step)
    with pytest.raises(recipes.RecipeError):
        recipe_runner.start_run(runner, "weekly", root=root)
    assert runner.requests == {}


# ── Carrying a request out, with no project ────────────────────────────────────────────────────────────


def test_a_request_runs_in_an_empty_folder_and_gives_the_records_a_run_here_would(root: Path, tmp_path: Path) -> None:
    request, files = recipe_runner.request_for_run("weekly", root=root)
    results = recipe_runner.run_request(request, recipe_runner._reader(files), tmp_path / "box", isolated=True)
    here, _ = recipes.run("weekly", root=root)
    assert [r.step for r in results.steps] == ["long", "capped"] and all(r.succeeded for r in results.steps)
    for there, local in zip(results.steps, here.runs, strict=True):
        # The same data, settings and code, so the same table and the same fingerprint of the step.
        assert (there.inputs, there.params, there.output, there.stored_as) == (
            local.inputs, local.params, local.output, local.stored_as)
        assert there.fingerprint == local.fingerprint and there.code == local.code
        assert there.isolated and not local.isolated
        assert there.recipe_commit == request.recipe_commit and there.author == request.author
    assert list(results.outputs) == ["capped"]
    assert recipe_runner.output_file(tmp_path / "box", results.outputs["capped"]).is_file()


def test_carrying_out_refuses_wrong_bytes_and_a_folder_in_use(root: Path, tmp_path: Path) -> None:
    request, files = recipe_runner.request_for_run("weekly", root=root)
    with pytest.raises(ValueError, match="aren't its fingerprint's"):
        recipe_runner.run_request(request, lambda fingerprint: iter([b"id,hours\n1,2\n"]), tmp_path / "a")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "x").write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="isn't empty"):
        recipe_runner.run_request(request, recipe_runner._reader(files), tmp_path / "b")


def test_a_step_that_reads_what_it_was_not_handed_is_stopped_there_too(root: Path, tmp_path: Path) -> None:
    recipe_edit.add_step("weekly", "peek", run="steps/mine.py:peek", inputs={"table": "long"}, root=root)
    recipe_edit.set_output("weekly", "peek", root=root)
    request, files = recipe_runner.request_for_run("weekly", output="peek", root=root)
    results = recipe_runner.run_request(request, recipe_runner._reader(files), tmp_path / "box")
    assert [r.succeeded for r in results.steps] == [True, False]
    assert "hostname" in (results.steps[-1].error or "") and results.outputs == {}


def test_the_caller_is_told_each_step_just_before_it_runs(root: Path, tmp_path: Path, monkeypatch) -> None:
    request, files = recipe_runner.request_for_run("weekly", root=root)
    events: list[str] = []
    run_step = recipes._run_step

    def watched(running, step, *rest, **more):
        events.append(f"ran {step.name}")
        return run_step(running, step, *rest, **more)

    monkeypatch.setattr(recipes, "_run_step", watched)
    results = recipe_runner.run_request(request, recipe_runner._reader(files), tmp_path / "box",
                                        on_step=lambda name: events.append(name))
    # Each name once, in order, and before its step's function is called.
    assert events == ["long", "ran long", "capped", "ran capped"]
    assert [r.step for r in results.steps] == ["long", "capped"]


def test_a_run_that_stops_at_a_failed_step_names_the_steps_up_to_it(root: Path, tmp_path: Path) -> None:
    recipe_edit.add_step("weekly", "boom", run="steps/mine.py:boom", inputs={"table": "long"}, root=root)
    recipe_edit.add_step("weekly", "after", run="steps/mine.py:keep", inputs={"table": "boom"}, key=["id"], root=root)
    recipe_edit.set_output("weekly", "after", root=root)
    request, files = recipe_runner.request_for_run("weekly", output="after", root=root)
    names: list[str] = []
    results = recipe_runner.run_request(request, recipe_runner._reader(files), tmp_path / "box", on_step=names.append)
    assert names == ["long", "boom"]
    assert [(r.step, r.succeeded) for r in results.steps] == [("long", True), ("boom", False)]


def test_a_callback_that_raises_does_not_stop_the_run_or_change_its_records(root: Path, tmp_path: Path) -> None:
    request, files = recipe_runner.request_for_run("weekly", root=root)
    told: list[str] = []

    def broken(name: str) -> None:
        told.append(name)
        raise RuntimeError("the sandbox couldn't pass it on")

    plain = recipe_runner.run_request(request, recipe_runner._reader(files), tmp_path / "plain")
    results = recipe_runner.run_request(request, recipe_runner._reader(files), tmp_path / "box", on_step=broken)
    assert told == ["long", "capped"] and all(r.succeeded for r in results.steps)
    assert results.outputs == plain.outputs

    def lasting(record):
        # Everything of a record but what differs between any two runs: its id, when it ran and for how long.
        return record.model_dump(exclude={"id", "started_at", "duration_seconds"})

    assert [lasting(r) for r in results.steps] == [lasting(r) for r in plain.steps]


# ── A run of a recipe, through a runner ────────────────────────────────────────────────────────────────


def test_a_run_is_recorded_and_committed_as_data_run_records_one(root: Path, runner: FakeRunner) -> None:
    run = recipe_runner.start_run(runner, "weekly", root=root)
    assert run.state == "queued" and run.kind == "run" and not run.settled
    assert recipes.list_runs(root=root) == [] and _status(root) == ""  # the note is on this machine only
    head = git.head_sha(root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and done.settled and done.isolated
    records = recipes.list_runs(root=root)
    assert [r.step for r in records] == ["long", "capped"] and all(r.isolated and r.succeeded for r in records)
    assert done.steps == records and done.outputs == {"capped": records[1].output}
    assert done.commit_sha == git.head_sha(root) != head and _status(root) == ""
    assert "Data run: weekly (2 steps ran)" in git.run_git(["log", "-1", "--format=%s"], cwd=root).stdout
    # Only the table asked for is stored: the other step's record says what it made, and that it isn't held.
    assert records[1].stored_as is not None and store.has(root, records[1].stored_as)
    assert records[0].stored_as is None and records[0].output is not None
    assert len(runner.asked_for) == 1
    # Asked again, it is the same run: nothing is recorded twice.
    assert recipe_runner.settle(runner, run.run_id, root) == done
    assert recipe_runner.follow(runner, run.run_id, root) == done and len(recipes.list_runs(root=root)) == 2
    # And a run here afterwards reads the stored output like any other.
    assert recipes._from_store(root, records[1].stored_as)["hours"].tolist() == [55, 58]


def test_a_step_marked_keep_is_asked_for_with_the_outputs(root: Path, runner: FakeRunner) -> None:
    _rewrite(root, lambda step: step.model_copy(update={"keep": True}) if step.name == "long" else step)
    git.run_git(["commit", "-am", "keep long"], cwd=root)
    assert recipes.get_recipe("weekly", root).steps[0].keep
    run = recipe_runner.start_run(runner, "weekly", root=root)
    assert run.request.outputs == ["capped", "long"]
    done = _finished(runner, root, run.run_id)
    assert all(r.stored_as is not None and store.has(root, r.stored_as) for r in done.steps)


def test_a_step_that_fails_is_a_finished_run_whose_record_says_why(root: Path, runner: FakeRunner) -> None:
    recipe_edit.add_step("weekly", "boom", run="steps/mine.py:boom", inputs={"table": "long"}, root=root)
    recipe_edit.set_output("weekly", "boom", root=root)
    run = recipe_runner.start_run(runner, "weekly", output="boom", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and [r.succeeded for r in done.steps] == [True, False]
    assert done.steps[-1].error == "RuntimeError: no" and done.outputs == {}
    assert "stopped at boom" in git.run_git(["log", "-1", "--format=%s"], cwd=root).stdout


def _refused(runner: FakeRunner, root: Path, match: str) -> None:
    head = git.head_sha(root)
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and done.settled and done.steps == []
    assert done.error is not None and done.error.startswith("the runner's results were refused:")
    assert match in done.error, done.error
    # Nothing of it is stored: no record, no commit, no object.
    assert recipes.list_runs(root=root) == [] and git.head_sha(root) == head and _status(root) == ""
    assert tables_stored(root) == 0


def test_an_output_whose_bytes_do_not_match_their_fingerprint_is_refused(root: Path, runner: FakeRunner) -> None:
    def corrupt(results: RunResults) -> RunResults:
        runner.corrupt = set(results.outputs.values())
        return results

    runner.change = corrupt
    _refused(runner, root, "bytes don't match their fingerprint")


def test_an_output_that_is_not_the_table_its_record_names_is_refused(root: Path, runner: FakeRunner) -> None:
    def other_table(results: RunResults) -> RunResults:
        long, capped = results.steps
        # `long`'s own table under `capped`'s name: real bytes, matching their fingerprint, of the wrong table.
        swapped = capped.model_copy(update={"stored_as": long.stored_as})
        return results.model_copy(update={"steps": [long, swapped], "outputs": {"capped": long.stored_as}})

    runner.change = other_table
    _refused(runner, root, "isn't the table its record names")


@pytest.mark.parametrize(("change", "match"), [
    (lambda r: r.model_copy(update={"steps": []}), "no step's record"),
    (lambda r: r.model_copy(update={"steps": r.steps[:1]}), "no record of capped"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0], r.steps[0]]}), "two records"),
    (lambda r: r.model_copy(update={"steps": [r.steps[1], r.steps[0]]}), "reads long, and no record before it"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0], r.steps[1].model_copy(
        update={"inputs": {"table": "sha256:" + "1" * 64}})]}), "isn't 'long' as this run has it"),
    (lambda r: r.model_copy(update={"outputs": {}}), "don't hold its output"),
    (lambda r: r.model_copy(update={"isolated": False}), "the runner says otherwise"),
    (lambda r: r.model_copy(update={"run_id": "run-9"}), "they are of run 'run-9'"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0].model_copy(update={"step": "other"}), r.steps[1]]}),
     "which the run didn't need"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0].model_copy(update={"params": {"above": 0}}), r.steps[1]]}),
     "settings aren't the step's"),
    (lambda r: r.model_copy(update={"steps": [
        r.steps[0].model_copy(update={"inputs": {"table": "sha256:" + "0" * 64}}), r.steps[1]]}),
     "isn't 'roster' as this run has it"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0].model_copy(update={"succeeded": False, "error": "x"}),
                                              r.steps[1]]}), "records follow it"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0], r.steps[1].model_copy(update={"rows": 99})]}),
     "rows and columns aren't those its record gives"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0].model_copy(update={"code": r.steps[0].code.model_copy(
        update={"files": {"steps/mine.py": "sha256:" + "0" * 64}})}), r.steps[1]]}),
     "isn't the code that was handed over"),
    # A failed record alone, with no inputs: the step it reads must have run before it.
    (lambda r: r.model_copy(update={"outputs": {}, "steps": [r.steps[1].model_copy(update={
        "succeeded": False, "error": "x", "inputs": {}, "output": None, "stored_as": None, "output_type": None,
        "rows": None, "columns": []})]}),
     "reads long, and no record before it says that ran"),
    # A record that made a table says, whole, what code made it.
    (lambda r: r.model_copy(update={"steps": [r.steps[0], r.steps[1].model_copy(update={"code": None})]}),
     "doesn't say what code ran"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0], r.steps[1].model_copy(update={
        "code": r.steps[1].code.model_copy(update={"files": {}})})]}),
     "doesn't name data/steps/"),
    (lambda r: r.model_copy(update={"steps": [r.steps[0], r.steps[1].model_copy(update={
        "code": r.steps[1].code.model_copy(update={"files": {
            k: v for k, v in r.steps[1].code.files.items() if k != "steps/helper.py"}})})]}),
     "doesn't name data/steps/helper.py, which the step runs"),
    (lambda r: _first(r, step_id="step_01ARZ3NDEKTSV4RRFFQ69G5FAV"), "names another step or recipe by id"),
    (lambda r: _first(r, recipe_id="recipe_01ARZ3NDEKTSV4RRFFQ69G5FAV"), "names another step or recipe by id"),
    (lambda r: _first(r, recipe="monthly"), "names another step or recipe by id"),
    (lambda r: _last(r, inputs={"other": r.steps[1].inputs["table"]}), "its record's inputs aren't the step's"),
    (lambda r: _last(r, inputs={**r.steps[1].inputs, "more": r.steps[1].inputs["table"]}),
     "its record's inputs aren't the step's"),
    # A failed record says what code ran too: a run works that out before the step is called.
    (lambda r: _last(r, succeeded=False, error="x", code=None, **NOTHING_MADE), "doesn't say what code ran"),
    # A record that succeeded has no error, and one that failed says why.
    (lambda r: _last(r, error="it didn't, really"), "says it succeeded and gives an error"),
    (lambda r: _last(r, succeeded=False, **NOTHING_MADE), "says it failed and doesn't say why"),
    (lambda r: _last(r, succeeded=False, error="", **NOTHING_MADE), "says it failed and doesn't say why"),
    # A record that succeeded describes an output, whole, of one kind: whether or not it was asked for.
    (lambda r: _first(r, **NOTHING_MADE), "says it succeeded and describes no output"),
    (lambda r: _last(r, **NOTHING_MADE), "says it succeeded and describes no output"),
    (lambda r: _last(r, stored_as=None), "says it succeeded and doesn't describe a table"),
    (lambda r: _last(r, output=None), "says it succeeded and doesn't describe a table"),
    (lambda r: _first(r, rows=None), "says it succeeded and doesn't describe a table"),
    (lambda r: _last(r, output_type=None), "says it succeeded and describes an output of no kind"),
    (lambda r: _first(r, lazy=True), "describes a table with what only another kind's record has (lazy)"),
    (lambda r: _first(r, output_type="grid"), "describes a grid with what only another kind's record has (columns, rows)"),
    # A step that failed made no output, or one its checks then failed on: these steps list no check.
    (lambda r: _last(r, succeeded=False, error="x"), "describes an output no check failed on"),
    (lambda r: _last(r, succeeded=False, error="x", output=None), "says it failed and doesn't describe a table"),
    (lambda r: _last(r, checks=[CheckResult(check="key-unique", passed=True)]),
     "doesn't give the result of each check the step lists"),
    (lambda r: _last(r, succeeded=False, error="x", checks=[CheckResult(check="key-unique", passed=True)],
                     **NOTHING_MADE), "gives checks' results for an output it doesn't describe"),
    # The table that came back is held to the whole of what its record says of it: each column's statistics too.
    (lambda r: _last(r, columns=[c.model_copy(update={"mean": c.mean + 1.0}) if c.name == "hours" else c
                                 for c in r.steps[1].columns]), "rows and columns aren't those its record gives"),
    (lambda r: _last(r, columns=[c.model_copy(update={"distinct": c.distinct + 1}) if c.name == "team" else c
                                 for c in r.steps[1].columns]), "rows and columns aren't those its record gives"),
    (lambda r: _last(r, columns=[c.model_copy(update={"maximum": "zz"}) if c.name == "team" else c
                                 for c in r.steps[1].columns]), "rows and columns aren't those its record gives"),
    (lambda r: _last(r, columns=list(reversed(r.steps[1].columns))), "rows and columns aren't those its record gives"),
    # A record's fingerprint is the one its step, data, code and environment give: reuse goes by it.
    (lambda r: _first(r, fingerprint="sha256:" + "2" * 64), "fingerprint isn't the one its data, settings, code"),
    (lambda r: _last(r, fingerprint=None), "fingerprint isn't the one its data, settings, code"),
    (lambda r: _last(r, environment=r.steps[1].environment.model_copy(update={"python": "2.7.18"})),
     "fingerprint isn't the one its data, settings, code"),
    (lambda r: _last(r, environment=None), "doesn't say what environment it ran in"),
    (lambda r: _first(r, rules=1), "made under the runner's rules 1"),
    (lambda r: _first(r, rules=None), "made under the runner's rules None"),
    # A step that failed because an input couldn't be read names no input, and has no fingerprint.
    (lambda r: r.model_copy(update={"outputs": {}, "steps": [r.steps[0].model_copy(update={
        "succeeded": False, "error": "x", "inputs": {}, **NOTHING_MADE})]}),
     "gives a fingerprint and not what the step was handed"),
    # An output asked for whose record stores it and the results don't hold it, or hold another.
    (lambda r: r.model_copy(update={"outputs": {"capped": r.steps[0].stored_as}}), "don't hold its output"),
])
def test_results_that_do_not_hold_to_the_request_are_refused_whole(root: Path, runner: FakeRunner, change, match) -> None:
    runner.change = change
    _refused(runner, root, match)


# What a step's record holds when the step raised before it made anything.
NOTHING_MADE = {"output": None, "stored_as": None, "output_type": None, "rows": None, "columns": []}


def _first(results: RunResults, **changes) -> RunResults:
    first, *rest = results.steps
    return results.model_copy(update={"steps": [first.model_copy(update=changes), *rest]})


def _last(results: RunResults, **changes) -> RunResults:
    """*results* with its last record changed; with the output it offered gone when the record now makes none."""
    *rest, last = results.steps
    changed = last.model_copy(update=changes)
    outputs = results.outputs if changed.output is not None else {}
    return results.model_copy(update={"steps": [*rest, changed], "outputs": outputs})


def test_a_step_that_could_not_read_its_input_is_a_finished_run_that_stopped_there(root: Path, runner: FakeRunner) -> None:
    # As a run here records it: no input named, no fingerprint, and why.
    runner.change = lambda r: r.model_copy(update={"outputs": {}, "steps": [r.steps[0].model_copy(update={
        "succeeded": False, "error": "ValueError: the file can't be read", "inputs": {}, "fingerprint": None,
        **NOTHING_MADE})]})
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and [r.succeeded for r in done.steps] == [False]
    assert done.steps[0].fingerprint is None and done.steps[0].inputs == {} and tables_stored(root) == 0


def test_a_record_that_names_code_its_step_does_not_run_is_refused(root: Path, runner: FakeRunner) -> None:
    # A file of the request, with its right fingerprint, that another step runs and this one doesn't.
    (ProjectPaths(root).data_steps_dir / "more.py").write_text("def same(table):\n    return table\n", encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=root)
    git.run_git(["commit", "-m", "another step's file"], cwd=root)
    recipe_edit.add_step("weekly", "again", run="steps/more.py:same", inputs={"table": "capped"}, root=root)
    recipe_edit.set_output("weekly", "again", root=root)
    recipe_edit.set_output("weekly", "capped", remove=True, root=root)

    def borrow(results: RunResults) -> RunResults:
        long, capped, again = results.steps
        files = {**long.code.files, "steps/more.py": again.code.files["steps/more.py"]}
        return results.model_copy(update={"steps": [
            long.model_copy(update={"code": long.code.model_copy(update={"files": files})}), capped, again]})

    runner.change = borrow
    _refused(runner, root, "names data/steps/more.py among the code it ran, which the step doesn't run")


def test_what_is_stored_of_an_output_is_what_was_worked_out_from_what_came_back(root: Path, runner: FakeRunner) -> None:
    # A mean added up in another order on another machine differs in its last digits: the record is taken,
    # and what is stored is the description worked out here.
    def nudge(results: RunResults) -> RunResults:
        columns = [c.model_copy(update={"mean": c.mean * (1 + 1e-13), "std": c.std * (1 - 1e-13)})
                   if c.name == "hours" else c for c in results.steps[1].columns]
        return _last(results, columns=columns)

    runner.change = nudge
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    honest = runner.made[run.run_id].steps[1]
    sent = runner.results(run.run_id).steps[1]
    assert sent.columns != honest.columns and done.steps[1].columns == honest.columns
    assert done.steps[1].rows == honest.rows == 2


# How ``accept`` treats each field of a record a runner sends back. Every field is here: one added to
# ``StepRun`` fails the test below until it is placed, and held in ``accept`` as it is placed.
HELD = {
    # given by the server, whatever the record says
    "id": "server", "recipe_commit": "server", "author": "server",
    # held to the request: the step, its settings, its data, its code
    "step_id": "request", "step": "request", "recipe_id": "request", "recipe": "request", "params": "request",
    "inputs": "request", "code": "request",
    # held to the rest of the record and to this Latris's rules
    "succeeded": "consistent", "error": "consistent", "checks": "consistent", "fingerprint": "consistent",
    "rules": "consistent", "isolated": "consistent",
    # the output: one kind's, whole or not at all, and worked out again here when it was asked for
    "output": "output", "stored_as": "output", "output_type": "output", "rows": "output", "columns": "output",
    "grid": "output", "lazy": "output", "shapes": "output",
    # the runner's word: only it was there
    "environment": "runner", "observed": "runner", "started_at": "runner", "duration_seconds": "runner",
}


def test_every_field_of_a_record_is_held_or_known_to_be_the_runners_word(root: Path, runner: FakeRunner) -> None:
    from latris.operations import data_kinds
    from latris.schema import StepRun
    from latris.schema.common import HumanActor

    assert set(HELD) == set(StepRun.model_fields)
    # A field only one kind of output fills is that kind's own, so no other kind's record may fill it.
    own = {name for kind in data_kinds.KINDS.values() for name in kind.own}
    assert own == {name for name, how in HELD.items() if how == "output"} - {"output", "stored_as", "output_type"}
    # What the server gives is its own, whatever came back.
    sent: dict[str, list] = {}

    def claim(results: RunResults) -> RunResults:
        steps = [r.model_copy(update={"recipe_commit": "f" * 40, "author": HumanActor(name="Someone Else")})
                 for r in results.steps]
        sent["ids"] = [r.id for r in steps]
        return results.model_copy(update={"steps": steps})

    runner.change = claim
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    assert not set(sent["ids"]) & {r.id for r in done.steps} and len({r.id for r in done.steps}) == 2
    assert all(r.id.startswith("data-run_") for r in done.steps)


def test_a_record_cannot_take_the_id_of_one_that_exists(root: Path, runner: FakeRunner) -> None:
    here, _ = recipes.run("weekly", root=root)
    taken = here.runs[0].id
    runner.change = lambda r: r.model_copy(update={"steps": [s.model_copy(update={"id": taken}) for s in r.steps]})
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    ids = [r.id for r in recipes.list_runs(root=root)]
    assert len(ids) == 4 and len(set(ids)) == 4


# ── Checks, through a runner ───────────────────────────────────────────────────────────────────────────


def _checked(root: Path, most: int) -> None:
    """``capped`` held to two checks: its key is unique, and no hours are above *most*."""
    checks = [{"check": "key-unique"}, {"check": "in-range", "params": {"column": "hours", "maximum": most}}]
    _rewrite(root, lambda step: recipes.Step.model_validate({**step.model_dump(mode="json"), "checks": checks})
             if step.name == "capped" else step)
    git.run_git(["commit", "-am", "checks"], cwd=root)


def test_a_step_whose_checks_hold_is_recorded_with_each_of_them(root: Path, runner: FakeRunner) -> None:
    _checked(root, most=60)
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    assert [(c.check, c.passed) for c in done.steps[1].checks] == [("key-unique", True), ("in-range", True)]
    here, _ = recipes.run("weekly", fresh=True, root=root)
    assert done.steps[1].checks == here.runs[1].checks


def test_a_step_whose_check_fails_is_recorded_as_a_run_here_records_it(root: Path, runner: FakeRunner) -> None:
    _checked(root, most=50)
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    capped = done.steps[1]
    # It failed, and says which check; the table it made is described and kept, to be looked at.
    assert not capped.succeeded and capped.error == "1 check failed on the output: in-range"
    assert [c.passed for c in capped.checks] == [True, False] and capped.checks[1].problems
    assert capped.output is not None and capped.stored_as is not None and store.has(root, capped.stored_as)
    assert done.outputs == {} and "stopped at capped" in git.run_git(["log", "-1", "--format=%s"], cwd=root).stdout


@pytest.mark.parametrize(("most", "change", "match"), [
    # A record that succeeded gives each check the step lists, in order, each of them passed.
    (60, lambda r: _last(r, checks=[]), "doesn't give the result of each check the step lists"),
    (60, lambda r: _last(r, checks=r.steps[1].checks[:1]), "doesn't give the result of each check the step lists"),
    (60, lambda r: _last(r, checks=list(reversed(r.steps[1].checks))), "doesn't give the result of each check"),
    (60, lambda r: _last(r, checks=[r.steps[1].checks[0], r.steps[1].checks[1].model_copy(
        update={"params": {"column": "hours", "maximum": 10_000}})]), "doesn't give the result of each check"),
    (60, lambda r: _last(r, checks=[r.steps[1].checks[0], r.steps[1].checks[1].model_copy(
        update={"passed": False, "problems": ["an hour is too long"]})]),
     "says it succeeded and that a check failed (in-range)"),
    (60, lambda r: _last(r, checks=[r.steps[1].checks[0], r.steps[1].checks[1].model_copy(
        update={"problems": ["an hour is too long"]})]), "gives a check that passed with problems, or failed with none"),
    (60, lambda r: _last(r, checks=[r.steps[1].checks[0], r.steps[1].checks[1].model_copy(
        update={"passed": False})]), "gives a check that passed with problems, or failed with none"),
    # One that failed with its output described gives a check that failed on it.
    (60, lambda r: _last(r, succeeded=False, error="1 check failed on the output: in-range"),
     "describes an output no check failed on"),
    # A check that failed isn't hidden by saying the step succeeded.
    (50, lambda r: _last(r, succeeded=True, error=None), "says it succeeded and that a check failed (in-range)"),
    (50, lambda r: _last(r, succeeded=True, error=None, checks=[c.model_copy(update={"passed": True, "problems": []})
                                                                  for c in r.steps[1].checks], stored_as=None),
     "says it succeeded and doesn't describe a table"),
    (50, lambda r: _last(r, checks=r.steps[1].checks[1:]), "doesn't give the result of each check the step lists"),
])
def test_a_record_whose_checks_are_not_the_steps_is_refused(root: Path, runner: FakeRunner, most, change, match) -> None:
    _checked(root, most=most)
    runner.change = change
    _refused(runner, root, match)


def test_a_failed_record_whose_checks_could_not_be_run_gives_none_of_them(root: Path, runner: FakeRunner) -> None:
    # A run here records this when a check can't be run at all: the output described, an error, no result.
    _checked(root, most=60)
    runner.change = lambda r: _last(r, succeeded=False, error="OSError: the table couldn't be opened", checks=[])
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and not done.steps[1].succeeded and done.steps[1].checks == []
    assert done.steps[1].stored_as is not None and store.has(root, done.steps[1].stored_as)


def test_an_undeclared_output_is_dropped(root: Path, runner: FakeRunner) -> None:
    def offer_more(results: RunResults) -> RunResults:
        long = results.steps[0]
        return results.model_copy(update={"outputs": {**results.outputs, "long": long.stored_as}})

    runner.change = offer_more
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished"
    long, capped = done.steps
    assert runner.asked_for == [capped.stored_as]  # the other was never read
    assert tables_stored(root) == 1 and long.stored_as is None


def test_who_asked_and_the_commit_are_the_requests_whatever_the_records_say(root: Path, runner: FakeRunner) -> None:
    from latris.schema.common import HumanActor

    runner.change = lambda r: r.model_copy(update={"steps": [
        s.model_copy(update={"author": HumanActor(name="Someone Else"), "recipe_commit": "f" * 40,
                             "code": s.code.model_copy(update={"commit": "f" * 40, "uncommitted": True,
                                                               "note": "trust me"})}) for s in r.steps]})
    run = recipe_runner.start_run(runner, "weekly", root=root)
    done = _finished(runner, root, run.run_id)
    assert all(r.author == run.request.author and r.author.name != "Someone Else" for r in done.steps)
    assert {r.recipe_commit for r in done.steps} == {run.request.recipe_commit}
    # And of the code: the commit, whether it was uncommitted, and the note beside it.
    here, _ = recipes.run("weekly", fresh=True, root=root)
    assert [r.code.model_copy(update={"commit": run.request.recipe_commit}) for r in here.runs] == [
        r.code for r in done.steps]
    assert {r.code.commit for r in done.steps} == {run.request.recipe_commit}


def test_a_runner_that_fails_is_a_runner_error(root: Path, runner: FakeRunner) -> None:
    runner.broken = "the box is unplugged"
    with pytest.raises(recipe_runner.RunnerError, match="couldn't take the run .*unplugged"):
        recipe_runner.start_run(runner, "weekly", root=root)
    runner.broken = None
    run = recipe_runner.start_run(runner, "weekly", root=root)
    runner.start(run.run_id)
    runner.finish(run.run_id)
    runner.broken = "gone"
    for call in (recipe_runner.follow, recipe_runner.cancel, recipe_runner.settle):
        with pytest.raises(recipe_runner.RunnerError):
            call(runner, run.run_id, root)
    runner.broken = None  # nothing was settled meanwhile: the run can still be taken
    assert recipe_runner.settle(runner, run.run_id, root).state == "finished"


def test_a_runner_that_answers_with_nonsense_is_a_runner_error(root: Path, runner: FakeRunner) -> None:
    runner.submit = lambda request, read: "../elsewhere"  # type: ignore[method-assign]
    with pytest.raises(recipe_runner.RunnerError, match="run id that can't be used"):
        recipe_runner.start_run(runner, "weekly", root=root)
    del runner.submit
    run = recipe_runner.start_run(runner, "weekly", root=root)
    runner.state = lambda run_id: {"state": "asleep"}  # type: ignore[method-assign]
    with pytest.raises(recipe_runner.RunnerError):
        recipe_runner.follow(runner, run.run_id, root)


def test_a_run_goes_queued_running_and_a_queued_one_can_be_cancelled(root: Path, runner: FakeRunner) -> None:
    first = recipe_runner.start_run(runner, "weekly", root=root)
    second = recipe_runner.start_run(runner, "weekly", root=root)
    assert recipe_runner.follow(runner, second.run_id, root).place == 2
    runner.start(first.run_id)
    at = recipe_runner.follow(runner, first.run_id, root)
    assert (at.state, at.step, at.place) == ("running", "long", None)
    assert recipe_runner.follow(runner, second.run_id, root).place == 1
    stopped = recipe_runner.cancel(runner, second.run_id, root)
    assert stopped.state == "cancelled" and stopped.settled
    runner.finish(second.run_id)  # too late: it stays cancelled, and nothing of it is taken
    assert recipe_runner.cancel(runner, second.run_id, root) == stopped
    assert recipe_runner.settle(runner, second.run_id, root) == stopped and recipes.list_runs(root=root) == []
    with pytest.raises(NotFoundError):
        recipe_runner.follow(runner, "run-77", root)
    with pytest.raises(NotFoundError):
        recipe_runner.follow(runner, "../run-1", root)


def test_a_state_of_another_run_is_a_runner_error_and_leaves_the_run_as_it_was(root: Path, runner: FakeRunner) -> None:
    from latris.schema.hosted_runs import RunState

    run = recipe_runner.start_run(runner, "weekly", root=root)
    other = RunState(run_id="run-9", state="cancelled")
    real_state, real_cancel = runner.state, runner.cancel
    runner.state = lambda run_id: other  # type: ignore[method-assign]
    runner.cancel = lambda run_id: other  # type: ignore[method-assign]
    with pytest.raises(recipe_runner.RunnerError, match="answered about run 'run-9'"):
        recipe_runner.follow(runner, run.run_id, root)
    with pytest.raises(recipe_runner.RunnerError, match="answered about run 'run-9'"):
        recipe_runner.cancel(runner, run.run_id, root)
    kept = recipe_runner.get_run(run.run_id, root)
    assert not kept.settled and kept.state == "queued"
    # Asked again once the runner answers about the right run, it is taken as usual.
    runner.state, runner.cancel = real_state, real_cancel  # type: ignore[method-assign]
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and len(done.steps) == 2


def test_a_run_the_runner_could_not_carry_out_is_failed_with_its_reason(root: Path, runner: FakeRunner) -> None:
    run = recipe_runner.start_run(runner, "weekly", root=root)
    runner.inputs[run.run_id] = {fingerprint: b"other bytes" for fingerprint in runner.inputs[run.run_id]}
    runner.start(run.run_id)
    runner.finish(run.run_id)
    failed = recipe_runner.follow(runner, run.run_id, root)
    assert failed.state == "failed" and failed.settled and "aren't its fingerprint's" in (failed.error or "")


def test_the_note_of_a_run_is_forgotten_a_day_after_it_ends(root: Path, runner: FakeRunner, monkeypatch) -> None:
    from datetime import timedelta

    from latris.schema.common import now_utc

    old = recipe_runner.start_run(runner, "weekly", root=root)
    recipe_runner.cancel(runner, old.run_id, root)
    open_run = recipe_runner.start_run(runner, "weekly", root=root)
    later = now_utc() + timedelta(days=2)
    monkeypatch.setattr(recipe_runner, "now_utc", lambda: later)
    recipe_runner.start_run(runner, "weekly", root=root)
    with pytest.raises(NotFoundError):
        recipe_runner.get_run(old.run_id, root)
    assert recipe_runner.get_run(open_run.run_id, root).state == "queued"  # one still going is kept


# ── A try, through a runner ────────────────────────────────────────────────────────────────────────────


def test_a_try_leaves_a_draft_and_its_view_and_records_nothing(root: Path, runner: FakeRunner) -> None:
    head = git.head_sha(root)
    run = recipe_runner.start_try(runner, "weekly", "tighter", run="steps/mine.py:capped",
                                  inputs={"table": "long"}, params={"most": 50}, key=["id"], root=root)
    assert run.kind == "try" and run.request.draft is not None and run.request.replaces is None
    assert run.request.outputs == ["tighter", "long"]  # the draft's table, and the one its view sets it against
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and done.draft is not None and done.ran == ["long"] and done.isolated
    assert done.draft.run.succeeded and done.draft.run.isolated and done.draft.run.rows == 2
    assert done.view is not None and done.view["comparison"] == "change" and done.view["change"]["cells_changed"] == 2
    assert recipes.list_runs(root=root) == [] and git.head_sha(root) == head and _status(root) == ""
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [done.draft.id]
    # It is a draft like any other: kept, it joins the recipe.
    _, step, _ = recipe_drafts.keep_step(done.draft.id, root=root)
    assert step.name == "tighter" and "tighter" in [s.name for s in recipes.get_recipe("weekly", root).steps]


def test_a_try_of_a_new_version_of_a_step(root: Path, runner: FakeRunner) -> None:
    run = recipe_runner.start_try(runner, "weekly", "long", replace="long", params={"above": 50}, root=root)
    assert run.request.replaces == recipes.get_recipe("weekly", root).steps[0].id
    assert run.request.outputs == ["long"]
    done = _finished(runner, root, run.run_id)
    assert done.draft is not None and done.draft.run.rows == 2 and done.ran == [] and done.view is not None


def test_a_try_with_a_template_copies_its_file_and_takes_it_out_when_no_draft_comes(root: Path, runner: FakeRunner) -> None:
    template = recipe_edit.get_template("deduplicate")
    file = ProjectPaths(root).data_steps_dir / f"{template.name}.py"
    with pytest.raises(ValueError):  # refused before it is handed over: nothing is left behind
        recipe_runner.start_try(runner, "weekly", "odd", template=template.name, inputs={"nothing": "long"}, root=root)
    assert not file.exists() and runner.requests == {}
    run = recipe_runner.start_try(runner, "weekly", "odd", template=template.name, inputs={"table": "long"},
                                  root=root)
    assert file.exists() and run.copied == [f"steps/{template.name}.py"]
    assert f"steps/{template.name}.py" in run.request.code
    assert recipe_runner.cancel(runner, run.run_id, root).state == "cancelled"
    assert not file.exists()


def test_a_try_whose_recipe_changed_while_it_ran_is_refused(root: Path, runner: FakeRunner) -> None:
    run = recipe_runner.start_try(runner, "weekly", "tighter", run="steps/mine.py:capped",
                                  inputs={"table": "long"}, params={"most": 50}, root=root)
    recipe_edit.set_step("weekly", "long", params={"above": 10}, root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and "changed while it ran" in (done.error or "")
    assert recipe_drafts.list_drafts(root=root) == []
    assert tables_stored(root) == 0


def test_a_try_whose_upstream_step_fails_says_which(root: Path, runner: FakeRunner) -> None:
    recipe_edit.add_step("weekly", "boom", run="steps/mine.py:boom", inputs={"table": "long"}, root=root)
    run = recipe_runner.start_try(runner, "weekly", "after", run="steps/mine.py:keep",
                                  inputs={"table": "boom"}, root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "failed" and (done.error or "").startswith("step 'boom', which the draft reads, failed")
    assert recipe_drafts.list_drafts(root=root) == []
    assert tables_stored(root) == 0  # not even the table of the step before it


# ── A table asked for lazily (#516) ────────────────────────────────────────────────────────────────────

LAZY = (
    "import pyarrow.dataset as pads\n\n\n"
    "def long_ones(table: pads.Dataset, *, above=0):\n"
    "    return table.to_table(filter=pads.field('hours') > above).to_pandas()\n"
)


def _lazily(root: Path) -> None:
    """A recipe ``lazily`` whose one step asks for the roster as a pyarrow dataset."""
    (ProjectPaths(root).data_steps_dir / "lazy.py").write_text(LAZY, encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=root)
    git.run_git(["commit", "-m", "lazy step"], cwd=root)
    recipes.create_recipe("lazily", datasets={"roster": "roster"}, outputs=["long"], root=root, steps=[
        {"name": "long", "run": "steps/lazy.py:long_ones", "inputs": {"table": "roster"}, "params": {"above": 45},
         "key": ["id"]}])


def _without_copies(request: RunRequest) -> RunRequest:
    """*request* as a runner that doesn't pass a table's copy on gives it to Latris: its inputs as they
    were before a request carried one."""
    inputs = {name: item.model_copy(update={"table_stored_as": None, "table_fingerprint": None,
                                           "objects": [o for o in item.objects if o != item.table_stored_as]})
              for name, item in request.inputs.items()}
    return request.model_copy(update={"inputs": inputs})


def test_a_dataset_no_step_asks_for_lazily_is_handed_over_as_it_always_was(root: Path) -> None:
    from latris.operations import datasets

    _lazily(root)
    request, files = recipe_runner.request_for_run("weekly", root=root)
    roster = datasets.get_dataset("roster", root=root)
    assert roster.table_stored_as is not None  # it has a copy: no step of this recipe scans it
    # The input, as written, is the one a request built before a copy could be carried: the same fields,
    # nothing more, and only the dataset's own bytes are handed over.
    written = json.loads(request.model_dump_json())["inputs"]["roster"]
    assert written == {"dataset_id": roster.id, "fingerprint": roster.fingerprint, "format": "csv",
                       "kind": "table", "objects": []}
    assert list(files) == [roster.fingerprint]


def test_a_dataset_a_step_asks_for_lazily_carries_its_copy(root: Path) -> None:
    from latris.operations import datasets

    _lazily(root)
    request, files = recipe_runner.request_for_run("lazily", root=root)
    roster = datasets.get_dataset("roster", root=root)
    item = request.inputs["roster"]
    assert (item.table_stored_as, item.table_fingerprint) == (roster.table_stored_as, roster.table_fingerprint)
    assert item.objects == [roster.table_stored_as]
    assert set(files) == {roster.fingerprint, roster.table_stored_as}
    assert RunRequest.model_validate_json(request.model_dump_json()) == request


def test_a_dataset_without_a_copy_is_handed_over_as_it_always_was(root: Path) -> None:
    from latris.operations import datasets

    _lazily(root)
    roster = datasets.get_dataset("roster", root=root)
    library = ProjectPaths(root).data_datasets_yaml
    from latris.repo.yaml_io import dump_model, load_model
    from latris.schema import DatasetLibrary

    held = load_model(DatasetLibrary, library)
    for entry in held.entries:
        entry.table_stored_as = entry.table_fingerprint = None
    dump_model(held, library)
    request, files = recipe_runner.request_for_run("lazily", root=root)
    assert json.loads(request.model_dump_json())["inputs"]["roster"] == {
        "dataset_id": roster.id, "fingerprint": roster.fingerprint, "format": "csv", "kind": "table", "objects": []}
    assert list(files) == [roster.fingerprint]


def test_a_copy_that_is_not_here_is_not_fetched_and_the_run_is_recorded_the_same(
        root: Path, runner: FakeRunner, monkeypatch) -> None:
    from latris.operations import data_remote, datasets
    from tests.store_objects import remove_object

    _lazily(root)
    roster = datasets.get_dataset("roster", root=root)
    remove_object(root, roster.table_stored_as)  # trimmed: only the remote would hold it
    reached: list[object] = []
    monkeypatch.setattr(data_remote, "ensure", lambda *a, **k: reached.append(a) or [])
    run = recipe_runner.start_run(runner, "lazily", root=root)
    assert reached == []  # making a request reaches no remote (#403)
    item = run.request.inputs["roster"]
    assert (item.table_stored_as, item.table_fingerprint, item.objects) == (None, None, [])
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished", done.error
    [record] = done.steps
    assert record.inputs == {"table": roster.table_fingerprint} and record.rows == 2


@pytest.mark.parametrize("passes_copy", [True, False])
def test_a_lazy_step_run_elsewhere_is_recorded_as_a_run_here_records_it(
        root: Path, runner: FakeRunner, monkeypatch, passes_copy: bool) -> None:
    from latris.operations import data_kinds

    _lazily(root)
    if not passes_copy:
        real = runner.submit
        monkeypatch.setattr(runner, "submit", lambda request, read: real(_without_copies(request), read))
    run = recipe_runner.start_run(runner, "lazily", root=root)
    # The runner reads the table whole only when it wasn't given the copy to scan.
    read_whole: list[str] = []
    real_table = data_kinds._dataset_table
    monkeypatch.setattr(data_kinds, "_dataset_table",
                        lambda paths, dataset: read_whole.append(dataset.name) or real_table(paths, dataset))
    runner.start(run.run_id)
    runner.finish(run.run_id)
    assert read_whole == ([] if passes_copy else ["roster"])
    monkeypatch.setattr(data_kinds, "_dataset_table", real_table)
    done = recipe_runner.follow(runner, run.run_id, root)
    done = recipe_runner.settle(runner, run.run_id, root)
    assert done.state == "finished", done.error
    [there] = done.steps
    here, _ = recipes.run("lazily", root=root, fresh=True)
    [local] = here.runs
    assert (there.inputs, there.output, there.fingerprint, there.rows) == (
        local.inputs, local.output, local.fingerprint, local.rows)


def test_a_copy_is_named_whole_and_only_for_a_table() -> None:
    from latris.schema.hosted_runs import RunInput

    one, two = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    base = {"dataset_id": "dataset_01MB3K26W3FWGFMB1DPN98ZVCX", "fingerprint": one, "format": "csv"}
    with pytest.raises(ValueError, match="both"):
        RunInput(**base, table_stored_as=two, objects=[two])
    with pytest.raises(ValueError, match="among the objects"):
        RunInput(**base, table_stored_as=two, table_fingerprint=two)
    with pytest.raises(ValueError, match="only a table"):
        RunInput(**{**base, "format": "zarr"}, kind="grid", table_stored_as=two, table_fingerprint=two, objects=[two])
    # A Parquet file's copy is its own object.
    parquet = RunInput(**base, table_stored_as=one, table_fingerprint=two)
    assert parquet.objects == [] and RunInput.model_validate_json(parquet.model_dump_json()) == parquet


def test_the_note_of_a_run_keeps_the_copy_it_handed_over(root: Path, runner: FakeRunner) -> None:
    _lazily(root)
    run = recipe_runner.start_run(runner, "lazily", root=root)
    item = recipe_runner.get_run(run.run_id, root).request.inputs["roster"]
    assert item == run.request.inputs["roster"] and item.table_stored_as is not None


@pytest.mark.parametrize(("text", "scans"), [
    ("import pyarrow.dataset as pads\ndef s(t: pads.Dataset, u): ...", {"t"}),
    ("import pyarrow.dataset\ndef s(t: pyarrow.dataset.Dataset): ...", {"t"}),
    ("from __future__ import annotations\nfrom pyarrow.dataset import Dataset as D\ndef s(t: 'D'): ...", {"t"}),
    ("from pyarrow import dataset as ds\ndef s(t: ds.Dataset): ...", {"t"}),
    ("def s(t: 'pyarrow.dataset.Dataset'): ...", {"t"}),  # written out in full, imported nowhere
    ("import pandas as pd\ndef s(t: pd.DataFrame, u): ...", set()),
    # Imported only for a type checker: the loaded function's annotation names nothing, so no scan.
    ("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import pyarrow.dataset as pads\n"
     "def s(t: 'pads.Dataset'): ...", set()),
    ("import pyarrow.dataset as pads\ndef s(*, t: pads.Dataset): ...", set()),  # a setting, not data
    ("def s(t: (", set()),
    ("import pyarrow.dataset as pads\ndef other(t: pads.Dataset): ...", set()),
])
def test_which_inputs_a_step_scans_is_read_from_its_text_as_the_loaded_function_reads(text: str, scans: set) -> None:
    from latris.operations import data_kinds

    assert data_kinds.scans_asked_in_text(text, "s") == scans
