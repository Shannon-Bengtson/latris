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


@pytest.fixture(autouse=True)
def only_the_tests_written_here(monkeypatch) -> None:
    """These are about the tests a person or an agent writes. The checks Latris adds itself when tests run
    (units, conservation, step size) have their own file: tests/operations/test_verification_tests.py."""
    from latris.operations import model_tests as register

    monkeypatch.setattr(register, "_add_automatic", lambda paths, tests: [])


def _channel(base: Path) -> Path:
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
    """A channel: discharge = velocity × width × depth (0.9 × 8 × 1.5 = 10.8 m³/s)."""
    root = built_once(_channel)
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


# ── the options each kind takes ──────────────────────────────────────
#
# Each kind a person writes declares the options of `test add` a test of it takes (``test_kinds.Options``), and
# `test add` refuses any other. So a kind's ``prepare`` and ``run`` read a test made only from options its schema
# lists: an option it read and didn't declare could never be given. What is checked here is the other half: that
# a test written with only what the schema requires is accepted, on a project of a model type that can have the
# kind.


def _with_a_source(base: Path) -> Path:
    from latris.operations.references import add_reference

    root = _channel(base)
    add_reference("chow1959", "Open-channel hydraulics", authors=["Chow, V. T."], year=1959, root=root)
    return root


def _example(name: str):
    def build(base: Path) -> Path:
        from latris.testing import build_example

        return build_example(name, base / name)

    build.__qualname__ = f"_example_{name}"
    return build


def _two_choosers(base: Path) -> Path:
    from latris.operations.build import build_from_spec, load_spec
    from tests.operations.test_comparison_tests import MCDA, TREE

    root = base / "sites"
    init_project(root, statement="Which site?")
    for spec in (MCDA, TREE):
        build_from_spec(load_spec(spec), root=root)
    return root


def _survey(base: Path) -> Path:
    """Age drives exercise and heart health, exercise drives heart health, and noise is drawn apart from all."""
    import numpy as np
    import pandas as pd

    from latris.operations import edges as edge_ops
    from latris.operations.datasets import add_dataset

    root = base / "heart"
    init_project(root, statement="How much does exercise improve heart health?")
    update_selected_models(["dag"], root=root)
    for label in ("Age", "Exercise", "Heart health", "Noise"):
        node_ops.add_node(label, kind="variable", root=root)
    for a, b in (("Age", "Exercise"), ("Age", "Heart health"), ("Exercise", "Heart health")):
        edge_ops.add_edge(a, b, kind="causal", root=root)
    rng = np.random.default_rng(3)
    age = rng.uniform(20, 80, 800)
    exercise = 10 - 0.1 * age + rng.normal(0, 1, 800)
    csv = base / "survey.csv"
    pd.DataFrame({"Age": age, "Exercise": exercise, "Heart health": 50 + 2 * exercise - 0.5 * age
                  + rng.normal(0, 2, 800), "Noise": rng.normal(0, 1, 800)}).to_csv(csv, index=False, encoding="utf-8")
    add_dataset(csv, name="survey", root=root)
    return root


# kind → (what builds a project that can have one, the model type, a test of it with only what its schema requires)
WRITTEN: dict[str, tuple] = {
    "direction": (_channel, MT, {"observe": "Discharge", "expect": "increases", "change": ["Depth=+20%"]}),
    "monotonic": (_channel, MT, {"observe": "Discharge", "expect": "increases", "across": "Depth=0.5..2.5"}),
    "magnitude": (_channel, MT, {"observe": "Discharge", "min": 5}),
    "response-size": (_channel, MT, {"observe": "Discharge", "min": 1, "change": ["Depth=+20%"]}),
    "extreme-condition": (_channel, MT, {"observe": "Discharge", "equals": 0, "change": ["Velocity=-100%"]}),
    "limiting-case": (_channel, MT, {"observe": "Discharge", "equals": 21.6, "change": ["Velocity=+100%"]}),
    "choice": (_example("mcda"), "mcda", {"observe": "model", "chooses": "?"}),
    "ordering": (_two_choosers, "mcda", {"observe": "Site A", "above": "Site B"}),
    "published-value": (_with_a_source, MT, {"observe": "Discharge", "equals": 10.8, "tolerance": "1%",
                                             "source": "chow1959"}),
    "agreement": (_two_choosers, "decision_tree", {"observe": "Which site", "with_type": "mcda"}),
    "held-out-fit": (_example("sd_calibration"), "sd", {"observe": "Members", "dataset": "members",
                                                         "time": "month"}),
    "implied-independence": (_survey, "dag", {"observe": "Noise", "dataset": "survey", "independent_of": "Age",
                                              "max": 0.1}),
    "refutation": (_survey, "dag", {"observe": "Heart health", "dataset": "survey", "treatment": "Exercise",
                                    "refuter": "placebo"}),
}


# What a test of a kind also needs that depends on what it reads, which its schema's description says
# (``Options.note``): an agreement between two choices names which of the factor's results is its choice, and the
# other model type's choice.
READS_TOO = {"agreement": {"cell": "decision_tree:best", "with_observe": "model"}}


