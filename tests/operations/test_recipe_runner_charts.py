"""A step's own chart where a host runs the recipe (#550; DATA.md → "Where it runs"): the chart's code travels
in the run request beside the step's, the runner draws it after the step, and the drawings and figures it
returns are held to checks of their own before any is stored. A drawing that doesn't pass is refused alone,
with why, and the step's own record stands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from latris.operations import charts, recipe_edit, recipe_runner, recipes, step_charts
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from latris.schema.common import HumanActor
from latris.schema.hosted_runs import RunRequest, RunResults, SubmittedRun
from latris.schema.recipes import ChartRun
from tests.operations.test_recipe_runner import _finished, _status, build
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")
pytest.importorskip("plotly")

# The charts' file imports a helper of its own, and reads nothing it isn't handed.
CHARTS = (
    "import plotly.graph_objects as go\n\nfrom shades import shade\n\n\n"
    "def hours(output):\n"
    "    return go.Figure([go.Bar(x=list(output['id']), y=list(output['hours']), marker_color=shade())])\n\n\n"
    "def against(output, table):\n"
    "    return go.Figure([go.Scatter(x=list(table['hours']), y=list(output['hours']))])\n\n\n"
    "def broken(output):\n    raise RuntimeError('no chart today')\n\n\n"
    "def peeking(output):\n    open('/etc/hostname').read()\n    return go.Figure()\n"
)


def _base(tmp_path: Path) -> Path:
    """``test_recipe_runner``'s project, with a chart of its own on each step of ``weekly``: ``long`` (whose
    table the run isn't asked for) and the output ``capped``."""
    root = build(tmp_path)
    steps = ProjectPaths(root).data_steps_dir
    (steps / "charts.py").write_text(CHARTS, encoding="utf-8")
    (steps / "shades.py").write_text("def shade():\n    return 'grey'\n", encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=root)
    git.run_git(["commit", "-m", "charts"], cwd=root)
    recipe_edit.set_step("weekly", "long", chart="steps/charts.py:hours", root=root)
    recipe_edit.set_step("weekly", "capped", chart="steps/charts.py:against", root=root)
    return root


@pytest.fixture
def root(built_once, git_identity) -> Path:
    return built_once(_base)


@pytest.fixture
def runner(tmp_path: Path) -> FakeRunner:
    return FakeRunner(tmp_path / "sandbox")


def _run(runner: FakeRunner, root: Path, change=None) -> SubmittedRun:
    if change is not None:
        runner.change = change
    run = recipe_runner.start_run(runner, "weekly", root=root)
    return _finished(runner, root, run.run_id)


def _chart_of(results: RunResults, step: str, **changes) -> RunResults:
    """*results* with the drawing of *step*'s chart changed."""
    return results.model_copy(update={"charts": [
        c.model_copy(update=changes) if c.step == step else c for c in results.charts]})


def _stands(root: Path, done: SubmittedRun) -> None:
    """The run's own result stands: finished, both records stored and committed, the output in the store."""
    records = recipes.list_runs(root=root)
    assert done.state == "finished" and done.error is None and done.steps == records
    assert [r.step for r in records] == ["long", "capped"] and all(r.succeeded for r in records)
    assert store.has(root, records[1].stored_as) and _status(root) == ""


# ── The request ────────────────────────────────────────────────────────────────────────────────────────


def test_a_run_request_carries_each_chart_functions_code_with_its_steps(root: Path) -> None:
    request, _ = recipe_runner.request_for_run("weekly", root=root)
    assert request.charts == ["long", "capped"]
    # The chart's file and what it imports, beside the steps' own; still nothing the run doesn't use.
    assert set(request.code) == {"steps/mine.py", "steps/helper.py", "steps/charts.py", "steps/shades.py"}
    assert request.code["steps/charts.py"] == CHARTS and request.uncommitted == []
    again = RunRequest.model_validate_json(request.model_dump_json())
    assert again == request and json.loads(request.model_dump_json())["charts"] == ["long", "capped"]
    # Only the charts of the steps the run needs are asked for.
    assert recipe_runner.request_for_run("weekly", output="capped", root=root)[0].charts == ["long", "capped"]
    recipe_edit.set_step("weekly", "long", clear_chart=True, root=root)
    assert recipe_runner.request_for_run("weekly", root=root)[0].charts == ["capped"]


