"""The reader's form of the shared analyses (#408): tornado, global sensitivity, network measures, influence and
dependence, and survival fitted to data. Each is one reader's summary and one reader's claims for every kind the
analysis registers, held to the checks in ``reader_form_checks``; the technical form stays as it was.

A library model is used wherever one can run the analysis: the network measures and influence on a model of each
whole-map type, the global sensitivity of the Ishigami benchmark, and the breast-cancer survival fit. No library
model of the risk, decision tree or Markov types gives its inputs ranges, so their tornado and global sensitivity
are read from the examples, which do.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, NamedTuple

import pytest

from latris.operations.formalisms import result_kinds
from latris.operations.formalisms.tornado import words
from latris.operations.result_claims import claims_for, reader_for
from tests.operations.reader_form_checks import assert_reads_for_a_reader, break_fetching, recorded

SHARED = ("tornado", "gsa", "network", "influence", "survival")
# The sections a reader's claim may go in beyond those its technical claims use.
EXTRA = {"open_questions", "assumptions_limitations"}


def _shared_kinds() -> list[str]:
    return sorted(r.kind for r in result_kinds() if r.kind.rsplit("-", 1)[-1] in SHARED)


def test_every_shared_analysis_kind_has_a_reader_form() -> None:
    kinds = _shared_kinds()
    assert {"ft-tornado", "markov-gsa", "cld-network", "fcm-influence", "markov-survival"} <= set(kinds)
    missing = [k for k in kinds if not any(r.kind == k and r.reader_summary and r.reader_claims
                                           for r in result_kinds())]
    assert not missing, f"no reader's form: {missing}"


def _identity(mp: pytest.MonkeyPatch) -> None:
    for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        mp.setenv(k, "Test Runner")
    for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        mp.setenv(k, "test-runner@example.invalid")


def _same_shape(kind: str, payload: dict[str, Any]) -> None:
    """The reader's claims sit in the technical claims' sections (or in the open questions and limitations), and
    the technical claims are there as before."""
    technical = claims_for(kind, payload)
    _, for_reader = reader_for(kind, payload)
    assert technical, f"{kind}: no technical claims"
    assert set(for_reader) <= set(technical) | EXTRA, f"{kind}: {sorted(set(for_reader) - set(technical))}"


# ── on the library's models ──────────────────────────────────────────


class Library(NamedTuple):
    """The payloads of each kind, and why a kind has none: its model's data can't be fetched here."""

    payloads: dict[str, list[dict[str, Any]]]
    unfetched: dict[str, str]

    def of(self, kind: str) -> list[dict[str, Any]]:
        """The payloads of ``kind``, or skip the test when its model's data couldn't be fetched."""
        if kind in self.unfetched:
            pytest.skip(self.unfetched[kind])
        return self.payloads.get(kind, [])


def _from_library(model: str, root: Path) -> str | None:
    """Start a project from a library model. A model whose data are fetched rather than shipped can't be
    started where the fetch fails: then the reason, for its tests to skip with (TESTING.md → "Hermetic")."""
    from latris.operations.library import get_entry, new_project
    from latris.operations.replications import ExternalDataError

    try:
        new_project(model, root)
    except ExternalDataError as e:
        if not get_entry(model).downloads:
            raise  # a model that ships its data has nothing to fetch, so this is a failure
        return f"{model}'s data can't be fetched here: {e}"
    return None


def _build_library(base: Path) -> Library:
    from latris.operations.formalisms import influence as inf
    from latris.operations.formalisms import network_measures as nm

    out: dict[str, list[dict[str, Any]]] = {}
    unfetched: dict[str, str] = {}
    with pytest.MonkeyPatch.context() as mp:
        _identity(mp)
        mp.setenv("LATRIS_AI_MOCK", "1")
        for model, model_type in (("system-archetypes", "cld"), ("pearl-backdoor", "dag"),
                                  ("kosko-kissinger", "fcm")):
            root = base / model
            assert _from_library(model, root) is None, f"{model} ships its data"
            out.setdefault(f"{model_type}-network", []).append(nm.analyse(model_type, root=root))
            out.setdefault(f"{model_type}-influence", []).append(inf.analyse(model_type, root=root))
        for model, kind in (("ishigami", "sd-gsa"), ("flexsurv-bc", "markov-survival")):
            root = base / model
            why = _from_library(model, root)
            if why is not None:
                unfetched[kind] = why
                continue
            out[kind] = recorded(root, kind)
    return Library(out, unfetched)


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> Library:
    """Payloads from library models: each whole-map type's network measures and influence run on a model of
    that type, and the results the Ishigami and breast-cancer models record. The breast-cancer data are
    fetched, not shipped: where they can't be, the survival cases skip and the rest still run."""
    return _build_library(tmp_path_factory.mktemp("library"))