def _first_choices(schema: dict) -> set[str]:
    groups = [schema["anyOf"]] if "anyOf" in schema else [g["anyOf"] for g in schema.get("allOf", [])]
    return {group[0]["required"][0] for group in groups}


def test_every_kind_a_person_writes_declares_its_options_and_one_nobody_writes_none() -> None:
    from latris.operations.specs import test as spec

    for k in test_kinds.kinds():
        written = not (k.automatic or k.comes_with)
        assert (k.options is not None) == written, k.name
        if k.options is None:
            assert spec.test_schema(k) is None and spec.edit_schema(k) is None
            continue
        for name in (*k.options.takes(), *k.options.required_for("sd"), *k.options.required_for("bn")):
            assert name in spec.TestAddInput.model_fields and name in spec.OPTION_FORMS, (k.name, name)
        for name in k.options.edits:
            assert name in spec.TestEditInput.model_fields and name in spec.OPTION_FORMS, (k.name, name)
        assert set(k.options.required) <= set(k.options.takes())
    assert set(WRITTEN) == {k.name for k in test_kinds.kinds() if k.options is not None}


def test_each_option_in_a_schema_says_what_it_is_as_an_analysis_option_does() -> None:
    from latris.operations.specs import test as spec
    from latris.schema.build_spec import ANALYSIS_OPTIONS

    inputs = {o.input for o in ANALYSIS_OPTIONS.values() if o.input}
    schema = spec.test_schema(test_kinds.kind("direction"))
    assert schema["required"] == ["observe", "expect", "rationale"]
    assert schema["anyOf"] == [{"required": ["change"]}, {"required": ["set_to"]}, {"required": ["do"]}]
    observe = schema["properties"]["observe"]
    assert (observe["title"], observe["x-input"]) == ("Output read", "factor")
    assert observe["description"].startswith("The output the test reads")
    assert {title for title, _ in spec.OPTION_FORMS.values()} and all(
        named in inputs for _, named in spec.OPTION_FORMS.values() if named)
    # A test against data names the dataset's time column only in a model type that runs over time.
    fit = test_kinds.kind("held-out-fit")
    assert "time" in spec.test_schema(fit, "sd")["required"]
    assert "time" not in spec.test_schema(fit, "bn")["required"] and "time" in spec.test_schema(fit)["properties"]
    # What the options can't say is in the schema's description.
    assert "two choices need nothing more" in spec.test_schema(test_kinds.kind("agreement"))["description"]
    edit = spec.edit_schema(test_kinds.kind("magnitude"))
    assert set(edit["properties"]) == {"statement", "rationale", "min", "max", "clear"}
    assert edit["properties"]["clear"]["items"]["enum"] == ["min", "max"]


@pytest.mark.parametrize("kind", sorted(WRITTEN))
def test_a_test_with_only_what_its_schema_requires_is_accepted(kind: str, built_once, monkeypatch) -> None:
    from latris.operations.spec import OpContext
    from latris.operations.specs import test as spec

    build, model_type, said = WRITTEN[kind]
    root = built_once(build)
    monkeypatch.chdir(root)
    k = test_kinds.kind(kind)
    schema = spec.test_schema(k, model_type)
    assert set(said) | {"rationale"} == set(schema["required"]) | _first_choices(schema)
    if kind == "choice":  # one of the model's own options, whichever it is
        from latris.operations import contract

        top = next(c for c in contract.predictor_for("mcda", ProjectPaths(root)).outputs() if "choice" in c.kinds)
        said = {**said, "chooses": top.states[0]}
    said = {**said, **READS_TOO.get(kind, {})}
    ctx = OpContext(root=root)
    done = spec.add(spec.TestAddInput(kind=kind, rationale="Why it must.", model_type=model_type, **said), ctx)
    assert done.result.kind == kind
    # Any option the schema doesn't list is refused, naming the option and the kind; never dropped.
    takes = set(spec.add_options(k))
    for name, value in (("with_state", "poor"), ("hold_out_after", 3.0), ("refuter", "subset"), ("points", 5)):
        if name in takes:
            continue
        flag = "--" + name.replace("_", "-")
        with pytest.raises(ValueError, match=f"a {kind} test doesn't take {flag}"):
            spec.add(spec.TestAddInput(kind=kind, rationale="Why it must.", model_type=model_type,
                                       **{**said, name: value}), ctx)


def test_an_option_the_kind_does_not_take_is_refused_whatever_its_value(project: Path) -> None:
    """Even a value the option would take anyway (11 points, seed 1): the option has no default of its own, so
    giving it at all is refused. Only a value that says nothing (null, false, an empty list) passes unnoticed."""
    from typer.testing import CliRunner

    from latris.cli.app import app

    base = ["test", "add", "magnitude", "--observe", "Discharge", "--min", "5", "--rationale", "Gauged."]
    for extra in (["--points", "11"], ["--seed", "1"], ["--log"], ["--given", "Depth"]):
        stray = CliRunner().invoke(app, [*base, *extra])
        assert stray.exit_code != 0, extra
        assert f"a magnitude test doesn't take {extra[0]}" in " ".join(stray.output.split()), extra
    assert model_tests.load(ProjectPaths(project)).tests == []
    made = CliRunner().invoke(app, base)
    assert made.exit_code == 0, made.output


