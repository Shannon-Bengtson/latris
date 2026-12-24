"""A step of a recipe as a provenance target, and a person's review of it
(``operations/step_review.py``; docs/engineering/DATA.md → "Trust"; #459).

A review is of the step's definition: its code, settings, docstring, checks and key. A change to any of
them clears it, however the change was made; a different environment doesn't.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.diff.semantic import diff_commits
from latris.operations import maturity, provenance, recipe_edit, recipes, step_identity, step_review, targets
from latris.operations import provenance_view as pv
from latris.operations._resolve import ResolveError
from latris.operations.commit import auto_commit
from latris.operations.datasets import add_dataset
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema.recipes import Recipe, Review, StepCheck

CODE = '''
from helpers import floor


def fill(table, *, with_value=0.0):
    """Fill missing rain with a value."""
    table["rain"] = table["rain"].fillna(floor(with_value))
    return table


def totals(table):
    return table.groupby("station", as_index=False)["rain"].sum()
'''
HELPER = "def floor(value):\n    return max(value, 0.0)\n"


@pytest.fixture
def project(empty_project_root: Path, tmp_path: Path) -> Path:
    """A project with a dataset and a recipe of two steps, the first of which imports a helper; nothing
    has run."""
    root = empty_project_root
    csv = tmp_path / "rain.csv"
    csv.write_text("station,day,rain\na,1,2.0\na,2,\nb,1,5.5\n", encoding="utf-8")
    add_dataset(csv, name="rain", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "rain.py").write_text(CODE, encoding="utf-8")
    (steps / "helpers.py").write_text(HELPER, encoding="utf-8")
    auto_commit(root, subject="Steps", paths=[steps / "rain.py", steps / "helpers.py"])
    recipes.create_recipe("wet", datasets={"rain": "rain"}, outputs=["totals"], root=root, steps=[
        {"name": "filled", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}, "params": {"with_value": 0.0},
         "key": ["station", "day"]},
        {"name": "totals", "run": "steps/rain.py:totals", "inputs": {"table": "filled"}},
    ])
    return root


def _step(root: Path, name: str = "filled"):
    return next(s for s in recipes.get_recipe("wet", root).steps if s.name == name)


def _edit(root: Path, name: str, **changes: object) -> None:
    """Change a step in its recipe's file by hand, as an editor would: no operation runs."""
    file = ProjectPaths(root).data_recipe("wet")
    recipe = load_model(Recipe, file)
    steps = [s.model_copy(update=changes) if s.name == name else s for s in recipe.steps]
    dump_model(recipe.model_copy(update={"steps": steps}), file)


def _rewrite(root: Path, file: str, old: str, new: str) -> None:
    path = ProjectPaths(root).data_steps_dir / file
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


# ── A step is a target ─────────────────────────────────────────────────────────────────────────────────


def test_a_step_is_found_by_recipe_and_step_name_by_id_and_with_its_kind(project: Path) -> None:
    step = _step(project)
    for typed in ("wet/filled", "WET/Filled", "step:wet/filled", step.id):
        found = targets.resolve(typed, project)
        assert (found.kind, found.target_id) == ("step", step.id), typed
    assert targets.name_of(step.id, project) == "wet/filled"
    assert targets.exists(step.id, project)
    with pytest.raises(ResolveError, match="nothing matches"):
        targets.resolve("wet/nothing", project)


def test_a_step_has_its_definition_to_name_and_an_output_is_spoken_of_through_its_step(project: Path) -> None:
    """An output has no address of its own (#463): it is named as its step, and ``output`` is no attribute."""
    totals = _step(project, "totals")
    assert targets.resolve("wet/totals", project).target_id == totals.id  # an output of the recipe
    assert targets.resolve("wet/filled", project, attribute="definition").attribute == "definition"
    for other in ("output", "colour"):
        with pytest.raises(ValueError, match=f"has no attribute '{other}'. It can be: definition"):
            targets.resolve("wet/filled", project, attribute=other)


