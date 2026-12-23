"""The shape of a decision threshold, and that it is stored with the project (schema/thresholds.py)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_model, load_model
from latris.schema import ProjectFoundation
from latris.schema.common import Check, HumanActor, Provenanced
from latris.schema.ids import new_id, parse_id
from latris.schema.project import SCHEMA_VERSION
from latris.schema.thresholds import DecisionThreshold

ADA = HumanActor(name="Ada")


def _threshold(**fields) -> DecisionThreshold:
    return DecisionThreshold(**{
        "id": new_id("threshold"), "factor_id": new_id("node"), "direction": "above", "value": 30.0,
        "units": "kt", "time": 10.0, "description": "The council's minimum stock.", "author": ADA, **fields,
    })


def test_a_project_round_trips_with_its_thresholds(tmp_path: Path) -> None:
    foundation = ProjectFoundation(statement="How much fish can be caught?", decision_thresholds=[
        _threshold(),
        _threshold(direction="below", value=1e-4, units="1/year", time=None, description="",
                   origin="ai-proposed", agent="an-agent", checked=Check(author=ADA)),
    ])
    path = tmp_path / "project.yaml"
    dump_model(foundation, path)
    assert load_model(ProjectFoundation, path) == foundation


def test_a_project_saved_without_thresholds_still_loads(tmp_path: Path) -> None:
    """The field is an addition: a project.yaml written before it existed has none, and reads as none.
    The schema version is unchanged, so such a project isn't refused at the door."""
    path = tmp_path / "project.yaml"
    path.write_text(f"statement: Why?\nschema_version: {SCHEMA_VERSION}\n", encoding="utf-8")
    assert load_model(ProjectFoundation, path).decision_thresholds == []
    assert SCHEMA_VERSION >= 8


def test_the_key_is_in_the_file_only_while_there_is_a_threshold(tmp_path: Path) -> None:
    """A project that records no threshold is written exactly as before the field existed, so an earlier
    Latris (which refuses a key it doesn't know) still opens it."""
    path = tmp_path / "project.yaml"
    bare = ProjectFoundation(statement="Why?")
    dump_model(bare, path)
    assert "decision_thresholds" not in path.read_text(encoding="utf-8")
    assert load_model(ProjectFoundation, path) == bare

    dump_model(bare.model_copy(update={"decision_thresholds": [_threshold()]}), path)
    assert "decision_thresholds:" in path.read_text(encoding="utf-8")
    dump_model(bare, path)  # the last one removed
    assert "decision_thresholds" not in path.read_text(encoding="utf-8")
    assert "decision_thresholds" in bare.model_dump(mode="json")  # a response still always sends it


def test_a_threshold_has_its_own_id_kind_and_the_provenance_fields() -> None:
    t = _threshold()
    assert parse_id(t.id)[0] == "threshold"
    assert isinstance(t, Provenanced)
    assert (t.origin, t.checked, t.source_id) == ("human-direct", None, None)


def test_when_it_was_recorded_is_read_from_its_id_and_never_stored() -> None:
    """SCHEMA_NOTES.md → "What the schema deliberately does NOT carry": no creation time beside a ULID."""
    from latris.schema.ids import id_timestamp

    t = _threshold()
    assert not {"at", "created_at"} & set(t.model_dump())
    assert id_timestamp(t.id).tzinfo is not None
    with pytest.raises(ValidationError):
        _threshold(at="2026-01-01T00:00:00Z")


@pytest.mark.parametrize("bad", [
    {"direction": "over"}, {"value": float("nan")}, {"value": float("inf")}, {"time": float("inf")},
    {"reason": "The council said so."},  # no free-text reason of its own: that is an entry about it
])
def test_what_a_threshold_refuses(bad: dict) -> None:
    with pytest.raises(ValidationError):
        _threshold(**bad)
