"""One vocabulary on the API and in the build spec: a field is named what the schema names it.

The schema says ``rationale`` for why, ``statement`` for what an entry says, and ``target`` with
``attribute`` for what it is about (docs/engineering/PROVENANCE.md → "Guards", "One vocabulary"). A request
model or a build-spec block that spells one of those another way is listed here, and the list only
shrinks: the entry routes that take the shared names are ``/api/provenance/entries``; the older
per-kind routes and the build spec's keys move over with the app and with imports (#147).

The command line's half of this guard is ``tests/cli/test_entry_verbs.py``.
"""

from __future__ import annotations

from pathlib import Path

from latris.server.app import create_app

# Another word for the rationale, on any model.
FORBIDDEN = {"reason", "why", "because", "target_attribute"}
# Another word for an entry's statement or rationale, on the models that take an entry.
ENTRY_WORDS = {
    "OpenChallengeRequest": {"argument"},
    "ResolveChallengeRequest": {"state"},
    "QuestionRequest": {"question"},
    "SignoffRequest": {"scope", "notes"},
    "MaturityRequest": {"scope", "notes"},
    "SpecChallenge": {"argument"},
}

# Where today's models fall short. Remove a line when the model is renamed; never add one.
GAPS: dict[str, set[str]] = {
    "AIRejectRequest": {"reason"},
    "CorrelationRequest": {"reason"},
    "LeaveOutRequest": {"reason"},
    "LinkRequest": {"reason"},
    "MaturityRequest": {"notes", "scope"},
    "OpenChallengeRequest": {"argument"},
    "QuestionRequest": {"question"},
    "RangeRequest": {"reason"},
    "ResolveChallengeRequest": {"state"},
    "SignoffRequest": {"notes", "scope"},
    "SkippedModelType": {"reason"},
    "SpecArgumentLink": {"reason"},
    "SpecBNScenario": {"reason"},
    "SpecBNUncertainty": {"reason"},
    "SpecChallenge": {"argument"},
    "SpecEquationScenario": {"reason"},
    "SpecEquationUncertainty": {"reason"},
    "SpecLink": {"reason"},
    "SpecPsaCorrelation": {"reason"},
    "SpecPsaRange": {"reason"},
    "SpecRiskUncertainty": {"reason"},
    "SpecScenario": {"reason"},
    "SpecUncertainty": {"reason"},
    "TableUncertaintyRequest": {"reason"},
    "latris__server__routes___risk_mc__UncertaintyRequest": {"reason"},
    "latris__server__routes__bn__ScenarioRequest": {"reason"},
    "latris__server__routes__equation_model__ScenarioRequest": {"reason"},
    "latris__server__routes__equation_model__UncertaintyRequest": {"reason"},
    "latris__server__routes__sd__ScenarioRequest": {"reason"},
    "latris__server__routes__sd__UncertaintyRequest": {"reason"},
}


def _found(root: Path) -> dict[str, set[str]]:
    schemas = create_app(project_root=root).openapi()["components"]["schemas"]
    out: dict[str, set[str]] = {}
    for name, schema in schemas.items():
        fields = set(schema.get("properties", {}))
        hit = (fields & FORBIDDEN) | (fields & ENTRY_WORDS.get(name, set()))
        if hit:
            out[name] = hit
    return out


def test_no_new_model_spells_the_vocabulary_its_own_way(empty_project_root: Path) -> None:
    found = _found(empty_project_root)
    new = {name: sorted(fields - GAPS.get(name, set())) for name, fields in found.items() if fields - GAPS.get(name, set())}
    assert not new, f"use rationale / statement / target / attribute: {new}"


def test_the_gap_list_only_shrinks(empty_project_root: Path) -> None:
    found = _found(empty_project_root)
    gone = {name: sorted(fields - found.get(name, set())) for name, fields in GAPS.items() if fields - found.get(name, set())}
    assert not gone, f"renamed: take these off GAPS: {gone}"


def test_the_shared_entry_routes_take_the_shared_names(empty_project_root: Path) -> None:
    schemas = create_app(project_root=empty_project_root).openapi()["components"]["schemas"]
    assert set(schemas["EntryRequest"]["properties"]) == {"kind", "statement", "rationale", "target", "attribute"}
    assert set(schemas["EditEntryRequest"]["properties"]) == {"statement", "rationale", "target", "attribute"}
    assert set(schemas["CloseEntryRequest"]["properties"]) == {"outcome", "rationale"}
