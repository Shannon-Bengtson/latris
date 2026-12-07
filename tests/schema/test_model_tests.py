"""The shape of a test and of a run (schema/model_tests.py)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_jsonl_append as append
from latris.repo.yaml_io import dump_model, iter_jsonl, load_model
from latris.schema.common import Check, HumanActor
from latris.schema.ids import new_id
from latris.schema.model_tests import (
    Change,
    Criterion,
    ModelTest,
    ModelTestRegister,
    ModelTestRun,
    Observation,
    Retirement,
    Setup,
)

ADA = HumanActor(name="Ada")


def _test(**fields) -> ModelTest:
    return ModelTest(**{
        "id": new_id("test"), "model_type": "sd", "kind": "direction",
        "statement": "Raising the contact rate raises peak infections",
        "setup": Setup(changes=[Change(target_id=new_id("node"), by="+20%")]),
        "observe": Observation(target_id=new_id("node"), metric="peak"),
        "criterion": Criterion(expect="increases"), "rationale": "More contacts, faster spread.", "author": ADA,
        **fields,
    })


def test_a_register_round_trips_with_everything_a_test_can_carry(tmp_path: Path) -> None:
    register = ModelTestRegister(tests=[
        _test(),
        _test(kind="magnitude", setup=Setup(), criterion=Criterion(min=1, max=50), origin="ai-proposed",
              agent="some-model", checked=Check(author=ADA), source_id=new_id("interaction"),
              retired=Retirement(rationale="The output was removed.", author=ADA)),
        _test(setup=Setup(changes=[Change(target_id=new_id("node"), to="yes", mode="set")]),
              observe=Observation(target_id=new_id("node"), state="poor")),
        _test(kind="agreement", setup=Setup(), criterion=Criterion(same_choice=True)),
    ])
    path = tmp_path / "tests.yaml"
    dump_model(register, path)
    assert load_model(ModelTestRegister, path) == register


def test_a_run_round_trips(tmp_path: Path) -> None:
    run = ModelTestRun(id=new_id("test-run"), test_id=new_id("test"), outcome="failed", measured=12.5, baseline=10,
                       units="person", detail="It rose.", definition="abc", model_fingerprint="def",
                       commit="0" * 40, latris_version="0.0.0", author=ADA)
    path = tmp_path / "runs.jsonl"
    append(run, path)
    assert list(iter_jsonl(ModelTestRun, path)) == [run]


def test_a_change_sets_or_moves_never_both_or_neither() -> None:
    node = new_id("node")
    with pytest.raises(ValidationError, match="give one of them"):
        Change(target_id=node)
    with pytest.raises(ValidationError, match="give one of them"):
        Change(target_id=node, to=1, by="+1")


def test_bounds_are_the_right_way_round_and_an_outcome_is_one_of_three() -> None:
    with pytest.raises(ValidationError, match="above the upper bound"):
        Criterion(min=5, max=1)
    with pytest.raises(ValidationError):
        ModelTestRun(id=new_id("test-run"), test_id=new_id("test"), outcome="not-run", definition="a",
                     model_fingerprint="b", author=ADA)
