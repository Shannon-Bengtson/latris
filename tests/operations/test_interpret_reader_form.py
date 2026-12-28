"""The claims an interpretation section someone deciding reads works out from the model itself (#464).

Since #409 those sections take each recorded result's reader's form. The claims their extractors compute from the
model (graph measures, a type's own measures, evidence coverage) are worded the same way: no statistics term and no
number with more digits than a reader is given, and a claim the recorded result's reader's form already makes is
said once. The sections for the modeller, and the extractors called for them, keep the technical claims.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from latris.operations import interpret
from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY
from latris.operations.library import get_entry, list_library, new_project
from latris.operations.replications import ExternalDataError
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import ProjectFoundation
from tests.operations.reader_form_checks import break_fetching, check_words, figures

READER_SECTIONS = sorted(s for s, spec in INTERPRET_SECTION_REGISTRY.items() if spec.reader_form)


def test_the_five_sections_someone_deciding_reads() -> None:
    assert READER_SECTIONS == ["answer_to_question", "confidence_assessment", "implications", "key_findings",
                               "sensitivity"]


def _library(base: Path, model: str) -> Path:
    """A project started from a library model. A model whose data are fetched rather than shipped is skipped
    where the fetch fails (TESTING.md → "Hermetic")."""
    root = base / model
    try:
        new_project(model, root)
    except ExternalDataError as e:
        if not get_entry(model).downloads:
            raise  # a model that ships its data has nothing to fetch, so this is a failure
        pytest.skip(f"{model}'s data can't be fetched here: {e}")
    return root


def _types(root: Path) -> list[str]:
    return list(load_model(ProjectFoundation, ProjectPaths(root).project_yaml).selected_model_types)


def _names(root: Path) -> set[str]:
    """Every factor's and link's label, and every recorded result's texts: digits in a name aren't numbers."""
    from latris.operations.analysis_results import get_result, report_results
    from latris.schema import Substrate
    from tests.operations.reader_form_checks import _names as texts

    substrate = load_model(Substrate, ProjectPaths(root).conceptual_yaml)
    names = {e.label for e in substrate.entities}
    payloads = [get_result(r.run.id, root=root)[1] for r in report_results(root=root, include_hidden=True)]
    return names | texts(payloads)


def _records_results(root: Path) -> bool:
    from latris.operations.analysis_results import report_results

    return bool(report_results(root=root, include_hidden=True))


# ── a fault tree: its importance said once, in a reader's words ─────────


def _pressure_tank(base: Path) -> Path:
    return _library(base, "nureg-pressure-tank")


@pytest.fixture
def pressure_tank(built_once) -> Path:
    return built_once(_pressure_tank)


def test_fault_tree_sensitivity_names_no_measure_and_says_each_importance_once(pressure_tank: Path) -> None:
    from latris.operations import fault_tree

    claims = interpret.extract_claims("sensitivity", "fault_tree", root=pressure_tank)
    assert claims
    assert not [c for c in claims if "fussell" in c.lower()]
    for c in claims:
        for shown in re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?", re.sub(r"\d[\d,]* in \d[\d,]*", " ", c)):
            assert figures(shown) <= 2, f"{shown} in {c!r}"
    important = [i["event"] for i in fault_tree.analyse(root=pressure_tank)["importance"][:3]
                 if i["fussell_vesely"] > 0]
    assert important
    for event in important:
        said = [c for c in claims if c.startswith(event) and "%" in c]
        assert len(said) == 1, f"{event}'s importance is said {len(said)} times: {claims}"


def test_fault_tree_answer_and_implications_word_the_chance(pressure_tank: Path) -> None:
    for section in ("answer_to_question", "implications"):
        claims = interpret.extract_claims(section, "fault_tree", root=pressure_tank)
        assert not [c for c in claims if "fussell" in c.lower() or "e-0" in c], claims
        assert len(claims) == len(set(claims)), f"{section}: a claim is said twice: {claims}"


def test_the_modellers_form_keeps_the_technical_claims(pressure_tank: Path) -> None:
    """The extractor called for the modeller, and the type's own technical claims, are as they were."""
    from latris.operations import formalisms

    paths = ProjectPaths(pressure_tank)
    technical = interpret._extract_sensitivity("fault_tree", paths)
    assert any("Fussell" in c for c in technical)
    assert any("Fussell" in c for c in formalisms.claims("fault_tree", paths, "implications"))
    assert interpret._extract_sensitivity("fault_tree", paths, for_reader=True) != technical


# ── a causal map: no graph measure named ──────────────────────────────


def _archetypes(base: Path) -> Path:
    return _library(base, "system-archetypes")


@pytest.fixture
def archetypes(built_once) -> Path:
    return built_once(_archetypes)


def test_causal_map_sections_name_no_graph_measure(archetypes: Path) -> None:
    for section in READER_SECTIONS:
        for c in interpret.extract_claims(section, "cld", root=archetypes):
            assert "betweenness" not in c.lower() and "centrality" not in c.lower(), f"{section}: {c!r}"
    paths = ProjectPaths(archetypes)
    assert any("betweenness" in c for c in interpret._extract_sensitivity("cld", paths))
    assert any("betweenness" in c for c in interpret._extract_key_findings("cld", paths))


