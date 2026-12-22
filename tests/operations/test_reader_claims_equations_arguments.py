"""The reader's form of equation models, argument maps and theory-of-change pathways and impact (#408).

Each result kind's reader's summary and claims are checked on a library model where one records it (or where
the analysis can be run on one), and on the examples otherwise: no statistics term, no more digits than the
rounding rule allows, and every number derivable from the technical payload (``reader_form_checks.py``).
The technical summaries and claims are what they were.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from latris.operations.result_claims import claims_for, reader_for
from tests.operations.reader_form_checks import assert_reads_for_a_reader, recorded

KINDS = ("eq-evaluation", "eq-sweep", "eq-monte-carlo", "argument-analysis", "toc-pathways", "toc-impact")


def test_each_kind_has_a_reader_form() -> None:
    from latris.operations.formalisms import result_kinds

    found = {r.kind: r for r in result_kinds()}
    for kind in KINDS:
        assert found[kind].reader_summary and found[kind].reader_claims, kind


# ── on library models ────────────────────────────────────────────────


def _library(model: str, tmp_path: Path) -> Path:
    from latris.operations.library import new_project

    root = tmp_path / model
    new_project(model, root)
    return root


def test_the_manning_channel_reads_for_a_reader(tmp_path: Path, git_identity: None) -> None:
    from latris.operations import equation_model as eq

    root = _library("manning-channel", tmp_path)
    (payload,) = recorded(root, "eq-evaluation")
    summary, claims = assert_reads_for_a_reader("eq-evaluation", payload)
    assert summary == "At the model's own values, Discharge is about 8.2 m³/s."
    assert claims["open_questions"][0].startswith("Are these right? Nobody has checked them against a source yet: ")

    swept = eq.sweep(input="Flow depth", target="Discharge", low=0.5, high=2.0, steps=7, root=root)
    summary, claims = assert_reads_for_a_reader("eq-sweep", swept)
    # Manning: Q = A R^(2/3) S^(1/2) / n, with b = 8 m, S = 0.001, n = 0.035: 2.10 m³/s at 0.5 m, 17.5 at 2 m.
    assert summary == "Discharge rises from about 2.1 to 18 m³/s as Flow depth goes from 0.5 to 2 m."
    assert ("Near the model's own value of Flow depth, each 1% more Flow depth gives about 1.5% more Discharge."
            in claims["sensitivity"])


@pytest.mark.parametrize(("model", "summary"), [
    ("dung-grounded", "The conclusion “A” doesn't stand: it is defeated by “B”, which nothing in the map answers."),
    ("dung-nixon-diamond", "Whether the conclusion “Nixon will refuse the draft” stands can't be settled from the "
                           "map: it depends on “Odd A”, “Nixon is a pacifist”, “Odd C”, “Nixon is not a "
                           "pacifist”, among others, which the map leaves unsettled."),
])
def test_the_dung_argument_maps_read_for_a_reader(model: str, summary: str, tmp_path: Path,
                                                  git_identity: None) -> None:
    root = _library(model, tmp_path)
    (payload,) = recorded(root, "argument-analysis")
    said, claims = assert_reads_for_a_reader("argument-analysis", payload)
    assert said == summary
    text = " ".join(c for section in claims.values() for c in section).lower()
    assert "grounded" not in text and "extension" not in text and "semantics" not in text


def test_the_sicily_smoking_ban_reads_for_a_reader(tmp_path: Path, git_identity: None) -> None:
    root = _library("bernal-its", tmp_path)
    payloads = recorded(root, "toc-impact")
    assert payloads
    for payload in payloads:
        assert_reads_for_a_reader("toc-impact", payload)
    said = [reader_for("toc-impact", p)[0] for p in payloads]
    # Bernal et al. (2017): a rate ratio of 0.885 (95% CI 0.839 to 0.933) for the level change.
    assert ("By the last period, for Admissions for acute coronary events, there were about 89 for every 100 the "
            "earlier course would have given (the data are consistent with anything from 84 to 93, at 95%)."
            in said)


def test_a_library_theory_of_changes_pathways_read_for_a_reader(tmp_path: Path, git_identity: None) -> None:
    from latris.operations import toc

    root = _library("van-evera-tests", tmp_path)
    payload, _ = toc.pathways(record=False, root=root)
    summary, _ = assert_reads_for_a_reader("toc-pathways", payload)
    assert summary.startswith(("The best-supported pathway, ", "The one pathway, "))


# ── on the examples ──────────────────────────────────────────────────


@pytest.fixture(scope="module")
def payloads(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[dict[str, Any]]]:
    """The payloads the equation model, argument map and theory-of-change examples record."""
    from latris.testing import build_example

    out: dict[str, list[dict[str, Any]]] = {}
    with pytest.MonkeyPatch.context() as mp:
        for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
            mp.setenv(k, "Test Runner")
        for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
            mp.setenv(k, "test-runner@example.invalid")
        for example in ("equation_model", "argument_map", "theory_of_change", "toc_impact"):
            root = build_example(example, tmp_path_factory.mktemp("examples") / example)
            for kind in KINDS:
                out.setdefault(kind, []).extend(recorded(root, kind))
    return out


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", KINDS)
def test_each_example_result_reads_for_a_reader(kind: str, payloads: dict) -> None:
    assert payloads[kind], f"no example records {kind}"
    for payload in payloads[kind]:
        assert_reads_for_a_reader(kind, payload)


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", KINDS)
def test_the_technical_claims_are_still_given(kind: str, payloads: dict) -> None:
    from latris.operations import formalisms

    found = formalisms.result_kind(kind)
    for payload in payloads[kind]:
        technical = claims_for(kind, payload)
        if found and found[1].claims:
            assert technical  # the kind's own claims, as they were
        summary, _ = reader_for(kind, payload)
        assert summary not in {c for section in technical.values() for c in section}


@pytest.mark.xdist_group("examples")
def test_the_examples_say_what_their_results_mean(payloads: dict) -> None:
    said = {k: [reader_for(k, p) for p in ps] for k, ps in payloads.items()}
    (evaluation,) = said["eq-evaluation"]
    assert ("Under Design flood (Flow depth set to 3.5 m), Discharge is about 38 m³/s, against about 8.2 m³/s at "
            "the model's own values." in evaluation[1]["answer_to_question"])
    assert evaluation[1]["assumptions_limitations"] == [
        "Some values go beyond the range their sources cover, so the results there are extrapolations: Flow depth "
        "under Design flood."]
    (sweep,) = said["eq-sweep"]
    assert sweep[0] == "Discharge rises from about 0.48 to 31 m³/s as Flow depth goes from 0.2 to 3 m."
    (mc,) = said["eq-monte-carlo"]
    assert mc[0] == ("Discharge, allowing for the uncertain values: most likely about 8.2 m³/s; 90 in 100 runs "
                     "fall between 6.2 and 10.")
    assert "The spread comes mostly from Roughness: the higher it is, the lower Discharge." in mc[1]["sensitivity"]
    (argument,) = said["argument-analysis"]
    assert argument[0] == "The conclusion “Fund the new drug” stands: it follows from “Patients want it”."
    assert ("The case that it follows from “The drug works” and “We can afford it” doesn't hold: “We can afford it” "
            "is defeated by “The budget is overspent”." in argument[1]["answer_to_question"])
    assert ("It turns on “Patients want it” (resting on a person's word): if that were given up, the conclusion "
            "would no longer stand." in argument[1]["sensitivity"])
    (pathways,) = said["toc-pathways"]
    assert pathways[0] == (
        "The best-supported pathway, Weekly mentoring sessions → Students mentored → School attendance → Grades → "
        "School completion, has links that no source supports yet. No pathway from activity to impact rests "
        "entirely on checked evidence yet.")
    assert ("What shows that School attendance leads to Grades? No source supports it yet."
            in pathways[1]["open_questions"])
    impact = {s for s, _ in said["toc-impact"]}
    assert ("After the start, for School attendance, its change in the treated group was about 3.7 higher than in "
            "the comparison group (the data are consistent with anything from 2.9 higher to 4.5 higher, at 95%)."
            in impact)
    assert ("By the last period, for School attendance, it was about 3.9 higher than the earlier course would have "
            "given (the data are consistent with anything from 3.0 higher to 4.9 higher, at 95%)." in impact)


# ── edge cases ───────────────────────────────────────────────────────


def test_an_impact_whose_range_includes_no_change_says_so() -> None:
    p = {"method": "its", "scale": "ratio", "outcome": "Admissions", "relative": -0.05,
         "effect": {"estimate": 0.95, "ci_low": 0.88, "ci_high": 1.03},
         "assumptions": ["Nothing else changed.", "The trend would have continued."], "warnings": [
             "the residuals are autocorrelated (lag-1 correlation 0.41), which the model doesn't allow for, so the "
             "interval is likely too narrow"]}
    summary, claims = assert_reads_for_a_reader("toc-impact", p)
    assert summary == ("By the last period, for Admissions, there were about 95 for every 100 the earlier course "
                       "would have given (the data are consistent with anything from 88 to 100, at 95%).")
    assert claims["confidence_assessment"] == [
        "The data are also consistent with the intervention having made no difference to Admissions."]
    assert claims["open_questions"][0].startswith("The range given is likely too narrow")


def test_a_sweep_that_rises_and_falls_names_its_highest_point() -> None:
    p = {"input": "x", "input_units": "", "target": "y", "target_units": "kg", "low": 0.0, "high": 4.0, "steps": 5,
         "x": [0.0, 1.0, 2.0, 3.0, 4.0], "series": {"y": [1.0, 3.0, 4.2, 3.0, 1.0]}, "shape": "mixed",
         "elasticity": None, "extrapolated": False, "failed": [3.0]}
    summary, claims = assert_reads_for_a_reader("eq-sweep", p)
    assert summary == "y goes from 1.0 to 1.0 kg as x goes from 0 to 4, reaching its highest, 4.2 kg, on the way."
    assert claims["assumptions_limitations"] == ["For some values of x, y can't be worked out at all."]


def test_an_unreadable_payload_gives_no_reader_form() -> None:
    for kind in KINDS:
        assert reader_for(kind, {}) == (None, {})
