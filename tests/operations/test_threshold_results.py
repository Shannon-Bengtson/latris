"""Results read against the recorded decision thresholds (``operations/threshold_results.py``).

The figures are checked against what the analyses already give without a threshold: the base case's side
against the simulation's own series, the default Monte Carlo share against the share computed with the
same threshold typed on the command.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.exporters import markdown as md_exporter
from latris.operations import library, thresholds
from latris.operations.analysis_results import report_results
from latris.operations.interpret import save_interpretation
from latris.operations.result_claims import claims_by_section
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import ProjectFoundation
from latris.schema.interpretation import InterpretationStore, InterpretSection

runner = CliRunner()
RUNS = "40"


def _cli(root: Path, *args: str) -> str:
    here = os.getcwd()
    os.chdir(root)
    try:
        got = runner.invoke(app, list(args), catch_exceptions=False)
    finally:
        os.chdir(here)
    assert got.exit_code == 0, got.output
    return got.output


def _sir(base: Path, with_threshold: bool) -> Path:
    root = base / "sir"
    library.new_project("sir-epidemic", root)
    _cli(root, "range", "set", "Contact rate", "triangular", "--min", "0.3", "--mode", "0.5", "--max", "0.6")
    if with_threshold:
        thresholds.add_threshold("Recovered", "above", 700_000, units="person", time=100, root=root)
    return root


@pytest.fixture
def sir(built_once) -> Path:
    return built_once(lambda base: _sir(base, True))


@pytest.fixture
def sir_plain(built_once) -> Path:
    return built_once(lambda base: _sir(base, False))


def _latest(root: Path, kind: str) -> dict:
    found = [r for r in report_results(root=root) if r.run.result_kind == kind]
    assert found, kind
    return found[0].payload


def _all_claims(root: Path) -> list[str]:
    """Every claim once (a claim can stand in more than one section)."""
    return list(dict.fromkeys(c for cs in claims_by_section("sd", ProjectPaths(root)).values() for c in cs))


def test_the_base_run_says_which_side_and_by_how_much(sir: Path) -> None:
    _cli(sir, "sd", "simulate")
    p = _latest(sir, "sd-simulation")
    (row,) = p["decision_thresholds"]
    # The simulation's own series, read at time 100 without Latris's threshold code.
    base = p["scenarios"][0]
    recovered = next(v for v, label in p["labels"].items() if label == "Recovered")
    times, series = p["times"], base["series"][recovered]
    i = max(k for k in range(len(times)) if times[k] <= 100)  # the reported times bracketing 100
    value = series[i] + (series[i + 1] - series[i]) * (100 - times[i]) / (times[i + 1] - times[i])
    assert row["value"] == pytest.approx(value, rel=1e-3)
    assert row["met"] is (value > 700_000)
    assert row["margin"] == pytest.approx(abs(value - 700_000), rel=1e-2)
    said = [c for c in _all_claims(sir) if c.startswith("In the base case, Recovered at time 100 is")]
    assert said and ("it meets it" if value > 700_000 else "it does not meet it") in said[0]
    side = "above" if value > 700_000 else "below"
    assert f"{side} the decision threshold (Recovered above 700,000 person at time 100)" in said[0]


def test_a_readers_section_gets_the_base_case_against_the_threshold_in_words(sir: Path) -> None:
    """The sections someone deciding reads take the base case's statement in the reader's form (#409): the
    value and the margin rounded as the reader's form rounds them, the threshold as it was given, and no
    technical statement beside it."""
    from latris.operations import reader

    _cli(sir, "sd", "simulate")
    (row,) = _latest(sir, "sd-simulation")["decision_thresholds"]
    worded = claims_by_section("sd", ProjectPaths(sir), for_reader=True)
    verdict = "it holds" if row["met"] else "it does not hold"
    side = "above" if row["value"] > row["line"] else "below"
    expected = (f"In the base case {verdict}: Recovered is {reader.rounded(row['value'], units='person')}, "
                f"{reader.rounded(row['margin'], units='person')} {side} the line "
                "(Recovered above 700,000 person at time 100).")
    for section in ("answer_to_question", "implications"):
        assert expected in worded[section]
        assert not any(c.startswith("In the base case, Recovered") for c in worded[section])
    # The section itself, as its prompt is given it; the technical statement stays for a modeller's sections.
    from latris.operations.interpret import extract_claims

    answer = extract_claims("answer_to_question", "sd", root=sir)
    assert expected in answer and not any(c.startswith("In the base case, Recovered") for c in answer)
    technical = claims_by_section("sd", ProjectPaths(sir))["answer_to_question"]
    assert any(c.startswith("In the base case, Recovered at time 100 is") for c in technical)


def test_monte_carlo_uses_the_recorded_threshold_and_matches_the_typed_one(sir: Path) -> None:
    _cli(sir, "analyse", "uncertainty", "--runs", RUNS)
    run = next(r.run for r in report_results(root=sir) if r.run.result_kind == "sd-monte-carlo")
    assert "(the recorded decision threshold)" in run.output_summary
    (default,) = _latest(sir, "sd-monte-carlo")["thresholds"]
    assert default["recorded"]["value"] == 700_000
    _cli(sir, "analyse", "uncertainty", "--runs", RUNS, "--threshold", "Recovered > 700000 person at 100")
    (typed,) = _latest(sir, "sd-monte-carlo")["thresholds"]
    assert "recorded" not in typed
    assert (default["met"], default["runs"], default["share"]) == (typed["met"], typed["runs"], typed["share"])


def _restated(claims: list[str]) -> list[str]:
    return [c for c in claims if "700,000" in c or "700000" in c]


def test_a_threshold_changed_in_place_makes_its_statements_out_of_date(sir: Path) -> None:
    _cli(sir, "sd", "simulate")
    _cli(sir, "analyse", "uncertainty", "--runs", RUNS)
    assert len(_restated(_all_claims(sir))) == 2  # the base case's and the Monte Carlo's
    paths = ProjectPaths(sir)
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    foundation.decision_thresholds[0].value = 750_000
    dump_model(foundation, paths.project_yaml)
    claims = _all_claims(sir)
    assert not _restated(claims)  # nothing is said against a number nobody chose any more
    changed = [c for c in claims if "750,000" in c]
    assert len(changed) == 2 and all("was changed after" in c for c in changed)
    # The report's results show the sampled runs without the old row, and say why.
    results = md_exporter.render(ProjectPaths(sir), ai=False).split("\n## Results", 1)[1].split("\n## ", 1)[0]
    assert "(the recorded decision threshold)" not in results
    assert "was changed after the sampled runs was computed" in results


def test_a_threshold_replaced_by_another_is_said_to_be_unanswered(sir: Path) -> None:
    _cli(sir, "sd", "simulate")
    (old,) = thresholds.list_thresholds(root=sir)
    thresholds.remove_threshold(old["id"], root=sir)
    thresholds.add_threshold("Recovered", "above", 750_000, units="person", time=100, root=sir)
    claims = _all_claims(sir)
    assert not _restated(claims)
    assert [c for c in claims if "750,000" in c and "was recorded after the base-case result was computed" in c]
    _answer(sir)
    assert "run the analysis again" in _opening(sir)


def test_a_threshold_added_after_the_run_is_said_to_be_unanswered(sir_plain: Path) -> None:
    _cli(sir_plain, "sd", "simulate")
    thresholds.add_threshold("Infectious", "below", 1000, units="person", root=sir_plain)
    claims = _all_claims(sir_plain)
    assert any("was recorded after the base-case result was computed" in c for c in claims)
    assert not any(c.startswith("In the base case, Infectious") for c in claims)


def test_a_project_with_no_threshold_records_and_claims_what_it_did(sir_plain: Path) -> None:
    _cli(sir_plain, "sd", "simulate")
    _cli(sir_plain, "analyse", "uncertainty", "--runs", RUNS)
    assert "decision_thresholds" not in _latest(sir_plain, "sd-simulation")
    assert "thresholds" not in _latest(sir_plain, "sd-monte-carlo")
    assert not [c for c in _all_claims(sir_plain) if "threshold" in c]


def test_a_fault_tree_states_the_side_of_its_top_event(built_once) -> None:
    def build(base: Path) -> Path:
        root = base / "ft"
        library.new_project("nureg-pressure-tank", root)
        return root

    root = built_once(build)
    top = _latest(root, "ft-analysis")["top"]
    thresholds.add_threshold(top, "below", 1e-6, root=root)
    _cli(root, "ft", "analyse")
    p = _latest(root, "ft-analysis")
    (row,) = p["decision_thresholds"]
    assert row["value"] == pytest.approx(p["probability"]["exact"], rel=1e-9)
    assert row["met"] is (p["probability"]["exact"] < 1e-6)
    assert "decision threshold" in report_results(root=root)[0].run.output_summary
    # A threshold at a time means nothing to a model with no clock: no statement, and nothing out of date.
    thresholds.add_threshold(top, "below", 1e-6, time=5, root=root)
    claims = [c for cs in claims_by_section("fault_tree", ProjectPaths(root)).values() for c in cs]
    assert not [c for c in claims if "at time 5" in c]


def _answer(root: Path) -> None:
    save_interpretation(InterpretationStore(sections=[InterpretSection(
        id="a", section_type="answer_to_question", model_type="sd",
        prose="Most people catch it.", generation_state="edited")]), root=root)


def _opening(root: Path) -> str:
    out = md_exporter.render(ProjectPaths(root), pack="client", ai=False)
    return out.split("\n### The answer\n", 1)[1].split("\n### ", 1)[0]


def test_the_client_report_follows_the_answer_with_each_threshold(sir: Path) -> None:
    _cli(sir, "sd", "simulate")
    _cli(sir, "analyse", "uncertainty", "--runs", RUNS)
    _answer(sir)
    (row,) = _latest(sir, "sd-monte-carlo")["thresholds"]
    opening = _opening(sir)
    assert opening.index("Most people catch it.") < opening.index("The decision turns on Recovered above")
    from latris.operations import reader

    assert f"it holds in {reader.count(row['met'] / row['runs'], 'runs')}" in opening


def test_the_client_report_says_the_base_case_when_no_monte_carlo_ran(sir: Path) -> None:
    _cli(sir, "sd", "simulate")
    _answer(sir)
    assert "The decision turns on Recovered above 700,000 person at time 100: in the base case it" in _opening(sir)


def test_the_client_report_adds_nothing_without_a_threshold(sir_plain: Path) -> None:
    _cli(sir_plain, "sd", "simulate")
    _answer(sir_plain)
    assert "decision turns on" not in _opening(sir_plain)
