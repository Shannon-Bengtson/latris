"""What the tests of a model say to the other surfaces: the report's untested outputs, tested range and
fit to fitting data, ``predict``'s ``testing`` block, the line a sign-off records, a finding that carries a
failed test, and a claim beside what the model said when it was written (MODEL_TESTING.md → "What every
surface shows")."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.exporters import markdown
from latris.operations import contract as contract_ops
from latris.operations import equation_model as eq
from latris.operations import findings, interpret, maturity, model_tests, outcomes, provenance, test_state
from latris.operations import nodes as node_ops
from latris.operations import predict as predict_ops
from latris.operations import provenance_view as pv
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema.provenance import PredictionLog, Signoff, SignoffLog

MT = "equation_model"


@pytest.fixture(autouse=True)
def only_the_tests_written_here(monkeypatch) -> None:
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, tests: [])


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
    contract_ops.init(MT, root=root)
    monkeypatch.chdir(root)
    return root


def _deeper(root: Path):
    return model_tests.add_test(
        "direction", observe={"target": "Discharge"}, changes=[{"target": "Depth", "by": "+20%"}],
        expect="increases", rationale="A deeper channel carries more water.", root=root)[0]


def _too_high(root: Path):
    return model_tests.add_test(
        "magnitude", "Discharge is at least 50", observe={"target": "Discharge"}, minimum=50,
        rationale="A made-up bound the model does not meet.", root=root)[0]


def _section(root: Path) -> str:
    report = markdown.render(ProjectPaths(root), pack="audit", ai=False)
    return report.split("## Model testing")[1].split("\n## ")[0]


def test_the_tested_range_is_what_the_tests_that_ran_gave_each_input(project: Path) -> None:
    _deeper(project)
    model_tests.add_test("monotonic", observe={"target": "Discharge"},
                         sweep={"target": "Depth", "low": 0.5, "high": 2.5}, expect="increases",
                         rationale="More depth, more water.", root=project)
    paths = ProjectPaths(project)
    assert test_state.tested_ranges(model_tests.standings(root=project), paths) == []  # nothing has run
    model_tests.run_tests(root=project)
    (depth,) = test_state.tested_ranges(model_tests.standings(root=project), paths)
    assert (depth.label, depth.low, depth.high, depth.units, depth.tests) == ("Depth", 0.5, 2.5, "m", 2)
    section = _section(project)
    assert "### Tested range" in section and "| Depth | 0.5 m | 2.5 m | 2 |" in section


def test_the_report_names_the_outputs_no_test_reads(project: Path) -> None:
    section = _section(project)
    assert "Discharge (the contract's output `discharge`): no test reads it." in section
    _deeper(project)
    assert "no test reads it" not in _section(project)


def test_the_report_reads_through_to_what_each_test_rests_on(project: Path) -> None:
    from latris.operations.provenance import add_entry, close_entry

    test = _deeper(project)
    paths = ProjectPaths(project)
    # Nobody has checked a value yet: the test leans on Depth's (which it changes) and Discharge's formula.
    [(s, lines)] = test_state.rests_on(model_tests.standings(root=project), paths)
    assert s.test.id == test.id
    assert lines == ["Depth: nobody has checked its value", "Discharge: nobody has checked its formula"]
    section = _section(project)
    assert "### What the tests rest on" in section and "  - Depth: nobody has checked its value" in section

    # Checking the value takes it off; an open question on a factor the test reads puts one on.
    eq.set_value("Depth", 1.5, "m", role="input", valid_min=0.2, valid_max=3, checked=True, root=project)
    question, _ = add_entry("question", "Is the survey depth the bankfull depth?", target="Discharge", root=project)
    [(_, lines)] = test_state.rests_on(model_tests.standings(root=project), paths)
    assert lines == ["Discharge: nobody has checked its formula; "
                     "open question: Is the survey depth the bankfull depth?"]
    # A question about a factor the test doesn't touch says nothing of it.
    add_entry("question", "Was the width surveyed?", target="Width", root=project)
    assert test_state.rests_on(model_tests.standings(root=project), paths)[0][1] == lines

    # Nothing is copied: once the question is answered and the formula checked, the test rests on nothing open.
    close_entry(question.id, outcome="answered", rationale="Yes, bankfull.", root=project)
    eq.set_formula("Discharge", "velocity * flow_area", "m**3/s", role="output", checked=True, root=project)
    assert test_state.rests_on(model_tests.standings(root=project), paths) == []
    assert "### What the tests rest on" not in _section(project)


def test_predict_says_how_the_tests_stand_and_warns_outside_the_tested_range(project: Path) -> None:
    _deeper(project)
    _too_high(project)
    model_tests.run_tests(root=project)
    inside = predict_ops.predict({"depth": 1.6}, root=project)["testing"]
    assert inside["summary"] == "2 tests: 1 passed, 1 failed."
    assert inside["counts"]["failed"] == 1 and inside["failed"][0]["statement"] == "Discharge is at least 50"
    assert [w for w in inside["warnings"] if "outside" in w] == []
    assert any("output discharge: a test of it fails" in w for w in inside["warnings"])
    outside = predict_ops.predict({"depth": 2.5}, root=project)["testing"]
    assert any("input depth = 2.5 m is outside the range the model's tests exercised (1.5 to 1.8 m)" in w
               for w in outside["warnings"])
    described = predict_ops.load(root=project).describe()
    assert described["testing"]["summary"] == "2 tests: 1 passed, 1 failed."


def test_a_signoff_records_the_tests_it_was_given_under(project: Path, tmp_path: Path) -> None:
    _deeper(project)
    failing = _too_high(project)
    model_tests.run_tests(root=project)
    model_tests.waive_test(failing.id, "This reach is unusually shallow.", root=project)
    signed, _ = provenance.record_signoff(root=project)
    assert signed.tests == "2 tests: 1 passed, 1 waived. Failures accepted by Test Runner."
    # Round trip, and a sign-off written before tests were recorded still loads.
    dump_model(SignoffLog(entries=[signed]), tmp_path / "s.yaml")
    assert load_model(SignoffLog, tmp_path / "s.yaml").entries[0].tests == signed.tests
    assert Signoff.model_validate(signed.model_dump(exclude={"tests"})).tests is None
    block = "\n".join(pv.block_lines(pv.block(None, root=project)))
    assert "tests then: 2 tests: 1 passed, 1 waived." in block
    report = markdown.render(ProjectPaths(project), pack="audit", ai=False)
    assert "Tests when it was given: 2 tests: 1 passed, 1 waived." in report


def test_a_signoff_is_not_blocked_by_a_failing_test(project: Path) -> None:
    _too_high(project)
    model_tests.run_tests(root=project)
    discharge = node_ops.list_nodes(root=project)[-1]
    maturity.approve(discharge.id, root=project)
    assert maturity.rung(discharge.id, root=project) == "signed-off"


def test_a_finding_about_an_output_with_a_failed_test_says_so(project: Path) -> None:
    paths = ProjectPaths(project)
    discharge = next(n for n in node_ops.list_nodes(root=project) if n.label == "Discharge")
    finding, _ = findings.record_new_finding("The channel carries the design flow.", "dynamics", MT,
                                             target_ids=[discharge.id], root=project)
    assert test_state.finding_notes([finding], paths) == {}
    failing = _too_high(project)
    model_tests.run_tests(root=project)
    (note,) = test_state.finding_notes([finding], paths)[finding.id]
    assert "fails and nobody has accepted the failure: Discharge is at least 50." in note
    report = markdown.render(paths, pack="audit", ai=False)
    assert note in report
    limits = interpret.extract_claims("assumptions_limitations", MT, root=project)
    assert any("A test of Discharge fails and nobody has accepted the failure" in c for c in limits)
    model_tests.waive_test(failing.id, "Accepted for this reach.", root=project)
    assert test_state.finding_notes([finding], paths) == {}
    assert not any("fails and nobody" in c for c in interpret.extract_claims("assumptions_limitations", MT,
                                                                           root=project))


def test_a_claim_about_an_output_keeps_what_the_model_said_then(project: Path) -> None:
    claim, _ = outcomes.add_prediction("The channel carries 12 cubic metres a second at the gauge.", "by 2027-Q1",
                                       observe={"target": "Discharge"}, value=12, root=project)
    assert claim.model_said == pytest.approx(10.8) and claim.model_said_units == "m**3/s"
    stored = load_model(PredictionLog, ProjectPaths(project).predictions_yaml).entries[0]
    assert stored.model_said == pytest.approx(10.8)
    eq.set_value("Depth", 3, "m", role="input", root=project)  # the model moves on; the record does not
    (scored,) = outcomes.scored(root=project)
    assert "the model said 10.8 m³/s when this was written" in scored.claim
    assert outcomes.describe(scored)["said_then"].startswith("the model said 10.8")
    plain, _ = outcomes.add_prediction("Demand rises.", "6 months", root=project)
    assert plain.model_said is None