def test_a_request_that_asks_for_no_chart_is_written_as_it_always_was(root: Path) -> None:
    for step in ("long", "capped"):
        recipe_edit.set_step("weekly", step, clear_chart=True, root=root)
    request, _ = recipe_runner.request_for_run("weekly", root=root)
    assert request.charts == [] and "charts" not in json.loads(request.model_dump_json())
    assert set(request.code) == {"steps/mine.py", "steps/helper.py"}


def test_a_request_names_only_charts_it_holds_the_code_of(root: Path) -> None:
    request, _ = recipe_runner.request_for_run("weekly", root=root)
    given = request.model_dump(mode="json")
    for change, match in [
        ({"charts": ["long", "long"]}, "twice"),
        ({"charts": ["nobody"]}, "no step of recipe"),
        ({"code": {k: v for k, v in given["code"].items() if k != "steps/charts.py"}, "uncommitted": []},
         "doesn't hold its chart's code"),
    ]:
        with pytest.raises(ValueError, match=match):
            RunRequest.model_validate({**given, **change})
    bare = request.recipe.model_copy(update={"steps": [
        s.model_copy(update={"chart": None}) for s in request.recipe.steps]})
    with pytest.raises(ValueError, match="a chart of its own"):
        RunRequest.model_validate({**given, "recipe": bare.model_dump(mode="json")})


def test_a_try_asks_for_no_chart_and_runs_where_a_step_names_one(root: Path, runner: FakeRunner) -> None:
    """A try draws no chart (as `data step try` draws none), so its request holds no chart's code, and the
    runner doesn't count the missing file against the recipe."""
    run = recipe_runner.start_try(runner, "weekly", "capped", replace="capped", run="steps/mine.py:capped",
                                  inputs={"table": "long"}, params={"most": 50}, key=["id"], root=root)
    assert run.request.charts == [] and "steps/charts.py" not in run.request.code
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and done.draft is not None, done.error
    assert done.charts == [] and done.charts_refused == [] and step_charts.list_drawings(ProjectPaths(root)) == []
    assert done.draft.run is not None and done.draft.run.succeeded


def _unasked_line(results: RunResults) -> RunResults:
    """*results* with a drawing nobody asked for: of its last record's step, well-formed."""
    from latris.schema import new_id

    record = results.steps[-1]
    line = ChartRun(id=new_id("chart-run"), step_id=record.step_id, step=record.step, recipe_id=record.recipe_id,
                    recipe=record.recipe, recipe_commit="", run_id=record.id, chart="steps/charts.py:against",
                    inputs=record.inputs, output=record.output, succeeded=False, error="no", fingerprint=record.output,
                    code=record.code, environment=record.environment, rules=step_charts.RULES, author=record.author,
                    duration_seconds=0.0)
    return results.model_copy(update={"charts": [line]})


def test_a_try_that_comes_back_with_a_chart_has_it_refused_and_leaves_its_draft(root: Path, runner: FakeRunner) -> None:
    runner.change = _unasked_line
    run = recipe_runner.start_try(runner, "weekly", "capped", replace="capped", run="steps/mine.py:capped",
                                  inputs={"table": "long"}, params={"most": 50}, key=["id"], root=root)
    done = _finished(runner, root, run.run_id)
    assert done.state == "finished" and done.draft is not None and done.charts == []
    assert [(r.step, r.error) for r in done.charts_refused] == [
        ("capped", "the run wasn't asked for a chart of step 'capped'")]
    assert not ProjectPaths(root).data_charts_jsonl.exists()


