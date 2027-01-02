"""A draft that is already there, tried in place through a host's runner (#570; DATA.md → "Where it runs": "A
draft tried in place"): ``recipe_runner.start_try_draft`` hands its step over, and settling gives that draft
the run. The routes are tested in ``tests/server/test_try_draft_routes.py``."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.ai.adapters import MockAdapter
from latris.ai.adapters.base import ChatResult
from latris.ai.proposals import ProposedStep
from latris.operations import recipe_drafts, recipe_edit, recipe_runner, recipes, step_proposals
from latris.operations.errors import NotFoundError
from latris.repo import git
from latris.repo.layout import ProjectPaths
from tests.operations.test_recipe_runner import build, tables_stored
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

BUSY = "def busy(table, *, above=0):\n    return table[table['hours'] > above]\n"


@pytest.fixture(autouse=True)
def _ai_mock_mode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    yield
    MockAdapter.reset_shared()


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    return build(tmp_path)


@pytest.fixture
def runner(tmp_path: Path) -> FakeRunner:
    return FakeRunner(tmp_path / "sandbox")


def _proposed(root: Path, name: str = "busy", **fields):
    MockAdapter.shared().register_default(response_cls=ProposedStep, result=ChatResult(
        parsed=ProposedStep(**(fields or {"function": "busy", "code": BUSY, "inputs": ["table=capped"],
                                          "settings": ["above=56"], "key": ["id"]})),
        raw="(mock)", model_id="mock-model"))
    return step_proposals.propose_step("weekly", name, "Keep the long hours.", root=root)


def _settled(runner: FakeRunner, root: Path, run_id: str):
    runner.start(run_id)
    runner.finish(run_id)
    assert recipe_runner.follow(runner, run_id, root).state == "finished"
    return recipe_runner.settle(runner, run_id, root)


def _drafts(root: Path) -> list[str]:
    return [d.id for d in recipe_drafts.list_drafts(root=root)]


def test_the_draft_s_own_step_is_handed_over_and_the_same_draft_gets_the_run(root: Path, runner: FakeRunner) -> None:
    proposed = _proposed(root)
    before = proposed.draft
    head = git.head_sha(root)
    run = recipe_runner.start_try_draft(runner, before.id, sample=3, root=root)
    assert run.kind == "try" and run.draft == before and run.copied == [] and (run.sample, run.listed) == (3, 10)
    assert run.request.draft == before.step and run.request.replaces is None
    assert run.request.outputs == ["busy", "capped"] and run.request.code["steps/busy.py"] == BUSY
    assert run.basis == before.basis  # what it was written against is what it is tried against
    untried = recipe_drafts.find_draft(ProjectPaths(root), before.id)
    assert untried == before and untried.run is None  # nothing of the draft changes until the run is settled

    done = _settled(runner, root, run.run_id)
    assert done.state == "finished" and done.draft is not None and done.ran == ["long", "capped"] and done.view
    after = recipe_drafts.find_draft(ProjectPaths(root), before.id)
    assert done.draft == after and _drafts(root) == [before.id]  # one draft throughout
    assert after.step == before.step and after.step.origin == "ai-proposed"
    assert after.step.source_id == proposed.interaction_id
    assert (after.copied, after.written, after.replaces, after.code) == (before.copied, before.written, None, {})
    assert after.run is not None and after.run.succeeded and after.run.rows == 1 and after.run.isolated
    assert after.tried_at > before.tried_at
    assert recipes.list_runs(root=root) == [] and git.head_sha(root) == head  # a try records nothing
    _, step, _ = recipe_drafts.keep_step(before.id, root=root)
    assert step.origin == "ai-proposed" and step.source_id == proposed.interaction_id


def test_a_person_s_draft_tried_in_place_stays_a_person_s_and_a_new_version_stays_one(
    root: Path, runner: FakeRunner,
) -> None:
    mine = recipe_drafts.try_step("weekly", "long", replace="long", params={"above": 50}, root=root).draft
    run = recipe_runner.start_try_draft(runner, mine.id[:12], root=root)  # by a prefix of its ID
    assert run.request.replaces == mine.replaces and run.request.outputs == ["long"]
    done = _settled(runner, root, run.run_id)
    assert done.draft is not None and done.draft.id == mine.id and done.draft.replaces == mine.replaces
    assert done.draft.step == mine.step and done.draft.step.origin != "ai-proposed"
    assert done.draft.run.rows == 2 and done.draft.run.isolated and _drafts(root) == [mine.id]


def test_what_try_draft_refuses_is_refused_before_anything_is_handed_over(root: Path, runner: FakeRunner) -> None:
    with pytest.raises(ValueError, match="isn't a draft's ID"):
        recipe_runner.start_try_draft(runner, "weekly", root=root)
    with pytest.raises(NotFoundError, match="no draft step"):
        recipe_runner.start_try_draft(runner, "draft_01J0000000000000000000NONE", root=root)
    draft = _proposed(root).draft
    with pytest.raises(ValueError, match="sample is -1"):
        recipe_runner.start_try_draft(runner, draft.id, sample=-1, root=root)
    combined = _proposed_combined(root)
    with pytest.raises(ValueError, match="latris data step combine weekly long capped --run"):
        recipe_runner.start_try_draft(runner, combined.id, root=root)
    assert set(_drafts(root)) == {draft.id, combined.id}  # a refusal of a draft that stands leaves it
    recipe_edit.add_step("weekly", "other", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    with pytest.raises(ValueError, match="has changed since, so it is discarded"):
        recipe_runner.start_try_draft(runner, draft.id, root=root)
    assert draft.id not in _drafts(root) and not (ProjectPaths(root).data_steps_dir / "busy.py").exists()
    assert runner.requests == {}


def _proposed_combined(root: Path):
    MockAdapter.shared().register_default(response_cls=ProposedStep, result=ChatResult(
        parsed=ProposedStep(function="both", code="def both(table, *, above=0, most):\n    return table\n",
                            inputs=["table=roster"], settings=["above=45", "most=58"], key=["id"]),
        raw="(mock)", model_id="mock-model"))
    return step_proposals.propose_step("weekly", "capped", None, combine=["long", "capped"], root=root).draft


def test_a_draft_discarded_or_kept_while_it_ran_gets_no_run_and_is_not_brought_back(
    root: Path, runner: FakeRunner,
) -> None:
    # A draft with no file of its own: discarding or keeping it changes nothing its basis covers but the recipe.
    mine = recipe_drafts.try_step("weekly", "long", replace="long", params={"above": 50}, root=root).draft
    run = recipe_runner.start_try_draft(runner, mine.id, root=root)
    recipe_drafts.discard_step(mine.id, root=root)
    done = _settled(runner, root, run.run_id)
    assert done.state == "failed" and done.error == (
        f"draft {mine.id} was kept or discarded while it ran, so the run has no draft to go to")
    assert _drafts(root) == [] and tables_stored(root) == 1  # only the first try's table: nothing of this run

    again = recipe_drafts.try_step("weekly", "long", replace="long", params={"above": 50}, root=root).draft
    run = recipe_runner.start_try_draft(runner, again.id, root=root)
    recipe_drafts.keep_step(again.id, root=root)
    done = _settled(runner, root, run.run_id)
    assert done.state == "failed" and "kept or discarded while it ran" in (done.error or "")
    assert _drafts(root) == []


def test_a_run_that_leaves_no_draft_leaves_the_one_it_was_of_as_it_was(root: Path, runner: FakeRunner) -> None:
    draft = _proposed(root, "sorted", template="sort_rows", settings=["by=[hours]"], inputs=["table=capped"]).draft
    copy = ProjectPaths(root).data_steps_dir / "sort_rows.py"
    assert draft.copied == ["steps/sort_rows.py"] and copy.is_file()
    # Cancelled: a try of a new step takes its template's copy out again; a try in place copied nothing in.
    run = recipe_runner.start_try_draft(runner, draft.id, root=root)
    assert recipe_runner.cancel(runner, run.run_id, root).state == "cancelled"
    assert copy.is_file() and recipe_drafts.find_draft(ProjectPaths(root), draft.id) == draft
    # What it was tried against changes while it runs: no run for it, and the next sweep discards it.
    run = recipe_runner.start_try_draft(runner, draft.id, root=root)
    recipe_edit.set_step("weekly", "long", params={"above": 10}, root=root)
    done = _settled(runner, root, run.run_id)
    assert done.state == "failed" and "changed while it ran" in (done.error or "")
    assert recipe_drafts.find_draft(ProjectPaths(root), draft.id).run is None
    assert _drafts(root) == []  # listing sweeps it: its basis no longer holds


def test_results_that_are_refused_leave_the_draft_untried(root: Path, runner: FakeRunner) -> None:
    draft = _proposed(root).draft

    def corrupt(results):
        runner.corrupt = set(results.outputs.values())
        return results

    runner.change = corrupt
    run = recipe_runner.start_try_draft(runner, draft.id, root=root)
    done = _settled(runner, root, run.run_id)
    assert done.state == "failed" and "refused" in (done.error or "")
    assert recipe_drafts.find_draft(ProjectPaths(root), draft.id) == draft and tables_stored(root) == 0
    assert (ProjectPaths(root).data_steps_dir / "busy.py").is_file()
