"""A library model's checks carried into the project started from it as comparison tests
(docs/engineering/MODEL_TESTING.md → "Comparison tests")."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from latris.operations import library, model_tests, test_kinds
from latris.repo.layout import ProjectPaths


def _built(tmp_path_factory, model_id: str) -> Path:
    with pytest.MonkeyPatch.context() as mp:
        for who in ("AUTHOR", "COMMITTER"):
            mp.setenv(f"GIT_{who}_NAME", "Test Runner")
            mp.setenv(f"GIT_{who}_EMAIL", "test-runner@example.invalid")
        root = tmp_path_factory.mktemp("library") / model_id
        library.new_project(model_id, root)
        return root


@pytest.fixture(scope="module")
def built_sir(tmp_path_factory) -> Path:
    return _built(tmp_path_factory, "sir-epidemic")


@pytest.fixture(scope="module")
def built_dag(tmp_path_factory) -> Path:
    return _built(tmp_path_factory, "pearl-backdoor")


@pytest.fixture
def sir(built_sir: Path, tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "sir"
    shutil.copytree(built_sir, root)
    monkeypatch.chdir(root)
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, register: [])
    return root


@pytest.fixture
def dag(built_dag: Path, tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "dag"
    shutil.copytree(built_dag, root)
    monkeypatch.chdir(root)
    return root


def _checks(root: Path) -> list[model_tests.Standing]:
    return [s for s in model_tests.standings(root=root) if s.test.kind == "library-check"]


def test_a_project_started_from_the_library_has_its_checks_as_tests(sir: Path) -> None:
    found = _checks(sir)
    assert [s.test.library.check_id for s in found] == [c.id for c in library.get_checks("sir-epidemic")]
    assert all(s.state == "passed" and s.test.origin == "imported" and s.test.checked is None for s in found)
    peak = next(s for s in found if s.test.library.check_id == "peak-prevalence")
    assert peak.test.statement == "Most people infectious at once"
    assert peak.test.library.result_kind and peak.test.library.analysis_key
    assert peak.criterion.startswith("Most people infectious at once: 153,431 (within ")
    assert peak.run.detail.startswith("It is 153,4") and "the source gives 153,431" in peak.run.detail
    assert test_kinds.kind("library-check").step == "test.comparison"


def test_a_changed_model_is_inconclusive_until_the_result_is_brought_up_to_date(sir: Path) -> None:
    """A test never runs an analysis: it says which result is out of date."""
    from latris.operations import sd as sd_ops

    sd_ops.set_constant("Contact rate", 0.9, "1/day", root=sir)
    assert all(s.state == "not-run" for s in _checks(sir))
    found, _ = model_tests.run_tests(root=sir)
    assert all(s.state == "inconclusive" and "recorded for an earlier model" in s.run.detail for s in found)
    settings = {"initial_time": 0, "final_time": 300, "dt": 0.125, "saveper": 0.125, "method": "rk4",
                "time_units": "day"}
    payload, runs = sd_ops.simulate_scenarios([], [], **settings, root=sir)
    sd_ops.record_comparison(payload, runs, root=sir)
    found, _ = model_tests.run_tests(root=sir)
    assert {s.state for s in found} == {"failed"}  # the model is no longer the source's


def test_a_check_of_the_structure_reads_the_model_itself(dag: Path) -> None:
    from latris.operations import edges as edge_ops

    found = _checks(dag)
    assert found and all(s.state == "passed" for s in found)
    holds = next(s for s in found if s.test.library.check_id == library.get_checks("pearl-backdoor")[0].id)
    assert holds.test.library.result_kind is None and holds.run.detail == "It holds, as the source says."
    edge_ops.add_edge("X1", "Xj", kind="causal", root=dag)  # a new backdoor path
    after, _ = model_tests.run_tests([s.test.id for s in found], root=dag)
    assert "failed" in {s.state for s in after}
    assert any(s.run.detail == "It no longer holds in this model." for s in after if s.state == "failed")


def test_nobody_writes_or_rewrites_one(sir: Path) -> None:
    with pytest.raises(ValueError, match="nobody writes a library-check test: it comes with a project started"):
        model_tests.add_test("library-check", observe={"target": "Infectious"}, rationale="Because.", root=sir)
    test = _checks(sir)[0].test
    with pytest.raises(ValueError, match="the library model's check"):
        model_tests.edit_test(test.id, criterion={"equals": 1.0}, root=sir)
    retired, _ = model_tests.retire_test(test.id, rationale="We have changed the population on purpose.", root=sir)
    assert retired.retired is not None and len(_checks(sir)) == 2


def test_it_stays_behind_in_a_spec_and_the_report_says_who_set_it(sir: Path) -> None:
    from latris.exporters import markdown
    from latris.operations.share_link import export_spec

    _, spec = export_spec(root=sir)
    assert spec.tests == []
    report = markdown.render(ProjectPaths(sir), pack="audit", ai=False)
    section = report[report.index("## Model testing"):]
    assert "### Comparison tests" in section and "the library (Test Runner loaded the model)" in section


def test_a_check_gone_from_the_library_is_inconclusive(sir: Path, monkeypatch) -> None:
    from latris.operations import replications as reps

    rep = reps.get_replication("sir-epidemic")
    monkeypatch.setattr(reps, "get_replication", lambda rep_id: rep.model_copy(update={"checks": rep.checks[1:]}))
    found, _ = model_tests.run_tests([_checks(sir)[0].test.id], root=sir)
    assert found[0].state == "inconclusive" and "has no check" in found[0].run.detail
    assert "no longer in this Latris's library" in found[0].criterion