# ── running ──────────────────────────────────────────────────────────


def test_a_run_records_the_outcome_what_was_read_and_the_model_it_ran_on(project: Path) -> None:
    deeper, bounded = _deeper(project), _bounded(project)
    found, sha = model_tests.run_tests(root=project)
    assert sha and [s.state for s in found] == ["passed", "passed"]
    run = found[0].run
    assert (run.baseline, run.measured, run.units) == (pytest.approx(10.8), pytest.approx(12.96), "m**3/s")
    assert "rose from 10.8" in run.detail and run.commit and run.author.name == "Test Runner"
    # An equation model's output is one value, not a run over time: there is no series to keep.
    assert all((s.run.series, s.run.baseline_series) == (None, None) for s in found)
    # ...and the runs file says nothing of one: the two keys are left out of each line, not written null.
    lines = ProjectPaths(project).test_runs_jsonl.read_text(encoding="utf-8").splitlines()
    assert lines and all("series" not in line and "baseline_series" not in line for line in lines)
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
    assert "**Verification**" in section
    # A step this model type can't have any test of is named once as not applying, not listed as undone (#338).
    assert "**Tests against data**" not in section
    assert "- Tests against data: none can apply to this model (Equation Model)." in section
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


# ── the other behaviour kinds ────────────────────────────────────────


def _add(root: Path, kind: str, **kwargs):
    kwargs.setdefault("observe", {"target": "Discharge"})
    return model_tests.add_test(kind, rationale="Because the channel says so.", root=root, **kwargs)[0]


def _ran(test, root: Path):
    found, _ = model_tests.run_tests([test.id], root=root)
    return found[0]


def test_a_monotonic_test_reads_the_output_across_a_range(project: Path) -> None:
    rises = _add(project, "monotonic", sweep={"target": "Depth", "low": 0.5, "high": 3}, expect="increases")
    assert rises.statement == "With Depth from 0.5 to 3: Discharge only rises"
    s = _ran(rises, project)
    assert s.state == "passed" and (s.run.baseline, s.run.measured) == (pytest.approx(3.6), pytest.approx(21.6))
    assert "read at 11 points" in s.run.detail

    falls = _ran(_add(project, "monotonic", sweep={"target": "Depth", "low": 0.5, "high": 3, "points": 5},
                      expect="decreases"), project)
    assert falls.state == "failed" and "It rose from 3.6 m³/s to 8.1 m³/s between Depth = 0.5 and 1.125" in falls.run.detail

    flat = _ran(_add(project, "monotonic", observe={"target": "Flow area"},
                     sweep={"target": "Velocity", "low": 0.5, "high": 2}, expect="increases"), project)
    assert flat.state == "failed" and "did not change" in flat.run.detail


def test_a_response_size_test_bounds_the_factor_an_output_changes_by(project: Path) -> None:
    doubling = [{"target": "Depth", "by": "+100%"}]
    held = _ran(_add(project, "response-size", changes=doubling, maximum=2), project)
    assert held.state == "passed" and held.run.measured == pytest.approx(2) and held.run.units is None
    assert held.criterion == "Discharge changes by a factor of at most 2"
    broke = _ran(_add(project, "response-size", changes=doubling, maximum=1.5), project)
    assert broke.state == "failed" and "a factor of 2; the test requires a factor of at most 1.5" in broke.run.detail

    eq.set_value("Velocity", 0, "m/s", role="parameter", root=project)
    nothing = _ran(held.test, project)
    assert nothing.state == "inconclusive" and "not a change by a factor" in nothing.run.detail


def test_extreme_conditions_and_limiting_cases_hold_an_output_to_a_known_value(project: Path) -> None:
    dry = _ran(_add(project, "extreme-condition", changes=[{"target": "Width", "to": 0}], equals=0), project)
    assert dry.state == "passed" and dry.criterion == "Discharge is 0"
    wrong = _ran(_add(project, "extreme-condition", changes=[{"target": "Width", "to": 0}], equals=1), project)
    assert wrong.state == "failed" and "It is 0 m³/s; the test requires 1 m³/s." in wrong.run.detail

    wider = [{"target": "Width", "to": 10}]  # 0.9 × 10 × 1.5 = 13.5
    near = _ran(_add(project, "limiting-case", changes=wider, equals=13, tolerance="5%"), project)
    assert near.state == "passed" and near.criterion == "Discharge is 13 (within 5%)"
    far = _ran(_add(project, "limiting-case", changes=wider, equals=13, tolerance=0.1), project)
    assert far.state == "failed" and "requires 13 m³/s (within 0.1 m³/s)" in far.run.detail


