"""A step written by AI from a description, as a draft (#383): the model's code or template becomes a draft step
that is ai-proposed, points at its call and that the recipe check accepts; nothing runs; an answer that can't be
used leaves no draft and no file, and says why."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.ai.adapters import MockAdapter
from latris.ai.adapters.base import ChatResult
from latris.ai.context import build_context
from latris.ai.interactions import get_interaction
from latris.ai.proposals import ProposedStep
from latris.operations import recipe_drafts, recipe_edit, recipes, step_proposals
from latris.repo import git
from latris.repo.layout import ProjectPaths

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

CODE = '''def busy(table, *, above=40):
    """The rows whose hours are above a number of hours (40 unless set). Rows with no hours are left out."""
    return table[table["hours"] > above]
'''


@pytest.fixture(autouse=True)
def _ai_mock_mode(monkeypatch):
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    yield
    MockAdapter.reset_shared()


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = tmp_path / "proj"
    init_project(root, statement="Who works longest?")
    csv = tmp_path / "roster.csv"
    csv.write_text("id,team,hours\n1,red,40\n2,red,55\n3,blue,60\n", encoding="utf-8")
    datasets.add_dataset(csv, name="roster", root=root)
    recipe_edit.new_recipe("weekly", root=root)
    recipe_edit.add_dataset("weekly", "roster", root=root)
    return root


def _answer(**fields) -> None:
    MockAdapter.shared().register_default(
        response_cls=ProposedStep,
        result=ChatResult(parsed=ProposedStep(**fields), raw="(mock)", model_id="mock-model"))


def _status(root: Path) -> str:
    return git.run_git(["status", "--porcelain", "--untracked-files=all"], cwd=root).stdout


def test_a_proposal_writes_its_code_as_a_draft_the_recipe_check_accepts_and_runs_nothing(root: Path) -> None:
    _answer(function="busy", code=CODE, inputs=["table=roster"], settings=["above=45"], key=["id"],
            rationale="Keeps the rows above 45 hours, as asked.")
    before = recipes.get_recipe("weekly", root)
    proposed = step_proposals.propose_step("weekly", "busy", "Keep people working more than 45 hours.", root=root)
    draft = proposed.draft
    step = draft.step
    assert draft.run is None and draft.replaces is None  # nothing ran it
    assert step.origin == "ai-proposed" and step.source_id == proposed.interaction_id
    assert step.run == "steps/busy.py:busy" and step.inputs == {"table": "roster"} and step.params == {"above": 45}
    assert step.key == ["id"] and step.rationale == "Keeps the rows above 45 hours, as asked."
    paths = ProjectPaths(root)
    assert (paths.data_steps_dir / "busy.py").read_text(encoding="utf-8") == CODE
    assert draft.copied == ["steps/busy.py"] and set(draft.written) == {"steps/busy.py"}
    # The recipe with the draft in it passes the recipe check (bar naming no outputs yet).
    after = recipe_drafts.with_draft(recipes.get_recipe("weekly", root), step, None)
    assert [p.kind for p in recipes.problems_of(after, paths)] in ([], ["no_outputs"])
    # The recipe isn't changed, nothing is recorded as a run, and the draft is listed.
    assert recipes.get_recipe("weekly", root) == before and recipes.list_runs(root=root) == []
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [draft.id]
    # The call is in the interaction log, with what it was asked.
    call = get_interaction(proposed.interaction_id, root=root)
    assert call.prompt_name == "ProposeStep" and call.adoption == "approved"
    assert call.prompt_inputs["description"] == "Keep people working more than 45 hours."


def test_a_template_that_does_the_job_is_used_with_its_settings(root: Path) -> None:
    _answer(template="sort_rows", settings=["by=[hours]"], inputs=["table=roster"],
            rationale="sort_rows sorts by the columns given.")
    proposed = step_proposals.propose_step("weekly", "by_hours", "Sort the roster by hours.", root=root)
    step = proposed.draft.step
    assert step.run.startswith("steps/sort_rows.py:") and step.params == {"by": ["hours"]}
    assert proposed.draft.copied == ["steps/sort_rows.py"] and proposed.draft.written == {}
    assert recipe_edit.code_origin(ProjectPaths(root), step).status == "unmodified"
    # Discarding it takes the template's copy out again.
    recipe_drafts.discard_step(proposed.draft.id, root=root)
    assert not (ProjectPaths(root).data_steps_dir / "sort_rows.py").exists()


@pytest.mark.parametrize(("fields", "why"), [
    ({}, "neither a template nor a function"),
    ({"template": "no_such_template", "inputs": ["table=roster"]}, "no template 'no_such_template'"),
    ({"function": "busy", "code": "def busy(table:\n", "inputs": ["table=roster"]}, "isn't Python"),
    ({"function": "other", "code": CODE, "inputs": ["table=roster"]}, "defines no function 'other'"),
    ({"function": "busy", "code": CODE, "inputs": ["tabel=roster"]}, "names no parameter"),
    ({"function": "busy", "code": CODE, "inputs": ["table=nowhere"]}, "nowhere"),
])
def test_an_unusable_answer_leaves_no_draft_and_no_file_and_says_why(root: Path, fields: dict, why: str) -> None:
    _answer(**fields)
    status = _status(root)
    with pytest.raises(ValueError, match="can't be used") as caught:
        step_proposals.propose_step("weekly", "busy", "Keep the long hours.", root=root)
    assert why in str(caught.value)
    assert recipe_drafts.list_drafts(root=root) == []
    assert not (ProjectPaths(root).data_steps_dir / "busy.py").exists()
    assert not (ProjectPaths(root).data_steps_dir / "sort_rows.py").exists()
    # The call stays on record, marked as not taken, with the reason.
    from latris.ai.interactions import iter_interactions

    call = [c for c in iter_interactions(root=root) if c.prompt_name == "ProposeStep"][-1]
    assert call.adoption == "rejected" and why in (call.rejection_reason or "")
    assert [line for line in _status(root).splitlines() if line not in status.splitlines()
            and "ai/interactions" not in line] == []  # nothing else was left behind


def test_inputs_the_person_fixed_are_kept_and_refused_when_the_model_changes_them(root: Path) -> None:
    _answer(function="busy", code=CODE, inputs=["table=roster"])
    with pytest.raises(ValueError, match="no dataset or step 'nowhere'"):  # refused before any call
        step_proposals.propose_step("weekly", "busy", "x", inputs={"table": "nowhere"}, root=root)
    recipe_edit.add_step("weekly", "long", run=None, template="sort_rows", inputs={"table": "roster"},
                         params={"by": ["hours"]}, root=root)
    with pytest.raises(ValueError, match="changed input 'table'"):
        step_proposals.propose_step("weekly", "busy", "x", inputs={"table": "long"}, root=root)


def test_a_proposal_never_writes_over_a_file_and_discard_keeps_an_edited_one(root: Path) -> None:
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "busy.py").write_text("# someone's own file\n", encoding="utf-8")
    _answer(function="busy", code=CODE, inputs=["table=roster"])
    draft = step_proposals.propose_step("weekly", "busy", "x", root=root).draft
    assert draft.step.run == "steps/busy_2.py:busy"
    assert (steps / "busy.py").read_text(encoding="utf-8") == "# someone's own file\n"
    (steps / "busy_2.py").write_text(CODE + "\n# edited\n", encoding="utf-8")
    recipe_drafts.discard_step(draft.id, root=root)
    assert (steps / "busy_2.py").exists()  # edited since it was written: it is the person's now
    draft = step_proposals.propose_step("weekly", "busy", "x", root=root).draft
    assert draft.step.run == "steps/busy_3.py:busy"
    recipe_drafts.discard_step(draft.id, root=root)
    assert not (steps / "busy_3.py").exists()  # as it was written: it goes with the draft


def test_a_draft_nothing_has_tried_cant_be_kept_and_says_how_to_try_it(root: Path) -> None:
    _answer(function="busy", code=CODE, inputs=["table=roster"], settings=["above=45"])
    draft = step_proposals.propose_step("weekly", "busy", "x", root=root).draft
    with pytest.raises(ValueError, match="hasn't been tried") as caught:
        recipe_drafts.keep_step(draft.id, root=root)
    assert f"latris data step try {draft.id})" in str(caught.value)


def test_a_proposed_draft_is_tried_in_place_and_kept_as_the_ai_s(root: Path) -> None:
    """#456: trying the AI's draft runs that draft, so the step kept is ai-proposed with the call's source_id."""
    _answer(function="busy", code=CODE, inputs=["table=roster"], settings=["above=45"], key=["id"])
    proposed = step_proposals.propose_step("weekly", "busy", "Keep the long hours.", root=root)
    draft = proposed.draft
    tried = recipe_drafts.try_draft(draft.id, root=root)  # a person tries it (ai=False)
    assert tried.draft.id == draft.id and tried.draft.run is not None and tried.draft.run.succeeded
    assert tried.draft.run.rows == 2 and tried.view is not None
    assert tried.draft.step == draft.step  # origin, source_id and the rest as the AI wrote them
    assert tried.draft.copied == draft.copied and tried.draft.written == draft.written
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [draft.id]  # one draft throughout
    assert recipes.list_runs(root=root) == []  # a try records nothing
    _, step, sha = recipe_drafts.keep_step(draft.id, root=root)
    assert step.origin == "ai-proposed" and step.source_id == proposed.interaction_id
    kept = recipe_edit._step(recipes.get_recipe("weekly", root), "busy")
    assert kept.origin == "ai-proposed" and kept.source_id == proposed.interaction_id
    message = git.run_git(["log", "-1", "--format=%B", sha], cwd=root).stdout
    assert "Provenance: ai-proposed" in message
    assert recipe_drafts.list_drafts(root=root) == []
    committed = git.run_git(["ls-files", "data/steps/busy.py"], cwd=root).stdout
    assert committed.strip() == "data/steps/busy.py"  # the AI's code is committed with the step


