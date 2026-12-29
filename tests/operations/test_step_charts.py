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
    assert drawing.succeeded and drawing.figure and drawing.step_run_id == outcome.runs[0].id
    assert drawing.output == outcome.runs[0].output and drawing.inputs == outcome.runs[0].inputs
    assert set(drawing.code.files) == {"steps/charts.py"}
    figure = pio.from_json(store.path(root, drawing.figure).read_text(encoding="utf-8"))
    assert list(figure.data[0].y) == [2.0, 4.0, 6.0] and list(figure.data[0].x) == [1.0, 2.0, 3.0]
    assert step_charts.list_drawings(ProjectPaths(root)) == [drawing]
    own = charts.own_step_chart("river", "doubled", root=root)
    assert own.chart is None and own.own is not None and own.own.succeeded
    assert pio.from_json(own.own.figure).data[0].mode == "markers"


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
    assert drawing.step_run_id == first.runs[0].id and drawing.fingerprint != first.charts[0].fingerprint
    assert sha and "1 chart drawn" in sha_subject(root, sha)
    assert pio.from_json(charts.own_step_chart("river", "doubled", root=root).own.figure).data[0].mode == "lines"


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
    own = charts.own_step_chart("river", "doubled", root=root).own
    assert own is not None and not own.succeeded and own.figure is None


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


def test_a_chart_is_named_and_taken_off_with_step_set(root: Path) -> None:
    step, _ = recipe_edit.set_step("river", "doubled", no_chart=True, root=root)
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


def test_the_figure_is_among_the_objects_the_project_needs(root: Path) -> None:
    from latris.operations import data_remote

    [drawing] = recipes.run("river", root=root)[0].charts
    assert drawing.figure in data_remote.needed_objects(root)


def test_the_record_round_trips(root: Path) -> None:
    from latris.schema.recipes import ChartRun

    [drawing] = recipes.run("river", root=root)[0].charts
    assert ChartRun.model_validate(json.loads(drawing.model_dump_json())) == drawing
