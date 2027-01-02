"""The reader's form of effect estimates, fuzzy cognitive maps and multi-criteria decision analyses (#408):
each result worded for someone who has to decide something, on the library models, with the technical
summary and claims left as they were."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from latris.operations.result_claims import claims_for, reader_for
from tests.operations.reader_form_checks import assert_reads_for_a_reader, recorded

# The library projects here take seconds to start; one worker runs the file, so NHEFS is built once in a run.
pytestmark = pytest.mark.xdist_group("reader-estimates")

KINDS = ("dag-estimate", "dag-external-estimate", "fcm-indices", "fcm-inference", "mcda-analysis")


def test_each_kind_has_a_reader_form() -> None:
    from latris.operations.formalisms import result_kinds

    found = {r.kind: r for r in result_kinds()}
    for kind in KINDS:
        assert found[kind].reader_summary and found[kind].reader_claims, kind


def _library(model: str, root: Path) -> Path:
    from latris.operations.library import new_project

    new_project(model, root)
    return root


# ── effect estimates, on Hernán & Robins's NHEFS ─────────────────────


def _nhefs(base: Path) -> Path:
    return _library("hernan-nhefs", base / "nhefs")


@pytest.fixture
def nhefs(built_once) -> Path:
    return built_once(_nhefs)


def test_the_nhefs_estimate_reads_for_a_reader(nhefs: Path) -> None:
    payloads = recorded(nhefs, "dag-estimate")
    assert payloads
    for p in payloads:
        summary, claims = assert_reads_for_a_reader("dag-estimate", p)
        assert claims_for("dag-estimate", p)["answer_to_question"][0].startswith("Effect of Quit smoking")
    p = next(p for p in payloads if p.get("se") == "model")
    summary, claims = reader_for("dag-estimate", p)
    # The library model's regression with model-based errors: 3.46 (2.60 to 4.32).
    assert summary == (
        "Weight gain is about 3.5 higher for each unit more of Quit smoking (for a yes-or-no factor, with it rather "
        "than without), after allowing for Activity: inactive, Activity: moderately active, Age and others; the 95% "
        "interval runs from 2.6 to 4.3.")
    assert ("Without allowing for Activity: inactive, Activity: moderately active, Age and others, the difference "
            "looks like about 2.5 rather than 3.5, so part of the plain comparison isn't the effect of Quit smoking."
            in claims["answer_to_question"])
    assert ("63 records were left out because a value was missing; the estimate uses the other 1,600 or so. Would "
            "those records change it?" in claims["open_questions"])


def test_an_estimate_that_includes_no_effect_says_so_and_a_logistic_one_speaks_of_odds(nhefs: Path) -> None:
    p = copy.deepcopy(recorded(nhefs, "dag-estimate")[0])
    p["effect"].update(estimate=-0.4, ci_low=-1.2, ci_high=0.5)
    p["warnings"] = ["only 4 row(s) in one treatment group; the estimate is fragile",
                     "about 6 rows per coefficient; with fewer than 10 the estimate is unstable"]
    summary, claims = assert_reads_for_a_reader("dag-estimate", p)
    assert summary.startswith("Weight gain is about 0.40 lower ") and "from -1.2 to 0.50." in summary
    assert claims["confidence_assessment"] == [
        "The data are consistent with Quit smoking making no difference to Weight gain: the 95% interval includes "
        "no effect."]
    assert len(claims["open_questions"]) == 2 and not any("row(s)" in q for q in claims["open_questions"])

    p["model"] = "logistic"
    p["coding"] = {"Quit smoking": {"0": "no", "1": "yes"}}
    p["effect"].update(odds_ratio=1.83, or_ci_low=1.21, or_ci_high=2.77, estimate=0.6, ci_low=0.19, ci_high=1.02)
    p["unadjusted"].update(odds_ratio=2.41, estimate=0.88)
    summary, claims = assert_reads_for_a_reader("dag-estimate", p)
    assert summary.startswith("The odds of Weight gain are about 1.8 times as high with Quit smoking yes rather "
                              "than no, after allowing for ")
    assert summary.endswith("the 95% interval runs from 1.2 to 2.8 times.")
    assert any("the odds look about 2.4 times as high, rather than 1.8" in c for c in claims["answer_to_question"])


def test_an_outside_estimate_reads_for_a_reader_and_says_when_the_methods_disagree(nhefs: Path) -> None:
    from latris.operations.estimation_brief import record_external

    # Hernán & Robins's inverse probability weighted estimate (Causal Inference: What If, chapter 12).
    record_external("Quit smoking", "Weight gain", 3.4, estimator="IPW", ci_low=2.4, ci_high=4.5, measure="kg",
                    root=nhefs)
    (p,) = recorded(nhefs, "dag-external-estimate")
    summary, claims = assert_reads_for_a_reader("dag-external-estimate", p)
    assert summary == ("Estimated outside Latris (by IPW), Quit smoking changes Weight gain by about 3.4 kg; the 95% "
                       "interval runs from 2.4 to 4.5.")
    assert "confidence_assessment" not in claims  # inside Latris's own interval: they agree
    far = copy.deepcopy(p)
    far["estimate"], far["ci_low"], far["ci_high"] = 6.1, 5.0, 7.2
    _, claims = assert_reads_for_a_reader("dag-external-estimate", far)
    assert "so the two methods disagree" in claims["confidence_assessment"][0]
    bare = {**p, "ci_low": None, "ci_high": None}
    summary, _ = assert_reads_for_a_reader("dag-external-estimate", bare)
    assert summary.endswith("by about 3.4 kg; no interval was given.")


# ── fuzzy cognitive maps ─────────────────────────────────────────────


def test_the_tank_process_maps_steady_states_read_for_a_reader(tmp_path: Path, git_identity: None) -> None:
    root = _library("tank-process-fcm", tmp_path / "tank")
    payloads = recorded(root, "fcm-inference")
    assert payloads
    for p in payloads:
        assert_reads_for_a_reader("fcm-inference", p)
    kosko = next(p for p in payloads if not p["settings"].get("memory"))
    summary, claims = reader_for("fcm-inference", kosko)
    assert summary == ("Where the map settles, Valve 2 ends highest (about 0.67 on a scale from 0 to 1) and Liquid "
                       "height in tank 1 lowest (about 0.48).")
    assert claims["answer_to_question"][1].startswith("From highest to lowest: Valve 2 (about 0.67), Valve 3 ")
    unsettled = {**kosko, "converged": False}
    summary, claims = assert_reads_for_a_reader("fcm-inference", unsettled)
    assert summary.startswith("Where the map stood when the run stopped, ")
    assert claims["confidence_assessment"][0].startswith("The map never settled")
    # A scenario is told as change from the baseline, every number of it from the result.
    from latris.operations.analysis import fcm_steady_state

    scenario = fcm_steady_state(clamp={"Temperature in tank 2": 0.9}, root=root)
    summary, claims = assert_reads_for_a_reader("fcm-inference", scenario)
    assert summary == ("Where the map settles with Temperature in tank 2 held at 0.9, Valve 2 rises by about 0.025 "
                       "(to about 0.70 on a scale from 0 to 1) and Liquid height in tank 1 falls by about 0.0051 (to "
                       "about 0.47), compared with where the map settles with nothing held.")
    assert claims["answer_to_question"][1].endswith(
        "The other 4 left free move by less than the run can tell apart, or not at all.")
    stopped = fcm_steady_state(clamp={"Valve 1": 1.0, "Heating element": 0.2}, settings={"max_iterations": 1},
                               root=root)
    summary, claims = assert_reads_for_a_reader("fcm-inference", stopped)
    assert summary.startswith("Where the map stood when the run stopped with Valve 1 held at 1 and Heating element "
                              "held at 0.2, Liquid height in tank 1 rises by about 0.094 ")
    assert len(claims["confidence_assessment"]) == 2


def test_the_kissinger_maps_structure_reads_for_a_reader(tmp_path: Path, git_identity: None) -> None:
    from latris.operations.fcm_indices import project_indices, record

    root = _library("kosko-kissinger", tmp_path / "kissinger")
    record(project_indices(root), root=root)
    (p,) = recorded(root, "fcm-indices")
    summary, claims = assert_reads_for_a_reader("fcm-indices", p)
    assert summary.startswith(f"The map has {p['factors']} factors joined by {p['connections']} links; ")
    most = next(f["label"] for f in p["by_factor"] if f["centrality"] > 0)
    assert claims["key_findings"][1].startswith(f"{most} is the most connected factor")
    assert claims_for("fcm-indices", p)["key_findings"][0].startswith("Fuzzy cognitive map structure:")


def test_an_unweighted_link_is_named_as_a_limitation() -> None:
    p = {"factors": 3, "connections": 2, "by_factor": [
        {"label": "A", "centrality": 0.5, "role": "transmitter"}, {"label": "B", "centrality": 0.5, "role": "receiver"},
        {"label": "C", "centrality": 0.0, "role": "unconnected"}], "unweighted": ["A -> C"]}
    summary, claims = assert_reads_for_a_reader("fcm-indices", p)
    assert summary == "The map has 3 factors joined by 2 links; A only drives others; B is only driven."
    assert claims["assumptions_limitations"] == [
        "Some links have no strength given (A -> C), so they count as links but add nothing to how connected a factor "
        "is."]


# ── multi-criteria decision analysis ─────────────────────────────────


@pytest.mark.parametrize("model", ["angelis-colorectal-mcda", "dclg-toaster-mcda"])
def test_the_library_decision_analyses_read_for_a_reader(model: str, tmp_path: Path, git_identity: None) -> None:
    root = _library(model, tmp_path / model)
    (p,) = recorded(root, "mcda-analysis")
    summary, claims = assert_reads_for_a_reader("mcda-analysis", p)
    assert summary.startswith(f"{p['ranking'][0]['option']} comes first with a score of about ")
    assert claims["sensitivity"] and claims["implications"]


def test_the_colorectal_analysis_says_its_answer_and_how_fragile_it_is(tmp_path: Path, git_identity: None) -> None:
    root = _library("angelis-colorectal-mcda", tmp_path / "angelis")
    (p,) = recorded(root, "mcda-analysis")
    summary, claims = reader_for("mcda-analysis", p)
    # The library model's totals: 45.7, 42.3 and 14.3 of 100.
    assert summary == "Cetuximab comes first with a score of about 46 out of 100, ahead of Panitumumab at about 42."
    assert ("In order, each out of 100: Cetuximab (about 46), Panitumumab (about 42), Aflibercept with FOLFIRI "
            "(about 14)." in claims["answer_to_question"])
    assert claims["sensitivity"] == [
        "The top choice changes if the weight on ATC level 4 novelty falls from about 6% to about 3% of the total: "
        "Panitumumab would then come first."]
    assert claims["implications"][0].startswith("The choice is fragile: a shift of 3.3 percentage points ")


def test_an_incomplete_analysis_says_so() -> None:
    summary, claims = reader_for("mcda-analysis", {"problems": [{"label": "x", "message": "y"}]})
    assert summary == "The decision analysis isn't complete yet, so it ranks nothing."
    assert claims == {"answer_to_question": [summary]}