def test_a_template_draft_tried_in_place_keeps_its_copy_and_a_failed_try_can_be_tried_again(root: Path) -> None:
    _answer(template="sort_rows", settings=["by=[nowhere]"], inputs=["table=roster"])
    draft = step_proposals.propose_step("weekly", "sorted", "Sort it.", root=root).draft
    tried = recipe_drafts.try_draft(draft.id[:10], root=root)  # by a prefix of its ID, as keep and discard take
    assert tried.draft.id == draft.id and not tried.draft.run.succeeded  # no column 'nowhere': the run says why
    assert (ProjectPaths(root).data_steps_dir / "sort_rows.py").is_file()  # a failed try leaves the draft whole
    with pytest.raises(ValueError, match="failed when it was tried"):
        recipe_drafts.keep_step(draft.id, root=root)
    again = recipe_drafts.try_draft(draft.id, root=root)
    assert again.draft.id == draft.id and [d.id for d in recipe_drafts.list_drafts(root=root)] == [draft.id]


def test_a_draft_tried_by_an_agent_is_ai_proposed_and_one_whose_basis_changed_is_discarded(root: Path) -> None:
    recipe_edit.add_step("weekly", "long", template="sort_rows", inputs={"table": "roster"},
                         params={"by": ["hours"]}, root=root)
    person = recipe_drafts.try_step("weekly", "long", replace="long", params={"by": ["team"]}, root=root).draft
    assert person.step.origin != "ai-proposed"
    by_agent = recipe_drafts.try_draft(person.id, ai=True, root=root).draft
    assert by_agent.id == person.id and by_agent.step.origin == "ai-proposed"
    # The recipe changes: the draft no longer stands, and trying it discards it.
    recipe_edit.add_step("weekly", "other", template="sort_rows", inputs={"table": "roster"},
                         params={"by": ["id"]}, root=root)
    with pytest.raises(ValueError, match="has changed since, so it is discarded"):
        recipe_drafts.try_draft(person.id, root=root)
    assert recipe_drafts.list_drafts(root=root) == []


