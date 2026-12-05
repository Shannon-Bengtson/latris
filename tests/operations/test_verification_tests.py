"""Verification tests: the checks Latris makes of a model itself and reports as tests
(docs/engineering/MODEL_TESTING.md → "Verification")."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import equation_model as eq
from latris.operations import formalisms, model_tests, ranges, test_kinds
from latris.operations import nodes as node_ops
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.testing import build_example


def _by_kind(root: Path) -> dict[str, model_tests.Standing]:
    return {s.test.kind: s for s in model_tests.standings(root=root)}


@pytest.fixture
def sd(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = build_example("sd_calibration", tmp_path / "sd")
    monkeypatch.chdir(root)
    return root


def test_latris_adds_the_checks_a_model_type_has_when_tests_run(sd: Path) -> None:
    assert model_tests.standings(root=sd) == []  # reading adds nothing
    found, sha = model_tests.run_tests(root=sd)
    assert sha and {s.test.kind for s in found} >= {"units", "step-size"}
    units = _by_kind(sd)["units"]
    assert (units.test.origin, units.confirmed, units.state) == ("computed", "latris", "passed")
    assert units.test.statement == "Every equation is dimensionally consistent."
    assert "dimensionally consistent" in units.run.detail
    step = _by_kind(sd)["step-size"]
    assert step.state == "passed" and step.run.detail.startswith("Halving the time step (")

    again, _ = model_tests.run_tests(root=sd)  # they are added once
    assert len(again) == len(found) and len(model_tests.load(_paths(sd)).tests) == len(found)


def _paths(root: Path):
    from latris.repo.layout import ProjectPaths

    return ProjectPaths(root)


def test_a_retired_check_is_not_added_again(sd: Path) -> None:
    model_tests.run_tests(root=sd)
    units = _by_kind(sd)["units"]
    model_tests.retire_test(units.test.id, "Units are checked elsewhere.", root=sd)
    found, _ = model_tests.run_tests(root=sd)
    assert "units" not in {s.test.kind for s in found}


def test_nobody_writes_or_edits_a_verification_test(sd: Path) -> None:
    with pytest.raises(ValueError, match="nobody writes a units test"):
        model_tests.add_test("units", observe={"target": "x"}, rationale="x", root=sd)
    model_tests.run_tests(root=sd)
    with pytest.raises(ValueError, match="Latris's own check"):
        model_tests.edit_test(_by_kind(sd)["units"].test.id, statement="x", root=sd)


def test_running_named_tests_adds_no_checks(sd: Path) -> None:
    model_tests.run_tests(root=sd)
    units = _by_kind(sd)["units"]
    model_tests.retire_test(_by_kind(sd)["step-size"].test.id, "Not now.", root=sd)
    found, _ = model_tests.run_tests([units.test.id], root=sd)
    assert [s.test.kind for s in found] == ["units"]


def test_a_check_is_inconclusive_while_the_model_is_incomplete(tmp_path: Path, git_identity) -> None:
    root = tmp_path / "half"
    init_project(root, statement="?")
    update_selected_models(["equation_model"], root=root)
    for label in ("Depth", "Area"):
        node_ops.add_node(label, root=root)
    eq.set_value("Depth", 1.5, "m", role="input", root=root)  # Area has no formula yet
    found, _ = model_tests.run_tests(root=root)
    assert [(s.test.kind, s.state) for s in found] == [("units", "inconclusive")]
    assert "it is not complete" in found[0].run.detail

    eq.set_formula("Area", "depth * depth", "m**2", role="output", root=root)
    found, _ = model_tests.run_tests(root=root)
    assert found[0].state == "passed" and found[0].run.detail == "Every formula is dimensionally consistent."


def test_conservation_is_checked_where_a_type_declares_it(tmp_path: Path, git_identity) -> None:
    from latris.operations import library

    library.new_project("asia", tmp_path / "asia")
    markov = build_example("markov", tmp_path / "markov")
    for root, model_type, said in ((tmp_path / "asia", "bn", "Every row of every probability table sums to one."),
                                   (markov, "markov", "The starting cohort sums to one")):
        found, _ = model_tests.run_tests(root=root)
        kept = {(s.test.model_type, s.test.kind): s for s in found}[(model_type, "conservation")]
        assert kept.state == "passed" and kept.run.detail.startswith(said), kept.run.detail


def test_an_event_tree_sequences_sum_to_one_and_a_tree_missing_a_probability_is_undecided(
        tmp_path: Path, git_identity) -> None:
    from latris.operations import event_tree
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import dump_model, load_model
    from latris.schema.event_tree import ETProbabilitySet

    root = build_example("event_tree", tmp_path / "et")
    found, _ = model_tests.run_tests(root=root)
    kept = _by_kind(root)["conservation"]
    n = len(event_tree.analyse(root=root)["sequences"])
    assert kept.state == "passed" and kept.run.detail == f"The {n} sequences' probabilities sum to one."

    path = event_tree._store.path(ProjectPaths(root), "probability")
    values = load_model(ETProbabilitySet, path)
    del values.entries[0]
    dump_model(values, path)
    found, _ = model_tests.run_tests(root=root)
    kept = {s.test.kind: s for s in found}["conservation"]
    assert kept.state == "inconclusive" and "missing" in kept.run.detail, kept.run.detail


def test_a_stock_declared_non_negative_is_watched_and_one_that_is_not_is_left_alone(tmp_path: Path, git_identity
                                                                                    ) -> None:
    from latris.operations import library

    library.new_project("bass-diffusion", tmp_path / "bass")
    found, _ = model_tests.run_tests(root=tmp_path / "bass")
    kept = {s.test.kind: s for s in found}
    assert kept["conservation"].run.detail.startswith("The 2 stocks declared non-negative stayed so over the run")
    assert kept["step-size"].state == "passed"

    plain = build_example("sd_calibration", tmp_path / "plain")  # no stock declared non-negative: nothing to hold
    assert "conservation" not in {s.test.kind for s in model_tests.run_tests(root=plain)[0]}


def test_every_declared_check_names_a_verification_kind_and_can_decide() -> None:
    automatic = {k.name for k in test_kinds.kinds() if k.automatic}
    assert automatic == {"units", "conservation", "step-size", "reproduces", "convergence"}
    assert all(k.step == "test.verification" for k in test_kinds.kinds() if k.automatic)
    for plugin in formalisms.all_formalisms():
        assert set(plugin.verification) <= automatic, plugin.model_type
        for name, check in plugin.verification.items():
            assert (check.run is None) != (not check.gap_types), (plugin.model_type, name)  # one way or the other
            if check.gap_types:
                assert check.passed and plugin.structure_problems is not None
                known = {g for gaps in plugin.validators.values() for g in gaps}
                assert set(check.gap_types) <= known, (plugin.model_type, name)
    assert test_kinds.kind("units").unable("bn").startswith("bn has no units check. The model types that do:")


def test_the_report_names_latris_as_who_set_a_check(sd: Path) -> None:
    from latris.exporters import markdown

    model_tests.run_tests(root=sd)
    report = markdown.render(_paths(sd), pack="audit", ai=False)
    assert "### Verification" in report and "| Latris |" in report


def test_a_recorded_result_is_run_again_and_nothing_is_recorded(sd: Path, tmp_path: Path) -> None:
    """With no result on the record there is nothing to run again; with some, the check re-runs each,
    compares the numbers and leaves the record as it was. A result recorded later makes the run out of date."""
    from latris.operations import analysis_results
    from latris.operations.analysis_replay import run_analysis
    from latris.schema.build_spec import make_analysis

    bare = tmp_path / "bare"
    init_project(bare, statement="Nothing run yet.")
    update_selected_models(["sd"], root=bare)
    model_tests.run_tests(root=bare)
    assert "reproduces" not in _by_kind(bare)

    run_analysis(make_analysis(kind="simulate"), root=sd)
    before = len(analysis_results.list_results(root=sd))
    model_tests.run_tests(root=sd)
    kept = _by_kind(sd)["reproduces"]
    assert kept.state == "passed", kept.run.detail
    assert kept.run.detail == (f"The {before} recorded results came out the same when run again, recording "
                               "nothing.")
    assert len(analysis_results.list_results(root=sd)) == before

    run_analysis(make_analysis(kind="sensitivity", variable="Members"), root=sd)
    assert _by_kind(sd)["reproduces"].stale
    model_tests.run_tests(root=sd)
    assert _by_kind(sd)["reproduces"].run.detail.startswith(f"The {before + 1} recorded results came out the same")


def test_a_result_that_no_longer_comes_out_the_same_fails(sd: Path, monkeypatch) -> None:
    import json

    from latris.operations import analysis_results
    from latris.operations.analysis_replay import run_analysis
    from latris.repo.layout import ProjectPaths
    from latris.schema.build_spec import make_analysis

    run_analysis(make_analysis(kind="simulate"), root=sd)
    run = analysis_results.list_results(root=sd)[-1][0]
    artifact = ProjectPaths(sd).root / run.output_artifacts[0]
    stored = json.loads(artifact.read_text(encoding="utf-8"))

    def nudge(x):  # the first number found in the stored result
        for k, v in (x.items() if isinstance(x, dict) else enumerate(x)):
            if isinstance(v, float) and v:
                x[k] = v * 1.5
                return True
            if isinstance(v, dict | list) and nudge(v):
                return True
        return False

    assert nudge(stored["result"])
    artifact.write_text(json.dumps(stored), encoding="utf-8")
    model_tests.run_tests(root=sd)
    kept = _by_kind(sd)["reproduces"]
    assert kept.state == "failed" and "1 value came out different" in kept.run.detail, kept.run.detail


def _channel(root: Path) -> Path:
    """Discharge = velocity × width × depth, with the depth uncertain."""
    init_project(root, statement="How much water can this channel carry?")
    update_selected_models(["equation_model"], root=root)
    for label in ("Depth", "Width", "Velocity", "Discharge"):
        node_ops.add_node(label, root=root)
    eq.set_value("Depth", 1.5, "m", role="input", root=root)
    eq.set_value("Width", 8, "m", role="input", root=root)
    eq.set_value("Velocity", 0.9, "m/s", role="parameter", root=root)
    eq.set_formula("Discharge", "velocity * width * depth", "m**3/s", role="output", root=root)
    ranges.set_range("equation_model", "Depth", "uniform", {"min": 1.0, "max": 2.0}, rationale="The gauge's range.", root=root)
    return root


def test_a_sampled_result_is_held_to_another_seed_and_twice_the_samples(tmp_path: Path, git_identity) -> None:
    """Ten random draws don't pin a mean down; two thousand stratified ones do. Nothing is recorded by the
    check, and a model with no sampled result has no such test."""
    from latris.operations import analysis_results
    from latris.operations.analysis_replay import run_analysis
    from latris.schema.build_spec import make_analysis

    root = _channel(tmp_path / "channel")
    run_analysis(make_analysis(kind="eq_evaluate"), root=root)
    model_tests.run_tests(root=root)
    assert "reproduces" in _by_kind(root) and "convergence" not in _by_kind(root)

    run_analysis(make_analysis(kind="eq_monte_carlo", runs=10, seed=1, sampling="random"), root=root)
    before = len(analysis_results.list_results(root=root))
    model_tests.run_tests(root=root)
    few = _by_kind(root)["convergence"]
    assert few.state == "failed", few.run.detail
    assert "moved by more than 5% of their interval's width" in few.run.detail
    assert few.run.detail.endswith("More samples would steady it.")
    assert len(analysis_results.list_results(root=root)) == before

    run_analysis(make_analysis(kind="eq_monte_carlo", runs=2000, seed=1, sampling="lhs"), root=root)
    assert _by_kind(root)["convergence"].stale  # another result is on the record
    model_tests.run_tests(root=root)
    many = _by_kind(root)["convergence"]
    assert many.state == "passed", many.run.detail
    assert many.run.detail.startswith("The 1 sampled result held with another seed and at another sample size")


def test_what_counts_as_a_reported_number() -> None:
    """A mean beside both ends of an interval, and a share of the variance; not an input's sampled range,
    which has ends and no mean. A number that can't move (no width) must stay where it was."""
    from latris.operations.test_kinds import verification

    found = verification._summaries({
        "labels": {"node_1": "Load"},
        "end": {"node_1": {"mean": 5.0, "p50": 5.1, "p2.5": 3.0, "p97.5": 7.0, "baseline": 5.0}},
        "outputs": [{"output": "Risk", "mean": 0.2, "p5": 0.1, "p95": 0.3, "point": 0.2}],
        "drivers": [{"input": "Valve", "p5": 0.0, "p95": 1.0}],
        "indices": [{"input": "X1", "S1": 0.3, "ST": 0.5, "S1_conf": 0.05, "p5": -3, "p95": 3}],
    })
    assert set(found) == {"end.Load.mean", "end.Load.p50", "end.Load.p2.5", "end.Load.p97.5", "outputs[Risk].mean",
                          "outputs[Risk].p5", "outputs[Risk].p95", "indices[X1].S1", "indices[X1].ST"}
    assert found["end.Load.mean"] == ([5.0], 4.0) and found["indices[X1].S1"] == ([0.3], 1.0)
    was = {"a": ([5.0], 4.0), "b": ([1.0], 0.0)}
    assert verification._moved(was, {"a": ([5.1], 9.0), "b": ([1.0], 0.0)})[:2] == (2, 0)
    assert verification._moved(was, {"a": ([5.3], 4.0), "b": ([1.5], 0.0)})[:2] == (2, 2)
