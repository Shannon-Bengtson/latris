"""The test register: tests of a model, their runs, and the rules that keep the record defensible
(docs/engineering/MODEL_TESTING.md)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.exporters import markdown
from latris.operations import equation_model as eq
from latris.operations import maturity, model_tests, provenance, test_kinds
from latris.operations import nodes as node_ops
from latris.operations import provenance_view as pv
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema.model_tests import ModelTestRegister
from latris.schema.provenance import Question

MT = "equation_model"


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch) -> Path:
    """A channel: discharge = velocity × width × depth (0.9 × 8 × 1.5 = 10.8 m³/s)."""
    root = tmp_path / "channel"
    init_project(root, statement="How much water can this channel carry?")
    update_selected_models([MT], root=root)
    for label in ("Depth", "Width", "Velocity", "Flow area", "Discharge"):
        node_ops.add_node(label, root=root)
    eq.set_value("Depth", 1.5, "m", role="input", valid_min=0.2, valid_max=3, root=root)
    eq.set_value("Width", 8, "m", role="input", root=root)
    eq.set_value("Velocity", 0.9, "m/s", role="parameter", root=root)
    eq.set_formula("Flow area", "width * depth", "m**2", role="computed", root=root)
    eq.set_formula("Discharge", "velocity * flow_area", "m**3/s", role="output", root=root)
    monkeypatch.chdir(root)
    return root


def _deeper(root: Path, expect: str = "increases"):
    return model_tests.add_test(
        "direction", observe={"target": "Discharge"}, changes=[{"target": "Depth", "by": "+20%"}],
        expect=expect, rationale="A deeper channel carries more water.", root=root)[0]


def _bounded(root: Path, lo: float | None = 5, hi: float | None = 20):
    return model_tests.add_test(
        "magnitude", "Discharge is plausible for a channel this size", observe={"target": "Discharge"},
        minimum=lo, maximum=hi, rationale="Gauged channels of this size carry 5 to 20 cubic metres a second.",
        root=root)[0]


def _state(test, root: Path) -> str:
    return model_tests.standing(test.id, root=root).state


# ── the register ─────────────────────────────────────────────────────


def test_a_project_with_no_tests_says_so(project: Path) -> None:
    assert model_tests.standings(root=project) == []
    assert model_tests.summary([]) == "No tests recorded."
    assert not ProjectPaths(project).tests_yaml.exists()  # nothing is written until a test is
    assert model_tests.run_tests(root=project) == ([], None)


def test_a_test_is_stored_by_id_with_the_provenance_block_and_round_trips(project: Path) -> None:
    test = _deeper(project)
    depth = next(e for e in node_ops.list_nodes(root=project) if e.label == "Depth")
    assert test.setup.changes[0].target_id == depth.id and test.setup.changes[0].by == "+20%"
    assert (test.origin, test.checked, test.author.name) == ("human-direct", None, "Test Runner")
    assert test.statement == "With Depth +20%: Discharge increases"  # written for the person when left out
    stored = load_model(ModelTestRegister, ProjectPaths(project).tests_yaml)
    assert stored.tests == [test]
    s = model_tests.standing(test.id, root=project)
    assert (s.state, s.runs, s.setup, s.criterion) == ("not-run", 0, "Depth +20%", "Discharge increases")


def test_a_test_is_found_by_the_start_of_its_id(project: Path) -> None:
    test = _deeper(project)
    assert model_tests.standing(test.id[:-6], root=project).test.id == test.id
    with pytest.raises(LookupError, match="no test's ID starts with"):
        model_tests.standing("test_ZZZZ", root=project)


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"kind": "direction", "observe": {"target": "Discharge"}, "expect": "increases"}, "changes at least one input"),
    ({"kind": "direction", "observe": {"target": "Discharge"}, "changes": [{"target": "Depth", "by": "+20%"}]},
     "what the output should do"),
    ({"kind": "magnitude", "observe": {"target": "Discharge"}}, "give a lower bound, an upper bound or both"),
    ({"kind": "magnitude", "observe": {"target": "Discharge"}, "minimum": 9, "maximum": 3}, "above the upper bound"),
    ({"kind": "magnitude", "observe": {"target": "Depth"}, "minimum": 0}, "can't be read by a test"),
    ({"kind": "direction", "observe": {"target": "Discharge"}, "expect": "increases",
      "changes": [{"target": "Discharge", "by": "+20%"}]}, "can't be changed by a test"),
    ({"kind": "direction", "observe": {"target": "Discharge"}, "expect": "increases",
      "changes": [{"target": "Depth", "by": "20%"}]}, "starts with \\+ or -"),
    ({"kind": "direction", "observe": {"target": "Discharge", "state": "high"}, "expect": "increases",
      "changes": [{"target": "Depth", "by": "+20%"}]}, "it has no states"),
    ({"kind": "smoke", "observe": {"target": "Discharge"}}, "unknown kind of test"),
])
def test_a_test_that_cannot_run_as_written_is_refused_in_plain_words(project: Path, kwargs, message) -> None:
    kind = kwargs.pop("kind")
    with pytest.raises(ValueError, match=message):
        model_tests.add_test(kind, rationale="Because.", root=project, **kwargs)
    assert model_tests.standings(root=project) == []


def test_a_test_needs_a_rationale(project: Path) -> None:
    with pytest.raises(ValueError, match="needs a rationale"):
        model_tests.add_test("magnitude", observe={"target": "Discharge"}, minimum=0, root=project)


def test_a_model_type_with_no_forward_calculation_has_no_behaviour_tests(project: Path) -> None:
    with pytest.raises(ValueError, match="dag has no behaviour tests"):
        model_tests.add_test("magnitude", observe={"target": "Discharge"}, minimum=0, rationale="x",
                             model_type="dag", root=project)
    assert test_kinds.kind("direction").unable(MT) is None


def test_every_kind_sits_in_a_step_of_the_test_stage() -> None:
    from latris.schema.workflow import step_ids

    kinds = test_kinds.kinds()
    assert {k.name for k in kinds} >= {"direction", "magnitude"}
    assert {k.step for k in kinds} <= set(step_ids("test"))


# ── running ──────────────────────────────────────────────────────────


def test_a_run_records_the_outcome_what_was_read_and_the_model_it_ran_on(project: Path) -> None:
    deeper, bounded = _deeper(project), _bounded(project)
    found, sha = model_tests.run_tests(root=project)
    assert sha and [s.state for s in found] == ["passed", "passed"]
    run = found[0].run
    assert (run.baseline, run.measured, run.units) == (pytest.approx(10.8), pytest.approx(12.96), "m**3/s")
    assert "rose from 10.8" in run.detail and run.commit and run.author.name == "Test Runner"
    assert found[1].run.detail.startswith("It is 10.8")
    assert model_tests.summary(model_tests.standings(root=project)) == "2 tests: 2 passed."
    assert [r.test_id for r in model_tests.runs(ProjectPaths(project))] == [deeper.id, bounded.id]


def test_a_test_reads_as_not_run_once_the_model_changes_and_runs_again(project: Path) -> None:
    bounded = _bounded(project)
    model_tests.run_tests(root=project)
    eq.set_value("Width", 30, "m", role="input", root=project)  # 0.9 × 30 × 1.5 = 40.5: outside the bounds now
    s = model_tests.standing(bounded.id, root=project)
    assert (s.state, s.stale) == ("not-run", True)
    assert model_tests.state_words(s) == "not run since the model or the test changed"
    found, _ = model_tests.run_tests(stale_only=True, root=project)
    assert [s.state for s in found] == ["failed"]
    assert "the test requires between 5 and 20" in found[0].run.detail
    assert model_tests.run_tests(stale_only=True, root=project) == ([], None)  # nothing is stale now


def test_a_test_whose_model_cannot_run_is_inconclusive_not_passed(project: Path) -> None:
    bounded = _bounded(project)
    node_ops.remove_node("Discharge", root=project)
    found, _ = model_tests.run_tests(root=project)
    assert found[0].state == "inconclusive" and "could not be run" in found[0].run.detail
    assert _state(bounded, project) == "inconclusive"


def test_a_direction_test_fails_when_the_output_moves_the_other_way(project: Path) -> None:
    wrong = _deeper(project, expect="decreases")
    flat = model_tests.add_test(
        "direction", observe={"target": "Flow area"}, changes=[{"target": "Velocity", "to": 2}], expect="unchanged",
        rationale="Area is geometry: speed doesn't enter it.", root=project)[0]
    found, _ = model_tests.run_tests(root=project)
    assert {s.test.id: s.state for s in found} == {wrong.id: "failed", flat.id: "passed"}
    assert "the test expects that it decreases" in model_tests.standing(wrong.id, root=project).run.detail


# ── failures stay on the record ──────────────────────────────────────


def test_a_failure_raises_a_question_that_is_answered_when_the_test_passes(project: Path) -> None:
    bounded = _bounded(project, lo=50, hi=None)
    model_tests.run_tests(root=project)
    asked = [q for q in provenance.load_entries(ProjectPaths(project), Question).entries if q.target_id == bounded.id]
    assert len(asked) == 1 and asked[0].origin == "computed" and asked[0].concerns == "test_outcome"
    assert asked[0].stands and "failed" in asked[0].statement
    model_tests.run_tests(root=project)  # failing again asks nothing new
    assert len(provenance.load_entries(ProjectPaths(project), Question).entries) == 1

    eq.set_value("Width", 60, "m", role="input", root=project)  # 0.9 × 60 × 1.5 = 81
    model_tests.run_tests(root=project)
    answered = provenance.load_entries(ProjectPaths(project), Question).entries[0]
    assert not answered.stands and answered.closed.outcome == "answered"
    assert len(model_tests.runs(ProjectPaths(project))) == 3  # the failures are kept


def test_a_person_accepts_a_failure_with_a_reason_and_it_is_a_decision_about_the_test(project: Path) -> None:
    bounded = _bounded(project, lo=50, hi=None)
    with pytest.raises(ValueError, match="no failure to accept: the test is not run"):
        model_tests.waive_test(bounded.id, "Too early.", root=project)
    model_tests.run_tests(root=project)
    with pytest.raises(ValueError, match="rationale"):
        model_tests.waive_test(bounded.id, " ", root=project)
    decision, _ = model_tests.waive_test(bounded.id, "This reach is unusually shallow.", root=project)
    assert (decision.target_id, decision.attribute) == (bounded.id, "failure")
    s = model_tests.standing(bounded.id, root=project)
    assert (s.state, s.waiver.id) == ("waived", decision.id)
    assert model_tests.summary([s]) == "1 test: 1 waived."
    assert not provenance.load_entries(ProjectPaths(project), Question).entries[0].stands
    with pytest.raises(ValueError, match="already accepted"):
        model_tests.waive_test(bounded.id, "Again.", root=project)
    # Running it again, on the same model, doesn't undo the acceptance ...
    model_tests.run_tests(root=project)
    assert _state(bounded, project) == "waived"
    # ... and a failure on a changed model needs a fresh look.
    eq.set_value("Width", 9, "m", role="input", root=project)
    model_tests.run_tests(root=project)
    assert _state(bounded, project) == "failed"


def test_an_ai_agent_proposes_and_runs_tests_and_cannot_confirm_or_waive(project: Path, monkeypatch) -> None:
    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    monkeypatch.setenv("LATRIS_RECORDED_BY_AGENT", "test-agent")
    proposed = _bounded(project, lo=50, hi=None)
    assert (proposed.origin, proposed.agent, proposed.checked) == ("ai-proposed", "test-agent", None)
    found, _ = model_tests.run_tests(root=project)  # an AI may run any test
    assert found[0].state == "failed" and found[0].confirmed == "never"
    with pytest.raises(ValueError, match="only a person"):
        model_tests.confirm_test(proposed.id, root=project)
    with pytest.raises(ValueError, match="a person's call"):
        model_tests.waive_test(proposed.id, "Fine.", root=project)

    monkeypatch.delenv("LATRIS_DEFAULT_ORIGIN")
    monkeypatch.delenv("LATRIS_RECORDED_BY_AGENT")
    confirmed, _ = model_tests.confirm_test(proposed.id, root=project)
    assert confirmed.checked.author.name == "Test Runner"
    assert maturity.rung(proposed.id, root=project) == "checked"
    # It had already run when a person stood behind it, and the record says so.
    assert model_tests.standing(proposed.id, root=project).confirmed == "after"


def test_a_test_with_runs_is_retired_not_removed(project: Path) -> None:
    never_run, ran = _deeper(project), _bounded(project)
    model_tests.run_tests([ran.id], root=project)
    with pytest.raises(ValueError, match="has been run, so it stays on the record: retire it"):
        model_tests.remove_test(ran.id, root=project)
    with pytest.raises(ValueError, match="needs a rationale"):
        model_tests.retire_test(ran.id, "", root=project)
    retired, _ = model_tests.retire_test(ran.id, "The channel was rebuilt.", root=project)
    assert retired.retired.author.name == "Test Runner"
    assert [s.test.id for s in model_tests.standings(root=project)] == [never_run.id]
    assert len(model_tests.standings(include_retired=True, root=project)) == 2
    assert len(model_tests.runs(ProjectPaths(project))) == 1  # its run is kept
    with pytest.raises(ValueError, match="a retired test isn't run"):
        model_tests.run_tests([ran.id], root=project)
    model_tests.remove_test(never_run.id, root=project)
    assert model_tests.standings(root=project) == []


# ── a test is a target ───────────────────────────────────────────────


def test_entries_go_on_a_test_and_its_block_shows_them(project: Path) -> None:
    bounded = _bounded(project)
    provenance.add_entry("assumption", "Gauged channels resemble this one.", target=bounded.id, root=project)
    provenance.add_entry("challenge", "The bounds are too wide to mean anything.", target=bounded.id,
                         attribute="criterion", root=project)
    block = pv.block(bounded.id, root=project)
    assert (block.kind, block.name) == ("test", "Discharge is plausible for a channel this size")
    assert block.rationale.startswith("Gauged channels") and set(block.entries) == {"assumption", "challenge"}
    with pytest.raises(ValueError):
        provenance.add_entry("challenge", "No such claim.", target=bounded.id, attribute="polarity", root=project)


# ── the report ───────────────────────────────────────────────────────


def _testing_section(root: Path, pack: str = "audit") -> str:
    report = markdown.render(ProjectPaths(root), pack=pack, ai=False)
    return report.split("## Model testing")[1].split("\n## ")[0]


@pytest.mark.parametrize("pack", ["audit", "client", "review", "publication"])
def test_the_report_always_has_the_section_and_says_when_nothing_was_tested(project: Path, pack: str) -> None:
    report = markdown.render(ProjectPaths(project), pack=pack, ai=False)
    assert "Model testing" in report and "No tests recorded." in report
    assert "valid" not in report.split("Model testing")[1].split("\n## ")[0].lower().replace("validity", "")


def test_the_report_shows_each_test_its_outcome_failures_and_what_was_not_tested(project: Path) -> None:
    _deeper(project)
    failing = _bounded(project, lo=50, hi=None)
    model_tests.run_tests(root=project)
    section = _testing_section(project)
    assert "2 tests: 1 passed, 1 failed." in section
    assert "### Behaviour tests" in section and "| With Depth +20%: Discharge increases |" in section
    assert "before any result" in section and "**failed**" in section
    assert "Nobody has accepted this failure." in section
    assert "**Verification**" in section and "**Tests against data**" in section
    assert "**Behaviour tests**" not in section.split("### What was not tested")[1]

    model_tests.waive_test(failing.id, "This reach is unusually shallow.", root=project)
    section = _testing_section(project)
    assert "2 tests: 1 passed, 1 waived." in section
    assert "Accepted by Test Runner" in section and "This reach is unusually shallow." in section
    # What is recorded about a test sits beside it, in the block's own words.
    assert "### What is recorded about each test" in section and "Decisions: (failure)" in section
    # A reader's pack keeps the outcome and the acceptance, without the tracking.
    client = markdown.render(ProjectPaths(project), pack="client", ai=False)
    assert "2 tests: 1 passed, 1 waived." in client and "This reach is unusually shallow." in client
    assert failing.id not in client
