"""A step's own chart (docs/engineering/DATA.md → "A step's own chart"; #401, decided in #537).

A step names a chart function; the runner draws it after the step under the step's read rule, keeps the
figure in the store and appends a record of its own to ``data/charts.jsonl``. Reusing a step appends
nothing to its runs; changing only the chart draws again without running the step."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.io as pio
import pytest

from latris.operations import charts, recipe_edit, recipes, step_charts
from latris.repo import store
from latris.repo.layout import ProjectPaths

STEPS = '''\
def doubled(table):
    out = table.copy()
    out["level"] = out["level"] * 2
    return out


def grid(table):
    return table
'''

CHART = '''\
import plotly.graph_objects as go


def levels(output, table):
    return go.Figure([go.Scatter(x=list(table["level"]), y=list(output["level"]), mode="markers")])
'''


def _project(tmp_path: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = tmp_path / "proj"
    init_project(root, statement="How high does the river get?")
    csv = tmp_path / "levels.csv"
    pd.DataFrame({"site": ["a", "b", "c"], "level": [1.0, 2.0, 3.0]}).to_csv(csv, index=False)
    datasets.add_dataset(csv, name="levels", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "river.py").write_text(STEPS, encoding="utf-8")
    (steps / "charts.py").write_text(CHART, encoding="utf-8")
    recipes.create_recipe("river", datasets={"levels": "levels"}, outputs=["doubled"], root=root, steps=[
        {"name": "doubled", "run": "steps/river.py:doubled", "inputs": {"table": "levels"},
         "chart": "steps/charts.py:levels"},
    ])
    return root


@pytest.fixture
def root(tmp_path: Path, git_identity: None) -> Path:
    return _project(tmp_path)


def _write_chart(root: Path, text: str) -> None:
    (ProjectPaths(root).data_steps_dir / "charts.py").write_text(text, encoding="utf-8")


def _runs(root: Path) -> int:
    return len(recipes.list_runs(root=root))


def test_a_step_with_its_own_chart_stores_a_figure_plotly_reads_back(root: Path) -> None:
    outcome, sha = recipes.run("river", root=root)
    assert outcome.succeeded and sha
    [drawing] = outcome.charts
    assert drawing.succeeded and drawing.figure and drawing.run_id == outcome.runs[0].id
    assert drawing.output == outcome.runs[0].output and drawing.inputs == outcome.runs[0].inputs
    assert set(drawing.code.files) == {"steps/charts.py"}
    figure = pio.from_json(store.path(root, drawing.figure).read_text(encoding="utf-8"))
    assert list(figure.data[0].y) == [2.0, 4.0, 6.0] and list(figure.data[0].x) == [1.0, 2.0, 3.0]
    assert step_charts.list_drawings(ProjectPaths(root)) == [drawing]
    # Who made it, where and when, as a run's record says them.
    run = outcome.runs[0]
    assert drawing.author == run.author and drawing.environment == run.environment
    assert drawing.recipe_commit == run.recipe_commit and drawing.started_at >= run.started_at


def test_own_gives_the_stored_figure_in_the_answer_a_standard_chart_has(root: Path) -> None:
    outcome, _ = recipes.run("river", root=root)
    [drawing] = outcome.charts
    standard = charts.chart_step("river", "doubled", ["level"], root=root)
    own = charts.own_step_chart("river", "doubled", root=root)
    assert set(type(own).model_fields) == set(type(standard).model_fields)
    assert (own.recipe, own.step, own.run_id, own.ran_at) == (standard.recipe, standard.step, standard.run_id,
                                                             standard.ran_at)
    # The figure is where a standard chart's is, as the same Plotly JSON: one renderer draws both.
    assert own.chart.kind == "own" and own.chart.columns == [] and own.chart.series == []
    assert own.chart.figure == store.path(root, drawing.figure).read_text(encoding="utf-8")
    assert pio.from_json(own.chart.figure).data[0].mode == "markers"
    assert "steps/charts.py:levels" in own.chart.note
    assert own.own is not None and standard.own is None
    assert (own.own.chart, own.own.chart_run_id, own.own.drawn_at, own.own.size) == (
        "steps/charts.py:levels", drawing.id, drawing.started_at, drawing.size)


def test_an_unchanged_step_and_chart_reuse_the_figure_and_append_nothing(root: Path) -> None:
    recipes.run("river", root=root)
    again, sha = recipes.run("river", root=root)
    assert again.reused == ["doubled"] and again.charts_reused == ["doubled"] and again.charts == []
    assert sha is None and _runs(root) == 1 and len(step_charts.list_drawings(ProjectPaths(root))) == 1


def test_editing_only_the_chart_draws_again_without_running_the_step(root: Path) -> None:
    first, _ = recipes.run("river", root=root)
    _write_chart(root, CHART.replace('mode="markers"', 'mode="lines"'))
    again, sha = recipes.run("river", root=root)
    assert again.reused == ["doubled"] and _runs(root) == 1  # the step didn't run
    [drawing] = again.charts
    assert drawing.succeeded and drawing.figure != first.charts[0].figure
    assert drawing.run_id == first.runs[0].id and drawing.fingerprint != first.charts[0].fingerprint
    assert sha and "1 chart drawn" in sha_subject(root, sha)
    assert pio.from_json(charts.own_step_chart("river", "doubled", root=root).chart.figure).data[0].mode == "lines"
    assert len(step_charts.list_drawings(ProjectPaths(root))) == 2  # one new line, and no step record


def sha_subject(root: Path, sha: str) -> str:
    import subprocess

    return subprocess.run(["git", "log", "-1", "--format=%s", sha], cwd=root, capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout


def test_a_chart_that_opens_an_undeclared_file_is_stopped_with_the_message(root: Path, tmp_path: Path) -> None:
    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n", encoding="utf-8")
    _write_chart(root, CHART.replace("    return go.Figure(", f"    open({str(secret)!r}).read()\n    return go.Figure("))
    outcome, _ = recipes.run("river", root=root)
    assert outcome.succeeded  # the step's output stands
    [drawing] = outcome.charts
    assert not drawing.succeeded and drawing.figure is None
    assert "secret.csv" in (drawing.error or "") and "datasets:" in (drawing.error or "")
    assert drawing.observed is not None  # what the runner saw is on the drawing's record
    with pytest.raises(ValueError, match="failed when it was last drawn.*secret.csv"):
        charts.own_step_chart("river", "doubled", root=root)


def test_a_failing_chart_doesnt_fail_the_step_and_is_drawn_again_next_run(root: Path) -> None:
    _write_chart(root, "def levels(output):\n    raise RuntimeError('no')\n")
    outcome, _ = recipes.run("river", root=root)
    assert outcome.succeeded and outcome.outputs
    [drawing] = outcome.charts
    assert not drawing.succeeded and drawing.error == "RuntimeError: no"
    again, _ = recipes.run("river", root=root)
    assert len(again.charts) == 1 and again.charts_reused == []  # a failed drawing isn't reused


def test_a_chart_that_returns_no_figure_is_recorded_as_failed(root: Path) -> None:
    _write_chart(root, "def levels(output):\n    return {'data': []}\n")
    [drawing] = recipes.run("river", root=root)[0].charts
    assert not drawing.succeeded and "not a Plotly figure" in (drawing.error or "")


def test_an_oversize_figure_is_refused(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step_charts, "MOST_BYTES", 100)
    [drawing] = recipes.run("river", root=root)[0].charts
    assert not drawing.succeeded and drawing.figure is None
    assert "over the 100" in (drawing.error or "") and "summarise" in (drawing.error or "")


def test_a_chart_that_cant_be_called_as_written_is_refused_by_the_recipe_check(root: Path) -> None:
    _write_chart(root, "def levels(output, rainfall):\n    return None\n")
    _, problems = recipes.check("river", root=root)
    assert [p.kind for p in problems] == ["chart"] and "'rainfall'" in problems[0].message
    with pytest.raises(recipes.RecipeError, match="rainfall"):
        recipes.run("river", root=root)


def test_a_positional_only_parameter_is_handed_what_it_names(root: Path) -> None:
    """A chart may keep a parameter with a default before an input it names. Each value reaches the
    parameter that names it: the one in between takes its default, never the input."""
    _write_chart(root, """\
