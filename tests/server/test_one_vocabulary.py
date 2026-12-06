"""One vocabulary on the API and in the build spec: a field is named what the schema names it.

The schema says ``rationale`` for why, ``statement`` for what an entry says, and ``target`` with
``attribute`` for what it is about (docs/engineering/PROVENANCE.md → "Guards", "One vocabulary"). A request
model or a build-spec block that spells one of those another way is listed here, and the list only
shrinks. It is empty: every request body and every build-spec block takes the shared names (#147). A field
that means something else by one of these words is in ``DOMAIN_WORDS``, with why.

The command line's half of this guard is ``tests/cli/test_entry_verbs.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.server import app as app_module
from latris.server.app import create_app

# Another word for the rationale, on any model.
FORBIDDEN = {"reason", "why", "because", "target_attribute"}
# Another word for an entry's statement or rationale, on the models that take an entry.
ENTRY_WORDS = {
    "ChallengeAddInput": {"argument"},
    "ChallengeCloseBody": {"state"},
    "QuestionAddInput": {"question"},
    "SignoffAddInput": {"scope", "notes"},
    "MaturityRequest": {"scope", "notes"},
    "SpecChallenge": {"argument"},
    "SpecLink": {"reason"},
}

# A field that says something else by the same word, not the rationale: each one explained.
DOMAIN_WORDS: dict[str, set[str]] = {
    # An argument map's link names the reason its premises share (premises under one reason support jointly).
    "ArgumentLinkInput": {"reason"},
    "ArgumentLinkEntry": {"reason"},
    "SpecArgumentLink": {"reason"},
    "SpecArgumentLink-Input": {"reason"},  # the same model, as `export spec` describes it
    "SpecArgumentLink-Output": {"reason"},
    "ArgumentReason": {"reason"},  # a reason in the analysed map: its name
    # A response: why a model type has no interpretation yet. Nobody writes it.
    "SkippedModelType": {"reason"},
    # A response: why Latris asks a checkpoint's questions now, in its own words. Nobody writes it.
    "Checkpoint": {"why"},
    # A response: why the coherence check flags a factor (the words it matched). Nobody writes it.
    "CoherenceFinding": {"reason"},
    # A response: why Latris wrote no test for an implied independence. Nobody writes it.
    "Skipped": {"why"},
}

# Where today's models fall short. Remove a line when the model is renamed; never add one. These four were
# in the JSON all along and showed here once their responses had models (#187); renaming them changes the
# API, so it is its own change (#189).
GAPS: dict[str, set[str]] = {
    "EqUncertainty": {"reason"},  # a range's rationale, in `eq show`
    "EqScenarioRow": {"reason"},  # a scenario's rationale, in `eq scenarios`
    "BriefLink": {"reason"},  # a link's rationale, in `analyse brief`
    "LeaveOut": {"reason"},  # why a factor isn't adjusted for, in `analyse brief`
}


@pytest.fixture(autouse=True)
def _latris_only(monkeypatch: pytest.MonkeyPatch) -> None:
    # latris's own models only: an installed plugin (the Latris app's) brings models this repo doesn't own.
    monkeypatch.setattr(app_module, "_register_plugins", lambda app: None)


def _found(root: Path) -> dict[str, set[str]]:
    schemas = create_app(project_root=root).openapi()["components"]["schemas"]
    out: dict[str, set[str]] = {}
    for name, schema in schemas.items():
        fields = set(schema.get("properties", {}))
        hit = ((fields & FORBIDDEN) | (fields & ENTRY_WORDS.get(name, set()))) - DOMAIN_WORDS.get(name, set())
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
    """Each kind's routes (``operations/specs/_entries.py``) take the shared names: what is added, edited and
    closed, for every kind that has the verb."""
    from latris.schema.provenance import ENTRY_KINDS, VERBS_NOT_FOR

    schemas = create_app(project_root=empty_project_root).openapi()["components"]["schemas"]
    for kind in (k.name for k in ENTRY_KINDS):
        title = kind.capitalize()
        if kind not in ("evidence", "signoff"):  # a citation names its source; a sign-off its signer's role
            assert set(schemas[f"{title}AddInput"]["properties"]) == {"statement", "rationale", "target", "attribute"}
        if (kind, "edit") not in VERBS_NOT_FOR:
            assert set(schemas[f"{title}EditBody"]["properties"]) == {"statement", "rationale", "target", "attribute"}
        if (kind, "close") not in VERBS_NOT_FOR:
            assert set(schemas[f"{title}CloseBody"]["properties"]) == {"outcome", "rationale"}