def test_a_combine_asks_for_no_chart_and_refuses_one_that_comes_back(root: Path, runner: FakeRunner) -> None:
    runner.change = _unasked_line
    run = recipe_runner.start_combine(runner, "weekly", ["long", "capped"], run="steps/mine.py:capped",
                                      inputs={"table": "roster"}, params={"most": 58}, key=["id"], root=root)
    assert run.kind == "combine" and run.request.charts == [] and run.compared.request.charts == []
    assert "steps/charts.py" not in {*run.request.code, *run.compared.request.code}
    for run_id in (run.run_id, run.compared.run_id):
        runner.start(run_id)
        runner.finish(run_id)
    done = recipe_runner.settle(runner, run.run_id, root)
    assert done.state == "finished" and done.draft is not None and done.draft.combines is not None, done.error
    # One came back with each of its two runs (the draft's, and the steps' as they are): both are noted.
    assert done.charts == [] and len(done.charts_refused) == 2
    assert all("wasn't asked for a chart of step 'capped'" in r.error for r in done.charts_refused)
    assert not ProjectPaths(root).data_charts_jsonl.exists()


# ── Carrying it out ────────────────────────────────────────────────────────────────────────────────────


def test_carrying_a_request_out_draws_the_charts_it_asks_for_and_no_other(root: Path, tmp_path: Path) -> None:
    import plotly.io as pio

    request, files = recipe_runner.request_for_run("weekly", root=root)
    results = recipe_runner.run_request(request, recipe_runner._reader(files), tmp_path / "work", isolated=True)
    assert [c.step for c in results.charts] == ["long", "capped"] and all(c.succeeded for c in results.charts)
    by_step = {r.step: r for r in results.steps}
    for drawing in results.charts:
        record = by_step[drawing.step]
        assert drawing.run_id == record.id and (drawing.output, drawing.inputs) == (record.output, record.inputs)
        assert set(drawing.code.files) == {"steps/charts.py", "steps/shades.py"}
        assert drawing.code.commit == request.recipe_commit and not drawing.code.uncommitted
        figure = recipe_runner.output_file(tmp_path / "work", drawing.figure).read_text(encoding="utf-8")
        assert pio.from_json(figure).data and len(figure.encode()) == drawing.size
    # Asked for one only, the other isn't drawn.
    one = request.model_copy(update={"charts": ["capped"]})
    results = recipe_runner.run_request(one, recipe_runner._reader(files), tmp_path / "again")
    assert [c.step for c in results.charts] == ["capped"]


@pytest.mark.parametrize(("chart", "match"), [
    ("steps/charts.py:broken", "RuntimeError: no chart today"),
    ("steps/charts.py:peeking", "hostname"),
])
def test_a_chart_that_fails_there_is_recorded_as_failed_and_its_step_stands(
        root: Path, runner: FakeRunner, chart: str, match: str) -> None:
    recipe_edit.set_step("weekly", "capped", chart=chart, root=root)
    done = _run(runner, root)
    _stands(root, done)
    assert done.charts_refused == []
    failed = next(c for c in done.charts if c.step == "capped")
    assert not failed.succeeded and failed.figure is None and match in failed.error
    assert step_charts.list_drawings(ProjectPaths(root)) == done.charts


# ── What comes back ────────────────────────────────────────────────────────────────────────────────────


def test_a_returned_figure_is_stored_and_its_line_appended(root: Path, runner: FakeRunner) -> None:
    import plotly.io as pio

    sent: dict[str, list[str]] = {}

    def remember(results: RunResults) -> RunResults:
        sent["ids"] = [c.id for c in results.charts]
        sent["runs"] = [c.run_id for c in results.charts]
        return results

    done = _run(runner, root, remember)
    _stands(root, done)
    drawings = step_charts.list_drawings(ProjectPaths(root))
    assert done.charts == drawings and done.charts_refused == []
    assert [d.step for d in drawings] == ["long", "capped"] and all(d.succeeded for d in drawings)
    records = {r.step: r for r in done.steps}
    for drawing in drawings:
        # Each line names its step's record as stored, under an id given here, and its figure is in the store.
        assert drawing.run_id == records[drawing.step].id and drawing.run_id not in sent["runs"]
        assert drawing.id not in sent["ids"] and drawing.id.startswith("chart-run_")
        assert drawing.author == done.request.author and drawing.recipe_commit == done.request.recipe_commit
        store.verify(root, drawing.figure)
        assert pio.from_json(store.path(root, drawing.figure).read_text(encoding="utf-8")).data
    # Appended and committed with the run's records, in the one commit.
    assert done.commit_sha == git.head_sha(root)
    changed = git.run_git(["show", "--name-only", "--format=%s", "HEAD"], cwd=root).stdout
    assert "Data run: weekly (2 steps ran, 2 charts drawn)" in changed
    assert "data/runs.jsonl" in changed and "data/charts.jsonl" in changed
    # `data chart --own` gives the stored figure, as after a run here.
    own = charts.own_step_chart("weekly", "capped", root=root)
    assert own.chart.kind == "own" and own.own.chart_run_id == drawings[1].id
    # Settled again, nothing is recorded twice.
    assert recipe_runner.settle(runner, done.run_id, root) == done
    assert len(step_charts.list_drawings(ProjectPaths(root))) == 2