import plotly.graph_objects as go


def levels(output, spare=7, table=None, /):
    assert spare == 7, f"spare was handed {type(spare).__name__}"
    return go.Figure([go.Scatter(x=list(table["level"]), y=list(output["level"]))])
""")
    assert recipes.check("river", root=root)[1] == []
    [drawing] = recipes.run("river", root=root)[0].charts
    assert drawing.succeeded, drawing.error
    figure = pio.from_json(charts.own_step_chart("river", "doubled", root=root).chart.figure)
    assert list(figure.data[0].x) == [1.0, 2.0, 3.0] and list(figure.data[0].y) == [2.0, 4.0, 6.0]


def test_own_says_to_run_the_recipe_when_the_step_has_no_successful_run(root: Path) -> None:
    with pytest.raises(ValueError, match="has no run to show: run the recipe first"):
        charts.own_step_chart("river", "doubled", root=root)
    steps = ProjectPaths(root).data_steps_dir
    (steps / "river.py").write_text(STEPS.replace('out["level"] * 2', 'out["nothing"] * 2'), encoding="utf-8")
    assert not recipes.run("river", root=root)[0].succeeded
    with pytest.raises(ValueError, match="its last run failed.*run the recipe first"):
        charts.own_step_chart("river", "doubled", root=root)


def test_a_chart_in_the_steps_own_code_is_refused(root: Path) -> None:
    """A chart is kept apart from the step's code. In the step's file, or one the step imports, an edit of the
    chart alone would be an edit of the step's code: the step would run again and lose its review."""
    steps = ProjectPaths(root).data_steps_dir
    together = STEPS + "\n\n" + CHART  # the step and its chart in one file
    (steps / "river.py").write_text(together, encoding="utf-8")
    with pytest.raises(ValueError, match="the step's own file"):
        recipe_edit.set_step("river", "doubled", chart="steps/river.py:levels", root=root)
    file = ProjectPaths(root).data_recipe("river")
    file.write_text(file.read_text(encoding="utf-8").replace("steps/charts.py:levels", "steps/river.py:levels"),
                    encoding="utf-8")
    _, problems = recipes.check("river", root=root)
    assert [p.kind for p in problems] == ["chart"]
    assert "run the step again and clear its review" in problems[0].message
    assert "'steps/<file>.py:levels'" in problems[0].message  # it says what to do
    with pytest.raises(recipes.RecipeError, match="the step's own file"):
        recipes.run("river", root=root)
    assert _runs(root) == 0 and not ProjectPaths(root).data_charts_jsonl.exists()  # nothing ran, nothing drawn
    # A file the step's code imports is the step's code as much as its own file is.
    (steps / "river.py").write_text("import charts\n" + STEPS, encoding="utf-8")
    file.write_text(file.read_text(encoding="utf-8").replace("steps/river.py:levels", "steps/charts.py:levels"),
                    encoding="utf-8")
    _, problems = recipes.check("river", root=root)
    assert [p.kind for p in problems] == ["chart"] and "a file the step's code reads or imports" in problems[0].message


