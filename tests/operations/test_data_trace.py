"""The trace from a factor back to its data (``operations/data_trace.py``; ``latris data trace``; the report's
data section; docs/engineering/DATA.md → "Binding outputs to factors"; #369).

What is here: a bound factor traced through the steps of its output to the dataset they start from, with each
step's summary, code origin, review, checks, tests and latest run; acceptance and who gave it; a factor with no
binding resting on judgement alone; the concerns a chain raises and how they clear; a binding of a dataset;
and the command, the route and the report saying the same.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.operations import bindings, data_trace, maturity, model_tests, recipes
from latris.operations._resolve import ResolveError
from latris.operations.commit import auto_commit
from latris.operations.datasets import add_dataset, list_datasets
from latris.operations.edges import add_edge
from latris.operations.nodes import add_node
from latris.repo.layout import ProjectPaths
from latris.schema.common import HumanActor

CODE = '''
def cleaned(table, *, least=0.0):
    """Keep the rows with at least this much exercise.

    The rest of the docstring isn't the summary.
    """
    return table[table["exercise_hours"] >= least]


def scored(table):
    table = table.copy()
    table["score"] = table["heart"]
    return table
'''


def _survey(n: int = 60, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    exercise = rng.uniform(0, 10, n)
    return pd.DataFrame({"exercise_hours": exercise, "heart": 50 + 2 * exercise + rng.normal(0, 1, n)})


def _build(base: Path) -> Path:
    """Exercise → Heart health; a survey; a recipe ``prep`` of two steps (``cleaned`` with a check, then
    ``scored``, the output), run once."""
    from latris.operations.init import init_project

    root = base / "heart"
    init_project(root, statement="How much does exercise improve heart health?")
    for label in ("Exercise", "Heart health"):
        add_node(label, kind="variable", root=root)
    add_edge("Exercise", "Heart health", kind="causal", root=root)
    csv = base / "survey.csv"
    _survey().to_csv(csv, index=False)
    add_dataset(csv, name="survey", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "prep.py").write_text(CODE, encoding="utf-8")
    auto_commit(root, subject="Steps", paths=[steps / "prep.py"])
    recipes.create_recipe("prep", datasets={"survey": "survey"}, outputs=["scored"], root=root, steps=[
        {"name": "cleaned", "run": "steps/prep.py:cleaned", "inputs": {"table": "survey"}, "params": {"least": 0.0},
         "checks": [{"check": "rows-unchanged"}]},
        {"name": "scored", "run": "steps/prep.py:scored", "inputs": {"table": "cleaned"}},
    ])
    assert recipes.run("prep", root=root)[0].succeeded
    bindings.bind("Heart health", "prep/scored", "score", units="points", root=root)
    return root


@pytest.fixture
def project(built_once, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = built_once(_build)
    monkeypatch.chdir(root)
    return root


def _test_of(root: Path, step: str, *, maximum: float) -> None:
    model_tests.add_test("magnitude", observe={}, root=root, rationale="Scores stay in range.", maximum=maximum,
                         step={"step": f"prep/{step}", "inputs": {"table": {"rows": [
                             {"exercise_hours": 1.0, "heart": 52.0}]}}, "column": "heart", "statistic": "max"})


def test_a_bound_factor_is_traced_through_its_steps_to_its_dataset(project: Path) -> None:
    t = data_trace.trace("heart health", root=project)

    assert (t.factor, t.rests_on) == ("Heart health", "data")
    (b,) = t.bindings
    assert (b.data, b.column, b.units, b.column_present) == ("prep/scored", "score", "points", True)
    assert b.statement == "Heart health: column score of prep/scored (points)"
    assert (b.accepted, b.accepted_by) == (False, [])
    assert [s.name for s in b.steps] == ["scored", "cleaned"]  # the output's step first, then upstream
    scored, cleaned = b.steps
    assert cleaned.summary == "Keep the rows with at least this much exercise."
    assert scored.summary == ""  # no docstring
    assert (cleaned.inputs, scored.inputs) == ({"table": "survey"}, {"table": "cleaned"})
    assert (cleaned.code, cleaned.origin, cleaned.reviewed, cleaned.review) == ("own", "human-direct", False, "")
    assert cleaned.code_words == "the project's own code, from no template"
    assert [(c.check, c.passed) for c in cleaned.checks] == [("rows-unchanged", True)]
    assert cleaned.latest_run is not None and cleaned.latest_run.succeeded
    assert cleaned.latest_run.recorded == "observed"  # Latris's runner listened; it never claims isolation
    (d,) = b.datasets
    (registered,) = list_datasets(root=project)
    assert (d.name, d.fingerprint, d.recorded, d.checked) == ("survey", registered.fingerprint, "claimed", False)
    assert d.location == registered.location


def test_a_factor_with_no_binding_rests_on_judgement_alone(project: Path) -> None:
    t = data_trace.trace("Exercise", root=project)
    assert (t.rests_on, t.bindings, t.concerns) == ("judgement", [], [])

    every = data_trace.traces(ProjectPaths(project))
    assert [(x.factor, x.rests_on) for x in every] == [("Exercise", "judgement"), ("Heart health", "data")]


def test_a_factor_the_model_lacks_is_refused(project: Path) -> None:
    with pytest.raises(ResolveError, match="a trace is of a factor of the model"):
        data_trace.trace("Nobody", root=project)


def test_with_nothing_bound_the_project_has_no_trace(project: Path) -> None:
    bindings.remove_binding("Heart health", root=project)
    assert data_trace.traces(ProjectPaths(project)) == []


def test_the_concerns_name_what_is_unreviewed_untested_and_unaccepted(project: Path) -> None:
    t = data_trace.trace("Heart health", root=project)
    assert t.concerns == [
        "Heart health: column score of prep/scored (points): not accepted (no sign-off about the binding stands)",
        "step prep/scored is unreviewed",
        "step prep/scored is untested",
        "step prep/cleaned is unreviewed",
        "step prep/cleaned is untested",
        "dataset survey is unchecked",
    ]


def test_reviews_tests_and_acceptance_clear_the_concerns(project: Path) -> None:
    for step in ("scored", "cleaned"):
        maturity.mark_checked(f"prep/{step}", how="code", root=project)
        _test_of(project, step, maximum=100)
    model_tests.run_tests(steps=True, root=project)
    maturity.mark_checked("survey", root=project)
    (b,) = bindings.load(ProjectPaths(project))
    maturity.approve(b.id, reviewer=HumanActor(name="Ana Reviewer"), role="Analyst", root=project)

    t = data_trace.trace("Heart health", root=project)

    assert t.concerns == []
    (chain,) = t.bindings
    assert (chain.accepted, chain.accepted_by) == (True, ["Ana Reviewer (Analyst)"])
    cleaned = chain.steps[1]
    assert cleaned.reviewed and cleaned.review.startswith("reviewed by ") and cleaned.review.endswith(
        "by reading its code")
    assert [(x.state, x.words) for x in cleaned.tests] == [("passed", "passed")]
    assert chain.datasets[0].checked


def test_a_failed_test_and_an_edited_step_are_named(project: Path) -> None:
    maturity.mark_checked("prep/cleaned", how="code", root=project)
    _test_of(project, "cleaned", maximum=10)  # the step's output exceeds it
    model_tests.run_tests(steps=True, root=project)
    path = ProjectPaths(project).data_steps_dir / "prep.py"
    path.write_text(path.read_text(encoding="utf-8").replace(">= least", ">= least  # edited"), encoding="utf-8")

    concerns = data_trace.trace("Heart health", root=project).concerns

    assert "step prep/cleaned is unreviewed" in concerns  # the edit cleared the review
    assert any(c.startswith('step prep/cleaned: test "') for c in concerns)


def test_a_latest_run_that_failed_a_check_is_named(project: Path) -> None:
    recipes.create_recipe("strict", datasets={"survey": "survey"}, outputs=["cleaned"], root=project, steps=[
        {"name": "cleaned", "run": "steps/prep.py:cleaned", "inputs": {"table": "survey"}, "params": {"least": 5.0},
         "checks": [{"check": "rows-unchanged"}]}])
    assert recipes.run("strict", root=project)[0].succeeded is False
    # A binding needs a run with columns: bind the other recipe's output, then point it at this one's step.
    from latris.repo.yaml_io import dump_model, load_model
    from latris.schema.bindings import BindingRegister

    strict = recipes.get_recipe("strict", project)
    file = ProjectPaths(project).data_bindings_yaml
    register = load_model(BindingRegister, file)
    moved = [b.model_copy(update={"dataset_id": f"{strict.id}/{strict.steps[0].id}"}) for b in register.bindings]
    dump_model(BindingRegister(bindings=moved), file)

    t = data_trace.trace("Heart health", root=project)

    (step,) = t.bindings[0].steps
    assert step.latest_run is not None and step.latest_run.failed_checks == ["rows-unchanged"]
    assert [c.passed for c in step.checks] == [False]
    assert "step strict/cleaned: its latest run failed check rows-unchanged" in t.concerns


def test_a_binding_of_a_dataset_has_the_dataset_and_no_steps(project: Path) -> None:
    bindings.bind("Exercise", "survey", "exercise_hours", root=project)
    (b,) = data_trace.trace("Exercise", root=project).bindings
    assert (b.steps, [d.name for d in b.datasets]) == ([], ["survey"])


def test_the_command_says_it_for_a_person_and_as_json(project: Path) -> None:
    runner = CliRunner()
    shown = runner.invoke(cli, ["data", "trace", "Heart health"])
    assert shown.exit_code == 0, shown.output
    for said in ("Heart health rests on data", "step prep/cleaned", "Keep the rows with at least this much",
                 "dataset survey", "claimed", "Needs a look", "unreviewed"):
        assert said in " ".join(shown.output.split())  # as read, whatever the terminal's width
    judged = runner.invoke(cli, ["data", "trace", "Exercise"])
    assert "rests on judgement alone" in judged.output

    as_json = runner.invoke(cli, ["--json", "data", "trace", "Heart health"])
    assert as_json.exit_code == 0, as_json.output
    assert '"rests_on": "data"' in as_json.output


def test_the_report_traces_each_bound_factor(project: Path) -> None:
    from latris.exporters.markdown import render

    text = render(ProjectPaths(project), ai=False)
    assert "### From each factor to its data" in text
    section = text.split("### From each factor to its data", 1)[1]
    assert "**Heart health** rests on data" in section
    assert "Keep the rows with at least this much exercise." in section
    assert "**Exercise** rests on judgement alone" in section
    assert "step prep/cleaned is unreviewed" in section


def _rewrite_runs(root: Path, step: str, **changes: object) -> None:
    """Change the runs of *step* of ``prep`` in ``data/runs.jsonl`` as another writer's records would read
    (``changes``), or drop them (``changes`` empty): the runner itself appends and never edits."""
    import json

    from latris.schema.recipes import StepRun

    file = ProjectPaths(root).data_runs_jsonl
    kept = []
    for line in file.read_text(encoding="utf-8").splitlines():
        run = StepRun.model_validate_json(line)
        if run.step == step:
            if not changes:
                continue
            run = run.model_copy(update=changes)
        kept.append(json.dumps(run.model_dump(mode="json")))
    file.write_text("\n".join(kept) + "\n", encoding="utf-8")


def _cleaned(root: Path) -> data_trace.DataTraceStep:
    return data_trace.trace("Heart health", root=root).bindings[0].steps[1]


def test_a_run_made_isolated_or_without_listening_says_so(project: Path) -> None:
    _rewrite_runs(project, "cleaned", isolated=True)
    assert _cleaned(project).latest_run.recorded == "isolated"

    _rewrite_runs(project, "cleaned", isolated=False, observed=None)
    step = _cleaned(project)
    assert step.latest_run.recorded == "unobserved"
    assert "recorded without observing what the step read" in " ".join(
        CliRunner().invoke(cli, ["data", "trace", "Heart health"]).output.split())


def test_a_step_never_run_and_a_run_that_failed_are_named(project: Path) -> None:
    _rewrite_runs(project, "cleaned")
    t = data_trace.trace("Heart health", root=project)
    assert t.bindings[0].steps[1].latest_run is None
    assert "step prep/cleaned has never run" in t.concerns
    shown = " ".join(CliRunner().invoke(cli, ["data", "trace", "Heart health"]).output.split())
    assert "latest run none" in shown
    from latris.exporters.markdown import render

    assert "never run" in render(ProjectPaths(project), ai=False).split("### From each factor to its data", 1)[1]

    _rewrite_runs(project, "scored", succeeded=False, error="it raised KeyError: 'heart'", checks=[])
    t = data_trace.trace("Heart health", root=project)
    run = t.bindings[0].steps[0].latest_run
    assert (run.succeeded, run.failed_checks) == (False, [])
    assert "step prep/scored: its latest run failed (it raised KeyError: 'heart')" in t.concerns
    shown = " ".join(CliRunner().invoke(cli, ["data", "trace", "Heart health"]).output.split())
    assert "latest run failed (it raised KeyError: 'heart')" in shown


def test_the_report_keeps_the_trace_when_the_dataset_is_gone(project: Path) -> None:
    from latris.exporters.markdown import render
    from latris.operations.datasets import remove_dataset

    remove_dataset("survey", root=project)
    assert bindings.load(ProjectPaths(project))  # the binding of the output stays

    text = render(ProjectPaths(project), ai=False)
    assert "_None registered._" in text
    section = text.split("### From each factor to its data", 1)[1]
    assert "**Heart health** rests on data" in section
    assert "is no longer registered" in section