def test_every_kind_of_entry_can_be_about_a_step_and_shows_in_its_block(project: Path) -> None:
    step = _step(project)
    decision, _ = provenance.add_entry("decision", "Missing rain is no rain.", target="wet/filled",
                                       rationale="The gauges report every wet day.", root=project)
    challenge, _ = provenance.add_entry("challenge", "Gauges fail in storms.", target="wet/filled", root=project)
    accepted, _ = provenance.add_entry("assumption", "Totals are per station.", target="wet/totals",
                                       attribute="definition", root=project)
    assert decision.target_id == challenge.target_id == step.id
    assert (accepted.target_id, accepted.attribute) == (_step(project, "totals").id, "definition")
    block = pv.block("wet/filled", root=project)
    assert (block.kind, block.name, block.rung) == ("step", "wet/filled", "proposed")
    said = "\n".join(pv.block_lines(block))
    assert "Missing rain is no rain." in said and "Gauges fail in storms." in said
    narrowed = pv.block("wet/totals", attribute="definition", root=project)
    assert [v.id for v in narrowed.entries["assumption"]] == [accepted.id]


# ── A review, and what clears it ───────────────────────────────────────────────────────────────────────


def test_a_review_says_how_it_was_made_and_puts_the_step_on_the_ladder(project: Path) -> None:
    assert maturity.rung("wet/filled", root=project) == "proposed"
    with pytest.raises(ValueError, match="--how code.*--how behaviour"):
        maturity.mark_checked("wet/filled", root=project)
    with pytest.raises(ValueError, match="say how you reviewed"):
        maturity.mark_checked("wet/filled", how="carefully", root=project)
    assert _step(project).checked is None

    rung, _ = maturity.mark_checked("wet/filled", how="code", root=project)
    review = _step(project).checked
    assert rung == "checked" and isinstance(review, Review)
    assert review.how == "code" and review.run_id is None  # nothing has run: no versions to name
    assert review.definition == step_review.definition(ProjectPaths(project), _step(project))
    block = pv.block("wet/filled", root=project)
    assert block.rung == "checked" and block.checked.endswith(", by reading its code")
    assert maturity.rung("wet/totals", root=project) == "proposed"  # each step is reviewed on its own

    rung, _ = maturity.approve("wet/filled", role="Lead", root=project)
    assert rung == "signed-off" and maturity.rung("wet/filled", root=project) == "signed-off"
    rung, _ = maturity.propose("wet/filled", root=project)
    assert rung == "proposed" and _step(project).checked is None


def test_how_is_for_a_step_and_nothing_else(project: Path) -> None:
    with pytest.raises(ValueError, match="step of a recipe"):
        maturity.mark_checked("rain", how="code", root=project)
    assert maturity.mark_checked("rain", root=project)[0] == "checked"  # a dataset is checked as before


def test_a_review_by_behaviour_needs_a_run_of_the_step_as_it_is_now(project: Path) -> None:
    with pytest.raises(ValueError, match="no successful run as it is defined now.*latris data run wet"):
        maturity.mark_checked("wet/filled", how="behaviour", root=project)
    outcome, _ = recipes.run("wet", root=project)
    assert outcome.succeeded
    maturity.mark_checked("wet/filled", how="behaviour", root=project)
    review = _step(project).checked
    assert review is not None and review.how == "behaviour" and review.run_id == outcome.runs[0].id
    assert pv.block("wet/filled", root=project).checked.endswith(", by its behaviour")

    recipe_edit.set_step("wet", "filled", params={"with_value": 1.0}, root=project)  # the run is of what it was
    with pytest.raises(ValueError, match="no successful run as it is defined now"):
        maturity.mark_checked("wet/filled", how="behaviour", root=project)