def test_a_chart_whose_file_imports_the_steps_is_apart_from_it(root: Path) -> None:
    """The other way round is fine: the chart's file reading the step's changes nothing about the step. An
    edit of the chart alone appends one chart record and no step record, and the review and sign-off stand."""
    _write_chart(root, "import river\n" + CHART)
    assert recipes.check("river", root=root)[1] == []
    first, _ = recipes.run("river", root=root)
    before = _reviewed(root)
    _write_chart(root, "import river\n" + CHART.replace('mode="markers"', 'mode="lines"'))
    again, _ = recipes.run("river", root=root)
    assert again.reused == ["doubled"] and _runs(root) == 1
    assert [d.succeeded for d in again.charts] == [True] and again.charts[0].figure != first.charts[0].figure
    assert len(step_charts.list_drawings(ProjectPaths(root))) == 2
    assert _standing(root) == before


def test_a_chart_is_named_and_taken_off_with_step_set(root: Path) -> None:
    step, _ = recipe_edit.set_step("river", "doubled", clear_chart=True, root=root)
    assert step.chart is None
    assert recipes.run("river", root=root)[0].charts == []
    with pytest.raises(ValueError, match="no chart of its own"):
        charts.own_step_chart("river", "doubled", root=root)
    with pytest.raises(ValueError, match="no function nothing"):
        recipe_edit.set_step("river", "doubled", chart="steps/charts.py:nothing", root=root)
    step, _ = recipe_edit.set_step("river", "doubled", chart="steps/charts.py:levels", root=root)
    assert step.chart == "steps/charts.py:levels"
    with pytest.raises(ValueError, match="hasn't been drawn"):
        charts.own_step_chart("river", "doubled", root=root)


def _reviewed(root: Path) -> tuple[str, str]:
    """Review the step and sign it off; the definition reviewed and the state the sign-off covers."""
    from latris.operations import maturity

    maturity.mark_checked("river/doubled", how="code", root=root)
    maturity.approve("river/doubled", notes="read it", root=root)
    return _standing(root)


def _standing(root: Path) -> tuple[str, str]:
    from latris.operations import maturity, step_review

    paths = ProjectPaths(root)
    step = recipes.get_recipe("river", root).steps[0]
    assert step.checked is not None and step_review.stands(paths, step)
    ladder = maturity.Ladder(paths)
    assert ladder.standing(step), "the sign-off about the step no longer stands"
    return step_review.definition(paths, step), ladder.fingerprint(step)


