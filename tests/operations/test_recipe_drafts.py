"""Draft steps (#365): a step tried before it joins the recipe, answered with its view and its checks; kept
as it was tried, or discarded; discarded when what it was tried against changes; never recorded, committed or
reported; and an AI's draft kept as ai-proposed."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import recipe_drafts, recipe_edit, recipes
from latris.operations.errors import NotFoundError
from latris.repo import git
from latris.repo.layout import ProjectPaths

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = tmp_path / "proj"
    init_project(root, statement="Who works longest?")
    csv = tmp_path / "roster.csv"
    csv.write_text("id,team,hours\n1,red,40\n2,red,55\n3,blue,60\n", encoding="utf-8")
    datasets.add_dataset(csv, name="roster", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "mine.py").write_text(
        "def keep(table, *, above=0):\n    return table[table['hours'] > above]\n\n\n"
        "def capped(table, *, most):\n    table['hours'] = table['hours'].clip(upper=most)\n    return table\n\n\n"
        "def boom(table):\n    raise RuntimeError('no')\n",
        encoding="utf-8")
    git.run_git(["add", "data/steps/mine.py"], cwd=root)
    git.run_git(["commit", "-m", "steps"], cwd=root)
    recipe_edit.new_recipe("weekly", root=root)
    recipe_edit.add_dataset("weekly", "roster", root=root)
    recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"},
                         params={"above": 45}, key=["id"], root=root)
    recipe_edit.set_output("weekly", "long", root=root)
    return root


def _head(root: Path) -> str:
    return git.head_sha(root)


def _status(root: Path) -> str:
    return git.run_git(["status", "--porcelain", "--untracked-files=all"], cwd=root).stdout


def _runs(root: Path) -> int:
    return len(recipes.list_runs(root=root))


def test_trying_a_new_step_changes_nothing_and_answers_with_its_view_and_checks(root: Path) -> None:
    head, before = _head(root), recipes.get_recipe("weekly", root)
    tried = recipe_drafts.try_step("weekly", "capped", run="steps/mine.py:capped", inputs={"table": "long"},
                                   params={"most": 50}, key=["id"], root=root)
    draft = tried.draft
    assert draft.run.succeeded and draft.run.rows == 2 and draft.replaces is None
    assert tried.ran == ["long"] and tried.reused == []  # `long` had never run: it was run for the try
    view = tried.view
    assert view is not None and view.comparison == "change" and view.step == "capped"
    assert view.change is not None and view.change.cells_changed == 2  # 55 and 60 capped at 50
    # The recipe, the record of runs and git are as they were: nothing recorded, nothing committed.
    assert recipes.get_recipe("weekly", root) == before
    assert _runs(root) == 0 and _head(root) == head and _status(root) == ""
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [draft.id]


def test_a_step_already_run_is_reused_and_nothing_is_recorded(root: Path) -> None:
    recipes.run("weekly", root=root)
    tried = recipe_drafts.try_step("weekly", "long", replace="long", params={"above": 50}, root=root)
    assert tried.reused == [] and tried.ran == []  # it reads the dataset alone
    assert tried.draft.replaces == recipes.get_recipe("weekly", root).steps[0].id
    assert tried.draft.run.rows == 2 and tried.view is not None
    recipe_edit.add_step("weekly", "again", run="steps/mine.py:keep", inputs={"table": "long"}, root=root)
    recipes.run("weekly", root=root)  # `again` isn't an output, so it doesn't run; `long` is reused
    runs = _runs(root)
    with_check = recipe_drafts.try_step("weekly", "after", run="steps/mine.py:keep", inputs={"table": "long"},
                                        params={"above": 100}, root=root)
    assert with_check.reused == ["long"] and with_check.ran == [] and with_check.draft.run.rows == 0
    assert _runs(root) == runs


def test_checks_are_answered_and_a_failing_one_fails_the_draft(root: Path) -> None:
    recipe = recipes.get_recipe("weekly", root)
    data = recipe.model_dump()
    data["steps"][0]["checks"] = [{"check": "rows-unchanged"}]
    from latris.repo.yaml_io import dump_model
    from latris.schema.recipes import Recipe

    dump_model(Recipe.model_validate(data), ProjectPaths(root).data_recipe("weekly"))
    tried = recipe_drafts.try_step("weekly", "long", replace="long", params={"above": 50}, root=root)
    assert [c.check for c in tried.draft.run.checks] == ["rows-unchanged"]
    assert not tried.draft.run.succeeded and not tried.draft.run.checks[0].passed
    assert tried.view is not None  # a failed check still has an output to look at
    with pytest.raises(ValueError, match="failed when it was tried"):
        recipe_drafts.keep_step(tried.draft.id, root=root)


def test_a_step_that_raises_is_a_failed_draft_with_no_view(root: Path) -> None:
    tried = recipe_drafts.try_step("weekly", "bad", run="steps/mine.py:boom", inputs={"table": "roster"}, root=root)
    assert not tried.draft.run.succeeded and "RuntimeError: no" in (tried.draft.run.error or "")
    assert tried.view is None


def test_a_draft_is_held_to_the_recipe_check(root: Path) -> None:
    with pytest.raises(recipes.RecipeError, match="needs the setting 'most'"):
        recipe_drafts.try_step("weekly", "capped", run="steps/mine.py:capped", inputs={"table": "long"}, root=root)
    with pytest.raises(ValueError, match="already has step 'long'"):
        recipe_drafts.try_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    with pytest.raises(ValueError, match="keeps its name"):
        recipe_drafts.try_step("weekly", "other", replace="long", root=root)
    with pytest.raises(ValueError, match="give the step's code"):
        recipe_drafts.try_step("weekly", "x", inputs={"table": "roster"}, root=root)
    assert recipe_drafts.list_drafts(root=root) == []


def test_keeping_adds_it_as_it_was_tried_and_commits(root: Path) -> None:
    tried = recipe_drafts.try_step("weekly", "capped", run="steps/mine.py:capped", inputs={"table": "long"},
                                   params={"most": 50}, key=["id"], rationale="Hours past 50 are a typo.", root=root)
    draft, step, sha = recipe_drafts.keep_step(tried.draft.id[:12], root=root)
    recipe = recipes.get_recipe("weekly", root)
    kept = recipe.steps[-1]
    assert kept == tried.draft.step and kept.origin != "ai-proposed"
    assert sha and _head(root) == sha and "Provenance: human" in git.run_git(
        ["log", "-1", "--format=%B"], cwd=root).stdout
    assert recipe_drafts.list_drafts(root=root) == []
    assert not ProjectPaths(root).data_draft(draft.id).exists()


def test_keeping_a_new_version_replaces_the_step(root: Path) -> None:
    old = recipes.get_recipe("weekly", root).steps[0]
    tried = recipe_drafts.try_step("weekly", "long", replace="long", params={"above": 50}, root=root)
    recipe_drafts.keep_step(tried.draft.id, root=root)
    steps = recipes.get_recipe("weekly", root).steps
    assert len(steps) == 1 and steps[0].id == old.id and steps[0].params == {"above": 50}


def test_an_ai_draft_is_kept_as_ai_proposed(root: Path) -> None:
    tried = recipe_drafts.try_step("weekly", "capped", run="steps/mine.py:capped", inputs={"table": "long"},
                                   params={"most": 50}, ai=True, root=root)
    assert tried.draft.step.origin == "ai-proposed"
    recipe_drafts.keep_step(tried.draft.id, ai=False, root=root)  # a person keeps it
    assert recipes.get_recipe("weekly", root).steps[-1].origin == "ai-proposed"
    assert "Provenance: ai-proposed" in git.run_git(["log", "-1", "--format=%B"], cwd=root).stdout


@pytest.mark.parametrize("change", ["recipe", "code", "data"])
def test_a_draft_is_discarded_when_what_it_was_tried_against_changes(root: Path, change: str, tmp_path: Path) -> None:
    tried = recipe_drafts.try_step("weekly", "capped", run="steps/mine.py:capped", inputs={"table": "long"},
                                   params={"most": 50}, root=root)
    paths = ProjectPaths(root)
    if change == "recipe":
        recipe_edit.set_step("weekly", "long", params={"above": 30}, root=root)
    elif change == "code":
        file = paths.data_steps_dir / "mine.py"
        file.write_text(file.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    else:
        from latris.operations import datasets

        before = datasets.get_dataset("roster", root=root).fingerprint
        newer = tmp_path / "newer" / "roster.csv"  # nothing edits a dataset in place: new bytes are a new version
        newer.parent.mkdir()
        newer.write_text("id,team,hours\n1,red,41\n", encoding="utf-8")
        datasets.add_dataset(newer, name="roster", root=root)
        assert datasets.get_dataset("roster", root=root).fingerprint != before
    assert recipe_drafts.list_drafts(root=root) == []
    with pytest.raises(ValueError, match="changed since, so it is discarded"):
        recipe_drafts.keep_step(tried.draft.id, root=root)
    assert not paths.data_draft(tried.draft.id).exists()


def test_keeping_one_draft_discards_the_others_of_its_recipe(root: Path) -> None:
    first = recipe_drafts.try_step("weekly", "a", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    second = recipe_drafts.try_step("weekly", "b", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    recipe_drafts.keep_step(first.draft.id, root=root)
    assert recipe_drafts.list_drafts(root=root) == []
    with pytest.raises(ValueError, match="discarded"):
        recipe_drafts.keep_step(second.draft.id, root=root)


def test_a_template_draft_copies_its_file_and_discarding_takes_it_out(root: Path) -> None:
    paths = ProjectPaths(root)
    copy = paths.data_steps_dir / "sort_rows.py"
    tried = recipe_drafts.try_step("weekly", "ordered", template="sort_rows", inputs={"table": "roster"},
                                   params={"by": ["hours"]}, root=root)
    assert copy.is_file() and tried.draft.copied == ["steps/sort_rows.py"]
    assert tried.view is not None and tried.view.comparison == "side_by_side"  # no key
    gone = recipe_drafts.discard_step(tried.draft.id, root=root)
    assert gone.id == tried.draft.id and not copy.exists() and recipe_drafts.list_drafts(root=root) == []
    with pytest.raises(NotFoundError, match="no draft step"):
        recipe_drafts.discard_step(tried.draft.id, root=root)


def test_a_kept_template_draft_commits_its_file(root: Path) -> None:
    tried = recipe_drafts.try_step("weekly", "ordered", template="sort_rows", inputs={"table": "roster"},
                                   params={"by": ["hours"]}, root=root)
    recipe_drafts.keep_step(tried.draft.id, root=root)
    files = git.run_git(["show", "--name-only", "--format="], cwd=root).stdout.split()
    assert "data/steps/sort_rows.py" in files and _status(root) == ""


def test_a_refused_try_leaves_no_copied_file(root: Path) -> None:
    with pytest.raises(recipes.RecipeError):
        recipe_drafts.try_step("weekly", "ordered", template="sort_rows", inputs={"table": "nothing"}, root=root)
    assert not (ProjectPaths(root).data_steps_dir / "sort_rows.py").exists()


def test_drafts_are_listed_by_recipe_and_found_by_the_start_of_their_id(root: Path) -> None:
    recipe_edit.new_recipe("other", root=root)
    recipe_edit.add_dataset("other", "roster", root=root)
    mine = recipe_drafts.try_step("weekly", "a", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    theirs = recipe_drafts.try_step("other", "a", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    assert [d.id for d in recipe_drafts.list_drafts("weekly", root=root)] == [mine.draft.id]
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [mine.draft.id, theirs.draft.id]
    with pytest.raises(NotFoundError):
        recipe_drafts.find_draft(ProjectPaths(root), "draft_")  # too short to be a prefix
    assert recipe_drafts.find_draft(ProjectPaths(root), theirs.draft.id).id == theirs.draft.id


def test_drafts_are_never_committed_nor_reported(root: Path) -> None:
    from latris.exporters import markdown
    from latris.repo.project import require_project

    tried = recipe_drafts.try_step("weekly", "capped", run="steps/mine.py:capped", inputs={"table": "long"},
                                   params={"most": 50}, root=root)
    paths = ProjectPaths(root)
    assert paths.data_draft(tried.draft.id).is_file()
    assert _status(root) == ""  # the drafts folder ignores itself
    git.run_git(["add", "-A"], cwd=root)  # even adding everything doesn't take a draft in
    assert ".graph-tooling/drafts" not in git.run_git(["diff", "--cached", "--name-only"], cwd=root).stdout
    report = markdown.render(require_project(root), ai=False)
    assert tried.draft.id not in report and tried.draft.run.id not in report


def test_a_kept_draft_commits_the_template_file_another_draft_copied(root: Path) -> None:
    """Review of #365, finding 1: draft A copies a template's file, draft B uses the copy; keeping B commits it."""
    first = recipe_drafts.try_step("weekly", "ordered", template="sort_rows", inputs={"table": "roster"},
                                   params={"by": ["hours"]}, root=root)
    second = recipe_drafts.try_step("weekly", "by_team", template="sort_rows", inputs={"table": "roster"},
                                    params={"by": ["team"]}, root=root)
    assert first.draft.copied == ["steps/sort_rows.py"] and second.draft.copied == []
    recipe_drafts.keep_step(second.draft.id, root=root)
    files = git.run_git(["show", "--name-only", "--format="], cwd=root).stdout.split()
    assert "data/steps/sort_rows.py" in files and _status(root) == ""
    recipe_drafts.discard_step(first.draft.id, root=root)  # the kept step runs it: it stays
    assert (ProjectPaths(root).data_steps_dir / "sort_rows.py").is_file()