@pytest.mark.parametrize("change", ["setting", "key", "checks", "code", "docstring", "imported", "function"])
def test_a_change_to_any_part_of_the_definition_clears_the_review_however_it_was_made(
    project: Path, change: str
) -> None:
    maturity.mark_checked("wet/filled", how="code", root=project)
    maturity.approve("wet/filled", root=project)
    assert maturity.rung("wet/filled", root=project) == "signed-off"
    reviewed = step_review.definition(ProjectPaths(project), _step(project))

    if change == "setting":
        _edit(project, "filled", params={"with_value": 2.5})
    elif change == "key":
        _edit(project, "filled", key=["station"])
    elif change == "checks":
        _edit(project, "filled", checks=[StepCheck(check="rows-unchanged")])
    elif change == "code":
        _rewrite(project, "rain.py", "fillna(floor(with_value))", "fillna(floor(with_value) + 0.0)")
    elif change == "docstring":
        _rewrite(project, "rain.py", "Fill missing rain with a value.", "Fill missing rain.")
    elif change == "imported":
        _rewrite(project, "helpers.py", "max(value, 0.0)", "max(value, 0.1)")
    else:
        _edit(project, "filled", run="steps/rain.py:totals")

    step = _step(project)
    assert step.checked is not None  # nothing ran to clear it: it is read as no longer covering the step
    assert step_review.definition(ProjectPaths(project), step) != reviewed
    assert maturity.rung("wet/filled", root=project) == "proposed"  # the check, and the sign-off, lapsed
    block = pv.block("wet/filled", root=project)
    assert block.rung == "proposed" and "changed since, so the check no longer stands" in block.checked
    assert "given for an earlier state" in "\n".join(pv.block_lines(block))


def test_what_is_not_the_definition_leaves_the_review_standing(project: Path) -> None:
    maturity.mark_checked("wet/filled", how="code", root=project)
    _edit(project, "filled", rationale="Gauges report every wet day.", keep=True)  # not what the step does
    _rewrite(project, "rain.py", 'return table.groupby("station"', 'return table.groupby( "station"')
    # ^ another function of the same file: the file is the step's code, so this does clear it ...
    assert maturity.rung("wet/filled", root=project) == "proposed"
    _rewrite(project, "rain.py", 'return table.groupby( "station"', 'return table.groupby("station"')
    # ... and the review stands again once the file is what was reviewed.
    assert maturity.rung("wet/filled", root=project) == "checked"


def test_changing_a_step_by_command_clears_its_review_in_the_file(project: Path) -> None:
    maturity.mark_checked("wet/filled", how="code", root=project)
    recipe_edit.set_step("wet", "filled", params={"with_value": 3.0}, root=project)
    assert _step(project).checked is None and maturity.rung("wet/filled", root=project) == "proposed"


