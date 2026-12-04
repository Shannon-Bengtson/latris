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
