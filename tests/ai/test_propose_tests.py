"""ProposeTests: the prompt that proposes tests of one model type (docs/engineering/MODEL_TESTING.md →
"An AI may propose and run tests. A person confirms them").

What is held here: the prompt is given the model and the kinds of test, never a result; applying its
proposal writes each test as `latris test add` does, AI-proposed and unconfirmed, and runs nothing; a test
Latris refuses is skipped and reported, and the rest are written."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.ai import prompts
from latris.ai import proposals as p
from latris.ai.adapters.base import ChatResult
from latris.ai.adapters.mock_adapter import MockAdapter
from latris.ai.context import build_context
from latris.ai.render import render
from latris.cli.app import app
from latris.operations import ai_calls, model_tests
from latris.operations import equation_model as eq
from latris.operations import nodes as node_ops
from latris.operations import references as ref_ops
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.operations.specs.test import TestAddInput as AddInput
from latris.repo.layout import ProjectPaths

MT = "equation_model"
runner = CliRunner()


@pytest.fixture(autouse=True)
def _mock_mode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    yield
    MockAdapter.reset_shared()


def _channel(base: Path) -> Path:
    """A channel: discharge = velocity × width × depth (0.9 × 8 × 1.5 = 10.8 m³/s)."""
    root = base / "channel"
    init_project(root, statement="How much water can this channel carry?")
    update_selected_models([MT], root=root)
    for label in ("Depth", "Width", "Velocity", "Flow area", "Discharge"):
        node_ops.add_node(label, root=root)
    eq.set_value("Depth", 1.5, "m", role="input", valid_min=0.2, valid_max=3, root=root)
    eq.set_value("Width", 8, "m", role="input", root=root)
    eq.set_value("Velocity", 0.9, "m/s", role="parameter", root=root)
    eq.set_formula("Flow area", "width * depth", "m**2", role="computed", root=root)
    eq.set_formula("Discharge", "velocity * flow_area", "m**3/s", role="output", root=root)
    return root


@pytest.fixture
def project(built_once, monkeypatch) -> Path:
    root = built_once(_channel)
    monkeypatch.chdir(root)
    return root


DEEPER = {"kind": "direction", "observe": "Discharge", "change": ["Depth=+20%"], "expect": "increases",
          "rationale": "A deeper channel carries more water."}
DRY = {"kind": "extreme-condition", "statement": "A dry channel carries nothing", "observe": "Discharge",
       "set_to": ["Depth=0"], "equals": 0, "rationale": "No water, no flow."}
NO_SUCH_FACTOR = {"kind": "direction", "observe": "Sediment load", "change": ["Depth=+20%"], "expect": "increases",
                  "rationale": "Deeper water moves more sediment."}
NO_SUCH_KIND_HERE = {"kind": "implied-independence", "observe": "Discharge", "independent_of": "Width",
                     "dataset": "gauge", "rationale": "The structure says so."}


def _answer(*tests: dict, model_type: str = MT) -> None:
    """What the mocked model answers: these tests."""
    MockAdapter.shared().register_default(
        response_cls=p.TestsProposal,
        result=ChatResult(parsed=p.TestsProposal(model_type=model_type, proposals=list(tests)), raw="(mock)",
                          model_id="mock-model"))


# ── the prompt ───────────────────────────────────────────────────────


def test_the_prompt_is_in_the_library_scoped_to_one_model_type() -> None:
    spec = prompts.get("ProposeTests")
    assert (spec.mode, spec.response_model, spec.scope.value) == ("mutating", p.TestsProposal, "model")
    assert set(spec.inputs.model_fields) == {"model_type", "focus"}
    with pytest.raises(ValueError, match="nope"):
        spec.inputs(model_type="nope")
    assert "{" not in spec.template  # the instructions are the system prompt, whole: nothing is filled in


def test_it_is_listed_with_the_other_prompts(project: Path) -> None:
    listed = runner.invoke(app, ["ai", "prompts", "list"])
    assert listed.exit_code == 0 and "ProposeTests" in listed.output


def test_a_proposed_test_takes_the_fields_of_test_add_and_can_not_drift_from_them() -> None:
    """A proposed test is `test add`'s input: a field added there is one a proposal can give. What the model
    is shown leaves out the fields of a step's test and the model type (the proposal names it once)."""
    assert issubclass(p.ProposedTest, AddInput)
    shown = p.TestsProposal.model_json_schema()["$defs"]["ProposedTest"]
    assert set(shown["properties"]) == set(AddInput.model_fields) - {"step", "inputs", "dates", "statistic",
                                                                     "model_type"}
    assert shown["additionalProperties"] is False
    assert all("cli" not in said for said in shown["properties"].values())
    with pytest.raises(ValueError, match="made_up"):
        p.ProposedTest(kind="direction", made_up=1)


