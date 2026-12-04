"""The registry of what a provenance entry can be about (``schema/targets.py``).

The guard here is "every ID kind placed": a new ``IDKind`` is a target, will become one, or never is, and
says which. It can't be added and forgotten.
"""

from __future__ import annotations

from typing import get_args

import pytest

from latris.schema.ids import IDKind, new_id
from latris.schema.targets import (
    FACTOR,
    FINDING,
    LINK,
    NOT_TARGETS,
    NOT_YET_TARGETS,
    PROJECT,
    TARGET_KINDS,
    kind_of_id,
    target_kind,
)


def test_every_id_kind_is_placed_exactly_once() -> None:
    targets = [k.id_kind for k in TARGET_KINDS if k.id_kind is not None]
    placed = [*targets, *NOT_YET_TARGETS, *NOT_TARGETS]
    assert sorted(placed) == sorted(get_args(IDKind)), (
        "every IDKind belongs in exactly one of TARGET_KINDS, NOT_YET_TARGETS or NOT_TARGETS (schema/targets.py)"
    )
    assert len(placed) == len(set(placed))


def test_kinds_have_distinct_names_and_a_reason_when_they_are_not_targets() -> None:
    assert len({k.name for k in TARGET_KINDS}) == len(TARGET_KINDS)
    assert [k for k in TARGET_KINDS if k.id_kind is None] == [PROJECT]  # only the model itself has no ID
    assert all(reason.strip() for reason in [*NOT_YET_TARGETS.values(), *NOT_TARGETS.values()])


def test_kind_of_id() -> None:
    assert kind_of_id(None) is PROJECT
    assert kind_of_id(new_id("node")) is FACTOR
    assert kind_of_id(new_id("edge")) is LINK
    assert kind_of_id(new_id("finding")) is FINDING
    assert kind_of_id(new_id("decision")) is None  # an entry is never about an entry
    assert kind_of_id("Staffing") is None  # text kept where an ID belongs
    assert target_kind("factor") is FACTOR


def test_an_unregistered_kind_gets_no_id() -> None:
    with pytest.raises(ValueError, match="Unknown ID kind 'is'"):
        new_id("is")  # type: ignore[arg-type]
    assert new_id("model-choice").startswith("model-choice_")