def test_a_chart_is_no_part_of_what_a_review_or_a_signoff_of_the_step_covers(root: Path) -> None:
    """The founder, 2026-12-29: a chart is a way of looking at a step. Naming, changing or removing it,
    however that is done, leaves the step's review and every sign-off about it standing."""
    recipes.run("river", root=root)
    before = _reviewed(root)
    # Its code edited in an editor.
    _write_chart(root, CHART.replace('mode="markers"', 'mode="lines"'))
    assert _standing(root) == before
    # Taken off and named again with the command, by a person and by an AI agent.
    recipe_edit.set_step("river", "doubled", clear_chart=True, root=root)
    assert _standing(root) == before
    step, _ = recipe_edit.set_step("river", "doubled", chart="steps/charts.py:levels", ai=True, root=root)
    assert step.origin != "ai-proposed" and _standing(root) == before
    # The recipe's file edited by hand.
    file = ProjectPaths(root).data_recipe("river")
    file.write_text(file.read_text(encoding="utf-8").replace("steps/charts.py:levels", "steps/charts.py:other"),
                    encoding="utf-8")
    assert recipes.get_recipe("river", root).steps[0].chart == "steps/charts.py:other"
    assert _standing(root) == before
    # With another change, that change clears the review as it always does.
    step, _ = recipe_edit.set_step("river", "doubled", chart="steps/charts.py:levels", keep=True, root=root)
    assert step.checked is None


def test_naming_a_chart_doesnt_run_the_step_again_and_a_step_without_one_is_written_as_before(root: Path) -> None:
    recipe_edit.set_step("river", "doubled", clear_chart=True, root=root)
    file = ProjectPaths(root).data_recipe("river")
    assert "chart" not in file.read_text(encoding="utf-8")  # no key for a step that names none
    first, _ = recipes.run("river", root=root)
    assert first.charts == [] and not ProjectPaths(root).data_charts_jsonl.exists()
    recipe_edit.set_step("river", "doubled", chart="steps/charts.py:levels", root=root)
    again, _ = recipes.run("river", root=root)
    assert again.reused == ["doubled"] and _runs(root) == 1 and len(again.charts) == 1


def test_the_figure_is_among_the_objects_the_project_needs(root: Path) -> None:
    from latris.operations import data_remote

    [drawing] = recipes.run("river", root=root)[0].charts
    assert drawing.figure in data_remote.needed_objects(root)


def test_the_record_round_trips(root: Path) -> None:
    from latris.schema.recipes import ChartRun

    [drawing] = recipes.run("river", root=root)[0].charts
    assert ChartRun.model_validate(json.loads(drawing.model_dump_json())) == drawing


# ── `--own` after something went back to what it was (the drawing a run reused isn't the newest line) ──


def _mode(root: Path) -> str:
    return str(pio.from_json(charts.own_step_chart("river", "doubled", root=root).chart.figure).data[0].mode)


def test_own_gives_the_figure_the_run_reused_after_the_charts_code_went_back(root: Path) -> None:
    first, _ = recipes.run("river", root=root)
    _write_chart(root, CHART.replace('mode="markers"', 'mode="lines"'))
    recipes.run("river", root=root)
    assert _mode(root) == "lines"
    _write_chart(root, CHART)
    third, sha = recipes.run("river", root=root)
    # The first figure is reused and nothing is appended, so the newest line is still the second chart's.
    assert third.charts == [] and third.charts_reused == ["doubled"] and sha is None
    assert step_charts.list_drawings(ProjectPaths(root))[-1].id != first.charts[0].id
    own = charts.own_step_chart("river", "doubled", root=root)
    assert pio.from_json(own.chart.figure).data[0].mode == "markers"
    assert own.own is not None and own.own.chart_run_id == first.charts[0].id


def test_own_gives_the_figure_the_run_reused_when_a_failed_drawing_came_between(root: Path) -> None:
    first, _ = recipes.run("river", root=root)
    _write_chart(root, "def levels(output, table):\n    raise RuntimeError('no chart today')\n")
    failed, _ = recipes.run("river", root=root)
    assert not failed.charts[0].succeeded
    with pytest.raises(ValueError, match="no chart today"):
        charts.own_step_chart("river", "doubled", root=root)
    _write_chart(root, CHART)
    third, _ = recipes.run("river", root=root)
    assert third.charts == [] and third.charts_reused == ["doubled"]
    own = charts.own_step_chart("river", "doubled", root=root)  # not refused for the failed drawing after it
    assert own.own is not None and own.own.chart_run_id == first.charts[0].id


