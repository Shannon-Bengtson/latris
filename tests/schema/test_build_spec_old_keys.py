"""A spec written before the keys were renamed still reads: share links in circulation spell them the old way."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from latris.schema.build_spec import BuildSpec


def test_old_keys_read_as_the_shared_words() -> None:
    spec = BuildSpec.model_validate({
        "factors": [{"label": "A"}, {"label": "B"}],
        "links": [{"from": "A", "to": "B", "polarity": "+", "reason": "More A, more B."}],
        "challenges": [{"argument": "B may come first.", "target": "A -> B"}],
    })
    assert spec.links[0].rationale == "More A, more B."
    assert spec.challenges[0].statement == "B may come first."
    written = spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    assert "reason" not in written["links"][0] and "argument" not in written["challenges"][0]


def test_both_spellings_at_once_are_refused() -> None:
    with pytest.raises(ValidationError):
        BuildSpec.model_validate({"factors": [{"label": "A"}, {"label": "B"}],
                                  "links": [{"from": "A", "to": "B", "reason": "x", "rationale": "y"}]})


def test_an_argument_maps_reason_is_its_own_word() -> None:
    spec = BuildSpec.model_validate({"argument_map": {"links": [{"link": "A -> B", "reason": "r1"}]}})
    assert spec.argument_map is not None and spec.argument_map.links[0].reason == "r1"
