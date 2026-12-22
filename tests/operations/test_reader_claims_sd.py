"""The reader's form of system dynamics results (#408): a simulation, a Monte Carlo, options compared, a
sensitivity, loop dominance and a calibration, each worded for someone who has to decide something beside
its technical form, which stays as it was. The rules every sentence is held to are in
``tests/operations/reader_form_checks.py``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from latris.operations.result_claims import claims_for, reader_for
from tests.operations.reader_form_checks import assert_reads_for_a_reader, recorded

SD_KINDS = ("sd-simulation", "sd-options", "sd-monte-carlo", "sd-sensitivity", "sd-loops", "sd-calibration")


def _library(model: str, tmp_path: Path) -> Path:
    from latris.operations.library import new_project

    root = tmp_path / model
    new_project(model, root)
    return root


def test_every_sd_result_kind_has_a_reader_form() -> None:
    from latris.operations.formalisms import result_kinds

    found = {r.kind: r for r in result_kinds()}
    for kind in SD_KINDS:
        assert found[kind].reader_summary and found[kind].reader_claims, kind


# ── on library models ────────────────────────────────────────────────


@pytest.mark.parametrize(("model", "kind"), [
    ("bass-diffusion", "sd-simulation"), ("sir-epidemic", "sd-simulation"), ("lotka-volterra", "sd-simulation"),
    ("fme-bacterial-growth", "sd-monte-carlo"), ("ltm-bass", "sd-loops"),
    ("lynx-hare-calibration", "sd-calibration"),
])
def test_the_sd_library_models_results_read_for_a_reader(model: str, kind: str, tmp_path: Path,
                                                         git_identity: None) -> None:
    payloads = recorded(_library(model, tmp_path), kind)
    assert payloads, f"{model} records no {kind}"
    for payload in payloads:
        assert_reads_for_a_reader(kind, payload)


def test_an_epidemic_is_said_with_its_peak_and_an_end_of_almost_none(tmp_path: Path, git_identity: None) -> None:
    (payload,) = recorded(_library("sir-epidemic", tmp_path), "sd-simulation")
    summary, _ = assert_reads_for_a_reader("sd-simulation", payload)
    assert summary == ("Between 0 and 300 days, Infectious goes from 10 person to almost none, highest at "
                       "150,000 person after about 46 days.")
    technical = claims_for("sd-simulation", payload)["answer_to_question"][0]
    assert technical.startswith("Simulation (baseline): Infectious goes from 10 to ")  # the technical form, as it was


def test_a_monte_carlo_says_its_range_and_what_drives_it_in_words(tmp_path: Path, git_identity: None) -> None:
    root = _library("fme-bacterial-growth", tmp_path)
    (payload,) = recorded(root, "sd-monte-carlo")
    summary, claims = assert_reads_for_a_reader("sd-monte-carlo", payload)
    assert summary == ("Bacteria after 10 hours: most likely about 0.98 mol/m^3; 95 in 100 runs fall between 0.90 "
                       "and 1.1.")
    assert ("Most of the spread in Bacteria comes from Respiration rate, whose range was AI-proposed and nobody "
            "has checked it.") in claims["sensitivity"]
    technical = claims_for("sd-monte-carlo", payload)
    assert any("rank correlation" in c for c in technical["sensitivity"])  # the statistic stays technical


def test_a_monte_carlo_threshold_is_said_with_the_number_asked_about(tmp_path: Path, git_identity: None) -> None:
    from latris.operations import sd as sd_ops

    root = _library("fme-bacterial-growth", tmp_path)
    payload = sd_ops.run_monte_carlo(runs=40, thresholds=["Bacteria < 0.98 at 10"], root=root)
    _, claims = assert_reads_for_a_reader("sd-monte-carlo", payload)
    (row,) = payload["thresholds"]
    from latris.operations import reader

    assert 0 < row["share"] < 1
    said = f"Bacteria is below 0.98 mol/m^3 after 10 hours in {reader.count(row['share'], 'runs')}."
    assert said in claims["answer_to_question"] and said in claims["confidence_assessment"]


def test_a_sensitivity_on_a_library_model_reads_for_a_reader(tmp_path: Path, git_identity: None) -> None:
    from latris.operations import sd as sd_ops

    payload = sd_ops.run_sensitivity("Bacteria", root=_library("fme-bacterial-growth", tmp_path))
    summary, claims = assert_reads_for_a_reader("sd-sensitivity", payload)
    assert summary == "Of the values with a stated range, Respiration rate moves Bacteria's final value most."
    assert any(c.startswith("Across its range, Respiration rate takes it from ") for c in claims["sensitivity"])


def test_loop_dominance_names_loops_by_what_they_go_through(tmp_path: Path, git_identity: None) -> None:
    payloads = recorded(_library("ltm-bass", tmp_path), "sd-loops")
    said = [assert_reads_for_a_reader("sd-loops", p)[0] for p in payloads]
    assert any(s.startswith("Which feedback drives the model changes over time: from 0 to 9.6 years, the "
                            "reinforcing loop through Adopters, ") for s in said)
    assert all("R1" not in s and "B1" not in s for s in said)


def test_a_calibration_gives_each_value_with_its_interval(tmp_path: Path, git_identity: None) -> None:
    (payload,) = recorded(_library("lynx-hare-calibration", tmp_path), "sd-calibration")
    summary, claims = assert_reads_for_a_reader("sd-calibration", payload)
    assert summary.startswith("Fitted to 42 observations of Hare and Lynx in hudson_bay: Hare growth rate about "
                              "0.54 1/year (95% interval 0.42 to 0.66); ")
    assert ("The fit moves Hare growth rate from the 1 1/year the model had to about 0.54 1/year (95% interval "
            "0.42 to 0.66).") in claims["answer_to_question"]
    assert claims_for("sd-calibration", payload)["answer_to_question"][0].startswith("Calibrated to hudson_bay")


# ── on the system example, which records every SD kind but calibration ──


@pytest.fixture(scope="module")
def system(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from latris.testing import build_example

    with pytest.MonkeyPatch.context() as mp:
        for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
            mp.setenv(k, "Test Runner")
        for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
            mp.setenv(k, "test-runner@example.invalid")
        return build_example("system", tmp_path_factory.mktemp("examples") / "system")


@pytest.fixture(scope="module")
def payloads(system: Path) -> dict[str, list[dict[str, Any]]]:
    return {kind: recorded(system, kind) for kind in SD_KINDS[:-1]}


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", SD_KINDS[:-1])
def test_each_sd_result_of_the_example_reads_for_a_reader(kind: str, payloads: dict) -> None:
    assert payloads[kind], f"the example records no {kind}"
    for payload in payloads[kind]:
        assert_reads_for_a_reader(kind, payload)
        _, for_reader = reader_for(kind, payload)
        assert set(for_reader) <= set(claims_for(kind, payload)) | {"assumptions_limitations"}


@pytest.mark.xdist_group("examples")
def test_a_scenario_is_said_as_an_absolute_change_beside_the_relative(payloads: dict) -> None:
    (p,) = payloads["sd-simulation"]
    summary, claims = reader_for("sd-simulation", p)
    assert summary == "Between 0 and 10 years, PM2.5 Load goes from 20 tonne to 120 tonne."
    said = ("With Clean transport (Emission Rate set to 6.5 tonne/month instead of 120 tonne/year), PM2.5 Load ends "
            "at 48 tonne, against 120 tonne without it: 72 tonne less (60% less).")
    assert said in claims["answer_to_question"] and said in claims["implications"]


@pytest.mark.xdist_group("examples")
def test_options_are_said_as_ranges_and_how_often_one_is_lower(payloads: dict) -> None:
    (p,) = payloads["sd-options"]
    summary, claims = reader_for("sd-options", p)
    assert summary == ("Options compared on PM2.5 Load, total over the run (summed over year), across 40 draws of "
                       "the uncertain values.")
    assert ("Whether Street trees gives a lower PM2.5 Load than the baseline (no scenario changes) isn't settled: "
            "it is lower in 85 in 100 draws (85%, very likely).") in claims["confidence_assessment"]
    assert any(c.startswith("Clean transport: most likely about 480 tonne × year; 95 in 100 draws fall between "
                            "320 and 940. Against the baseline (no scenario changes), it most likely gives 580 "
                            "tonne × year less") for c in claims["implications"])


@pytest.mark.xdist_group("examples")
def test_an_options_threshold_is_said_in_percentage_points(system: Path) -> None:
    from latris.operations import sd as sd_ops

    p = sd_ops.run_compare(["Clean transport"], "PM2.5 Load", runs=40, thresholds=["PM2.5 Load < 60"], root=system)
    _, claims = assert_reads_for_a_reader("sd-options", p)
    said = [c for c in claims["confidence_assessment"] if "is below 60 tonne after 10 years" in c]
    assert len(said) == 2 and any("percentage points" in c and "than the baseline" in c for c in said)


@pytest.mark.xdist_group("examples")
def test_a_sensitivity_and_its_unchecked_values(payloads: dict) -> None:
    (p,) = payloads["sd-sensitivity"]
    summary, claims = reader_for("sd-sensitivity", p)
    assert summary == ("Of the values with a stated range, Dispersal Rate and Emission Rate move PM2.5 Load's final "
                       "value most.")
    assert "Across its range, Dispersal Rate takes it from 59 tonne to 170 tonne." in claims["sensitivity"]
    assert ("Dispersal Rate moves PM2.5 Load a lot, but its value was elicited and nobody has checked it."
            in claims["open_questions"])


@pytest.mark.xdist_group("examples")
def test_a_loop_built_on_a_function_is_named_without_its_hidden_parts(payloads: dict) -> None:
    (p,) = payloads["sd-loops"]
    summary, claims = reader_for("sd-loops", p)
    assert summary.startswith("Which feedback drives the model changes over time: from 0 to 2.2 years, the "
                              "balancing loop through PM2.5 Load and Dispersal; then ")
    said = " ".join([summary, *claims["open_questions"]])
    assert "[" not in said and "the balancing loop of Smooth of Perceived Load" in said