def test_confidence_is_counted_not_a_percentage(archetypes: Path) -> None:
    claims = interpret.extract_claims("confidence_assessment", "cld", root=archetypes)
    assert re.match(r"\d+ of the \d+ links have a source", claims[0]), claims
    assert not [c for c in claims if "%" in c], claims


# ── every library model that records results ──────────────────────────


@pytest.mark.parametrize("model", sorted(e.id for e in list_library()))
def test_every_claim_of_the_reader_sections_reads_for_a_reader(model: str, tmp_path: Path, git_identity,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    root = _library(tmp_path, model)
    if not _records_results(root):
        pytest.skip(f"{model} records no result")
    names = _names(root)
    for model_type in _types(root):
        for section in READER_SECTIONS:
            claims = interpret.extract_claims(section, model_type, root=root)
            for c in claims:
                check_words(c, sorted(names), f"{model} {model_type} {section}")
            said = [c for c in claims if not c.startswith("  - ")]
            assert len(said) == len(set(said)), f"{model} {model_type} {section}: a claim said twice: {claims}"


def test_a_model_whose_data_cant_be_fetched_is_skipped(tmp_path: Path, git_identity,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    break_fetching(monkeypatch, tmp_path / "cache")
    with pytest.raises(pytest.skip.Exception, match="flexsurv-bc's data can't be fetched"):
        test_every_claim_of_the_reader_sections_reads_for_a_reader("flexsurv-bc", tmp_path / "bc", git_identity,
                                                                   monkeypatch)
    # A model that ships its data still runs where nothing can be fetched: a skip of it fails this test.
    try:
        test_every_claim_of_the_reader_sections_reads_for_a_reader("ishigami", tmp_path / "ishigami", git_identity,
                                                                   monkeypatch)
    except pytest.skip.Exception as e:
        pytest.fail(f"ishigami was skipped where nothing can be fetched: {e}")


def test_a_model_that_ships_its_data_fails_rather_than_skips(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(model: str, root: Path) -> None:
        raise ExternalDataError("couldn't fetch anything (refused by the test)")

    monkeypatch.setattr(f"{__name__}.new_project", refused)
    with pytest.raises(ExternalDataError):
        _library(tmp_path, "ishigami")


# ── an event tree: its frequencies said once, in a reader's words ─────


def _lunar_base(base: Path) -> Path:
    return _library(base, "nasa-lunar-base-smoldering")


@pytest.fixture
def lunar_base(built_once) -> Path:
    return built_once(_lunar_base)


def test_event_tree_answer_gives_no_raw_frequency(lunar_base: Path) -> None:
    from latris.operations import formalisms

    technical = formalisms.claims("event_tree", ProjectPaths(lunar_base), "answer")
    assert any(" per year, mostly through " in c for c in technical)
    claims = interpret.extract_claims("answer_to_question", "event_tree", root=lunar_base)
    assert not [c for c in claims if " per year, mostly through " in c or "=yes" in c or "=no" in c], claims
    assert any("times a year" in c or "times in" in c for c in claims)
    sensitivity = interpret.extract_claims("sensitivity", "event_tree", root=lunar_base)
    assert any("nobody has verified" in c for c in sensitivity), sensitivity


# ── said once ─────────────────────────────────────────────────────────


def test_a_claim_and_its_items_are_said_once() -> None:
    model = ["Alone.", "Heading:", "  - a", "  - b"]
    extra = ["Alone.", "Heading:", "  - a", "  - b",  # the same claim with the same items: once
             "Other heading:", "  - c", "  - c",  # an item twice under its claim: once
             "Heading:", "  - z",  # the same claim with other items: kept with them
             "New."]
    assert interpret._said_once(model, extra) == ["Other heading:", "  - c", "Heading:", "  - z", "New."]


# ── ties ─────────────────────────────────────────────────────────────


def test_factors_tied_for_the_most_links_are_named_together(tmp_path: Path, git_identity) -> None:
    from latris.operations.edges import add_edge
    from latris.operations.init import init_project
    from latris.operations.nodes import add_node
    from latris.operations.project import update_selected_models

    root = tmp_path / "tied"
    init_project(root, statement="What drives turnover?")
    update_selected_models(["cld"], root=root)
    for label in ("Pay", "Morale", "Workload", "Turnover"):
        add_node(label, root=root)
    for a, b in (("Pay", "Morale"), ("Workload", "Morale"), ("Morale", "Turnover"), ("Turnover", "Workload"),
                 ("Pay", "Workload")):
        add_edge(a, b, root=root)
    claims = interpret.extract_claims("key_findings", "cld", root=root)
    linked = [c for c in claims if "links" in c]
    assert linked == ["Morale and Workload each have 3 links, more than any other factor."], claims
