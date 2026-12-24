"""The reader's form of recorded results (#407): each result kind's summary and claims worded for someone who
has to decide something, beside the technical ones, which stay as they are.

The words are held to three rules: no ``P(`` and no ``|`` notation; no more digits than the reader's form
gives (a count out of one of its denominators, and that count's percentage, carry what the denominator
needs; any other number at most three significant figures); and every number comes from the result's own
payload, as it is (rounded to the figures it is shown with) or as a percentage, a count, a ratio of two of
its probabilities, the share one of them is of another as a percentage, or one of the reader's form's fixed
numbers (its denominators, a 95% interval's "95 in 100", a 90% interval's "90 in 100").
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import pytest

from latris.operations import reader
from latris.operations.formalisms import result_kinds
from latris.operations.result_claims import claims_for, reader_for

# Result kinds with no reader's form yet. It can only shrink: a new kind comes with its reader's form, and
# a kind that gains one leaves the list. #407 gave the Bayesian network's kinds theirs, #435 the fault
# tree, event tree and bow-tie's own kinds, #436 the decision tree, Markov, ACH and process tracing kinds,
# and #408 every other model type and the shared analyses (their tests are in test_reader_claims_*.py,
# held to the checks in reader_form_checks.py). Every kind has one now.
WITHOUT_READER: set[str] = set()

BN_KINDS = ("bn-query", "bn-explanation", "bn-monte-carlo", "bn-options", "bn-sensitivity")
# The decision and evidence types' own kinds (#436), with the example that records each.
DECISION_KINDS = {"dt-analysis": "decision_tree", "dt-psa": "decision_tree", "markov-analysis": "markov",
                  "markov-psa": "markov", "ach-analysis": "ach", "toc-process-trace": "theory_of_change"}
# The risk model types' own result kinds (#435); their tornado and global sensitivity kinds are shared ones.
RISK_KINDS = ("ft-analysis", "ft-monte-carlo", "et-analysis", "et-monte-carlo", "bt-analysis", "bt-monte-carlo")

_LEVEL_90 = re.compile(r"\b90 in 100(?= \w+ fall between)")
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_COUNT = re.compile(r"(\d[\d,]*) in (\d[\d,]*)(?:[^(]*?\((?:less than |more than )?(\d[\d.]*)%)?")


def _kinds_without_reader() -> set[str]:
    return {r.kind for r in result_kinds() if not (r.reader_summary or r.reader_claims)}


def test_the_list_of_kinds_without_a_reader_form_only_shrinks() -> None:
    missing = _kinds_without_reader()
    assert not missing - WITHOUT_READER, f"give these a reader's form: {sorted(missing - WITHOUT_READER)}"
    assert not WITHOUT_READER - missing, f"these have one now; take them off the list: {sorted(WITHOUT_READER - missing)}"


def test_every_bayesian_network_result_kind_has_a_reader_form() -> None:
    assert not set(BN_KINDS) & _kinds_without_reader()


def test_every_decision_and_evidence_result_kind_has_a_reader_form() -> None:
    assert not set(DECISION_KINDS) & _kinds_without_reader()
    for kind in DECISION_KINDS:
        found = result_kinds_by_kind()[kind]
        assert found.reader_summary and found.reader_claims, kind


def result_kinds_by_kind() -> dict:
    return {r.kind: r for r in result_kinds()}


# ── the checks every reader's claim is held to ───────────────────────


def _numbers(value: Any) -> list[float]:
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [float(value)] if math.isfinite(value) else []
    if isinstance(value, dict):
        return [n for v in value.values() for n in _numbers(v)]
    if isinstance(value, list | tuple):
        return [n for v in value for n in _numbers(v)]
    return []


def _names(value: Any) -> set[str]:
    """Every text in the payload (factor names, states, scenario names): digits inside them aren't numbers
    the reader's form wrote."""
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return {k for k in value if isinstance(k, str)} | {n for v in value.values() for n in _names(v)}
    if isinstance(value, list | tuple):
        return {n for v in value for n in _names(v)}
    return set()


def _without_names(text: str, payload: dict[str, Any]) -> str:
    for name in sorted(_names(payload), key=len, reverse=True):
        if len(name) > 1 and any(c.isdigit() for c in name):
            text = text.replace(name, " ")
    return text