def test_the_context_gives_the_model_the_kinds_and_the_tests_written(project: Path) -> None:
    written = model_tests.add_test("magnitude", "Discharge is plausible", observe={"target": "Discharge"},
                                   minimum=5, maximum=20, rationale="Gauged channels carry 5 to 20.",
                                   root=project)[0]
    pack = build_context("ProposeTests", {"focus": "what happens in a drought"}, ProjectPaths(project))
    assert prompts.get("ProposeTests").template in pack.system
    user = pack.user
    assert f"Model type: {MT}" in user and f"Give `model_type` as {MT}." in user  # the project's own type
    for label in ("Depth", "Width", "Velocity", "Flow area", "Discharge"):
        assert f'"{label}"' in user
    # What a test can read and change, as the model type has them: an input's value is part of the model.
    reads = user.split("## What a test can read")[1].split("## What a test can change")[0]
    changes = user.split("## What a test can change")[1].split("## Assumptions")[0]
    assert '"Discharge"; units: m**3/s' in reads and '"Depth"' not in reads
    assert '"Depth"; units: m; set to 1.5; valid from 0.2 to 3' in changes
    # The kinds this model type can have, each with what it needs; not the ones it can't, or nobody writes.
    kinds = user.split("## Kinds of test this model type can have")[1].split("## What each option holds")[0]
    assert "- direction: Changing an input moves an output up, down, or not at all. Needs: observe, expect, " \
           "one of change / set_to / do." in kinds
    for absent in ("implied-independence", "refutation", "units:", "library-check"):
        assert f"- {absent}" not in kinds
    assert "- expect: direction: increases, decreases or unchanged." in user
    assert f"- magnitude: {written.statement}" in user
    assert "# What the person asked for\nwhat happens in a drought" in user


def test_a_kind_is_offered_only_when_the_project_has_what_it_names(project: Path) -> None:
    """No reference to cite, no dataset, one model type: the kinds that need one are left out."""
    def kinds() -> str:
        user = build_context("ProposeTests", {}, ProjectPaths(project)).user
        return user.split("## Kinds of test this model type can have")[1].split("## What each option holds")[0]

    before = kinds()
    assert "- published-value" not in before and "- held-out-fit" not in before and "- agreement" not in before
    ref_ops.add_reference(bibkey="chow1959", title="Open-channel hydraulics", authors=["Chow, V. T."], year=1959,
                          root=project)
    after = kinds()
    assert "- published-value" in after and "- held-out-fit" not in after
    assert "- chow1959: Open-channel hydraulics" in build_context("ProposeTests", {}, ProjectPaths(project)).user


def test_the_context_never_shows_a_result(project: Path) -> None:
    """An expectation set after seeing the result proves little: no output's value, no run of a test, and not
    where a test stands."""
    failing = model_tests.add_test("magnitude", "Discharge is tiny", observe={"target": "Discharge"}, maximum=1,
                                   rationale="A made-up bound the model breaks.", root=project)[0]
    model_tests.run_tests(root=project)
    assert model_tests.standing(failing.id, root=project).state == "failed"
    pack = build_context("ProposeTests", {}, ProjectPaths(project))
    assert "10.8" not in pack.system + pack.user  # the discharge the model gives, and the run measured
    for word in ("failed", "passed", "not run"):
        assert word not in pack.user
    assert "- magnitude: Discharge is tiny" in pack.user  # the test is named, so it isn't proposed again