@pytest.mark.parametrize(("name", "replace", "match"), [
    ("long", None, "already has step 'long'"),  # a name the recipe has
    ("x", "nothing", "has no step 'nothing'"),  # a step to replace that isn't there
    ("other", "long", "keeps its name"),  # a new version under another name
])
def test_a_try_refused_before_it_runs_leaves_no_copied_file(root: Path, name: str, replace: str | None,
                                                            match: str) -> None:
    """Review of #365, finding 3: every refusal, not only the recipe check's, leaves the template's file out."""
    with pytest.raises((ValueError, NotFoundError), match=match):
        recipe_drafts.try_step("weekly", name, template="sort_rows", replace=replace, inputs={"table": "roster"},
                               params={"by": ["hours"]}, root=root)
    assert not (ProjectPaths(root).data_steps_dir / "sort_rows.py").exists()


def test_a_draft_whose_recipe_is_gone_is_discarded_and_shown(root: Path) -> None:
    """Review of #365, finding 4: discarding a draft whose recipe file was removed answers with the draft."""
    from latris.operations.spec import OpContext
    from latris.operations.specs.data.drafts import DraftInput, step_discard

    tried = recipe_drafts.try_step("weekly", "capped", run="steps/mine.py:capped", inputs={"table": "long"},
                                   params={"most": 50}, root=root)
    ProjectPaths(root).data_recipe("weekly").unlink()
    done = step_discard(DraftInput(draft=tried.draft.id), OpContext(root=root))
    assert done.result.id == tried.draft.id and done.result.step.name == "capped"
    assert not ProjectPaths(root).data_draft(tried.draft.id).exists()


@pytest.mark.parametrize("how", ["discard", "sweep"])
def test_an_edited_template_copy_survives_its_draft(root: Path, how: str) -> None:
    """Review of #365, round 2: a copy someone edited is their code, whether the draft is discarded or swept
    away for being stale (the edit itself makes it stale)."""
    copy = ProjectPaths(root).data_steps_dir / "sort_rows.py"
    tried = recipe_drafts.try_step("weekly", "ordered", template="sort_rows", inputs={"table": "roster"},
                                   params={"by": ["hours"]}, root=root)
    edited = copy.read_text(encoding="utf-8") + "\n# my change\n"
    copy.write_text(edited, encoding="utf-8")
    if how == "discard":
        recipe_drafts.discard_step(tried.draft.id, root=root)
    else:
        recipe_drafts.try_step("weekly", "other", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    assert not ProjectPaths(root).data_draft(tried.draft.id).exists()
    assert copy.read_text(encoding="utf-8") == edited