def _derivable(shown: str, payload: dict[str, Any]) -> bool:
    n = float(shown.replace(",", ""))
    places = len(shown.split(".")[1]) if "." in shown else 0
    # A whole number of more than two figures may have been rounded to two ("20,000" is 20,489 so rounded):
    # its trailing zeros past the first two figures aren't figures, so it may be off by half the last one
    # that is ("140" by 5, "20,000" by 500). "20" or "145" is held to half a unit, and a number with a
    # decimal point to half its last place.
    digits = shown.replace(",", "")
    zeros = 0 if "." in digits or set(digits) <= {"0"} else len(digits) - len(digits.rstrip("0"))
    zeros = min(zeros, max(0, len(digits.lstrip("-")) - reader.FIGURES))
    tolerance = 0.5 * 10 ** (zeros - places) * (1 + 1e-9)
    if n in {float(d) for d in reader.DENOMINATORS} | {95.0, 1.0, 99.0}:
        return True
    values = _numbers(payload)
    scales = (1, 100, *reader.DENOMINATORS)
    if any(abs(v * s - n) <= tolerance for v in values for s in scales):
        return True
    probabilities = [v for v in values if 0 < v <= 1]
    if any(abs(a / b - n) <= tolerance for a in probabilities for b in probabilities):
        return True
    positive = [v for v in values if v > 0]
    return any(a <= b and abs(a / b * 100 - n) <= tolerance for a in positive for b in positive)


def _figures(shown: str) -> int:
    digits = shown.replace(",", "").replace(".", "").lstrip("0")
    return len(digits.rstrip("0")) if "." not in shown else len(digits)


def assert_reads_for_a_reader(kind: str, payload: dict[str, Any]) -> None:
    summary, claims = reader_for(kind, payload)
    assert summary, f"{kind}: no reader's summary"
    texts = [summary, *(c for section in claims.values() for c in section)]
    for text in texts:
        _check_text(text, payload, kind)


# ── on the examples every result kind records ────────────────────────

