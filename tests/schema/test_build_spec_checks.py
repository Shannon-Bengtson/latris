"""A build spec's carried checks and prose claims round-trip (share links, #55)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from latris.schema.build_spec import BuildSpec


def test_carried_checks_and_claims_round_trip() -> None:
    data = {
        "factors": [{"label": "A"}, {"label": "B"}],
        "links": [{"from": "A", "to": "B", "sources": [
            "plain2020", {"key": "smith2021", "check": {"verdict": "supports", "quote": "a passage from it"}},
        ]}],
        "interpretation": [{"section": "evidence_coverage", "prose": "p", "written_against": ["Coverage: 1/1."]}],
    }
    spec = BuildSpec.model_validate(data)
    again = BuildSpec.model_validate(spec.model_dump(mode="json", by_alias=True, exclude_none=True))
    assert again == spec
    assert again.links[0].sources[1].check.verdict == "supports"  # type: ignore[union-attr]
    assert again.interpretation[0].written_against == ["Coverage: 1/1."]


def test_a_citation_check_carries_the_person_who_made_it() -> None:
    """#384: the person's check behind a verdict travels in the spec, like a factor's or a link's."""
    data = {"factors": [{"label": "A", "sources": [{"key": "smith2021", "check": {
        "verdict": "supports", "quote": "a passage from it",
        "checked": {"by": "Ada", "at": "2026-12-01T00:00:00Z", "given_in": "Asia (library)"}}}]}]}
    spec = BuildSpec.model_validate(data)
    again = BuildSpec.model_validate(spec.model_dump(mode="json", by_alias=True, exclude_none=True))
    assert again == spec
    checked = again.factors[0].sources[0].check.checked  # type: ignore[union-attr]
    assert (checked.by, checked.given_in) == ("Ada", "Asia (library)")
    # A check with no person (an AI's verdict, a link made before this) still reads.
    plain = BuildSpec.model_validate({"factors": [{"label": "A", "sources": [
        {"key": "k", "check": {"verdict": "supports", "quote": "q"}}]}]})
    assert plain.factors[0].sources[0].check.checked is None  # type: ignore[union-attr]


def test_a_carried_check_cannot_claim_to_be_unverified_or_unknown() -> None:
    for verdict in ("unverified", "approved"):
        with pytest.raises(ValidationError):
            BuildSpec.model_validate({"factors": [{"label": "A", "sources": [
                {"key": "k", "check": {"verdict": verdict}}]}]})