def test_an_ordering_test_ranks_one_output_against_another(project: Path) -> None:
    node_ops.add_node("Half discharge", root=project)
    eq.set_formula("Half discharge", "discharge / 2", "m**3/s", role="output", root=project)
    above = _ran(_add(project, "ordering", rank="above", than={"target": "Half discharge"}), project)
    assert above.state == "passed" and above.criterion == "Discharge is above Half discharge"
    assert (above.run.measured, above.run.baseline) == (pytest.approx(10.8), pytest.approx(5.4))
    below = _ran(_add(project, "ordering", rank="below", than={"target": "Half discharge"}), project)
    assert below.state == "failed" and "above the other (5.4 m³/s); the test expects it below" in below.run.detail

    with pytest.raises(ValueError, match="different units"):
        _add(project, "ordering", rank="above", than={"target": "Flow area"})
    with pytest.raises(ValueError, match="above or below itself"):
        _add(project, "ordering", rank="above", than={"target": "Discharge"})


@pytest.mark.parametrize(("kind", "kwargs", "message"), [
    ("magnitude", {"minimum": 1, "equals": 3}, "a magnitude test has no use for a value to equal"),
    ("direction", {"changes": [{"target": "Depth", "by": "+1"}], "expect": "increases", "maximum": 3},
     "a direction test has no use for an upper bound"),
    ("monotonic", {"expect": "increases"}, "takes one input across a range"),
    ("monotonic", {"sweep": {"target": "Depth", "low": 1, "high": 2}, "expect": "unchanged"}, "increases or decreases"),
    ("monotonic", {"sweep": {"target": "Depth", "low": 2, "high": 1}, "expect": "increases"}, "is not below"),
    ("magnitude", {"sweep": {"target": "Depth", "low": 1, "high": 2}, "minimum": 1}, "a monotonic test does"),
    ("response-size", {"changes": [{"target": "Depth", "by": "+1"}]}, "bounds the factor"),
    ("response-size", {"maximum": 2}, "changes at least one input"),
    ("extreme-condition", {"changes": [{"target": "Width", "to": 0}]}, "says the value the output must take"),
    ("limiting-case", {"changes": [{"target": "Width", "to": 0}], "equals": 0, "tolerance": "5%"}, "share of zero"),
    ("limiting-case", {"changes": [{"target": "Width", "to": 1}], "equals": 1, "tolerance": "lots"}, "a tolerance is"),
    ("ordering", {}, "names the output this one ranks"),
])
def test_each_kind_refuses_a_criterion_it_cannot_hold(project: Path, kind, kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        _add(project, kind, **kwargs)
    assert model_tests.standings(root=project) == []


# ── editing ──────────────────────────────────────────────────────────


def test_a_changed_criterion_is_a_different_test(project: Path) -> None:
    test = _bounded(project)
    model_tests.run_tests(root=project)
    was = model_tests.standing(test.id, root=project)
    assert (was.state, was.edited_after_run) == ("passed", False)

    edited, sha = model_tests.edit_test(test.id, criterion={"max": 10, "min": None}, root=project)
    assert sha and (edited.criterion.min, edited.criterion.max) == (None, 10)
    now = model_tests.standing(test.id, root=project)
    assert (now.state, now.stale, now.edited_after_run) == ("not-run", True, True)
    assert now.test.statement == "Discharge is plausible for a channel this size"  # a person's words are kept
    assert _ran(now.test, project).state == "failed"
    assert model_tests.describe(model_tests.standing(test.id, root=project))["edited_after_run"] is True


def test_editing_the_words_leaves_the_runs_standing(project: Path) -> None:
    test = _deeper(project)
    model_tests.run_tests(root=project)
    model_tests.edit_test(test.id, statement="Deeper water, more flow", rationale="Continuity.", root=project)
    now = model_tests.standing(test.id, root=project)
    assert (now.state, now.edited_after_run) == ("passed", False)
    assert (now.test.statement, now.test.rationale) == ("Deeper water, more flow", "Continuity.")
    with pytest.raises(ValueError, match="nothing to change"):
        model_tests.edit_test(test.id, criterion={"expect": "increases"}, root=project)
    with pytest.raises(ValueError, match="say what to change"):
        model_tests.edit_test(test.id, root=project)
    with pytest.raises(ValueError, match="no 'observe'"):
        model_tests.edit_test(test.id, criterion={"observe": "Width"}, root=project)


def test_a_statement_written_for_the_person_follows_the_criterion(project: Path) -> None:
    test = _deeper(project)
    edited, _ = model_tests.edit_test(test.id, criterion={"expect": "decreases"}, root=project)
    assert edited.statement == "With Depth +20%: Discharge decreases"


def test_a_confirmation_lapses_when_the_criterion_changes(project: Path, monkeypatch) -> None:
    def agent(on: bool) -> None:
        for name, value in (("LATRIS_DEFAULT_ORIGIN", "ai-proposed"), ("LATRIS_RECORDED_BY_AGENT", "test-agent")):
            monkeypatch.setenv(name, value) if on else monkeypatch.delenv(name)

    agent(True)
    test = _bounded(project)
    agent(False)
    model_tests.confirm_test(test.id, root=project)
    assert model_tests.standing(test.id, root=project).test.checked is not None
    edited, _ = model_tests.edit_test(test.id, criterion={"max": 25}, root=project)
    assert edited.checked is None and edited.origin == "ai-proposed"

    mine = _deeper(project)
    assert mine.origin == "human-direct"
    agent(True)
    theirs, _ = model_tests.edit_test(mine.id, criterion={"expect": "unchanged"}, root=project)
    assert (theirs.origin, theirs.agent) == ("ai-proposed", "test-agent")  # an agent's criterion is its proposal


def test_a_retired_test_is_not_edited(project: Path) -> None:
    test = _deeper(project)
    model_tests.retire_test(test.id, "Superseded.", root=project)
    with pytest.raises(ValueError, match="retired"):
        model_tests.edit_test(test.id, statement="x", root=project)


def test_what_a_test_asks_is_hashed_without_its_unset_fields(project: Path) -> None:
    test = _deeper(project)
    asked = model_tests.definition(test)
    assert asked == model_tests.definition(test.model_copy(deep=True))
    assert asked != model_tests.definition(test.model_copy(update={"kind": "magnitude"}))


# ── in a build spec ──────────────────────────────────────────────────


def _copy(spec, tmp_path: Path, name: str = "copy", **kwargs) -> tuple[Path, object]:
    from latris.operations.build import build_from_spec

    root = tmp_path / name
    init_project(root, statement="How much water can this channel carry?")
    return root, build_from_spec(spec, root=root, **kwargs)


def test_a_spec_carries_the_tests_and_the_copy_runs_them_itself(project: Path, tmp_path: Path) -> None:
    from latris.operations.share_link import export_spec

    _deeper(project)
    named = _bounded(project)
    _add(project, "limiting-case", changes=[{"target": "Width", "to": 10}], equals=13, tolerance="5%")
    retired = _add(project, "magnitude", minimum=0)
    model_tests.run_tests(root=project)
    model_tests.retire_test(retired.id, "Says nothing.", root=project)

    _, spec = export_spec(root=project)
    assert [t.kind for t in spec.tests] == ["direction", "magnitude", "limiting-case"]  # the retired one stays behind
    assert spec.tests[0].statement is None and spec.tests[1].statement == named.statement
    assert spec.tests[0].changes[0].model_dump(exclude_none=True) == {"target": "Depth", "by": "+20%"}
    assert spec.tests[2].tolerance == "5%"

    copy, result = _copy(spec, tmp_path)
    assert len(result.tests) == 3 and result.tests_summary == "3 tests: 3 passed."
    there = model_tests.standings(root=copy)
    assert [s.test.statement for s in there][:2] == ["With Depth +20%: Discharge increases", named.statement]
    assert all(s.runs == 1 and s.state == "passed" for s in there)  # run on the copy, not carried
    assert there[2].test.criterion.tolerance == pytest.approx(0.05) and there[2].test.criterion.tolerance_relative


def test_a_confirmed_test_keeps_its_check_in_a_persons_copy(project: Path, tmp_path: Path, monkeypatch) -> None:
    from latris.operations.share_link import export_spec

    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    monkeypatch.setenv("LATRIS_RECORDED_BY_AGENT", "test-agent")
    test = _deeper(project)
    monkeypatch.delenv("LATRIS_DEFAULT_ORIGIN")
    monkeypatch.delenv("LATRIS_RECORDED_BY_AGENT")
    model_tests.confirm_test(test.id, root=project)
    _, spec = export_spec(root=project)
    assert spec.tests[0].origin == "ai-proposed" and spec.tests[0].checked.by == "Test Runner"

    copy, _ = _copy(spec, tmp_path, checks_from="Channel")
    kept = model_tests.standings(root=copy)[0].test
    assert kept.origin == "ai-proposed" and kept.checked.author.name == "Test Runner"
    assert kept.checked.given_in == "Channel"

    theirs, result = _copy(spec, tmp_path, "agents", verified_by="ai")
    assert model_tests.standings(root=theirs)[0].test.checked is None  # only a person's build brings a check


def test_a_test_the_copy_cannot_hold_is_noted_and_the_rest_is_built(project: Path, tmp_path: Path) -> None:
    from latris.operations.share_link import export_spec
    from latris.schema.build_spec import SpecTest

    _deeper(project)
    _, spec = export_spec(root=project)
    spec.tests.append(SpecTest(kind="magnitude", observe={"target": "Depth"}, min=1, rationale="x"))
    copy, result = _copy(spec, tmp_path)
    assert len(result.tests) == 1 and any(n.startswith("tests[2] (magnitude) not recorded") for n in result.notes)

    bare = spec.model_copy(update={"model_type": None, "equation_model": None})
    from latris.operations.build import build_from_spec

    root = tmp_path / "bare"
    init_project(root, statement="?")
    with pytest.raises(ValueError, match="tests: no model type"):
        build_from_spec(bare, root=root)


# ── the checkpoints ──────────────────────────────────────────────────


_AS_AN_AGENT = {"LATRIS_DEFAULT_ORIGIN": "ai-proposed", "LATRIS_RECORDED_BY_AGENT": "test-agent"}


def _ai_channel(base: Path) -> Path:
    root = base / "ai-channel"
    with pytest.MonkeyPatch.context() as mp:
        for k, v in _AS_AN_AGENT.items():
            mp.setenv(k, v)
        init_project(root, statement="How much water can this channel carry?")
        update_selected_models([MT], root=root)
        for label in ("Depth", "Width", "Velocity", "Discharge"):
            node_ops.add_node(label, root=root)
        eq.set_value("Depth", 1.5, "m", role="input", root=root)
        eq.set_value("Width", 8, "m", role="input", root=root)
        eq.set_value("Velocity", 0.9, "m/s", role="parameter", root=root)
        eq.set_formula("Discharge", "velocity * width * depth", "m**3/s", role="output", root=root)
    return root


@pytest.fixture
def ai_built(built_once, monkeypatch) -> Path:
    """The channel again, built by an AI agent: checkpoints open only for a model an AI built."""
    root = built_once(_ai_channel)
    for k, v in _AS_AN_AGENT.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(root)
    return root


def _checkpoint(root: Path, cid: str):
    from latris.operations import checkpoints as cp

    report = cp.checkpoint_report(root=root)
    status = next(s for s in report.checkpoints if s.id == cid)
    return status, cp._BUILDERS[cid](cp._load(root))


def test_the_values_checkpoint_asks_what_the_model_must_do_until_it_has_a_test(ai_built: Path) -> None:
    _, values = _checkpoint(ai_built, "values")
    assert values.questions[-1].startswith("If the model is right, what must 'Discharge' do?")
    assert "`latris test add`" in values.then
    _bounded(ai_built)
    _, values = _checkpoint(ai_built, "values")
    assert not any("If the model is right" in q for q in values.questions) and "test add" not in values.then


def test_the_testing_checkpoint_asks_about_failures_and_unconfirmed_tests(ai_built: Path, monkeypatch) -> None:
    from latris.operations import checkpoints as cp

    status, _ = _checkpoint(ai_built, "testing")
    assert (status.state, status.phase) == ("not_reached", "Test → Interpret")  # no tests: nothing to ask

    low = _bounded(ai_built, lo=50, hi=None)
    deeper = _deeper(ai_built)
    model_tests.run_tests(root=ai_built)
    _, asked = _checkpoint(ai_built, "testing")
    assert len(asked.questions) == 2
    assert asked.questions[0].startswith(f"The test “{low.statement}” failed. It is 10.8 m³/s")
    assert "Is the model wrong, or do you accept this as it is?" in asked.questions[0]
    assert "I wrote these tests of the model, and nobody has confirmed them" in asked.questions[1]
    assert set(asked.covers) == {low.id, deeper.id} and "--confirmed-by-person" in asked.then

    cp.record_input("testing", "Accept the first: the bound was a guess. The second is right.", root=ai_built)
    status, _ = _checkpoint(ai_built, "testing")
    assert status.state == "answered"

    another = _add(ai_built, "magnitude", maximum=1)  # a test the person hasn't seen reopens it
    status, asked = _checkpoint(ai_built, "testing")
    assert status.state == "open" and another.statement in asked.questions[-1]

    monkeypatch.delenv("LATRIS_DEFAULT_ORIGIN")
    monkeypatch.delenv("LATRIS_RECORDED_BY_AGENT")
    for t in (low, deeper, another):
        model_tests.confirm_test(t.id, root=ai_built)
    model_tests.waive_test(low.id, "The bound was a guess.", root=ai_built)
    assert _checkpoint(ai_built, "testing")[1] is None  # every test confirmed, the failure accepted


def test_the_report_says_a_test_was_edited_after_it_had_run(project: Path) -> None:
    test = _bounded(project)
    model_tests.run_tests(root=project)
    assert "edited after it had run" not in markdown.render(ProjectPaths(project), pack="audit", ai=False)
    model_tests.edit_test(test.id, criterion={"max": 30}, root=project)
    model_tests.run_tests(root=project)
    assert "; edited after it had run |" in markdown.render(ProjectPaths(project), pack="audit", ai=False)


def test_a_test_names_one_of_a_factors_parameters_as_the_model_type_does(tmp_path: Path, git_identity) -> None:
    """A criterion's weight is 'Cost (weight)' in the contract, so that is what the test calls it, not the
    cell's id; a parameter the model no longer has keeps the id, so the test still says what it asked."""
    from latris.operations import contract
    from latris.repo.layout import ProjectPaths
    from latris.testing import build_example

    root = build_example("mcda", tmp_path / "mcda")
    predictor = contract.predictor_for("mcda", ProjectPaths(root))
    weight = next(c for c in predictor.inputs() if c.cell == "mcda:weight")
    total = next(c for c in predictor.outputs() if c.cell and c.target_id != "model")
    test, _ = model_tests.add_test(
        "direction", observe={"target": total.target_id, "cell": total.cell},
        changes=[{"target": weight.target_id, "cell": weight.cell, "by": "+10%"}], expect="increases",
        rationale="The weights matter.", root=root)
    [standing] = model_tests.standings(root=root)
    assert standing.setup == f"{weight.label} +10%" and standing.criterion == f"{total.label} increases"
    assert "mcda:" not in standing.setup + standing.criterion

    from latris.operations.test_kinds import behaviour

    assert behaviour._name(weight.target_id, "mcda:gone", {weight.target_id: "Cost"}) == "Cost (mcda:gone)"


def test_a_test_starts_from_a_saved_scenario_and_measures_a_change_from_it(project: Path) -> None:
    """The channel in flood is 3 m deep (in the scenario's own units, 300 cm): discharge 21.6. A change by
    +10% moves the scenario's depth, and the reading it is compared with is the scenario's too."""
    scenario, _ = eq.set_scenario("Flood", ["Depth=300 cm"], root=project)
    flood, _ = model_tests.add_test(
        "magnitude", observe={"target": "Discharge"}, scenario="flood", minimum=21.5, maximum=21.7,
        rationale="The flood of record.", root=project)
    assert flood.setup.scenario == scenario.id
    assert flood.statement == "With the scenario Flood: Discharge is between 21.5 and 21.7"
    deeper, _ = model_tests.add_test(
        "response-size", observe={"target": "Discharge"}, scenario=scenario.id,
        changes=[{"target": "Depth", "by": "+10%"}], minimum=1.09, maximum=1.11, rationale="Linear in depth.",
        root=project)
    found, _ = model_tests.run_tests(root=project)
    assert [s.state for s in found] == ["passed", "passed"]
    assert found[1].run.baseline == pytest.approx(21.6) and found[1].run.measured == pytest.approx(1.1)

    eq.set_scenario("Flood", ["Depth=2.5 m"], root=project)  # the scenario changed: the runs are of an earlier one
    assert {s.state for s in model_tests.standings(root=project)} == {"not-run"}
    found, _ = model_tests.run_tests(root=project)
    assert [s.state for s in found] == ["failed", "passed"]


def test_a_scenario_that_is_not_saved_is_refused_and_one_removed_later_leaves_the_test_undecided(
        project: Path) -> None:
    with pytest.raises(ValueError, match="no scenario 'Drought'"):
        model_tests.add_test("magnitude", observe={"target": "Discharge"}, scenario="Drought", minimum=0,
                             rationale="r", root=project)
    eq.set_scenario("Flood", ["Depth=3 m"], root=project)
    test, _ = model_tests.add_test("magnitude", observe={"target": "Discharge"}, scenario="Flood", minimum=20,
                                   rationale="r", root=project)
    eq.remove_scenario("Flood", root=project)
    [standing] = model_tests.run_tests([test.id], root=project)[0]
    assert standing.state == "inconclusive"
    assert standing.run.detail == "The test could not be run: the scenario it starts from is no longer saved"
    assert standing.setup == "the scenario (since removed)"


def test_a_network_test_starts_from_what_a_scenario_observes_but_not_from_a_changed_table(
        tmp_path: Path, git_identity) -> None:
    from latris.operations import bn_scenarios, library
    from latris.repo.layout import ProjectPaths

    root = tmp_path / "asia"
    library.new_project("asia", root)
    net = bn_scenarios._network(ProjectPaths(root))
    labels = {e.id: e.label for e in net.substrate.entities}
    smoker = next(i for i, label in labels.items() if "smok" in label.casefold())
    cancer = next(i for i, label in labels.items() if "cancer" in label.casefold())
    bn_scenarios.set_scenario("Smoker", observe=[f"{labels[smoker]}={net.states[smoker][0]}"], root=root)
    state = net.states[cancer][0]
    plain = model_tests.add_test("magnitude", observe={"target": cancer, "state": state}, minimum=0,
                                 rationale="r", root=root)[0]
    given = model_tests.add_test("magnitude", observe={"target": cancer, "state": state}, scenario="Smoker",
                                 minimum=0, rationale="r", root=root)[0]
    found = {s.test.id: s for s in model_tests.run_tests([plain.id, given.id], root=root)[0]}
    assert found[given.id].run.measured != pytest.approx(found[plain.id].run.measured)

    bn_scenarios.set_scenario("Other", soft=[f"{labels[smoker]}={net.states[smoker][0]}:0.8"], root=root)
    with pytest.raises(ValueError, match="a test can't start from"):
        model_tests.add_test("magnitude", observe={"target": cancer, "state": state}, scenario="Other",
                             minimum=0, rationale="r", root=root)


def test_a_choice_test_holds_the_model_to_the_option_it_must_choose(tmp_path: Path, git_identity) -> None:
    from latris.operations import contract
    from latris.repo.layout import ProjectPaths
    from latris.schema.contract import ContractOutput
    from latris.testing import build_example

    root = build_example("mcda", tmp_path / "mcda")
    predictor = contract.predictor_for("mcda", ProjectPaths(root))
    top = next(c for c in predictor.outputs() if "choice" in c.kinds)
    total = next(c for c in predictor.outputs() if "choice" not in c.kinds)
    best = predictor.run({}, {}, [ContractOutput(
        name="best", target_id=top.target_id, cell=top.cell, kind="choice")]).outputs["best"]
    other = next(o for o in top.states if o != best)

    right = model_tests.add_test("choice", observe={"target": "model"}, choice=best.upper(),
                                 rationale="The panel's ranking.", root=root)[0]
    assert right.statement == f"{top.label} is {best.upper()}"
    wrong = model_tests.add_test("choice", observe={"target": "model"}, choice=other, rationale="r", root=root)[0]
    found = {s.test.id: s for s in model_tests.run_tests([right.id, wrong.id], root=root)[0]}
    assert found[right.id].state == "passed" and found[right.id].run.detail == f"The model chooses {best}."
    assert found[wrong.id].state == "failed"
    assert found[wrong.id].run.detail == f"The model chooses {best}; the test expects {other}."

    with pytest.raises(ValueError, match="is not one of the options"):
        model_tests.add_test("choice", observe={"target": "model"}, choice="Nowhere", rationale="r", root=root)
    with pytest.raises(ValueError, match="is not a choice the model makes: read Top option"):
        model_tests.add_test("choice", observe={"target": total.target_id, "cell": total.cell}, choice=best,
                             rationale="r", root=root)
    with pytest.raises(ValueError, match="names the option"):
        model_tests.add_test("choice", observe={"target": "model"}, rationale="r", root=root)
    with pytest.raises(ValueError, match="no use for an option to be chosen"):
        model_tests.add_test("magnitude", observe={"target": total.target_id, "cell": total.cell}, minimum=0,
                             choice=best, rationale="r", root=root)

    fixed, _ = model_tests.edit_test(wrong.id, criterion={"choice": best}, root=root)
    assert fixed.criterion.choice == best


def test_a_spec_carries_a_tests_scenario_and_what_was_said_about_the_test(project: Path, tmp_path: Path) -> None:
    from latris.operations.provenance import add_assumption, log_decision
    from latris.operations.share_link import export_spec
    from latris.schema.provenance import Assumption, Decision

    eq.set_scenario("Flood", ["Depth=3 m"], root=project)
    retired = _add(project, "magnitude", minimum=0)
    model_tests.retire_test(retired.id, "Says nothing.", root=project)
    _deeper(project)
    flood = model_tests.add_test("magnitude", observe={"target": "Discharge"}, scenario="Flood", minimum=21,
                                 maximum=22, rationale="The flood of record.", root=project)[0]
    add_assumption("The gauge was read at the flood's peak.", "The record says so.", target_id=flood.id,
                   root=project)

    from latris.operations.findings import record_new_finding
    from latris.operations.scenarios import saved
    from latris.repo.layout import ProjectPaths

    finding, _ = record_new_finding("The channel carries the flood of record.", "inference", MT, root=project)
    [(_, scenario)] = saved(ProjectPaths(project))
    add_assumption("The flood of record is the largest the reach will see.", "No larger one in 80 years.",
                   target_id=scenario.id, root=project)
    add_assumption("Carrying it means no overtopping.", "The banks are level.", target_id=finding.id, root=project)
    log_decision("Hold the flood to the record, not the design value.", "The record is what happened.",
                 target_id=flood.id, root=project)

    _, spec = export_spec(root=project)
    assert [t.scenario for t in spec.tests] == [None, "Flood"]
    assert [a.target for a in spec.assumptions[-3:]] == ["tests[2]", "scenario: Flood", "findings[1]"]
    assert spec.decisions[-1].target == "tests[2]"

    copy, result = _copy(spec, tmp_path)
    assert result.tests_summary == "2 tests: 2 passed."
    there = model_tests.standings(root=copy)[1].test
    assert there.setup.scenario is not None and there.setup.scenario != flood.setup.scenario
    from latris.operations import provenance as _entries
    from latris.operations.findings import list_findings

    about = [a.target_id for a in _entries.load_entries(ProjectPaths(copy), Assumption).entries[-3:]]
    assert about == [there.id, there.setup.scenario, list_findings(model_type=MT, root=copy)[0].id]
    assert _entries.load_entries(ProjectPaths(copy), Decision).entries[-1].target_id == there.id

    spec.assumptions[-1].target = "tests[5]"
    from latris.operations.build import build_from_spec
    from latris.operations.init import init_project as init

    init(tmp_path / "bad", statement="s")
    with pytest.raises(ValueError, match=r"the spec has no tests\[5\] \(it has 2 tests\)"):
        build_from_spec(spec, root=tmp_path / "bad")
