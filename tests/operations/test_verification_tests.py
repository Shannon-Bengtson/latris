"""Verification tests: the checks Latris makes of a model itself and reports as tests
(docs/engineering/MODEL_TESTING.md → "Verification")."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import equation_model as eq
from latris.operations import formalisms, model_tests, test_kinds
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
    assert automatic == {"units", "conservation", "step-size"}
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
