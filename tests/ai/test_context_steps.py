"""The AI's provenance prompts pointed at a step of a recipe (#488).

A step is a provenance target, so `FillProvenanceField`, `GenerateAssumptions`, `RaiseQuestions` and
`SuggestDecisions` take one, and are given what a reader of the step knows: its definition, and the counts
of what its newest run changed. Never a value of the data, and never its code.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from latris.ai import proposals as proposal_module
from latris.ai.adapters.base import ChatResult
from latris.ai.adapters.mock_adapter import MockAdapter
from latris.ai.context import build_context
from latris.operations import ai_calls, recipes
from latris.operations import nodes as node_ops
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import AssumptionLog, DecisionLog, QuestionLog

STEPS = '''
"""Steps for the counts table. Plain functions: nothing here knows about Latris."""


def capped(table, *, most):
    """Counts above ``most`` are recording errors: bring each down to ``most``.

    The sensor saturates, so a larger count says nothing more than "full".
    """
    table.loc[table["count"] > most, "count"] = most
    return table[table["site"] != "SECRETSITE"]


def undocumented(table):
    return table
'''

# 4 rows: two counts above the cap of 50 (so two cells change), and one site the step drops.
ROWS = pd.DataFrame({
    "id": [1, 2, 3, 4],
    "site": ["north", "south", "SECRETSITE", "east"],
    "count": [10, 73519, 20, 88],
})


def _base(base: Path) -> tuple[Path, str, str]:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How many birds use each site?")
    csv = base / "counts.csv"
    ROWS.to_csv(csv, index=False)
    datasets.add_dataset(csv, name="counts", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "counts.py").write_text(STEPS, encoding="utf-8")
    recipe, _ = recipes.create_recipe(
        "tidy", datasets={"counts": "counts"}, outputs=["capped", "plain"], root=root,
        steps=[
            {"name": "capped", "run": "steps/counts.py:capped", "inputs": {"table": "counts"},
             "params": {"most": 50}, "key": ["id"], "checks": [{"check": "columns-present", "params": {"columns": ["id"]}}]},
            {"name": "plain", "run": "steps/counts.py:undocumented", "inputs": {"table": "capped"}},
        ],
    )
    outcome, _ = recipes.run("tidy", root=root)
    assert outcome.succeeded, [r.error for r in outcome.runs]
    by_name = {s.name: s.id for s in recipe.steps}
    return root, by_name["capped"], by_name["plain"]


@pytest.fixture
def project(built_once, monkeypatch: pytest.MonkeyPatch) -> tuple[ProjectPaths, str, str]:
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    root, capped, plain = built_once(_base)
    yield ProjectPaths(root), capped, plain
    MockAdapter.reset_shared()


def _holds_the_definition(user: str, step_id: str) -> None:
    assert "# Target step (a step of a data recipe)" in user
    assert f"- id: {step_id}\n- name: tidy/capped\n- function: steps/counts.py:capped" in user
    assert "- where its code came from: the project's own code, from no template" in user
    assert "- written by: human-direct" in user
    assert "- a person has checked it: no" in user
    assert "- the recipe keeps its result as an output: yes" in user
    assert "- key (the columns that identify a row of its output): id" in user
    # the whole docstring, not its first line alone
    assert "Counts above ``most`` are recording errors" in user and "The sensor saturates" in user
    assert "## What it reads (argument: where it comes from)\n- table: counts (dataset)" in user
    assert "## Settings\n- most = 50" in user
    assert "## Checks held on every run's output\n- columns-present: columns = ['id']" in user


def _holds_what_the_run_changed(user: str) -> None:
    # Worked out from ROWS: 4 rows in, the SECRETSITE row dropped, counts 73519 and 88 capped.
    assert "## What its newest run changed" in user
    assert "- output: 3 rows; columns: id (int64), site (string), count (int64)" in user
    assert "- compared with table, rows matched by id" in user
    assert "- rows: 4 before, 3 after; 3 matched, 0 added, 1 removed" in user
    assert "- cells changed: 2 of 6 compared (count: 2)" in user


def _holds_no_data_and_no_code(user: str) -> None:
    assert "SECRETSITE" not in user and "73519" not in user and "north" not in user  # no value of a cell
    assert "table.loc" not in user and "def capped" not in user  # nor the step's code
    assert "The step's code and the values of its data are not shown." in user


# ── FillProvenanceField ──────────────────────────────────────────────────────


def test_fill_field_takes_a_step_and_its_prompt_holds_the_steps_definition(project) -> None:
    paths, capped, _ = project
    inputs = {"target_kind": "step", "target_id": capped, "field_path": "rationale", "current_value": "caps"}
    # Rendered as a call renders it, under LATRIS_AI_MOCK=1: nothing is sent and nothing written.
    called = ai_calls.call("FillProvenanceField", inputs, dry_run=True, root=paths.root)
    user = json.loads(called.rendered)["user"]
    _holds_the_definition(user, capped)
    _holds_what_the_run_changed(user)
    _holds_no_data_and_no_code(user)
    assert "Current value: 'caps'" in user
    assert "# Field to fill\nrationale" in user
    assert "why this step is in the recipe" in user  # the step's own guidance, not an assumption's
    pack = build_context("FillProvenanceField", inputs, paths)
    assert pack.user == user and pack.target_ids == [capped] and pack.related_attributes == ["rationale"]


def test_fill_field_runs_for_a_step_and_answers_with_a_value(project) -> None:
    from latris.ai.adapters.mock_fixtures import register_gui_defaults

    paths, capped, _ = project
    register_gui_defaults()  # the canned answers a server gives under LATRIS_AI_MOCK=1
    called = ai_calls.call(
        "FillProvenanceField", {"target_kind": "step", "target_id": capped, "field_path": "rationale"}, root=paths.root)
    assert called.proposal is not None and called.proposal["value"]


def test_a_step_is_named_by_its_id_or_as_recipe_and_step(project) -> None:
    paths, capped, _ = project
    by_id = build_context("FillProvenanceField", {"target_kind": "step", "target_id": capped, "field_path": "x"}, paths)
    by_name = build_context(
        "FillProvenanceField", {"target_kind": "step", "target_id": "tidy/capped", "field_path": "x"}, paths)
    assert by_name.user == by_id.user and by_name.target_ids == [capped]  # the ID is what is recorded


def test_fill_field_on_a_step_that_is_gone_or_is_no_step_adds_no_target_block(project) -> None:
    paths, _, _ = project
    node, _ = node_ops.add_node("Birds", kind="variable", root=paths.root)
    for target in ("step_01JZZZZZZZZZZZZZZZZZZZZZZZ", node.id, ""):
        pack = build_context("FillProvenanceField", {"target_kind": "step", "target_id": target, "field_path": "x"}, paths)
        assert "# Target" not in pack.user
        assert "# Field to fill\nx" in pack.user


def test_a_step_with_no_docstring_settings_or_checks_says_so(project) -> None:
    paths, _, plain = project
    user = build_context("RaiseQuestions", {"target_id": plain}, paths).user
    assert "- name: tidy/plain" in user
    assert "## Its function's docstring\n_(none)_" in user
    assert "## What it reads (argument: where it comes from)\n- table: capped (another step)" in user
    assert "## Settings\n_(none)_" in user and "## Checks held on every run's output\n_(none)_" in user
    assert "- key (" not in user
    # No key, so its run isn't called a change: the input beside the output, as counts.
    assert "- not compared with what it reads: " in user
    assert "- it read table (capped): 3 rows; columns: id (int64), site (string), count (int64)" in user


def test_a_step_that_never_ran_is_described_without_a_run(project) -> None:
    paths, _, _ = project
    recipe, _ = recipes.create_recipe(
        "fresh", datasets={"counts": "counts"}, outputs=["first"], root=paths.root,
        steps=[{"name": "first", "run": "steps/counts.py:capped", "inputs": {"table": "counts"}, "params": {"most": 9}}],
    )
    user = build_context("GenerateAssumptions", {"target_id": recipe.steps[0].id}, paths).user
    assert "- name: fresh/first" in user and "## Settings\n- most = 9" in user
    assert "## What its newest run changed\n_(nothing to show: " in user
    assert "- output:" not in user


# ── The proposing prompts ────────────────────────────────────────────────────


def _proposed(response_cls: type, parsed: object) -> None:
    MockAdapter.shared().register_default(
        response_cls=response_cls, result=ChatResult(parsed=parsed, raw="(test)", model_id="mock"))


def _called_and_applied(prompt: str, paths: ProjectPaths, step_id: str) -> str:
    """Call *prompt* about the step and apply what it proposed; the prompt as it was rendered."""
    rendered = json.loads(ai_calls.call(prompt, {"target_id": step_id}, dry_run=True, root=paths.root).rendered)["user"]
    _holds_the_definition(rendered, step_id)
    _holds_what_the_run_changed(rendered)
    _holds_no_data_and_no_code(rendered)
    assert f"Give `target_id` as the step's ID, {step_id}." in rendered
    assert "# Target element" not in rendered  # a step isn't described as a factor or a link
    assert "## Prior AI interactions on this step\n_(none)_" in rendered and "for context only" not in rendered
    called = ai_calls.call(prompt, {"target_id": step_id}, root=paths.root)
    assert called.proposal is not None and called.proposal["target_id"] == step_id
    applied, _ = ai_calls.apply_pending(called.interaction_id, root=paths.root)
    assert len(applied) == 1
    return rendered


def test_generate_assumptions_is_about_the_step(project) -> None:
    paths, capped, _ = project
    _proposed(proposal_module.AssumptionsProposal, proposal_module.AssumptionsProposal(
        target_id=capped,
        assumptions=[proposal_module.DraftAssumption(statement="The sensor saturates at 50.", rationale="Its docstring.")],
    ))
    rendered = _called_and_applied("GenerateAssumptions", paths, capped)
    assert "key assumptions this step makes about its data" in rendered
    assert "## Existing assumptions (avoid duplicates)" in rendered
    entries = load_model(AssumptionLog, paths.assumptions_yaml).entries
    assert [(e.statement, e.target_id) for e in entries] == [("The sensor saturates at 50.", capped)]


def test_suggest_decisions_is_about_the_step(project) -> None:
    paths, capped, _ = project
    _proposed(proposal_module.DecisionsProposal, proposal_module.DecisionsProposal(
        target_id=capped,
        decisions=[proposal_module.DecisionEntry(statement="Cap counts at 50.", rationale="Above it the sensor is full.")],
    ))
    rendered = _called_and_applied("SuggestDecisions", paths, capped)
    assert "key decisions embedded in this step" in rendered
    assert "## Existing assumptions" in rendered and "## Existing exclusions" in rendered
    entries = load_model(DecisionLog, paths.decisions_yaml).entries
    assert [(e.statement, e.target_id) for e in entries] == [("Cap counts at 50.", capped)]


def test_raise_questions_is_about_the_step(project) -> None:
    paths, capped, _ = project
    _proposed(proposal_module.QuestionsProposal, proposal_module.QuestionsProposal(
        target_id=capped, questions=[proposal_module.QuestionEntry(question="Why was one row removed?")],
    ))
    rendered = _called_and_applied("RaiseQuestions", paths, capped)
    assert "unresolved questions about this step" in rendered
    entries = load_model(QuestionLog, paths.questions_yaml).entries
    assert [(e.statement, e.target_id) for e in entries] == [("Why was one row removed?", capped)]


def test_a_factor_is_still_described_as_a_factor(project) -> None:
    paths, _, _ = project
    node, _ = node_ops.add_node("Birds", kind="variable", root=paths.root)
    for prompt in ("GenerateAssumptions", "SuggestDecisions", "RaiseQuestions"):
        pack = build_context(prompt, {"target_id": node.id}, paths)
        assert "# Target element\n- kind: node" in pack.user and "# Target step" not in pack.user
        assert pack.target_ids == [node.id]


def test_the_prompts_refuse_what_is_neither_a_factor_a_link_nor_a_step(project) -> None:
    paths, _, _ = project
    for prompt in ("GenerateAssumptions", "SuggestDecisions", "RaiseQuestions"):
        with pytest.raises(ValueError, match="not a factor or a link"):
            build_context(prompt, {"target_id": "dataset:counts"}, paths)


@pytest.mark.parametrize("prompt", ["GenerateAssumptions", "SuggestDecisions", "RaiseQuestions"])
def test_what_was_proposed_about_the_step_before_is_replayed_with_its_tag(project, prompt: str) -> None:
    from latris.ai import interactions as inter_ops

    paths, capped, plain = project
    for target, summary, adoption in ((capped, "The cap of 50 is arbitrary.", "rejected"),
                                      (capped, "The sensor saturates.", "approved"),
                                      (plain, "About the other step.", "rejected")):
        inter_ops.record_interaction(
            prompt_name=prompt, prompt_inputs={}, model_id="mock", response_summary=summary,
            target_ids=[target], adoption=adoption, root=paths.root,
        )
    user = build_context(prompt, {"target_id": capped}, paths).user
    block = user.split("## Prior AI interactions on this step\n")[1].split("\n# Task")[0]
    rejected, approved = (next(line for line in block.splitlines() if summary in line)
                          for summary in ("The cap of 50 is arbitrary.", "The sensor saturates."))
    assert "[REJECTED BY HUMAN]" in rejected and "[APPROVED BY HUMAN]" in approved
    assert "About the other step." not in user  # only this step's
    assert "don't propose again what a person rejected" in block
