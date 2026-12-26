"""A step's code sent with a try (``operations/pending_code.py``; #519; DATA.md → "Where it runs"): read in
place of the project's file while it is held, part of what a draft was tried against, and written to the
project only when the draft is kept. The routes are tested in ``tests/server/test_draft_code_routes.py``."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import pending_code, recipe_drafts, recipe_runner, recipes, step_identity
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.schema.recipes import DraftStep
from tests.operations.test_recipe_runner import MINE, build
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

HALVED = "def halved(table, *, by=2):\n    table['hours'] = table['hours'] / by\n    return table\n"
EDITED = MINE.replace("clip(upper=limit(most))", "clip(upper=limit(most) - 1)")


def _lf(found: bytes) -> bytes:
    """A project file's bytes with Unix line ends: the project these tests build writes its step files as
    text, so on Windows they end their lines with CR LF, and what is read back from one is its bytes."""
    return found.replace(b"\r\n", b"\n")


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    return build(tmp_path)


@pytest.fixture
def paths(root: Path) -> ProjectPaths:
    return ProjectPaths(root)


@pytest.fixture
def runner(tmp_path: Path) -> FakeRunner:
    return FakeRunner(tmp_path / "sandbox")


def _tried(runner: FakeRunner, root: Path, name: str, **options) -> DraftStep:
    run = recipe_runner.start_try(runner, "weekly", name, root=root, **options)
    runner.start(run.run_id)
    runner.finish(run.run_id)
    done = recipe_runner.settle(runner, run.run_id, root)
    assert done.state == "finished" and done.draft is not None, done.error
    return done.draft


def _new(runner: FakeRunner, root: Path) -> DraftStep:
    return _tried(runner, root, "halved", run="steps/halve.py:halved", inputs={"table": "capped"}, key=["id"],
                  code={"steps/halve.py": HALVED})


def _staged(root: Path) -> str:
    return git.run_git(["diff", "--cached", "--name-only"], cwd=root).stdout.strip()


# ── Reading ────────────────────────────────────────────────────────────────────────────────────────────


def test_held_text_is_read_in_place_of_the_file_and_only_while_it_is_held(paths: ProjectPaths) -> None:
    mine, new = paths.data_steps_dir / "mine.py", paths.data_steps_dir / "halve.py"
    assert _lf(pending_code.read_bytes(mine)) == MINE.encode() and not pending_code.is_file(new)
    with pending_code.holding(paths, {"steps/mine.py": EDITED, "steps/halve.py": HALVED}):
        assert pending_code.read_text(mine) == EDITED and pending_code.read_bytes(new) == HALVED.encode()
        assert pending_code.is_file(new) and pending_code.under(paths.data_steps_dir) != []
        assert pending_code.read_text(paths.data_steps_dir / "helper.py").startswith("def limit")  # the rest as it is
        with pending_code.holding(paths, None):  # holding nothing changes nothing
            assert pending_code.read_text(mine) == EDITED
    assert _lf(pending_code.read_bytes(mine)) == MINE.encode() and not pending_code.is_file(new)
    assert pending_code.under(paths.data_steps_dir) == [] and not new.exists()


def test_code_identity_and_the_recipe_check_read_held_text(paths: ProjectPaths) -> None:
    mine = paths.data_steps_dir / "mine.py"
    before = step_identity.code_identity(paths, [mine], "").files
    with pending_code.holding(paths, {"steps/mine.py": EDITED}):
        held = step_identity.code_identity(paths, [mine], "").files
    assert set(held) == set(before) == {"steps/mine.py", "steps/helper.py"}  # what it imports is still found
    assert held["steps/mine.py"] != before["steps/mine.py"] and held["steps/helper.py"] == before["steps/helper.py"]
    recipe = recipes.get_recipe("weekly", paths.root)
    with pending_code.holding(paths, {"steps/mine.py": "def keep(table):\n    return table\n"}):
        kinds = {p.kind for p in recipes.problems_of(recipe, paths)}
    assert "unknown_parameter" in kinds and recipes.problems_of(recipe, paths) == []


@pytest.mark.parametrize("name", ["../x.py", "steps/../x.py", "x.py", "steps/x.txt", "steps\\x.py", "C:/steps/x.py"])
def test_a_path_that_is_not_a_python_file_under_steps_is_refused(paths: ProjectPaths, name: str) -> None:
    with pytest.raises(ValueError, match="isn't a Python file under steps/"):
        pending_code.checked(paths, {name: HALVED})


def test_checked_reads_windows_line_endings_as_one_and_holds_the_size(paths: ProjectPaths) -> None:
    assert pending_code.checked(paths, {"steps/halve.py": "a = 1\r\nb = 2\r\n"}) == {"steps/halve.py": "a = 1\nb = 2\n"}
    with pytest.raises(ValueError, match="at most"):
        pending_code.checked(paths, {"steps/halve.py": "#" * (pending_code.MOST + 1)})
    (paths.data_steps_dir / "folder.py").mkdir()
    with pytest.raises(ValueError, match="a link or a folder"):
        pending_code.checked(paths, {"steps/folder.py": HALVED})


def test_write_gives_back_what_restore_needs(paths: ProjectPaths) -> None:
    mine, new = paths.data_steps_dir / "mine.py", paths.data_steps_dir / "deep" / "halve.py"
    written, before = pending_code.write(paths, {"steps/mine.py": EDITED, "steps/deep/halve.py": HALVED})
    assert sorted(written) == sorted([mine, new]) and mine.read_text(encoding="utf-8") == EDITED
    assert new.read_text(encoding="utf-8") == HALVED and before[new] is None
    assert _lf(before[mine]) == MINE.encode() and set(before) == {mine, new}
    pending_code.restore(before)
    assert mine.read_text(encoding="utf-8") == MINE and not new.exists()
    # A write that can't finish restores what it had already written.
    with pytest.raises(ValueError):
        pending_code.write(paths, {"steps/mine.py": EDITED, "nowhere.py": HALVED})
    assert mine.read_text(encoding="utf-8") == MINE


# ── A draft that carries code ──────────────────────────────────────────────────────────────────────────


def test_a_try_hands_the_runner_the_text_and_the_draft_carries_it(runner: FakeRunner, root: Path, paths: ProjectPaths) -> None:
    draft = _new(runner, root)
    request = runner.requests["run-1"]
    assert request.code["steps/halve.py"] == HALVED and "steps/halve.py" in request.uncommitted
    assert draft.code == {"steps/halve.py": HALVED} and draft.run is not None and draft.run.succeeded
    assert draft.run.code.files["steps/halve.py"] == recipe_runner._code_fingerprint(HALVED)
    assert not (paths.data_steps_dir / "halve.py").exists()
    assert DraftStep.model_validate_json(draft.model_dump_json()) == draft  # as its file holds it
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [draft.id]


def test_the_basis_covers_the_text_and_what_the_project_holds_in_its_place(root: Path, paths: ProjectPaths) -> None:
    recipe = recipes.get_recipe("weekly", root)
    step = next(s for s in recipe.steps if s.name == "capped")
    plain = recipe_drafts._basis(paths, recipe, step, step.id)
    edited = recipe_drafts._basis(paths, recipe, step, step.id, {"steps/mine.py": EDITED})
    assert edited != plain
    assert edited == recipe_drafts._basis(paths, recipe, step, step.id, {"steps/mine.py": EDITED})
    assert edited != recipe_drafts._basis(paths, recipe, step, step.id, {"steps/mine.py": EDITED + "# more\n"})
    assert plain == recipe_drafts._basis(paths, recipe, step, step.id, {})  # no code: the basis it always had
    (paths.data_steps_dir / "mine.py").write_text(MINE + "# theirs\n", encoding="utf-8")
    assert edited != recipe_drafts._basis(paths, recipe, step, step.id, {"steps/mine.py": EDITED})


def test_code_for_another_file_or_with_a_template_is_refused_and_nothing_is_handed_over(
    runner: FakeRunner, root: Path,
) -> None:
    with pytest.raises(ValueError, match="the step runs 'steps/mine.py'"):
        recipe_runner.start_try(runner, "weekly", "capped", replace="capped", code={"steps/helper.py": HALVED}, root=root)
    with pytest.raises(ValueError, match="not both"):
        recipe_runner.start_try(runner, "weekly", "x", template="set_cells", code={"steps/set_cells.py": "x"}, root=root)
    with pytest.raises(recipes.RecipeError):
        recipe_runner.start_try(runner, "weekly", "halved", run="steps/halve.py:halved", code={"steps/halve.py": "x = 1\n"},
                                root=root)
    assert runner.requests == {}


def test_a_draft_is_discarded_when_the_file_changes_while_the_try_runs(runner: FakeRunner, root: Path, paths: ProjectPaths) -> None:
    run = recipe_runner.start_try(runner, "weekly", "capped", replace="capped", code={"steps/mine.py": EDITED}, root=root)
    (paths.data_steps_dir / "mine.py").write_text(MINE + "# theirs\n", encoding="utf-8")
    runner.start(run.run_id)
    runner.finish(run.run_id)
    done = recipe_runner.settle(runner, run.run_id, root)
    assert done.state == "failed" and "changed while it ran" in (done.error or "")
    assert recipe_drafts.list_drafts(root=root) == []


def test_keeping_writes_the_file_and_commits_it_with_the_step(runner: FakeRunner, root: Path, paths: ProjectPaths) -> None:
    draft = _new(runner, root)
    _, step, sha = recipe_drafts.keep_step(draft.id, root=root)
    assert (paths.data_steps_dir / "halve.py").read_text(encoding="utf-8") == HALVED
    assert sha == git.head_sha(root) and step.run == "steps/halve.py:halved"
    committed = git.run_git(["show", "--name-only", "--format=", "HEAD"], cwd=root).stdout.split()
    assert sorted(committed) == ["data/recipes/weekly.yaml", "data/steps/halve.py"]
    assert git.run_git(["status", "--porcelain"], cwd=root).stdout == ""


def test_a_commit_that_fails_after_staging_leaves_neither_the_file_nor_the_index_changed(
    runner: FakeRunner, root: Path, paths: ProjectPaths, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The code is staged and then the commit fails: the working tree and the index are as they were, for a
    new file and for an edited one, so no later commit carries code whose keep failed."""
    new = _new(runner, root)
    edit = _tried(runner, root, "capped", replace="capped", code={"steps/mine.py": EDITED})
    real = git.commit_staged
    seen: list[str] = []

    def fails(cwd, message, **kwargs):
        seen.append(_staged(root))  # what the failed commit would have recorded
        raise git.GitError(["git", "commit"], 1, "", "the commit could not be made")

    monkeypatch.setattr(git, "commit_staged", fails)
    for draft in (new, edit):
        with pytest.raises(git.GitError):
            recipe_drafts.keep_step(draft.id, root=root)
    assert "data/steps/halve.py" in seen[0] and "data/steps/mine.py" in seen[1]  # they were staged
    assert _staged(root) == ""
    assert not (paths.data_steps_dir / "halve.py").exists()
    assert (paths.data_steps_dir / "mine.py").read_text(encoding="utf-8") == MINE
    assert git.run_git(["status", "--porcelain"], cwd=root).stdout == ""  # the recipe's file too
    monkeypatch.setattr(git, "commit_staged", real)
    assert recipe_drafts.keep_step(new.id, root=root)[1].name == "halved"  # the draft is still there to keep
