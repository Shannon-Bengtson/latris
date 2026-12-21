"""The reader's form of recorded results (#407): each result kind's summary and claims worded for someone who
has to decide something, beside the technical ones, which stay as they are.

The words are held to three rules: no ``P(`` and no ``|`` notation; no more digits than the reader's form
gives (a count out of one of its denominators, and that count's percentage, carry what the denominator
needs; any other number at most three significant figures); and every number comes from the result's own
payload, as it is or as a percentage, a count, a ratio of two of its probabilities, the share one of them
is of another as a percentage, or one of the reader's form's fixed numbers (its denominators, a 95% or 90%
interval's "95 in 100" or "90 in 100").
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
# a kind that gains one leaves the list. #407 covers the probability model types; this list holds what of
# them is still to come (its decision tree, Markov, ACH and process tracing parts), and the rest is the
# sibling task's. #435 gave the fault tree, event tree and bow-tie their own kinds.
WITHOUT_READER = {
    "ach-analysis", "argument-analysis", "bn-gsa", "bt-gsa", "bt-tornado",
    "cld-influence", "cld-network", "dag-estimate", "dag-external-estimate", "dag-influence", "dag-network",
    "dt-analysis", "dt-gsa", "dt-psa", "dt-tornado", "eq-evaluation", "eq-monte-carlo", "eq-sweep",
    "et-gsa", "et-tornado", "fcm-indices", "fcm-inference", "fcm-influence",
    "fcm-network", "ft-gsa", "ft-tornado", "markov-analysis", "markov-gsa",
    "markov-psa", "markov-survival", "markov-tornado", "mcda-analysis", "sd-calibration", "sd-gsa", "sd-loops",
    "sd-monte-carlo", "sd-options", "sd-sensitivity", "sd-simulation", "toc-impact", "toc-pathways",
    "toc-process-trace",
}

BN_KINDS = ("bn-query", "bn-explanation", "bn-monte-carlo", "bn-options", "bn-sensitivity")
# The risk model types' own result kinds (#435); their tornado and global sensitivity kinds are shared ones.
RISK_KINDS = ("ft-analysis", "ft-monte-carlo", "et-analysis", "et-monte-carlo", "bt-analysis", "bt-monte-carlo")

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
    tolerance = 0.5 * 10 ** -places * (1 + 1e-9)
    if n in {float(d) for d in reader.DENOMINATORS} | {95.0, 90.0, 1.0, 99.0}:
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


# ── on a library model ───────────────────────────────────────────────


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
    for shown in _NUMBER.findall(plain):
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