def test_trying_a_draft_refuses_what_isn_t_a_draft_and_a_combined_draft(root: Path) -> None:
    with pytest.raises(ValueError, match="isn't a draft's ID"):
        recipe_drafts.try_draft("weekly", root=root)
    from latris.operations.errors import NotFoundError

    with pytest.raises(NotFoundError, match="no draft step"):
        recipe_drafts.try_draft("draft_01J0000000000000000000NONE", root=root)
    for name in ("first", "second"):
        recipe_edit.add_step("weekly", name, template="sort_rows",
                             inputs={"table": "roster" if name == "first" else "first"},
                             params={"by": ["hours"]}, root=root)
    _answer(template="sort_rows", settings=["by=[hours]"], inputs=["table=roster"])
    combined = step_proposals.propose_step("weekly", "second", None, combine=["first", "second"], root=root).draft
    with pytest.raises(ValueError, match="latris data step combine weekly first second --run"):
        recipe_drafts.try_draft(combined.id, root=root)


def test_a_taken_name_is_refused_before_any_call(root: Path) -> None:
    recipe_edit.add_step("weekly", "long", template="sort_rows", inputs={"table": "roster"},
                         params={"by": ["hours"]}, root=root)
    with pytest.raises(ValueError, match="already has step 'long'"):
        step_proposals.propose_step("weekly", "long", "x", root=root)  # no answer registered: no call made


def test_the_model_is_shown_the_contract_the_templates_and_the_columns(root: Path) -> None:
    pack = build_context("ProposeStep", {"recipe": "weekly", "name": "busy", "description": "Keep long hours.",
                                         "inputs": {"table": "roster"}}, ProjectPaths(root))
    assert "keyword-only" in pack.user and "Keep long hours." in pack.user
    assert "- sort_rows:" in pack.user  # the templates, by name
    assert "dataset roster: 3 rows; columns: id (int64), team (string), hours (int64)" in pack.user
    assert "- table = roster" in pack.user
    assert pack.target_ids == [recipes.get_recipe("weekly", root).id]