@pytest.fixture(scope="module")
def payloads(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The payloads the ``system`` example records (its Bayesian network records every kind it has)."""
    from latris.operations.analysis_results import get_result, report_results
    from latris.testing import build_example

    with pytest.MonkeyPatch.context() as mp:
        for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
            mp.setenv(k, "Test Runner")
        for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
            mp.setenv(k, "test-runner@example.invalid")
        root = build_example("system", tmp_path_factory.mktemp("examples") / "system")
        out: dict[str, list[dict[str, Any]]] = {}
        for r in report_results(root=root, include_hidden=True):
            _, payload = get_result(r.run.id, root=root)
            if payload is not None:
                out.setdefault(r.run.result_kind, []).append(payload)
        return out


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", BN_KINDS)
def test_each_bayesian_network_result_reads_for_a_reader(kind: str, payloads: dict) -> None:
    assert payloads[kind], f"no example records {kind}"
    for payload in payloads[kind]:
        assert_reads_for_a_reader(kind, payload)


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", BN_KINDS)
def test_the_technical_claims_are_still_given(kind: str, payloads: dict) -> None:
    for payload in payloads[kind]:
        technical = claims_for(kind, payload)
        _, for_reader = reader_for(kind, payload)
        assert set(for_reader) <= set(technical) | {"open_questions"}
        assert bool(technical) == bool(for_reader)


@pytest.mark.xdist_group("examples")
def test_a_most_likely_combinations_probability_carries_the_scales_word(payloads: dict) -> None:
    for payload in payloads["bn-explanation"]:
        if payload.get("probability") is None:
            continue
        summary, _ = reader_for("bn-explanation", payload)
        assert reader.chance(payload["probability"], "cases") in summary
        assert reader.word(payload["probability"]) is None or f", {reader.word(payload['probability'])})" in summary


def _options_with_warnings(payload: dict[str, Any]) -> dict[str, Any]:
    """An options comparison with one option built on an option left out of it, one that sounds deferred,
    and an uncertain difference: the warnings are the shared comparison rules' own."""
    import copy

    from latris.operations._compare import references

    class _Opt:
        def __init__(self, name: str, extends: str | None) -> None:
            self.name, self.extends = name, extends

    p = copy.deepcopy(payload)
    base = next(r for r in p["options"] if r["name"] == "baseline")
    _, warnings, _ = references([_Opt("Levee upgrade, storm season", "Levee upgrade"), _Opt("Delay dredging", None)],
                                None)
    assert len(warnings) == 2
    for name, extends in (("Levee upgrade, storm season", "Levee upgrade"), ("Delay dredging", None)):
        row = {"name": name, "point": base["point"], "reference": "baseline",
               "difference": {"point": 0.0, "share_lower": 0.62, "share_higher": 0.38}}
        if extends:
            row["extends"] = extends
        p["options"].append(row)
    p["warnings"] = warnings
    return p


@pytest.mark.xdist_group("examples")
def test_an_options_comparisons_warnings_and_uncertain_differences_are_worded_for_a_reader(payloads: dict) -> None:
    p = _options_with_warnings(payloads["bn-options"][0])
    assert_reads_for_a_reader("bn-options", p)
    _, claims = reader_for("bn-options", p)
    technical = claims_for("bn-options", p)
    asked = [q for q in claims["open_questions"] if "compared with" in q]
    assert len(asked) == len(p["warnings"]) == 2
    assert any(q.startswith("Levee upgrade, storm season is built on Levee upgrade, which isn't among") for q in asked)
    assert any(q.startswith("Delay dredging sounds like a delayed option") for q in asked)
    assert all("extends=" not in q for q in asked)
    assert set(p["warnings"]) <= set(technical["open_questions"])  # the technical form keeps them as they are
    uncertain = [c for c in claims["confidence_assessment"] if c.startswith("Whether Delay dredging")]
    assert uncertain and f"{reader.chance(0.62, 'draws of the uncertain tables')}" in uncertain[0]
    assert ", about as likely as not)" in uncertain[0] or f", {reader.word(0.62)})" in uncertain[0]


def test_a_warning_naming_no_option_is_still_asked() -> None:
    from latris.operations.formalisms.bn import _reader_options_warning

    said = _reader_options_warning({"options": [{"name": "baseline"}]}, "Something else entirely.")
    assert said and "P(" not in said


# ── the decision and evidence types (#436) ───────────────────────────

@pytest.fixture(scope="module")
def decision_payloads(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The payloads the decision tree, Markov, ACH and theory of change examples record."""
    from latris.operations.analysis_results import get_result, report_results
    from latris.testing import build_example

    with pytest.MonkeyPatch.context() as mp:
        for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
            mp.setenv(k, "Test Runner")
        for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
            mp.setenv(k, "test-runner@example.invalid")
        out: dict[str, list[dict[str, Any]]] = {}
        for example in sorted(set(DECISION_KINDS.values())):
            root = build_example(example, tmp_path_factory.mktemp("examples") / example)
            for r in report_results(root=root, include_hidden=True):
                _, payload = get_result(r.run.id, root=root)
                if payload is not None and r.run.result_kind in DECISION_KINDS:
                    out.setdefault(r.run.result_kind, []).append(payload)
        return out


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", sorted(DECISION_KINDS))
def test_each_decision_and_evidence_result_reads_for_a_reader(kind: str, decision_payloads: dict) -> None:
    assert decision_payloads.get(kind), f"no example records {kind}"
    for payload in decision_payloads[kind]:
        assert_reads_for_a_reader(kind, payload)
        _, claims = reader_for(kind, payload)
        assert claims and all(claims.values()), f"{kind}: no claims, or an empty section: {claims}"


@pytest.mark.xdist_group("examples")
def test_the_examples_say_what_their_results_mean(decision_payloads: dict) -> None:
    said = {k: reader_for(k, p[0]) for k, p in decision_payloads.items()}
    assert said["dt-analysis"][0] == "The best first choice is License: on average it comes to 90 $k, against 80 $k for Launch."
    assert ("The best choice changes if the chance that Demand is High, now 40 in 100 cases (40%, unlikely), "
            "rises above about 42 in 100 cases (42%, unlikely), which makes Launch best."
            in said["dt-analysis"][1]["sensitivity"])
    assert said["dt-psa"][0].endswith("comes out best in about 56 in 100 runs (56%, likely).")
    assert ("The best choice isn't settled: Launch comes out best in about 44 in 100 runs (44%, unlikely)."
            in said["dt-psa"][1]["confidence_assessment"])
    assert ("Of the uncertain inputs, learning the chance that Demand is High is worth most: up to about 20 $k. A "
            "study costing more than what learning an input is worth isn't worth doing."
            in said["dt-psa"][1]["implications"])
    assert said["markov-analysis"][0] == ("At £20,000 per QALY, New drug is the better choice: over 30 years it "
                                          "costs about £20,000 and gives about 9.9 QALY per person.")
    assert "Each extra QALY New drug gives over Standard care costs about £4,300." in \
        said["markov-analysis"][1]["answer_to_question"]
    assert said["markov-psa"][0].endswith("New drug is the most cost-effective in about 90 in 100 runs "
                                          "(90%, very likely).")
    assert any("the chance of going from Healthy to Sick each cycle under New drug" in q
               for q in said["markov-psa"][1]["open_questions"])
    assert said["ach-analysis"][0] == ("Software bug fits the evidence best: nothing counts against it. Then, in "
                                       "order: Hardware failure and Cyber attack.")
    assert said["toc-process-trace"][0].startswith("The most credible pathway, Weekly mentoring sessions → "
                                                   "Students mentored → School completion, holds with a chance of "
                                                   "25 in 100 cases (25%, unlikely)")
    # #436's second review: every count of process tracing names its group ("in 100 cases", never "in 100 (").
    traced = [said["toc-process-trace"][0], *(c for cs in said["toc-process-trace"][1].values() for c in cs)]
    assert not [t for t in traced if re.search(r"\d in [\d,]+ \(", t)], traced


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", sorted(DECISION_KINDS))
def test_the_decision_kinds_reader_claims_carry_no_notation_and_sit_beside_the_technical(
        kind: str, decision_payloads: dict) -> None:
    """The reader's claims have no notation, and where a kind has technical claims of its own, the reader's
    are in the same interpretation sections. (That the technical claims themselves are as they were is held
    by their own tests, which this piece doesn't change.)"""
    for payload in decision_payloads[kind]:
        technical = claims_for(kind, payload)
        assert all("P(" not in c for section in reader_for(kind, payload)[1].values() for c in section)
        if technical:  # the kinds with claims of their own keep them; the reader's form says the same in words
            assert set(reader_for(kind, payload)[1]) & set(technical)


@pytest.mark.parametrize(("name", "said"), [
    ("P(Demand = High)", "the chance that Demand is High"),
    ("P(Court (refused) = $5bn)", "the chance that Court (refused) is $5bn"),
    ("P(Healthy → Sick) under New drug", "the chance of going from Healthy to Sick each cycle under New drug"),
    # A group of inputs learnt together (#436's second review): each name in words, none left in notation.
    ("P(Demand = High) and P(Court (refused) = $5bn)",
     "the chance that Demand is High and the chance that Court (refused) is $5bn"),
    ("P(Healthy → Sick) under New drug and P(Sick → Dead) under New drug",
     "the chance of going from Healthy to Sick each cycle under New drug and the chance of going from Sick to "
     "Dead each cycle under New drug"),
    ("Launched, high demand (payoff)", "Launched, high demand (payoff)"),
])
def test_an_inputs_notation_is_put_in_words(name: str, said: str) -> None:
    from latris.operations.formalisms._psa import reader_input

    assert reader_input(name) == said


def test_a_list_of_names_says_there_are_others() -> None:
    from latris.operations.formalisms._psa import reader_list

    assert reader_list(["a"]) == "a"
    assert reader_list(["a", "b", "c"]) == "a, b and c"
    assert reader_list(["a", "b", "c", "d", "e"]) == "a, b, c and others"
    assert reader_list(["x, high", "y"]) == "x, high; and y"


# ── on a library model ───────────────────────────────────────────────


@pytest.mark.parametrize(("model", "kind"), [("texaco-pennzoil", "dt-analysis"), ("briggs-thr", "markov-analysis"),
                                             ("heuer-ach", "ach-analysis"), ("van-evera-tests", "toc-process-trace")])
def test_a_library_models_decision_results_read_for_a_reader(model: str, kind: str, tmp_path: Path,
                                                            git_identity: None) -> None:
    from latris.operations.analysis_results import report_results
    from latris.operations.library import new_project

    root = tmp_path / model
    new_project(model, root)
    results = [r for r in report_results(root=root) if r.run.result_kind == kind]
    assert results, f"{model} records no {kind}"
    for r in results:
        assert_reads_for_a_reader(kind, r.payload)
    summary, claims = reader_for(kind, results[0].payload)
    if model == "texaco-pennzoil":  # Raiffa's figure: counteroffer, 4.63 $bn expected
        assert summary == ("The best first choice is Counteroffer $5bn: on average it comes to about 4.6 $bn, "
                           "against 2.0 $bn for Accept $2bn.")
    if model == "briggs-thr":  # Briggs, Claxton & Sculpher's ICER of the new prosthesis, £2,199 per QALY
        assert "Each extra QALY NP1 prosthesis gives over Standard prosthesis costs about £2,200." in \
            claims["answer_to_question"]
        assert "The strategies give nearly the same QALY; what separates them is cost." in claims["answer_to_question"]
    if model == "heuer-ach":
        assert summary.startswith("Iraq will sponsor some minor terrorist actions fits the evidence best")
    if model == "van-evera-tests":
        assert any(c.startswith("That Staff trained → Clinics opened holds: about 11 in 100 cases (11%, very "
                                "unlikely).")
                   for c in claims["confidence_assessment"])




def test_the_asia_networks_results_read_for_a_reader(tmp_path: Path, git_identity: None) -> None:
    from latris.operations.analysis_results import report_results
    from latris.operations.library import new_project

    root = tmp_path / "asia"
    new_project("asia", root)
    results = [r for r in report_results(root=root) if r.run.result_kind == "bn-query"]
    assert results
    for r in results:
        assert_reads_for_a_reader("bn-query", r.payload)
    said = [c for r in results for c in reader_for("bn-query", r.payload)[1].get("answer_to_question", [])]
    # Lauritzen & Spiegelhalter's Table 1: bronchitis given a visit to Asia and dyspnoea, 0.81.
    assert ("Where Visit to Asia is yes and Dyspnoea is yes, Bronchitis is yes in about 81 in 100 cases like "
            "this (81%, very likely). Knowing this takes it from about 45 in 100 to about 81 in 100 (about 1.8 "
            "times as likely).") in said


# ── the risk model types (#435) ──────────────────────────────────────


def test_every_risk_result_kind_has_a_reader_form() -> None:
    assert not set(RISK_KINDS) & _kinds_without_reader()


@pytest.fixture(scope="module")
def risk_payloads(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The payloads the fault tree, event tree and bow-tie examples record, each of its own kinds."""
    from latris.operations.analysis_results import get_result, report_results
    from latris.testing import build_example

    out: dict[str, list[dict[str, Any]]] = {}
    with pytest.MonkeyPatch.context() as mp:
        for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
            mp.setenv(k, "Test Runner")
        for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
            mp.setenv(k, "test-runner@example.invalid")
        for example in ("fault_tree", "event_tree", "bow_tie"):
            root = build_example(example, tmp_path_factory.mktemp("examples") / example)
            for r in report_results(root=root, include_hidden=True):
                _, payload = get_result(r.run.id, root=root)
                if payload is not None and r.run.result_kind in RISK_KINDS:
                    out.setdefault(r.run.result_kind, []).append(payload)
    return out


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", RISK_KINDS)
def test_each_risk_result_reads_for_a_reader(kind: str, risk_payloads: dict) -> None:
    assert risk_payloads[kind], f"no example records {kind}"
    for payload in risk_payloads[kind]:
        assert_reads_for_a_reader(kind, payload)


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", ("ft-monte-carlo", "et-monte-carlo", "bt-monte-carlo"))
def test_the_monte_carlo_technical_claims_are_still_given(kind: str, risk_payloads: dict) -> None:
    for payload in risk_payloads[kind]:
        technical = claims_for(kind, payload)
        _, for_reader = reader_for(kind, payload)
        assert technical["sensitivity"][0].startswith(payload["primary"])  # the technical sentence, as it was
        assert set(for_reader) <= set(technical) | {"answer_to_question"}


@pytest.mark.xdist_group("examples")
def test_a_monte_carlo_says_its_range_in_words_and_names_its_inputs_without_notation(risk_payloads: dict) -> None:
    p = next(p for p in risk_payloads["et-monte-carlo"] if any(d["input"].startswith("P(") for d in p["drivers"]))
    summary, claims = reader_for("et-monte-carlo", p)
    assert summary and " in 100 runs fall between " in summary and "(per year)" not in summary
    said = " ".join(c for section in claims.values() for c in section)
    assert "the chance that Ignition is yes when Gas detected is no" in said
    assert "P(" not in said and "=" not in said


@pytest.mark.xdist_group("examples")
def test_a_threshold_is_said_with_the_number_asked_about(risk_payloads: dict) -> None:
    import copy

    p = copy.deepcopy(risk_payloads["ft-monte-carlo"][0])
    p["thresholds"] = [{"output": p["primary"], "op": "<", "value": 0.0025, "units": None, "share": 0.8125,
                        "met": 325, "runs": 400, "se": 0.0195, "asked": f"{p['primary']} < 0.0025"}]
    assert_reads_for_a_reader("ft-monte-carlo", p)
    _, claims = reader_for("ft-monte-carlo", p)
    said = f"{p['primary']} stays below 0.0025 in {reader.count(0.8125, 'runs')}."
    assert said in claims["answer_to_question"] and said in claims["confidence_assessment"]


@pytest.mark.parametrize(("model", "kind"), [
    ("nureg-pressure-tank", "ft-analysis"), ("nureg-three-motor", "ft-analysis"),
    ("ngnp-hx-leak", "et-analysis"), ("nasa-lunar-base-smoldering", "et-analysis"),
    ("hse-tank-overfill-lopa", "bt-analysis"), ("harsono-lopa-drainage", "bt-analysis"),
])
def test_the_risk_library_models_results_read_for_a_reader(model: str, kind: str, tmp_path: Path,
                                                            git_identity: None) -> None:
    from latris.operations.analysis_results import report_results
    from latris.operations.library import new_project

    root = tmp_path / model
    new_project(model, root)
    results = [r for r in report_results(root=root) if r.run.result_kind == kind]
    assert results
    for r in results:
        assert_reads_for_a_reader(kind, r.payload)


def test_the_pressure_tanks_rupture_is_said_as_a_count(tmp_path: Path, git_identity: None) -> None:
    from latris.operations.analysis_results import report_results
    from latris.operations.library import new_project

    root = tmp_path / "tank"
    new_project("nureg-pressure-tank", root)
    payload = next(r.payload for r in report_results(root=root) if r.run.result_kind == "ft-analysis")
    summary, claims = reader_for("ft-analysis", payload)
    # NUREG-0492's pressure tank: a top-event probability of about 3.5 in 100,000 (3.501584875e-05 exact).
    assert summary == "Pressure tank rupture happens in about 35 in 1,000,000 cases (0.0035%, almost no chance)."
    assert ("Any one of these alone brings about Pressure tank rupture: K2 contacts fail to open and Tank ruptures "
            "(primary).") in claims["answer_to_question"]
    assert any(c.startswith("K2 contacts fail to open is part of the ways that make up 86% of the chance")
               for c in claims["sensitivity"])


def test_an_unquantified_fault_tree_says_how_many_ways_and_what_is_missing(tmp_path: Path,
                                                                          git_identity: None) -> None:
    from latris.operations.analysis_results import report_results
    from latris.operations.library import new_project

    root = tmp_path / "motor"
    new_project("nureg-three-motor", root)
    payload = next(r.payload for r in report_results(root=root) if r.run.result_kind == "ft-analysis")
    assert not payload["quantified"]
    summary, claims = reader_for("ft-analysis", payload)
    assert summary and f"in {payload['cut_sets_total']} distinct ways" in summary
    assert any(payload["missing_probabilities"][0] in q for q in claims["open_questions"])


def test_an_event_tree_end_is_said_out_of_the_initiating_events_and_a_year() -> None:
    from latris.operations.formalisms.event_tree import _reader_end

    p = {"initiator": "Loss of containment", "frequency": {"per_year": 0.02}}
    d = {"end_state": "Jet fire", "probability": 0.0346, "frequency": 0.00069}
    assert _reader_end(p, d) == ("Jet fire: about 35 in 1,000 cases of Loss of containment (3.5%, almost no "
                                 "chance), which is about 7 times in 10,000 years.")


def test_the_risk_types_inputs_are_named_in_words() -> None:
    from latris.operations.formalisms._risk_mc import answers_words, input_words

    assert input_words("P(Ignition=yes | Gas detected=no)") == "the chance that Ignition is yes when Gas detected is no"
    assert input_words("P(Reactor trips=yes given Operator isolates=no, Pump runs=yes) (no value)") == (
        "the chance that Reactor trips is yes when Operator isolates is no and Pump runs is yes (no value)")
    assert input_words("P(Gas detected=yes)") == "the chance that Gas detected is yes"
    assert input_words("Pressure relief valve (PFD)") == "the chance that Pressure relief valve fails when it is needed"
    assert input_words("Corrosion (frequency)") == "how often Corrosion happens"
    assert input_words("Control fault") == 'the chance of "Control fault"'
    assert answers_words("(start)") == ""


# ── the checks themselves ────────────────────────────────────────────


def test_the_checks_catch_notation_digits_and_numbers_from_nowhere() -> None:
    payload = {"evidence": {"a": "yes"}, "soft": {}, "likelihood": {}, "interventions": {},
               "posteriors": {"b": {"yes": 0.27, "no": 0.73}}, "priors": {"b": {"yes": 0.5, "no": 0.5}},
               "labels": {"a": "A", "b": "B"}}
    assert_reads_for_a_reader("bn-query", payload)
    _check_text("B is no in 73 in 100 cases (73%, likely), from 50 in 100 (about 1.5 times as likely).", payload)
    for wrong in ("P(B = no) = 73%.", "B is no in 73 in 100 cases | A.", "B is no in 72.98 of cases.",
                  "B is no in 64 in 100 cases.", "B is no in 73 in 300 cases."):
        with pytest.raises(AssertionError):
            _check_text(wrong, payload)


def _check_text(text: str, payload: dict[str, Any], kind: str = "") -> None:
    assert "P(" not in text and "|" not in text, f"{kind}: notation in {text!r}"
    plain = _without_names(text, payload)
    for count, denominator, _ in _COUNT.findall(plain):
        assert int(denominator.replace(",", "")) in reader.DENOMINATORS, f"{kind}: {count} in {denominator}"
    for shown in _NUMBER.findall(_COUNT.sub(" ", plain)):
        assert _figures(shown) <= 3, f"{kind}: {shown} has more digits than a reader is given, in {text!r}"
    # A 90% interval's level is the reader's form's own ("90 in 100 runs fall between"), not the result's;
    # any other 90 must come from the result.
    for shown in _NUMBER.findall(_LEVEL_90.sub(" ", plain)):
        assert _derivable(shown, payload), f"{kind}: {shown} doesn't come from the result, in {text!r}"


def test_a_payload_it_cannot_read_gives_no_reader_form() -> None:
    assert reader_for("bn-query", {"labels": {}}) == (None, {})
    assert reader_for("no-such-kind", {}) == (None, {})


def test_results_show_carries_both_forms(tmp_path: Path, git_identity: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from latris.cli.app import app as cli
    from latris.operations.analysis_results import report_results
    from latris.operations.library import new_project

    root = tmp_path / "asia"
    new_project("asia", root)
    run = next(r for r in report_results(root=root) if r.run.result_kind == "bn-query" and r.payload["evidence"])
    monkeypatch.chdir(root)
    runner = CliRunner()
    shown = json.loads(runner.invoke(cli, ["--json", "results", "show", run.run.id]).output)["result"]
    assert shown["claims"] == claims_for("bn-query", run.payload)
    assert shown["reader_summary"] and "P(" not in shown["reader_summary"]
    assert shown["reader_claims"]["answer_to_question"]
    printed = runner.invoke(cli, ["results", "show", run.run.id, "--reader"])
    assert printed.exit_code == 0, printed.output
    flat = " ".join(printed.output.split())
    assert shown["reader_summary"].split(",")[0] in flat and "Answer to question" in flat
    assert '"posteriors"' not in flat
    full = runner.invoke(cli, ["results", "show", run.run.id])
    assert '"posteriors"' in full.output


@pytest.mark.xdist_group("examples")
def test_a_skewed_run_keeps_the_mean_as_the_expected_value(decision_payloads: dict) -> None:
    """#436's second review: on a skewed spread of runs (most at nothing, a rare large payoff) the mean lies
    outside the 5th to 95th percentiles. The reader is still told the mean as the expected value, with the
    interval said apart, never the median in its place."""
    payload = json.loads(json.dumps(decision_payloads["dt-psa"][0]))
    best = next(o for o in payload["outputs"] if o["output"] == payload["best"])
    best.update(p5=0.0, p50=0.0, p95=50.0, mean=120.0)
    summary, _ = reader_for("dt-psa", payload)
    assert f"{payload['best']} has the best expected value (120" in summary, summary
    assert "pulled outside where most runs fall by a few far from the rest; 90 in 100 runs fall between 0 and 50" \
        in summary
    assert_reads_for_a_reader("dt-psa", payload)


def test_an_interval_alone_reads_as_in_a_spread() -> None:
    assert reader.between(28.4, 55.1) == "95 in 100 runs fall between 28 and 55"
    assert reader.spread(41.2, 28.4, 55.1).endswith("; " + reader.between(28.4, 55.1))
    assert reader.between(0.0, 50.0, level=0.9, draws="draws") == "90 in 100 draws fall between 0 and 50"
    with pytest.raises(ValueError, match="above the high end"):
        reader.between(5, 1)


def test_the_checker_holds_a_number_to_what_its_rounding_allows() -> None:
    """#436's second review: the checker's tolerance, and its one fixed level, said exactly."""
    assert _derivable("140", {"v": 144.9}) and not _derivable("140", {"v": 145.6})  # two figures: 5 either way
    assert _derivable("20,000", {"v": 20489.0}) and not _derivable("20,000", {"v": 20600.0})
    assert _derivable("20", {"v": 20.4}) and not _derivable("20", {"v": 20.6})  # two figures: half a unit
    assert not _derivable("90", {"v": 12.0})  # a 90 is no longer taken as given
    _check_text("Over 2,000 runs, 90 in 100 runs fall between 0 and 50.", {"runs": 2000, "p5": 0.0, "p95": 50.0})
    with pytest.raises(AssertionError, match="90 doesn't come from the result"):
        _check_text("It comes to 90 $k.", {"ev": 12.0})


def test_of_several_options_the_two_shown_are_told_apart(decision_payloads: dict) -> None:
    """#436's second review: with a third option far off, two close ones still read differently."""
    payload = json.loads(json.dumps(decision_payloads["dt-analysis"][0]))
    best, other = payload["options"][0]["option"], payload["options"][1]["option"]
    payload["best"], payload["ev"] = best, 1.02
    payload["options"] = [{**payload["options"][0], "ev": 1.02}, {**payload["options"][1], "ev": 1.01},
                          {**payload["options"][0], "option": "Far off", "ev": 0.0}]
    summary, _ = reader_for("dt-analysis", payload)
    assert summary.startswith(f"The best first choice is {best}: on average it comes to 1.02"), summary
    assert f"against 1.01 {payload['units']} for {other}" in summary or f"against 1.01 for {other}" in summary
    # #436's second review, round 3: at any scale, so a trailing zero isn't taken for a figure.
    for best_ev, other_ev, shown in ((1020.0, 1010.0, ("1,020", "1,010")), (10200.0, 10100.0, ("10,200", "10,100")),
                                     (0.0102, 0.0101, ("0.0102", "0.0101"))):
        payload["ev"] = best_ev
        payload["options"][0]["ev"], payload["options"][1]["ev"] = best_ev, other_ev
        summary, _ = reader_for("dt-analysis", payload)
        assert f"comes to {shown[0]}" in summary and f"against {shown[1]}" in summary, summary


def test_a_decision_trees_thresholds_are_chances_in_full(decision_payloads: dict) -> None:
    """#436's second review, round 3: the chance now and where the choice turns are each a count with its
    group, its percentage and the scale's word, never a bare percentage."""
    payload = json.loads(json.dumps(decision_payloads["dt-analysis"][0]))
    x = payload["thresholds"][0]
    best, other = payload["best"], next(o["option"] for o in payload["options"] if o["option"] != payload["best"])
    payload["thresholds"] = [{**x, "p": 0.5, "down": {"p": 0.25, "option": other}, "up": {"p": 0.75, "option": other}},
                             {**x, "p": 0.5, "down": None, "up": None}]
    assert_reads_for_a_reader("dt-analysis", payload)
    _, claims = reader_for("dt-analysis", payload)
    both, never = claims["sensitivity"][-2:]
    assert (f", now 50 in 100 cases (50%, {reader.word(0.5)}), falls below 25 in 100 cases (25%, {reader.word(0.25)}), "
            f"which makes {other} best, or rises above 75 in 100 cases (75%, {reader.word(0.75)}), which makes {other} "
            "best.") in both, both
    assert never.endswith(f"would change the best choice (it is 50 in 100 cases (50%, {reader.word(0.5)}) now)."), never
    assert best and not re.search(r"(?<!\()\b\d+%", both + never), "a bare percentage outside a chance's brackets"


def test_a_count_is_said_in_full() -> None:
    assert reader.whole(2000) == "2,000" and reader.whole(7) == "7"
    with pytest.raises(ValueError):
        reader.whole(2.5)
    assert [reader.given(x) for x in (0.5, 3.0, 1.25)] == ["0.5", "3", "1.25"]
    # #436's second review, round 2: every digit as set, and never an exponent.
    assert [reader.given(x) for x in (0.123456789, 1234567.0, 1e-7, 2.5e12, 1 / 12)] == [
        "0.123456789", "1,234,567", "0.0000001", "2,500,000,000,000", "0.08333333333333333"]
    assert all(float(reader.given(x).replace(",", "")) == x for x in (0.1, 1 / 3, 123.456, 7e-9))


def test_a_number_a_person_set_is_said_as_they_gave_it(decision_payloads: dict) -> None:
    """A threshold, a willingness to pay and a discount rate are what was asked, so none is rounded
    (REPORT-SURFACE.md → ``given``)."""
    def said(kind: str, change) -> tuple[str, dict]:
        payload = json.loads(json.dumps(decision_payloads[kind][0]))
        change(payload)
        return reader_for(kind, payload)

    summary, claims = said("markov-analysis", lambda p: p["settings"].update(
        wtp=20123.0, discount_rate=0.0125, outcome_discount_rate=0.0125))
    assert summary.startswith("At £20,123 per QALY, ")
    assert "Costs and outcomes are discounted by 1.25% a year." in claims["assumptions_limitations"]
    assert "at £20,123 per QALY, " in said("markov-psa", lambda p: p.update(wtp=20123.0))[0]
    row = {"output": "Drug cost", "op": "<", "value": 0.1234, "units": None, "share": 0.4}
    _, claims = said("markov-psa", lambda p: p.update(thresholds=[row]))
    assert any("0.1234 in " in c for c in claims["answer_to_question"]), claims["answer_to_question"]