def test_other_versions_do_not_clear_a_review_and_are_said(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    recipes.run("wet", root=project)
    maturity.mark_checked("wet/filled", how="behaviour", root=project)
    assert "versions" not in pv.block("wet/filled", root=project).checked

    real = step_identity.environment()
    packages = {**real.packages, "pandas": "99.0", "made-up-package": "1.2"}
    monkeypatch.setattr(step_identity, "environment",
                        lambda: real.model_copy(update={"python": "9.9.9", "packages": packages}))
    again, _ = recipes.run("wet", root=project)  # another environment: nothing is reused
    assert again.succeeded and again.reused == []

    assert maturity.rung("wet/filled", root=project) == "checked"
    said = pv.block("wet/filled", root=project).checked
    assert "by its behaviour; reviewed under other versions than its latest run used" in said
    assert f"Python {real.python} then, 9.9.9 in its latest run" in said
    assert "made-up-package not installed then, 1.2 in its latest run" in said
    assert f"pandas {real.packages['pandas']} then, 99.0 in its latest run" in said
    report_line = "\n".join(pv.block_lines(pv.block("wet/filled", root=project)))
    assert "other versions" in report_line


def test_an_ai_agents_session_cannot_review_a_step(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    with pytest.raises(ValueError, match="only a person"):
        maturity.mark_checked("wet/filled", how="code", root=project)
    assert _step(project).checked is None


# ── Where it is shown ──────────────────────────────────────────────────────────────────────────────────


def test_the_commands_review_a_step_and_show_its_block(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(project)
    refused = CliRunner().invoke(cli, ["mature", "review", "wet/filled"])
    assert refused.exit_code != 0 and "--how code" in " ".join(refused.output.split())
    done = CliRunner().invoke(cli, ["mature", "review", "wet/filled", "--how", "code"])
    assert done.exit_code == 0, done.output
    CliRunner().invoke(cli, ["decision", "add", "Missing rain is no rain.", "--target", "wet/filled",
                             "--rationale", "The gauges report every wet day."])
    shown = CliRunner().invoke(cli, ["provenance", "wet/filled"])
    assert shown.exit_code == 0, shown.output
    said = " ".join(shown.output.split())
    assert "wet/filled" in said and "by reading its code" in said and "Missing rain is no rain." in said


def test_the_report_shows_what_is_recorded_about_a_step(project: Path) -> None:
    from latris.exporters import markdown

    maturity.mark_checked("wet/filled", how="code", root=project)
    provenance.add_entry("decision", "Missing rain is no rain.", target="wet/filled",
                         rationale="The gauges report every wet day.", root=project)
    report = markdown.render(ProjectPaths(project), pack="audit", ai=False)
    listed = report.split("### Steps of recipes")[1].split("\n### ")[0]  # every step, with how it stands
    filled = next(line for line in listed.splitlines() if line.startswith("| wet/filled "))
    assert "`steps/rain.py:fill`" in filled and "by reading its code" in filled
    assert any(line.startswith("| wet/totals | `steps/rain.py:totals` |") for line in listed.splitlines())
    section = report.split("### What is recorded about each step of a recipe")[1].split("\n## ")[0]
    assert "**wet/filled**" in section and "by reading its code" in section
    assert "Missing rain is no rain." in section and "wet/totals" not in section  # nothing is said of it


def test_the_report_says_when_a_reviewed_steps_latest_run_used_other_versions(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from latris.exporters import markdown

    recipes.run("wet", root=project)
    maturity.mark_checked("wet/filled", how="behaviour", root=project)
    real = step_identity.environment()
    monkeypatch.setattr(step_identity, "environment", lambda: real.model_copy(update={"python": "9.9.9"}))
    recipes.run("wet", root=project)
    report = markdown.render(ProjectPaths(project), pack="audit", ai=False)
    filled = next(line for line in report.splitlines() if line.startswith("| wet/filled "))
    assert "reviewed under other versions than its latest run used" in filled and "9.9.9" in filled
    _rewrite(project, "rain.py", "Fill missing rain with a value.", "Fill missing rain.")
    report = markdown.render(ProjectPaths(project), pack="audit", ai=False)
    filled = next(line for line in report.splitlines() if line.startswith("| wet/filled "))
    assert "the step has changed since, so the check no longer stands" in filled


def test_the_diff_shows_a_steps_changes_its_review_and_its_entries(project: Path) -> None:
    before = git.head_sha(project)
    recipe_edit.set_step("wet", "filled", params={"with_value": 1.0}, key=["station"], root=project)
    maturity.mark_checked("wet/filled", how="code", root=project)
    provenance.add_entry("challenge", "Gauges fail in storms.", target="wet/filled", root=project)
    recipe_edit.add_step("wet", "doubled", run="steps/rain.py:fill", inputs={"table": "totals"}, root=project)
    step = _step(project)
    events = diff_commits(project, before, git.head_sha(project))
    mine = [e.summary for e in events if e.target_id == step.id]
    assert "Changed step wet/filled: its settings, its key" in mine
    assert any(s.startswith("Step wet/filled: checked by ") for s in mine)
    assert any("wet/filled" in s and "Gauges fail in storms." in s for s in mine)
    assert any(e.kind == "step_added" and "wet/doubled" in e.summary for e in events)
    assert not [e for e in events if e.kind == "file_changed" and "recipes" in e.path]


# ── What the second review of this piece found ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("change", ["function", "checks", "setting", "code"])
def test_a_run_of_another_definition_is_no_behaviour_to_have_reviewed(project: Path, change: str) -> None:
    """A review by behaviour rests on a run of the step as it is now: the same function, settings, checks
    and code, told by the run's own fingerprint."""
    assert recipes.run("wet", root=project)[0].succeeded
    if change == "function":
        _edit(project, "filled", run="steps/rain.py:totals", params={})
    elif change == "checks":
        _edit(project, "filled", checks=[StepCheck(check="rows-unchanged")])
    elif change == "setting":
        _edit(project, "filled", params={"with_value": 4.0})
    else:
        _rewrite(project, "helpers.py", "max(value, 0.0)", "max(value, 0.1)")
    with pytest.raises(ValueError, match="no successful run as it is defined now"):
        maturity.mark_checked("wet/filled", how="behaviour", root=project)
    assert _step(project).checked is None


def test_a_key_changed_since_the_run_leaves_its_behaviour_the_one_reviewed(project: Path) -> None:
    """A run doesn't read a step's key (a view does, to tell rows apart), so the run is still of the step
    as it is defined: the review names it, and covers the key it was made with."""
    outcome, _ = recipes.run("wet", root=project)
    _edit(project, "filled", key=["station"])
    maturity.mark_checked("wet/filled", how="behaviour", root=project)
    review = _step(project).checked
    assert review is not None and review.run_id == outcome.runs[0].id
    _edit(project, "filled", key=["station", "day"], checked=review)  # the key changes after the review
    assert maturity.rung("wet/filled", root=project) == "proposed"


def test_a_ladder_read_at_another_commit_reads_the_steps_code_there(project: Path) -> None:
    paths = ProjectPaths(project)
    maturity.mark_checked("wet/filled", how="code", root=project)
    _, sha = maturity.approve("wet/filled", root=project)
    then = git.head_sha(project)
    reviewed = _step(project)
    _rewrite(project, "helpers.py", "max(value, 0.0)", "max(value, 0.1)")  # the working files move on
    auto_commit(project, subject="Floor at 0.1", paths=[paths.data_steps_dir / "helpers.py"])

    assert maturity.Ladder(paths).rung(reviewed) == "proposed"
    there = maturity.Ladder(paths, ref=then)
    assert there.rung(reviewed) == "signed-off" and there.check_stands(reviewed)
    assert step_review.definition(paths, reviewed, ref=then) == reviewed.checked.definition  # type: ignore[union-attr]
    assert step_review.definition(paths, reviewed) != reviewed.checked.definition  # type: ignore[union-attr]
    # And the other way: at the commit before the change the review made after it doesn't cover the step.
    maturity.mark_checked("wet/filled", how="code", root=project)
    again = _step(project)
    assert maturity.Ladder(paths).rung(again) == "checked"
    assert not maturity.Ladder(paths, ref=then).check_stands(again)  # (the sign-off given there still stands there)


def test_the_versions_note_names_python_the_platform_three_packages_and_counts_the_rest(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recipes.run("wet", root=project)
    maturity.mark_checked("wet/filled", how="behaviour", root=project)
    real = step_identity.environment()
    packages = {**real.packages, **{f"aaa-made-up-{n}": "1.0" for n in range(5)}}
    monkeypatch.setattr(step_identity, "environment", lambda: real.model_copy(
        update={"python": "9.9.9", "platform": "Another-OS", "packages": packages}))
    recipes.run("wet", root=project)
    note = step_review.versions_note(ProjectPaths(project), _step(project))
    assert f"Python {real.python} then, 9.9.9 in its latest run" in note
    assert f"the platform {real.platform} then, Another-OS in its latest run" in note
    assert [f"aaa-made-up-{n}" in note for n in range(5)] == [True, True, True, False, False]
    assert note.endswith("; and 2 more packages)")


def test_the_diff_says_when_only_what_produced_a_step_changed(project: Path) -> None:
    before = git.head_sha(project)
    paths = ProjectPaths(project)
    _edit(project, "filled", source_id="interaction_01HZZZZZZZZZZZZZZZZZZZZZZZ", origin="ai-proposed")
    auto_commit(project, subject="Say what produced the step", paths=[paths.data_recipe("wet")])
    middle = git.head_sha(project)
    _edit(project, "filled", source_id="interaction_01HYYYYYYYYYYYYYYYYYYYYYYY")
    auto_commit(project, subject="Another call", paths=[paths.data_recipe("wet")])
    assert [e.summary for e in diff_commits(project, before, middle)] == [
        "Changed step wet/filled: its origin, what produced it"]
    assert [e.summary for e in diff_commits(project, middle, git.head_sha(project))] == [
        "Changed step wet/filled: what produced it"]