def test_own_gives_the_earlier_figure_while_an_edited_chart_hasnt_been_run(root: Path) -> None:
    first, _ = recipes.run("river", root=root)
    _write_chart(root, CHART.replace('mode="markers"', 'mode="lines"'))
    own = charts.own_step_chart("river", "doubled", root=root)  # no drawing by the chart's code as it is now
    assert own.own is not None and own.own.chart_run_id == first.charts[0].id and _mode(root) == "markers"


SEASON_STEPS = '''\
def doubled(table, season):
    out = table.copy()  # the season is read by the chart alone: the output doesn't depend on it
    out["level"] = out["level"] * 2
    return out
'''

SEASON_CHART = '''\
import plotly.graph_objects as go


def levels(output, season):
    name = str(season["season"][0])
    if name == "dry":
        raise RuntimeError("nothing to draw in the dry")
    return go.Figure([go.Scatter(x=list(output["level"]), y=list(output["level"]), name=name)])
'''


def _season(root: Path, tmp_path: Path, name: str) -> None:
    from latris.operations import datasets

    csv = tmp_path / "season.csv"
    pd.DataFrame({"season": [name]}).to_csv(csv, index=False)
    datasets.add_dataset(csv, name="season", root=root)


def _seasonal(root: Path, tmp_path: Path) -> None:
    """The step also takes a dataset its output doesn't depend on and its chart draws."""
    _season(root, tmp_path, "wet")
    steps = ProjectPaths(root).data_steps_dir
    (steps / "river.py").write_text(SEASON_STEPS, encoding="utf-8")
    _write_chart(root, SEASON_CHART)
    recipes.create_recipe("seasons", datasets={"levels": "levels", "season": "season"}, outputs=["doubled"],
                          root=root, steps=[
        {"name": "doubled", "run": "steps/river.py:doubled", "inputs": {"table": "levels", "season": "season"},
         "chart": "steps/charts.py:levels"},
    ])


@pytest.mark.parametrize("between", ["flood", "dry"])  # the chart fails in the dry
def test_own_gives_the_figure_the_run_reused_after_an_input_went_back(
    root: Path, tmp_path: Path, between: str,
) -> None:
    _seasonal(root, tmp_path)
    first, _ = recipes.run("seasons", root=root)
    _season(root, tmp_path, between)
    second, _ = recipes.run("seasons", root=root)
    # The step ran again of the new input and made the same output; its chart was drawn again of both.
    assert second.runs[0].id != first.runs[0].id and second.runs[0].output == first.runs[0].output
    assert second.charts[0].succeeded is (between != "dry")
    _season(root, tmp_path, "wet")
    third, _ = recipes.run("seasons", root=root)
    # Back as it was: the first run and its figure are reused, and neither log gains a line.
    assert third.reused == ["doubled"] and third.charts == [] and third.charts_reused == ["doubled"]
    assert recipes.list_runs(root=root)[-1].id == second.runs[0].id
    own = charts.own_step_chart("seasons", "doubled", root=root)
    assert pio.from_json(own.chart.figure).data[0].name == "wet"
    assert own.own is not None and own.own.chart_run_id == first.charts[0].id
    assert own.run_id == first.runs[0].id and own.ran_at == first.runs[0].started_at


def test_the_standing_run_is_the_one_a_run_would_reuse_and_none_when_the_step_would_run(
    root: Path, tmp_path: Path,
) -> None:
    _seasonal(root, tmp_path)
    recipe = recipes.get_recipe("seasons", root)
    [step] = recipe.steps
    paths = ProjectPaths(root)
    assert recipes.standing_run(recipe, step, paths) is None  # never run
    first, _ = recipes.run("seasons", root=root)
    assert recipes.standing_run(recipe, step, paths).id == first.runs[0].id
    _season(root, tmp_path, "flood")
    assert recipes.standing_run(recipe, step, paths) is None  # its data changed: it would run again
    second, _ = recipes.run("seasons", root=root)
    assert recipes.standing_run(recipe, step, paths).id == second.runs[0].id
    _season(root, tmp_path, "wet")
    assert recipes.standing_run(recipe, step, paths).id == first.runs[0].id
    before = (len(recipes.list_runs(root=root)), len(step_charts.list_drawings(paths)))
    (paths.data_steps_dir / "river.py").unlink()
    assert recipes.standing_run(recipe, step, paths) is None  # it can't be told: no answer, and no error
    assert before == (len(recipes.list_runs(root=root)), len(step_charts.list_drawings(paths)))