LIBRARY_KINDS = ("cld-network", "dag-network", "fcm-network", "cld-influence", "dag-influence", "fcm-influence",
                 "sd-gsa", "markov-survival")


@pytest.mark.xdist_group("reader_library")
@pytest.mark.parametrize("kind", LIBRARY_KINDS)
def test_each_library_result_reads_for_a_reader(kind: str, library: Library) -> None:
    payloads = library.of(kind)
    assert payloads, f"no library model gives {kind}"
    for payload in payloads:
        assert_reads_for_a_reader(kind, payload)
        _same_shape(kind, payload)


@pytest.mark.xdist_group("reader_library")
def test_the_library_results_say_what_they_mean(library: Library) -> None:
    kissinger = library.of("fcm-influence")[0]
    assert reader_for("fcm-influence", kissinger)[0] == (
        "Islamic fundamentalism and Arab radicalism drive the map: they act on much and are acted on by little.")
    summary, claims = reader_for("fcm-network", library.of("fcm-network")[0])
    assert summary == ("The shortest routes from one factor to another most often pass through PLO terrorism, Syrian "
                       "control of Lebanon and Arab radicalism, in that order; Islamic fundamentalism leads, through "
                       "chains of links, to the most other factors (5 of the 6).")
    archetypes = reader_for("cld-network", library.of("cld-network")[0])[1]
    assert ("The map falls into 9 parts with no link between them, so a factor's place in one says nothing about "
            "the others.") in archetypes["assumptions_limitations"]
    ishigami = reader_for("sd-gsa", library.of("sd-gsa")[0])[0]
    assert ishigami and ishigami.startswith("Most of the uncertainty in ")


@pytest.mark.xdist_group("reader_library")
def test_the_survival_fit_says_what_it_means(library: Library) -> None:
    summary, claims = reader_for("markov-survival", library.of("markov-survival")[0])
    assert summary == ("Of the 686 records in bc, 299 had the event during up to about 7.3 of follow-up (time in "
                       "recyrs). On the curve that fits them best, half of the Good group have had the event after "
                       "about 8.8.")
    assert ("The Poor group has the event at about 5.3 times the rate of the Good group, and half of the Poor group "
            "have had the event after about 2.6.") in claims["answer_to_question"]
    assert any("the curve that fits best has about 26 in 1,000 of the Good group (2.6%) still without the event"
               in c for c in claims["assumptions_limitations"])