def test_a_runner_that_returns_no_chart_lines_is_as_it_always_was(root: Path, runner: FakeRunner) -> None:
    done = _run(runner, root, lambda results: results.model_copy(update={"charts": []}))
    _stands(root, done)
    assert done.charts == [] and done.charts_refused == []
    assert not ProjectPaths(root).data_charts_jsonl.exists()
    assert "Data run: weekly (2 steps ran)" in git.run_git(["log", "-1", "--format=%s"], cwd=root).stdout
    assert len(runner.asked_for) == 1  # the output's table, and no figure


def _taken_and_refused(root: Path, done: SubmittedRun, match: str, *, taken: list[str]) -> None:
    """The run stands, the drawings of *taken* alone are stored, and the one refusal says *match*."""
    _stands(root, done)
    assert [c.step for c in done.charts] == taken
    assert step_charts.list_drawings(ProjectPaths(root)) == done.charts
    [refused] = done.charts_refused
    assert match in refused.error, refused.error


def test_a_line_for_a_step_that_was_not_in_the_request_is_refused(root: Path, runner: FakeRunner) -> None:
    def stray(results: RunResults) -> RunResults:
        return results.model_copy(update={"charts": [*results.charts,
                                                     results.charts[0].model_copy(update={"step": "elsewhere"})]})

    done = _run(runner, root, stray)
    _taken_and_refused(root, done, "wasn't asked for a chart of step 'elsewhere'", taken=["long", "capped"])
    assert done.charts_refused[0].step == "elsewhere"


def test_a_line_for_a_step_whose_chart_was_not_asked_for_is_refused(root: Path, runner: FakeRunner) -> None:
    """A step of the recipe, but not one the request asked a chart of: nothing of it is read or stored."""
    run = recipe_runner.start_run(runner, "weekly", root=root)
    wider = runner.requests[run.run_id]
    note = ProjectPaths(root).data_submitted_run(run.run_id)
    narrowed = run.model_copy(update={"request": run.request.model_copy(update={"charts": ["capped"]})})
    from latris.repo.yaml_io import dump_model

    dump_model(narrowed, note)  # the server asked for one chart; the runner draws two all the same
    assert wider.charts == ["long", "capped"]
    done = _finished(runner, root, run.run_id)
    _taken_and_refused(root, done, "wasn't asked for a chart of step 'long'", taken=["capped"])
    assert len(runner.asked_for) == 2  # the output and the one figure


def test_a_figure_whose_bytes_do_not_match_is_refused(root: Path, runner: FakeRunner) -> None:
    def corrupt(results: RunResults) -> RunResults:
        runner.corrupt.add(results.charts[1].figure)
        return results

    done = _run(runner, root, corrupt)
    _taken_and_refused(root, done, "bytes don't match their fingerprint", taken=["long"])
    assert not store.has(root, runner.made[done.run_id].charts[1].figure)


def test_an_oversize_figure_is_refused_without_its_bytes_being_asked_for(root: Path, runner: FakeRunner) -> None:
    # The drawing says it is over the cap: its bytes are never asked for.
    done = _run(runner, root, lambda results: _chart_of(results, "capped", size=step_charts.MOST_BYTES + 1))
    _taken_and_refused(root, done, f"over the {step_charts.MOST_BYTES:,} a chart may be", taken=["long"])
    assert runner.made[done.run_id].charts[1].figure not in runner.asked_for