def test_a_project_with_no_model_type_is_told_to_select_one(tmp_path: Path, git_identity) -> None:
    root = tmp_path / "bare"
    init_project(root, statement="What bears on what?")
    with pytest.raises(ValueError, match="proposes tests of one model type"):
        build_context("ProposeTests", {}, ProjectPaths(root))


def test_earlier_proposals_are_replayed_as_a_person_left_them(project: Path) -> None:
    _answer(DEEPER)
    called = ai_calls.call("ProposeTests", {}, root=project)
    ai_calls.reject(called.interaction_id, rationale="wrong-scope", root=project)
    user = build_context("ProposeTests", {}, ProjectPaths(project)).user
    assert "[REJECTED BY HUMAN]" in user and "wrong-scope" in user


# ── the round trip ───────────────────────────────────────────────────


def test_call_then_apply_writes_the_tests_ai_proposed_unconfirmed_and_runs_nothing(project: Path) -> None:
    _answer(DEEPER, DRY)
    called = runner.invoke(app, ["--json", "ai", "call", "run", "ProposeTests"])
    assert called.exit_code == 0, called.output
    call = json.loads(called.output)["result"]
    assert call["adoption"] == "pending" and call["applied_ids"] == []
    assert model_tests.standings(root=project) == []  # nothing is written until a person applies it
    assert "[0] direction:" in call["rendered"] and "[1] extreme-condition: A dry channel carries nothing" in \
        call["rendered"]

    applied = runner.invoke(app, ["--json", "ai", "apply", call["interaction_id"]])
    assert applied.exit_code == 0, applied.output
    out = json.loads(applied.output)["result"]
    assert len(out["applied_ids"]) == 2 and out["skipped"] == []

    listed = json.loads(runner.invoke(app, ["--json", "test", "list"]).output)["result"]
    tests = {t["id"]: t for t in listed["tests"]}
    assert set(tests) == set(out["applied_ids"])
    for t in tests.values():
        assert t["confirmed"] == "never" and t["checked"] is None  # it waits for a person
        assert (t["origin"], t["source_id"], t["agent"]) == ("ai-proposed", call["interaction_id"], "mock-model")
        assert (t["state"], t["runs"], t["last_run"]) == ("not-run", 0, None)  # nothing was run
        assert t["model_type"] == MT
    assert {t["statement"] for t in tests.values()} == {"With Depth +20%: Discharge increases",
                                                        "A dry channel carries nothing"}
    assert model_tests.runs(ProjectPaths(project)) == []


def test_a_test_latris_refuses_is_reported_and_skipped_and_the_rest_are_written(project: Path) -> None:
    _answer(NO_SUCH_FACTOR, DEEPER, NO_SUCH_KIND_HERE, {**DRY, "rationale": None},
            {**DEEPER, "step": "clean/fill"})
    out = ai_calls.call("ProposeTests", {}, apply=True, root=project)
    assert out.adoption == "approved" and len(out.applied_ids) == 1
    written = model_tests.load(ProjectPaths(project)).tests
    assert [t.id for t in written] == out.applied_ids and written[0].kind == "direction"
    why = {s["statement"]: s["why"] for s in out.skipped}
    assert list(why) == ["direction test of Sediment load", "implied-independence test of Discharge",
                         "A dry channel carries nothing", "direction test of Discharge"]
    assert "Sediment load" in why["direction test of Sediment load"]  # a factor that isn't there
    assert "equation_model" in why["implied-independence test of Discharge"]  # a kind the type can't have
    assert "needs a rationale" in why["A dry channel carries nothing"]
    assert "test of a step" in why["direction test of Discharge"]