def test_where_the_breast_cancer_data_cant_be_fetched_only_its_cases_skip(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    break_fetching(monkeypatch, tmp_path / "cache")
    lib = _build_library(tmp_path)
    assert set(lib.unfetched) == {"markov-survival"}
    assert "flexsurv-bc's data can't be fetched here" in lib.unfetched["markov-survival"]
    assert set(lib.payloads) == set(LIBRARY_KINDS) - {"markov-survival"}
    with pytest.raises(pytest.skip.Exception, match="flexsurv-bc's data can't be fetched"):
        lib.of("markov-survival")
    assert lib.of("sd-gsa")


def test_a_model_that_ships_its_data_fails_rather_than_skips(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from latris.operations.replications import ExternalDataError

    def refused(model: str, root: Path) -> None:
        raise ExternalDataError("couldn't fetch anything (refused by the test)")

    monkeypatch.setattr("latris.operations.library.new_project", refused)
    with pytest.raises(ExternalDataError):
        _from_library("ishigami", tmp_path / "ishigami")
    assert "flexsurv-bc's data can't be fetched here" in (_from_library("flexsurv-bc", tmp_path / "bc") or "")


# ── on the examples (the risk, decision and Markov types, and the system's Bayesian network) ──


EXAMPLE_KINDS = {"ft-tornado": "fault_tree", "ft-gsa": "fault_tree", "et-tornado": "event_tree",
                 "et-gsa": "event_tree", "bt-tornado": "bow_tie", "bt-gsa": "bow_tie",
                 "dt-tornado": "decision_tree", "dt-gsa": "decision_tree", "markov-tornado": "markov",
                 "markov-gsa": "markov", "bn-gsa": "system", "sd-gsa": "system", "cld-network": "system",
                 "cld-influence": "system", "fcm-network": "fcm", "fcm-influence": "fcm",
                 "dag-network": "effect_estimate", "dag-influence": "effect_estimate"}


@pytest.fixture(scope="module")
def examples(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[dict[str, Any]]]:
    from latris.testing import build_example

    out: dict[str, list[dict[str, Any]]] = {}
    with pytest.MonkeyPatch.context() as mp:
        _identity(mp)
        for example in sorted(set(EXAMPLE_KINDS.values())):
            root = build_example(example, tmp_path_factory.mktemp("examples") / example)
            for kind, there in EXAMPLE_KINDS.items():
                if there == example:
                    out[kind] = recorded(root, kind)
    return out


@pytest.mark.xdist_group("examples")
@pytest.mark.parametrize("kind", sorted(EXAMPLE_KINDS))
def test_each_example_result_reads_for_a_reader(kind: str, examples: dict) -> None:
    assert examples.get(kind), f"the {EXAMPLE_KINDS[kind]} example records no {kind}"
    for payload in examples[kind]:
        assert_reads_for_a_reader(kind, payload)
        _same_shape(kind, payload)


@pytest.mark.xdist_group("examples")
def test_the_examples_say_what_their_sensitivity_means(examples: dict) -> None:
    said = {k: reader_for(k, v[0]) for k, v in examples.items()}
    assert said["ft-tornado"][0] == (
        "Loss of cooling is about 12 in 10,000 cases (0.12%, almost no chance) at the best estimates; Control fault "
        "moves it most, from about 75 in 100,000 to about 569 in 100,000 cases (about 7.6 times as likely) across "
        "the range that input is likely to lie in.")
    assert said["dt-tornado"][0].endswith("moves it most, from -92 to 110 $k across the range that input is likely "
                                          "to lie in, enough on its own to turn it from positive to negative.")
    assert said["et-tornado"][0].startswith("Jet fire is about 7 times in 10,000 years at the best estimates; how "
                                            "often Loss of containment happens moves it most")
    assert said["ft-gsa"][0] == ("Most of the uncertainty in Loss of cooling comes from Control fault, which "
                                 "accounts for about 92% of its spread, counting what it does together with the "
                                 "other inputs.")
    assert said["markov-gsa"][0] == (
        "The inputs that move net monetary benefit of New drug over Standard care most are the chance of going from "
        "Healthy to Sick each cycle under New drug, the chance of going from Healthy to Sick each cycle and Sick "
        "utility, in that order.")
    assert "P(" not in said["bn-gsa"][0] and "Respiratory Health is poor when Transport Policy is strict" in \
        said["bn-gsa"][0]
    assert said["fcm-influence"][0] == "Congestion is where the map's effects arrive: acted on by much, it acts on little."


def test_input_names_are_put_in_words() -> None:
    assert words("P(Healthy → Sick) under New drug") == \
        "the chance of going from Healthy to Sick each cycle under New drug"
    assert words("P(Ignition=yes | Gas detected=no)") == "the chance that Ignition is yes when Gas detected is no"
    assert words("Launched, high demand (payoff)") == 'the payoff of "Launched, high demand"'
    assert words("Air Quality (probability table)") == "the probabilities in Air Quality's table"
    assert words("Overpressure (frequency)") == "how often Overpressure happens"
    assert words("Jet fire (per year)") == "Jet fire"
    assert words("Sick cost") == "Sick cost"


def test_a_tornado_with_nothing_that_moves_it_says_so() -> None:
    payload = {"primary": "Profit", "units": "$", "baseline": 12.0, "parameters": [], "fixed": []}
    summary, claims = reader_for("dt-tornado", payload)
    assert summary == "Profit is 12 $ at the best estimates; none of the inputs with a range moves it."
    assert claims == {"sensitivity": [summary]}


def test_an_unreadable_payload_gives_no_reader_form(tmp_path: Path) -> None:
    assert reader_for("ft-tornado", {"primary": "x"}) == (None, {})
    assert reader_for("markov-survival", {}) == (None, {})