def test_a_figure_that_arrives_larger_than_a_chart_may_be_is_refused(
        root: Path, runner: FakeRunner, monkeypatch) -> None:
    run = recipe_runner.start_run(runner, "weekly", root=root)
    runner.start(run.run_id)
    runner.finish(run.run_id)
    sizes = [c.size for c in runner.made[run.run_id].charts]
    # A cap between the two figures' sizes: the smaller is taken, the larger stopped as it arrives, though its
    # drawing gives a size under the cap.
    monkeypatch.setattr(step_charts, "MOST_BYTES", (min(sizes) + max(sizes)) // 2)
    small, large = sorted(runner.made[run.run_id].charts, key=lambda c: c.size)
    runner.change = lambda results: _chart_of(results, large.step, size=min(sizes))
    done = recipe_runner.settle(runner, run.run_id, root)
    _taken_and_refused(root, done, "more than the", taken=[small.step])
    assert not store.has(root, large.figure)


def test_a_figure_that_is_not_the_size_its_line_says_is_refused(root: Path, runner: FakeRunner) -> None:
    done = _run(runner, root, lambda results: _chart_of(results, "capped", size=results.charts[1].size - 1))
    _taken_and_refused(root, done, "bytes its drawing says", taken=["long"])


def test_a_figure_that_is_not_json_is_refused(root: Path, runner: FakeRunner) -> None:
    """The fingerprint and the size hold, but the object is the output's table: no figure."""
    def table_for_figure(results: RunResults) -> RunResults:
        table = results.outputs["capped"]
        size = recipe_runner.output_file(runner.folder / results.run_id, table).stat().st_size
        return _chart_of(results, "capped", figure=table, size=size)

    done = _run(runner, root, table_for_figure)
    _taken_and_refused(root, done, "isn't a JSON object", taken=["long"])


def test_a_figure_nested_past_what_the_decoder_reads_is_refused_alone(root: Path, runner: FakeRunner,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """The fingerprint, the size and the cap all hold, and reading it as JSON raises ``RecursionError``, not a
    ``ValueError``: the drawing is refused like any other figure that isn't one, and the run is settled.

    How deep the decoder reads depends on the interpreter (3.14's reads this figure whole), so the decoder is
    made to raise for this figure alone, on every Python, as it does on some for one nested deep enough."""
    depth = 100_000
    nested = ('{"a":' * depth + "1" + "}" * depth).encode()
    assert len(nested) < step_charts.MOST_BYTES
    loads = json.loads

    def too_deep(text, *args, **kwargs):  # type: ignore[no-untyped-def]
        if text == nested.decode("utf-8"):
            raise RecursionError("maximum recursion depth exceeded while decoding a JSON object")
        return loads(text, *args, **kwargs)

    monkeypatch.setattr(json, "loads", too_deep)

    def deep(results: RunResults) -> RunResults:
        figure = store.put_bytes(runner.folder / results.run_id, nested)
        return _chart_of(results, "capped", figure=figure, size=len(nested))

    done = _run(runner, root, deep)
    _taken_and_refused(root, done, "isn't a JSON object", taken=["long"])
    assert done.settled and not store.has(root, runner.change(runner.made[done.run_id]).charts[1].figure)


def test_a_runner_that_cannot_give_a_figure_loses_the_chart_and_not_the_run(root: Path, runner: FakeRunner) -> None:
    given = runner.output

    def output(run_id: str, fingerprint: str):
        if fingerprint in {c.figure for c in runner.made[run_id].charts}:
            raise ConnectionError("gone")
        return given(run_id, fingerprint)

    runner.output = output  # type: ignore[method-assign]
    done = _run(runner, root)
    _stands(root, done)
    assert done.charts == [] and len(done.charts_refused) == 2
    assert all("its figure didn't come back" in r.error and "ConnectionError: gone" in r.error
               for r in done.charts_refused)


def _other_code(results: RunResults) -> RunResults:
    code = results.charts[1].code
    return _chart_of(results, "capped", code=code.model_copy(update={"files": {"steps/charts.py": code.files[
        "steps/shades.py"], "steps/shades.py": code.files["steps/shades.py"]}}))


def _less_code(results: RunResults) -> RunResults:
    code = results.charts[1].code
    return _chart_of(results, "capped", code=code.model_copy(update={"files": {
        "steps/charts.py": code.files["steps/charts.py"]}}))


def _second(results: RunResults) -> RunResults:
    return results.model_copy(update={"charts": [*results.charts, results.charts[1]]})


@pytest.mark.parametrize(("change", "match"), [
    (lambda r: _chart_of(r, "capped", run_id=r.steps[0].id), "names no run of step 'capped'"),
    (lambda r: _chart_of(r, "capped", run_id="data-run_01HZZZZZZZZZZZZZZZZZZZZZZZ"), "names no run of step"),
    (lambda r: _chart_of(r, "capped", step_id=r.steps[0].step_id), "another step or recipe by id"),
    (lambda r: _chart_of(r, "capped", recipe="other"), "another step or recipe by id"),
    (lambda r: _chart_of(r, "capped", chart="steps/charts.py:hours"), "the step names 'steps/charts.py:against'"),
    (lambda r: _chart_of(r, "capped", output=r.steps[0].output), "aren't the ones its step's record gives"),
    (lambda r: _chart_of(r, "capped", inputs={}), "aren't the ones its step's record gives"),
    (_other_code, "isn't the chart's code as it was handed over"),
    (_less_code, "isn't the chart's code as it was handed over"),
    (lambda r: _chart_of(r, "capped", rules=step_charts.RULES + 1), "the runner has to run the same Latris"),
    (lambda r: _chart_of(r, "capped", fingerprint=r.charts[0].fingerprint), "its fingerprint isn't the one"),
    (lambda r: _chart_of(r, "capped", environment=r.charts[1].environment.model_copy(update={"python": "2.7"})),
     "another environment"),
    (lambda r: _chart_of(r, "capped", error="and yet"), "says it succeeded and gives an error"),
    (lambda r: _chart_of(r, "capped", figure=None), "says it succeeded and gives an error, or names no figure"),
    (lambda r: _chart_of(r, "capped", succeeded=False), "says it failed and doesn't say why, or names a figure"),
    (lambda r: _chart_of(r, "capped", succeeded=False, figure=None, size=None), "says it failed and doesn't say why"),
    (_second, "has two drawings of its chart"),
])
def test_a_line_that_does_not_hold_to_the_request_is_refused_alone(root: Path, runner: FakeRunner, change,
                                                                   match: str) -> None:
    done = _run(runner, root, change)
    taken = ["long", "capped"] if change is _second else ["long"]
    _taken_and_refused(root, done, match, taken=taken)
    assert done.charts_refused[0].step == "capped"


def test_a_chart_of_a_step_that_failed_is_refused(root: Path, runner: FakeRunner) -> None:
    """No chart is drawn of a step that made nothing: a runner that returns one all the same has it refused,
    and the run is recorded as the failed run it was."""
    recipe_edit.set_step("weekly", "capped", params={"most": 58}, root=root)
    recipe = recipes.get_recipe("weekly", root)
    from latris.repo.yaml_io import dump_model

    dump_model(recipe.model_copy(update={"steps": [
        s.model_copy(update={"run": "steps/mine.py:boom", "params": {}}) if s.name == "capped" else s
        for s in recipe.steps]}), ProjectPaths(root).data_recipe("weekly"))
    git.run_git(["commit", "-am", "boom"], cwd=root)

    def claim(results: RunResults) -> RunResults:
        assert [c.step for c in results.charts] == ["long"]  # the failed step's chart wasn't drawn
        failed = results.steps[1]
        return results.model_copy(update={"charts": [*results.charts, results.charts[0].model_copy(update={
            "step": "capped", "step_id": failed.step_id, "run_id": failed.id, "chart": "steps/charts.py:against"})]})

    done = _run(runner, root, claim)
    assert done.state == "finished" and not done.steps[-1].succeeded
    assert [c.step for c in done.charts] == ["long"]
    assert "made no output in this run" in done.charts_refused[0].error


# How the server treats each field of a drawing a runner sends back (``recipe_runner._charts_checked``). Every
# field is here: one added to ``ChartRun`` fails the test below until it is placed, and held as it is placed.
HELD = {
    # given by the server, whatever the drawing says
    "id": "server", "recipe_commit": "server", "author": "server",
    # held to the request: the step, its chart and the chart's code
    "step_id": "request", "step": "request", "recipe_id": "request", "recipe": "request", "chart": "request",
    "code": "request",
    # held to the step's record in the same results (``run_id`` is then given as the stored record's)
    "run_id": "record", "inputs": "record", "output": "record", "environment": "record",
    # held to the rest of the drawing and to this Latris's rules
    "succeeded": "consistent", "error": "consistent", "fingerprint": "consistent", "rules": "consistent",
    # the figure: its bytes read back, and held to the fingerprint, the size and the cap
    "figure": "figure", "size": "figure",
    # the runner's word: only it was there
    "observed": "runner", "started_at": "runner", "duration_seconds": "runner",
}


def test_every_field_of_a_drawing_is_held_or_known_to_be_the_runners_word(root: Path, runner: FakeRunner) -> None:
    assert set(HELD) == set(ChartRun.model_fields)

    def claim(results: RunResults) -> RunResults:
        return results.model_copy(update={"charts": [
            c.model_copy(update={"recipe_commit": "f" * 40, "author": HumanActor(name="Someone Else"),
                                 "code": c.code.model_copy(update={"commit": "f" * 40, "uncommitted": True})})
            for c in results.charts]})

    done = _run(runner, root, claim)
    assert done.charts_refused == [] and len(done.charts) == 2
    for drawing in done.charts:
        assert drawing.author == done.request.author != HumanActor(name="Someone Else")
        assert drawing.recipe_commit == drawing.code.commit == done.request.recipe_commit != "f" * 40
        assert not drawing.code.uncommitted


def test_the_note_of_a_run_round_trips_with_its_charts_and_refusals(root: Path, runner: FakeRunner) -> None:
    done = _run(runner, root, lambda results: _chart_of(results, "capped", size=1))
    assert done.charts and done.charts_refused
    assert recipe_runner.get_run(done.run_id, root) == done


# ── The route's answer ─────────────────────────────────────────────────────────────────────────────────


def test_the_runs_route_answers_with_the_charts_it_took(root: Path, tmp_path: Path, monkeypatch) -> None:
    """`GET /api/data/runs/{run_id}` answers as `data run` does: ``result.charts`` are the drawings stored,
    and a refused one isn't among them."""
    from fastapi.testclient import TestClient

    from latris.server import app as app_module
    from tests.server import test_recipe_runner_routes as routes

    fake = FakeRunner(tmp_path / "sandbox")
    fake.change = lambda results: _chart_of(results, "capped", size=1)
    monkeypatch.setattr("importlib.metadata.entry_points", lambda *, group: [])
    monkeypatch.setenv("LATRIS_SERVER_PLUGINS", f"{routes.__name__}:register")
    monkeypatch.setattr(routes, "_runner", fake)
    client = TestClient(app_module.create_app(project_root=root), raise_server_exceptions=False)
    run_id = client.post("/api/data/recipes/weekly/run").json()["run_id"]
    fake.start(run_id)
    fake.finish(run_id)
    done = client.get(f"/api/data/runs/{run_id}").json()
    assert done["state"] == "finished" and done["error"] is None and done["result"]["succeeded"] is True
    [drawing] = done["result"]["charts"]
    [stored] = step_charts.list_drawings(ProjectPaths(root))
    assert (drawing["step"], drawing["id"], drawing["figure"]) == ("long", stored.id, stored.figure)
    assert done["result"]["charts_reused"] == []
    assert [r.step for r in recipe_runner.get_run(run_id, root).charts_refused] == ["capped"]