def test_the_command_line_says_what_was_skipped_and_why(project: Path) -> None:
    _answer(NO_SUCH_FACTOR, DEEPER)
    result = runner.invoke(app, ["ai", "call", "run", "ProposeTests", "--apply"])
    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    assert "Skipped, not written: - direction test of Sediment load:" in flat and "applied: test_" in flat
    # `ai apply` says the same, a line each.
    _answer(NO_SUCH_FACTOR)
    waiting = ai_calls.call("ProposeTests", {}, root=project)
    applied = runner.invoke(app, ["ai", "apply", waiting.interaction_id])
    assert applied.exit_code == 0, applied.output
    assert "skipped: direction test of Sediment load:" in " ".join(applied.output.split())


def test_the_route_answers_as_the_command_does(project: Path) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    _answer(NO_SUCH_FACTOR, DEEPER)
    client = TestClient(create_app(project_root=project))
    call = client.post("/api/ai/call", json={"prompt_name": "ProposeTests", "inputs": {"model_type": MT}})
    assert call.status_code == 200, call.text
    applied = client.post(f"/api/ai/apply/{call.json()['result']['interaction_id']}", json={})
    assert applied.status_code == 200, applied.text
    body = applied.json()["result"]
    assert len(body["applied_ids"]) == 1
    assert [s["statement"] for s in body["skipped"]] == ["direction test of Sediment load"]
    assert [t["confirmed"] for t in client.get("/api/tests").json()["tests"]] == ["never"]


def test_a_person_chooses_which_tests_to_write(project: Path) -> None:
    _answer(DEEPER, DRY)
    called = ai_calls.call("ProposeTests", {}, root=project)
    applied, skipped, _ = ai_calls.apply_reporting(called.interaction_id, approved_indices=[1], root=project)
    assert skipped == [] and len(applied) == 1
    assert [t.statement for t in model_tests.load(ProjectPaths(project)).tests] == ["A dry channel carries nothing"]


def test_the_tests_are_of_the_model_type_the_proposal_names_or_none(project: Path) -> None:
    """An answer that names a model type the project doesn't use writes nothing, and says why for each."""
    _answer(DEEPER, model_type="sd")
    out = ai_calls.call("ProposeTests", {}, apply=True, root=project)
    assert out.applied_ids == [] and len(out.skipped) == 1
    assert model_tests.standings(root=project) == []


def test_a_cited_source_that_is_not_in_the_library_writes_no_test(project: Path) -> None:
    """Never a fabricated citation: a test whose source isn't a reference of the project is skipped whole."""
    _answer({"kind": "published-value", "observe": "Discharge", "equals": 10.8, "tolerance": "5%",
             "source": "madeup2020", "rationale": "The handbook's worked example."})
    out = ai_calls.call("ProposeTests", {}, apply=True, root=project)
    assert out.applied_ids == [] and "madeup2020" in out.skipped[0]["why"]
    assert model_tests.standings(root=project) == []


# ── how a person reads it ────────────────────────────────────────────


def test_the_proposal_reads_as_numbered_tests_with_what_each_was_given() -> None:
    text = render("ProposeTests", p.TestsProposal(model_type=MT, proposals=[DEEPER, DRY]))
    assert text.splitlines()[0] == (f"Proposed tests of {MT} (each waits for a person to confirm it; nothing is "
                                    "run):")
    assert "  [0] direction: direction test of Discharge" in text
    assert "      change: Depth=+20%" in text and "      expect: increases" in text
    assert "      Rationale: A deeper channel carries more water." in text
    assert "  [1] extreme-condition: A dry channel carries nothing" in text and "      equals: 0.0" in text
    assert render("ProposeTests", p.TestsProposal(model_type=MT)) == "(no tests proposed)"


def test_the_placeholder_answer_of_mock_mode_is_skipped_with_why(project: Path) -> None:
    """With LATRIS_AI_MOCK=1 and nothing registered (the app in development), the placeholder answers; applying
    it writes nothing and says so."""
    from latris.ai.adapters.mock_fixtures import register_gui_defaults

    register_gui_defaults()
    out = ai_calls.call("ProposeTests", {}, apply=True, root=project)
    assert out.applied_ids == [] and [s["statement"] for s in out.skipped] == [
        "(mock) The output rises when the input does."]
