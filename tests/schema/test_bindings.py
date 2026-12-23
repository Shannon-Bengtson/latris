"""The shape of a binding, and that the register round-trips (schema/bindings.py)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_model, load_model
from latris.schema.bindings import Binding, BindingRegister
from latris.schema.common import Check, HumanActor, Provenanced
from latris.schema.ids import new_id, parse_id

ADA = HumanActor(name="Ada")


def _binding(**fields) -> Binding:
    return Binding(**{
        "id": new_id("binding"), "factor_id": new_id("node"),
        "dataset_id": f"{new_id('recipe')}/{new_id('step')}", "column": "catch_kt", "units": "kt",
        "author": ADA, **fields,
    })


def test_the_register_round_trips(tmp_path: Path) -> None:
    register = BindingRegister(bindings=[
        _binding(),
        _binding(dataset_id=new_id("dataset"), units="", attribute="sd:constant", origin="ai-proposed",
                 agent="an-agent", checked=Check(author=ADA), rationale="The only series there is."),
    ])
    path = tmp_path / "bindings.yaml"
    dump_model(register, path)
    assert load_model(BindingRegister, path) == register


def test_a_binding_carries_the_provenance_fields_and_its_own_kind_of_id() -> None:
    made = _binding()
    assert isinstance(made, Provenanced) and made.origin == "human-direct" and made.checked is None
    assert parse_id(made.id)[0] == "binding"
    assert made.attribute is None  # the factor itself


@pytest.mark.parametrize("fields", [
    {"id": new_id("threshold")},  # not a binding's ID
    {"factor_id": new_id("edge")},  # a binding is of a factor
    {"dataset_id": "survey"},  # a name, not a reference
    {"dataset_id": f"{new_id('recipe')}/scored"},  # an output is named by its step's ID
    {"dataset_id": f"{new_id('dataset')}/{new_id('step')}"},  # a dataset has no outputs
    {"column": "  "},  # it names a column
    {"unknown": 1},  # strict: nothing unnamed is stored
])
def test_what_a_binding_cannot_hold_is_refused(fields: dict) -> None:
    with pytest.raises(ValidationError):
        _binding(**fields)
