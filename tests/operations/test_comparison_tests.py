"""Comparison tests: the model's result against a result from somewhere else
(docs/engineering/MODEL_TESTING.md → "Comparison tests")."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import library, model_tests, test_kinds
from latris.operations import provenance as entries
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.schema.provenance import Evidence

# One xdist worker runs the whole file, so its module fixtures build their projects once per run rather
# than once per worker (docs/engineering/TESTING.md, "Speed").
pytestmark = pytest.mark.xdist_group("comparison-tests")

SOURCE = "kermack1927"
WHY = "The paper's final size relation (p. 713)."


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    """The Kermack–McKendrick epidemic from the library, built once: its source is in the references."""
    root = tmp_path_factory.mktemp("library") / "sir"
    with pytest.MonkeyPatch.context() as mp:
        for who in ("AUTHOR", "COMMITTER"):
            mp.setenv(f"GIT_{who}_NAME", "Test Runner")
            mp.setenv(f"GIT_{who}_EMAIL", "test-runner@example.invalid")
        # The checks the library model brings as tests have their own file (test_library_check_tests.py).
        mp.setattr(library, "_keep_checks", lambda rep, root, runs: None)
        library.new_project("sir-epidemic", root)
    return root


@pytest.fixture
def sir(built: Path, tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "sir"
    shutil.copytree(built, root)
    monkeypatch.chdir(root)
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, register: [])
    return root


def _final_size(root: Path, **kwargs) -> model_tests.ModelTest:
    said = {"observe": {"target": "Recovered"}, "equals": 796815.55, "tolerance": "0.1%", "source": SOURCE,
            "rationale": WHY, **kwargs}
    test, _ = model_tests.add_test("published-value", root=root, **said)
    return test


def _cited(root: Path, test_id: str) -> list[Evidence]:
    return [e for e in entries.load_entries(ProjectPaths(root), Evidence).entries if e.target_id == test_id]


def test_a_published_value_test_holds_an_output_to_what_a_source_reports(sir: Path) -> None:
    kind = test_kinds.kind("published-value")
    assert (kind.step, kind.cites, kind.automatic) == ("test.comparison", True, False)
    before = git.head_sha(sir)
    test = _final_size(sir)
    assert test.statement == "Recovered (final) is 796,816, as the source reports (within 0.1%)"
    # The citation is evidence on the test's criterion, recorded in the commit that added the test.
    [cited] = _cited(sir, test.id)
    assert (cited.bibkey, cited.attribute, cited.stance) == (SOURCE, "criterion", "for")
    assert git.head_sha(sir) != before and git.recent_commits(sir, 2)[1]["sha"] == before

    [s], _ = model_tests.run_tests(root=sir)
    assert s.state == "passed"
    assert s.run.detail.startswith("It is 796,816 person; the source reports 796,816 person (within 0.1%)")


def test_a_published_value_the_model_misses_fails_and_says_both_numbers(sir: Path) -> None:
    test = _final_size(sir, observe={"target": "Infectious", "metric": "peak"}, equals=150000, tolerance=1000)
    [s], _ = model_tests.run_tests([test.id], root=sir)
    assert s.state == "failed"
    assert s.run.detail == "It is 153,431 person; the source reports 150,000 person (within 1,000 person)."


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"source": None}, "names the source that reports the value"),
    ({"source": "nobody2020"}, "unknown reference 'nobody2020'"),
    ({"tolerance": None}, "says how close counts"),
    ({"equals": None}, "says the value the source reports"),
    ({"expect": "increases"}, "has no use for a direction"),
])
def test_a_published_value_test_needs_its_source_its_value_and_a_tolerance(sir: Path, kwargs, message) -> None:
    before = git.head_sha(sir)
    with pytest.raises(ValueError, match=message):
        _final_size(sir, **kwargs)
    assert git.head_sha(sir) == before and not git.has_uncommitted_changes(sir)  # nothing is left behind
    assert model_tests.load(ProjectPaths(sir)).tests == []


def test_any_kind_of_test_can_cite_where_its_criterion_comes_from(sir: Path) -> None:
    test, _ = model_tests.add_test("magnitude", observe={"target": "Infectious", "metric": "peak"}, maximum=200000,
                                   source=SOURCE, rationale="The paper's peak, with room.", root=sir)
    assert [e.bibkey for e in _cited(sir, test.id)] == [SOURCE]


def test_a_spec_carries_the_source_and_the_copy_cites_it(sir: Path, tmp_path: Path) -> None:
    from latris.operations.build import build_from_spec
    from latris.operations.init import init_project
    from latris.operations.share_link import export_spec

    _final_size(sir)
    _, spec = export_spec(root=sir)
    assert [(t.kind, t.source) for t in spec.tests] == [("published-value", SOURCE)]

    copy = tmp_path / "copy"
    init_project(copy, statement="How big is the epidemic?")
    result = build_from_spec(spec, root=copy)
    assert len(result.tests) == 1 and not [n for n in result.notes if n.startswith("tests")]
    there = model_tests.standing(result.tests[0], root=copy)
    assert there.state == "passed" and [e.bibkey for e in _cited(copy, there.test.id)] == [SOURCE]


def test_the_report_puts_the_test_under_comparison_tests_with_its_source(sir: Path) -> None:
    from latris.exporters import markdown

    _final_size(sir)
    model_tests.run_tests(root=sir)
    report = markdown.render(ProjectPaths(sir), pack="audit", ai=False)
    section = report[report.index("## Model testing"):]
    assert "### Comparison tests" in section
    assert "Comparison tests" not in section[section.index("### What was not tested"):]
    assert "Kermack" in section  # what is recorded about the test, beside it


def test_from_the_command_line(sir: Path) -> None:
    runner = CliRunner()
    made = runner.invoke(app, ["test", "add", "published-value", "--observe", "Recovered", "--equals", "796815.55",
                               "--tolerance", "0.1%", "--source", SOURCE, "--rationale", WHY])
    assert made.exit_code == 0, made.output
    assert "as the source reports" in made.output
    listed = runner.invoke(app, ["test", "kinds"])
    assert "published-value" in listed.output
    refused = runner.invoke(app, ["test", "add", "published-value", "--observe", "Recovered", "--equals", "1",
                                  "--tolerance", "1", "--rationale", WHY])
    assert refused.exit_code != 0 and "names the source" in refused.output


# ── agreement between two model types ────────────────────────────────


@pytest.fixture(scope="module")
def two_types(tmp_path_factory) -> Path:
    """The example with a system dynamics model and a Bayesian network drawn from one model map."""
    from latris.testing import build_example

    with pytest.MonkeyPatch.context() as mp:
        for who in ("AUTHOR", "COMMITTER"):
            mp.setenv(f"GIT_{who}_NAME", "Test Runner")
            mp.setenv(f"GIT_{who}_EMAIL", "test-runner@example.invalid")
        return build_example("system", tmp_path_factory.mktemp("two") / "system")


@pytest.fixture
def system(two_types: Path, tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "system"
    shutil.copytree(two_types, root)
    monkeypatch.chdir(root)
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, register: [])
    return root


def _agree(root: Path, air: str = "poor", **kwargs) -> model_tests.ModelTest:
    said = {
        "observe": {"target": "PM2.5 Load"}, "changes": [{"target": "Emission Rate", "by": "+20%"}],
        "other": {"model_type": "bn", "observe": {"target": "Respiratory Health", "state": "poor"},
                  "changes": [{"target": "Air Quality Index", "to": air}]},
        "rationale": "Dirtier air is worse for health, however it is modelled.", "model_type": "sd", **kwargs}
    test, _ = model_tests.add_test("agreement", root=root, **said)
    return test


def test_two_model_types_are_held_to_move_the_same_way(system: Path) -> None:
    test = _agree(system)
    assert test.other is not None and (test.model_type, test.other.model_type) == ("sd", "bn")
    assert test.statement == (
        "With Emission Rate +20% in System Dynamics; Air Quality Index = poor in Bayesian Network: "
        "PM2.5 Load (final) in System Dynamics and P(Respiratory Health = poor) in Bayesian Network "
        "move the same way")
    [s], _ = model_tests.run_tests(root=system)
    assert s.state == "passed", s.run.detail
    assert s.run.detail.startswith("In System Dynamics it rose (")
    assert "in Bayesian Network it rose (" in s.run.detail

    other = _agree(system, air="good")
    [s], _ = model_tests.run_tests([other.id], root=system)
    assert s.state == "failed" and "in Bayesian Network it fell (" in s.run.detail


def test_a_change_to_either_model_type_makes_the_run_one_of_an_earlier_model(system: Path) -> None:
    from latris.operations import sd

    test = _agree(system)
    plain, _ = model_tests.add_test("magnitude", observe={"target": "Respiratory Health", "state": "poor"},
                                    maximum=1, rationale="A probability.", model_type="bn", root=system)
    model_tests.run_tests(root=system)
    assert {s.state for s in model_tests.standings(root=system)} == {"passed"}
    sd.set_constant("Emission Rate", 130.0, "tonne/year", root=system)
    by_id = {s.test.id: s for s in model_tests.standings(root=system)}
    assert by_id[test.id].state == "not-run" and by_id[test.id].stale  # it reads the system dynamics model too
    assert by_id[plain.id].state == "passed"  # the network is as it was


def test_two_outputs_in_the_same_units_are_held_to_the_same_value(system: Path) -> None:
    said = {"observe": {"target": "Stagnation Effect"}, "changes": []}
    close = _agree(system, **said, tolerance=1)
    tight = _agree(system, air="good", **said, tolerance="1%")
    found, _ = model_tests.run_tests(root=system)
    by_id = {s.test.id: s for s in found}
    assert by_id[close.id].state == "passed"
    assert by_id[close.id].run.detail == ("It is 0.5 in System Dynamics and 0.5 in Bayesian Network: "
                                          "0 apart (within 1).")
    assert by_id[tight.id].state == "failed" and "(within 1% of the larger)" in by_id[tight.id].run.detail
    assert "take the same value (within 1)" in close.statement


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"other": None}, "names the other model type"),
    ({"other": {"model_type": "sd", "observe": {"target": "PM2.5 Load"}}, "tolerance": 1}, "names the same one twice"),
    ({"other": {"model_type": "cld", "observe": {"target": "PM2.5 Load"}}, "tolerance": 1}, "cld"),
    ({"other": {"model_type": "bn", "observe": {"target": "Respiratory Health", "state": "poor"}}},
     "says what must agree"),
    ({"tolerance": 5}, "in different units"),
    ({"expect": "increases"}, "has no use for a direction"),
    ({"other": {"model_type": "bn", "observe": {"target": "Respiratory Health"},
                "changes": [{"target": "Air Quality Index", "to": "poor"}]}}, "say which state"),
])
def test_an_agreement_test_that_cannot_run_as_written_is_refused(system: Path, kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        _agree(system, **kwargs)
    assert model_tests.load(ProjectPaths(system)).tests == []


def test_a_test_of_two_model_types_stays_behind_when_one_type_is_exported(system: Path) -> None:
    from latris.operations.share_link import export_spec

    _agree(system)
    _, spec = export_spec(model_type="sd", root=system)
    assert spec.tests == []


def test_agreement_from_the_command_line_and_over_http(system: Path) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    made = CliRunner().invoke(app, [
        "test", "add", "agreement", "-m", "sd", "--observe", "PM2.5 Load", "--change", "Emission Rate=+20%",
        "--with-type", "bn", "--with-observe", "Respiratory Health", "--with-state", "poor",
        "--with-set", "Air Quality Index=poor", "--rationale", "Dirtier air is worse for health."])
    assert made.exit_code == 0, made.output
    stray = CliRunner().invoke(app, ["test", "add", "magnitude", "-m", "sd", "--observe", "PM2.5 Load", "--max", "1",
                                     "--with-state", "poor", "--rationale", "x"])
    assert stray.exit_code != 0 and "describe the other model type" in stray.output

    client = TestClient(create_app(project_root=system))
    resp = client.post("/api/tests", json={
        "kind": "agreement", "model_type": "sd", "observe": {"target": "PM2.5 Load"},
        "changes": [{"target": "Emission Rate", "by": "+20%"}], "rationale": "Dirtier air is worse for health.",
        "other": {"model_type": "bn", "observe": {"target": "Respiratory Health", "state": "poor"},
                  "changes": [{"target": "Air Quality Index", "to": "good"}]}})
    assert resp.status_code == 201, resp.text
    assert resp.json()["result"]["other"]["model_type"] == "bn"
    ran = client.post("/api/tests/run", json={}).json()["result"]
    assert [t["state"] for t in ran["ran"]] == ["passed", "failed"]
