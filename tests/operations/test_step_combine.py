"""Combining consecutive steps into one, kept only when the output is identical (#382)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import recipe_drafts, recipe_edit, recipes, step_combine
from latris.repo import git
from latris.repo.layout import ProjectPaths

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

EDITS = [
    # Three hand edits, one after another: the third changes a cell the first changed.
    [{"key": 1, "column": "hours", "value": 41, "rationale": "Timesheet said 41."}],
    [{"key": 2, "column": "team", "value": "blue"}],
    [{"key": 1, "column": "hours", "value": 42, "rationale": "Corrected again: 42."},
     {"key": 3, "column": "hours", "value": 50, "rationale": "Capped by hand."}],
]


def build(tmp_path: Path) -> Path:
    """A project whose recipe ``roster`` edits its dataset by hand three times (``fix1`` to ``fix3``), then
    sorts the result (``sorted``, its output)."""
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = tmp_path / "proj"
    init_project(root, statement="Who works longest?")
    csv = tmp_path / "people.csv"
    csv.write_text("id,team,hours\n1,red,40\n2,red,55\n3,blue,60\n", encoding="utf-8")
    datasets.add_dataset(csv, name="people", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "mine.py").write_text(
        "def by_hours(table):\n    return table.sort_values('hours')\n\n\n"
        "def all_at_once(table, *, third):\n"
        "    table = table.copy()\n"
        "    table.loc[table['id'] == 1, 'hours'] = 42\n"
        "    table.loc[table['id'] == 2, 'team'] = 'blue'\n"
        "    table.loc[table['id'] == 3, 'hours'] = third\n"
        "    return table\n\n\n"
        "def boom(table):\n    raise RuntimeError('no')\n", encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=root)
    git.run_git(["commit", "-m", "steps"], cwd=root)
    recipe_edit.new_recipe("roster", root=root)
    recipe_edit.add_dataset("roster", "people", root=root)
    before = "people"
    for n, edits in enumerate(EDITS, start=1):
        recipe_edit.add_step("roster", f"fix{n}", template="set_cells", inputs={"table": before},
                             params={"key": "id", "edits": edits, "rationale": "From the site visit."},
                             key=["id"], root=root)
        before = f"fix{n}"
    recipe_edit.add_step("roster", "sorted", run="steps/mine.py:by_hours", inputs={"table": "fix3"}, key=["id"],
                         root=root)
    recipe_edit.set_output("roster", "sorted", root=root)
    return root


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    return build(tmp_path)


def test_three_set_cells_steps_combine_into_one_and_keep_with_an_identical_output(root: Path) -> None:
    tried = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], root=root)
    draft = tried.draft
    assert draft.run is not None and draft.run.succeeded
    assert draft.combines is not None and draft.combines.names == ["fix1", "fix2", "fix3"]
    assert draft.run.output == draft.combines.output and draft.combines.difference is None
    # Latris wrote one set_cells: the later edit of a cell wins, and every edit keeps its rationale.
    assert draft.step.name == "fix3" and draft.step.run == "steps/set_cells.py:set_cells"
    assert draft.step.inputs == {"table": "people"} and draft.step.key == ["id"]
    assert draft.step.params == {"key": "id", "edits": [
        {"key": 2, "column": "team", "value": "blue", "rationale": "From the site visit."},
        {"key": 1, "column": "hours", "value": 42, "rationale": "Corrected again: 42."},
        {"key": 3, "column": "hours", "value": 50, "rationale": "Capped by hand."},
    ]}

    kept_draft, step, sha = recipe_drafts.keep_step(draft.id, root=root)
    recipe = recipes.get_recipe("roster", root)
    assert [s.name for s in recipe.steps] == ["fix3", "sorted"] and recipe.steps[0].id == step.id
    assert recipe.outputs == ["sorted"]
    message = git.run_git(["log", "-1", "--format=%B"], cwd=root).stdout
    assert "combine steps fix1, fix2, fix3 into fix3" in message
    for name in ("fix1", "fix2", "fix3"):
        assert f"replaces: {name} (step_" in message
    # The recipe runs as before, and makes the same table.
    run = recipes.run("roster", root=root)[0]
    assert run.succeeded


def test_a_combined_step_that_differs_in_one_value_is_refused_naming_it(root: Path) -> None:
    tried = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], run="steps/mine.py:all_at_once",
                                      params={"third": 51}, root=root)
    draft = tried.draft
    assert draft.run is not None and draft.run.succeeded
    assert draft.combines is not None and draft.run.output != draft.combines.output
    assert draft.combines.difference == "column 'hours', id=3: 51 here, 50 in 'fix3''s output"
    with pytest.raises(ValueError, match="51 here, 50 in 'fix3''s output") as refused:
        recipe_drafts.keep_step(draft.id, root=root)
    assert "can't replace them" in str(refused.value)
    assert [s.name for s in recipes.get_recipe("roster", root).steps] == ["fix1", "fix2", "fix3", "sorted"]

    # The same code with the right value is identical, and is kept.
    right = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], run="steps/mine.py:all_at_once",
                                      params={"third": 50}, root=root).draft
    assert right.run is not None and right.combines is not None and right.run.output == right.combines.output
    recipe_drafts.keep_step(right.id, root=root)
    recipe = recipes.get_recipe("roster", root)
    assert [s.name for s in recipe.steps] == ["fix3", "sorted"] and recipe.steps[0].run == "steps/mine.py:all_at_once"


def test_steps_that_are_not_consecutive_are_refused(root: Path) -> None:
    with pytest.raises(ValueError, match="aren't consecutive: 'fix3' reads fix2, not only 'fix1'"):
        step_combine.combine_step("roster", ["fix1", "fix3"], root=root)
    with pytest.raises(ValueError, match="aren't consecutive"):
        step_combine.combine_step("roster", ["fix2", "fix1"], root=root)
    with pytest.raises(ValueError, match="at least two"):
        step_combine.combine_step("roster", ["fix1"], root=root)
    with pytest.raises(ValueError, match="named twice"):
        step_combine.combine_step("roster", ["fix1", "fix1"], root=root)
    assert recipe_drafts.list_drafts(root=root) == []


def test_a_step_read_by_another_or_an_output_cannot_be_combined_away(root: Path) -> None:
    recipe_edit.add_step("roster", "also", run="steps/mine.py:by_hours", inputs={"table": "fix2"}, root=root)
    with pytest.raises(ValueError, match="'fix2' is read by 'also' too"):
        step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], root=root)
    recipe_edit.set_output("roster", "fix1", root=root)
    with pytest.raises(ValueError, match="'fix1' is one of the recipe's outputs"):
        step_combine.combine_step("roster", ["fix1", "fix2"], root=root)
    # Combining the last of a chain that ends in an output is fine: the combined step takes its name.
    tried = step_combine.combine_step("roster", ["fix3", "sorted"], run="steps/mine.py:by_hours", root=root)
    assert tried.draft.combines is not None and tried.draft.combines.difference is not None  # fix3's edit is lost


def test_set_cells_is_written_only_for_set_cells_steps_on_one_key(root: Path) -> None:
    with pytest.raises(ValueError, match="'sorted' doesn't run the set_cells template"):
        step_combine.combine_step("roster", ["fix3", "sorted"], root=root)
    recipe_edit.set_step("roster", "fix2", params={"key": ["id", "team"],
                                                   "edits": [{"key": [2, "red"], "column": "hours", "value": 1}]},
                         root=root)
    with pytest.raises(ValueError, match="don't all edit by the same key"):
        step_combine.combine_step("roster", ["fix1", "fix2"], root=root)


def test_an_untried_combined_draft_says_how_to_try_it(root: Path) -> None:
    draft = step_combine.combine_step("roster", ["fix1", "fix2"], root=root).draft
    untried = draft.model_copy(update={"run": None})
    recipe_drafts._write(ProjectPaths(root), untried)
    with pytest.raises(ValueError, match="latris data step combine roster fix1 fix2 --run steps/set_cells.py"):
        recipe_drafts.keep_step(draft.id, root=root)


def test_the_first_difference_names_a_column_its_type_or_the_rows() -> None:
    import pandas as pd

    a = pd.DataFrame({"id": [1, 2], "x": [1.0, 2.0]})
    assert step_combine.first_difference(a, a.drop(columns="x"), ["id"], "s") == "it has no column 'x', which 's' makes"
    assert "makes a column 'y'" in step_combine.first_difference(a, a.assign(y=1), ["id"], "s")
    assert "column 'x' is" in step_combine.first_difference(a, a.assign(x=["1", "2"]), ["id"], "s")
    assert step_combine.first_difference(a, a.iloc[:1], ["id"], "s") == "it makes 1 rows, and 's' 2"
    assert step_combine.first_difference(a, a.assign(x=[1.0, None]), [], "s") == \
        "column 'x', row 2: missing here, 2.0 in 's''s output"


def test_a_proposal_with_combine_writes_one_step_in_their_place_tried_the_same_way(
    root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from latris.ai.adapters import MockAdapter
    from latris.ai.adapters.base import ChatResult
    from latris.ai.interactions import get_interaction
    from latris.ai.proposals import ProposedStep
    from latris.operations import step_proposals

    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    code = ("def fix3(table):\n    \"\"\"The three hand edits at once.\"\"\"\n    table = table.copy()\n"
            "    table.loc[table['id'] == 1, 'hours'] = 42\n    table.loc[table['id'] == 2, 'team'] = 'blue'\n"
            "    table.loc[table['id'] == 3, 'hours'] = 50\n    return table\n")
    MockAdapter.shared().register_default(response_cls=ProposedStep, result=ChatResult(
        parsed=ProposedStep(function="fix3", code=code, inputs=["table=people"], key=["team"], rationale="One step."),
        raw="(mock)", model_id="mock-model"))
    try:
        with pytest.raises(ValueError, match="takes the name of the last of them"):
            step_proposals.propose_step("roster", "fixed", None, combine=["fix1", "fix2", "fix3"], root=root)
        proposed = step_proposals.propose_step("roster", "fix3", None, combine=["fix1", "fix2", "fix3"], root=root)
    finally:
        MockAdapter.reset_shared()
    draft = proposed.draft
    assert draft.run is None and draft.combines is not None and draft.combines.names == ["fix1", "fix2", "fix3"]
    assert draft.step.origin == "ai-proposed" and draft.step.inputs == {"table": "people"}
    assert draft.step.key == ["id"], "the last replaced step's key, not the one the model gave"
    asked = get_interaction(proposed.interaction_id, root=root).prompt_inputs["description"]
    assert "replaces the recipe's consecutive steps fix1, fix2, fix3" in asked and "def set_cells(" in asked
    # It can't be kept untried; trying it with `data step combine` says it is identical, and then it can.
    with pytest.raises(ValueError, match="latris data step combine roster fix1 fix2 fix3 --run steps/fix3.py:fix3"):
        recipe_drafts.keep_step(draft.id, root=root)
    tried = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], run=draft.step.run, ai=True, root=root).draft
    assert tried.run is not None and tried.combines is not None and tried.run.output == tried.combines.output
    recipe_drafts.keep_step(tried.id, root=root)
    assert [s.name for s in recipes.get_recipe("roster", root).steps] == ["fix3", "sorted"]


def test_a_combined_draft_is_discarded_when_a_step_it_replaces_changes(root: Path) -> None:
    """Tried identical, then one of the steps it replaces is changed: the comparison was with what they were,
    so the draft is discarded rather than kept."""
    draft = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], run="steps/mine.py:all_at_once",
                                      params={"third": 50}, root=root).draft
    assert draft.run is not None and draft.combines is not None and draft.run.output == draft.combines.output
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [draft.id]
    # The set_cells template's own file is what fix1 to fix3 run: an edit to it changes what they make.
    template = ProjectPaths(root).data_steps_dir / "set_cells.py"
    template.write_text(template.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    assert recipe_drafts.list_drafts(root=root) == []
    with pytest.raises(ValueError, match="changed since, so it is discarded"):
        recipe_drafts.keep_step(draft.id, root=root)
    assert [s.name for s in recipes.get_recipe("roster", root).steps] == ["fix1", "fix2", "fix3", "sorted"]


def test_a_combined_draft_is_discarded_when_an_intermediate_step_changes(root: Path) -> None:
    draft = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], root=root).draft
    recipe_edit.set_step("roster", "fix2", params={"edits": [{"key": 2, "column": "team", "value": "green"}]},
                         root=root)
    with pytest.raises(ValueError, match="changed since, so it is discarded"):
        recipe_drafts.keep_step(draft.id, root=root)


def test_the_combined_step_keeps_the_last_steps_keep_and_checks(root: Path) -> None:
    recipe_edit.set_output("roster", "sorted", remove=True, root=root)
    recipe = recipes.get_recipe("roster", root)
    last = recipe_edit._step(recipe, "fix3")
    marked = last.model_copy(update={"keep": True})
    recipe = recipe.model_copy(update={"steps": [marked if s.id == last.id else s for s in recipe.steps]})
    recipe_edit._save(ProjectPaths(root), recipe, subject="mark fix3 keep", body="", ai=False)
    draft = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], root=root).draft
    assert draft.step.keep is True
    _, step, _ = recipe_drafts.keep_step(draft.id, root=root)
    kept = recipe_edit._step(recipes.get_recipe("roster", root), "fix3")
    assert step.keep is True and kept.keep is True and kept.id == step.id


@pytest.mark.parametrize("replaces_one", [False, True], ids=["combination", "ordinary replacement"])
def test_evidence_about_a_step_goes_only_with_a_step_that_is_removed(root: Path, replaces_one: bool) -> None:
    """A combination takes its steps out, so the evidence about each goes and what was argued stays, in the
    same commit (PROVENANCE.md → "Removal"). A step replaced by a draft is still that step: its evidence stays."""
    from latris.operations import evidence, provenance, targets
    from latris.operations.references import add_reference

    add_reference("visit2023", "Site visit notes", authors=["Okafor, M"], year=2023, root=root)
    claim = next(iter(targets.target_kind("step").attributes))
    about = {s: evidence.add_evidence(f"roster/{s}", claim, "visit2023", root=root)[0].id
             for s in ("fix1", "fix2", "fix3", "sorted")}
    argued = provenance.add_entry("decision", "Edit by hand.", rationale="Few rows.", target="roster/fix2",
                                  root=root)[0].id
    if replaces_one:
        draft = recipe_drafts.try_step("roster", "fix3", replace="fix3", root=root, params={
            "edits": [{"key": 3, "column": "hours", "value": 51}]}).draft
        gone: set[str] = set()
    else:
        draft = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], root=root).draft
        gone = {about[s] for s in ("fix1", "fix2", "fix3")}
    _, _, sha = recipe_drafts.keep_step(draft.id, root=root)
    left = {e.id for e in provenance.list_entries(root=root)}
    assert left == {*about.values(), argued} - gone
    assert git.run_git(["status", "--porcelain"], cwd=root).stdout.strip() == ""
    changed = git.run_git(["show", "--name-only", "--format=", sha], cwd=root).stdout
    assert ("evidence" in changed) == bool(gone)


def test_a_combined_step_kept_from_a_template_brings_the_template_tests_as_one_added_from_it_does(
        root: Path) -> None:
    from latris.operations import model_tests

    paths = ProjectPaths(root)
    ids = {s.name: s.id for s in recipes.get_recipe("roster", root).steps}

    def tests_of(step_id: str) -> list[str]:
        return sorted(t.statement for t in model_tests.load(paths).tests if t.subject.step_id == step_id)

    shipped = tests_of(ids["fix3"])
    assert shipped and all(s.startswith("set_cells:") for s in shipped)
    draft = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], root=root).draft
    _, step, sha = recipe_drafts.keep_step(draft.id, root=root)
    # The combined step is a step of its own, from set_cells: it carries the template's tests once, and they
    # are in the commit that keeps it.
    assert step.id not in ids.values()
    assert tests_of(step.id) == shipped
    assert paths.tests_yaml.relative_to(root).as_posix() in git.run_git(["show", "--name-only", "--format=", sha], cwd=root).stdout


def test_outputs_that_are_not_both_tables_are_said_to_differ_without_being_read_as_tables(root: Path) -> None:
    """Only two tables are compared cell by cell (#552): a grid's or shapes' stored output is never read as a
    table to name a difference, so a combine of such steps answers instead of failing."""
    paths = ProjectPaths(root)
    recipe = recipes.get_recipe("roster", root)
    named, step = step_combine.combined(paths, recipe, ["fix1", "fix2", "fix3"])
    tried = step_combine.combine_step("roster", ["fix1", "fix2", "fix3"], root=root).draft
    assert tried.run is not None
    other = "sha256:" + "0" * 64
    theirs = tried.run.model_copy(update={"output": other, "stored_as": other, "output_type": "grid"})
    mine = tried.run.model_copy(update={"output_type": "grid"})
    for a, b, words in ((theirs, mine, "it makes a grid, whose fingerprint isn't that of a grid 'fix3' makes"),
                        (theirs, tried.run, "it makes a table, whose fingerprint isn't that of a grid 'fix3' makes")):
        found = step_combine.combination(paths, named, step, a, None, b, tried.basis)
        assert found.output == other and found.difference is not None and found.difference.startswith(words)
    same = step_combine.combination(paths, named, step, mine, None, mine, tried.basis)
    assert same.difference is None and same.output == mine.output


def test_grid_steps_combine_end_to_end_and_only_an_identical_grid_is_kept(tmp_path: Path, git_identity) -> None:
    """Steps that make a grid, combined by the command (#552): an identical grid is kept; one that differs is
    said to differ, by what each output is, and is never read as a table (which, before, failed the command
    whatever the outputs were)."""
    pytest.importorskip("xarray")
    pytest.importorskip("zarr")
    pytest.importorskip("h5netcdf")
    from latris.operations import datasets
    from latris.operations.init import init_project
    from tests.operations.test_grids import STEPS, field

    root = tmp_path / "proj"
    init_project(root, statement="How warm is it?")
    field().to_netcdf(tmp_path / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(tmp_path / "tas.nc", name="tas", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "grid.py").write_text(STEPS, encoding="utf-8")
    git.run_git(["add", "data/steps"], cwd=root)
    git.run_git(["commit", "-m", "steps"], cwd=root)
    recipes.create_recipe("warming", datasets={"tas": "tas"}, outputs=["hotter"], root=root, steps=[
        {"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}, "params": {"by": 2.0}},
        {"name": "hotter", "run": "steps/grid.py:warmer", "inputs": {"field": "warm"}, "params": {"by": 1.0}},
    ])
    wrong = step_combine.combine_step("warming", ["warm", "hotter"], run="steps/grid.py:warmer",
                                      params={"by": 4.0}, root=root).draft
    assert wrong.combines is not None and wrong.combines.difference is not None
    assert wrong.combines.difference.startswith("it makes a grid, whose fingerprint isn't that of a grid 'hotter' makes")
    with pytest.raises(ValueError):
        recipe_drafts.keep_step(wrong.id, root=root)
    right = step_combine.combine_step("warming", ["warm", "hotter"], run="steps/grid.py:warmer",
                                      params={"by": 3.0}, root=root).draft
    assert right.combines is not None and right.combines.difference is None
    assert right.run is not None and right.run.output == right.combines.output
    recipe_drafts.keep_step(right.id, root=root)
    assert [s.name for s in recipes.get_recipe("warming", root).steps] == ["hotter"]
