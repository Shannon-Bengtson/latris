"""A model type declares the values its factors and links hold (``ModelTypeSpec.values``).

An entry about a value names it with the model type (``sd:constant``); a name the type doesn't declare
is refused. This guard holds the declarations to the names the code uses: each typed name written in
the package (a range's cell, a value file) is declared, or listed here as something that isn't a value
a factor or link holds. Design: docs/engineering/PROVENANCE.md → "Targets".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import latris
from latris.operations import targets
from latris.schema.model_types import MODEL_TYPE_REGISTRY
from latris.schema.targets import FACTOR, FINDING

# Typed names in the code that are not values a factor or link holds. This list only shrinks.
NOT_VALUES = {
    ("decision_tree", "best"): "a result: the best option",
    ("decision_tree", "ev"): "a result: an expected value",
    ("decision_tree", "evpi"): "a result: the value of perfect information",
    ("decision_tree", "settings"): "the model type's settings, an attribute of the project (settings:decision_tree)",
    ("markov", "settings"): "the model type's settings, an attribute of the project (settings:markov)",
    ("mcda", "best"): "a result: the best option",
    ("mcda", "total"): "a result: an option's overall value",
    ("bow_tie", "status"): "a result: a barrier's status in the assessment",
    ("event_tree", "structure"): "the tree's shape, not a value",
    ("equation_model", "scenarios"): "scenarios are things of their own (scenario_…)",
}


def _names_in_code() -> set[tuple[str, str]]:
    types = "|".join(sorted(MODEL_TYPE_REGISTRY, key=len, reverse=True))
    found: set[tuple[str, str]] = set()
    package = Path(latris.__file__).parent
    for path in sorted(package.rglob("*.py")):
        if "replications" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        found.update(re.findall(rf'"({types}):([a-z_]+)', text))
        found.update(re.findall(rf'_cell\("({types})", "([a-z_]+)"', text))
        owner = re.search(r'^_?MODEL_TYPE = "([a-z_]+)"', text, re.M)
        if owner:
            stores = re.findall(r'_store\.(?:save|load|path)\((?:paths|root), "([a-z_]+)"', text)
            stores += re.findall(r'(?:_path|_load)\(paths, (?:\w+, )?"([a-z_]+)"', text)
            found.update((owner.group(1), name) for name in stores)
    return found


def test_every_typed_value_name_the_code_uses_is_declared() -> None:
    declared = {(m, v) for m, spec in MODEL_TYPE_REGISTRY.items() for v in (*spec.values, *spec.model_attributes)}
    used = _names_in_code()
    assert used - declared - set(NOT_VALUES) == set(), (
        "a model type holds a value its ModelTypeSpec.values doesn't declare (schema/model_types.py)"
    )
    assert set(NOT_VALUES) <= used, "NOT_VALUES names something the code no longer uses: remove it"
    assert not set(NOT_VALUES) & declared


def test_every_declared_value_belongs_to_a_registered_model_type() -> None:
    for model_type, spec in MODEL_TYPE_REGISTRY.items():
        assert len(set(spec.values)) == len(spec.values), model_type
        assert all(re.fullmatch(r"[a-z_]+", v) for v in spec.values), model_type


@pytest.mark.parametrize(
    "attribute", ["sd:constant", "bn:cpt", "polarity", "weight", "event_tree:probability:pump=fails", "markov:cost"]
)
def test_a_declared_value_is_an_attribute_of_a_factor(attribute: str) -> None:
    assert targets.check_attribute(FACTOR, attribute) == attribute


@pytest.mark.parametrize("attribute", ["sd:nonsense", "bn:constant", "sd:", "causal_dag:anything"])
def test_a_value_its_model_type_does_not_declare_is_refused(attribute: str) -> None:
    with pytest.raises(ValueError, match="holds no"):
        targets.check_attribute(FACTOR, attribute)


def test_the_refusal_says_what_the_model_type_holds() -> None:
    with pytest.raises(ValueError, match="sd:constant, sd:initial_value"):
        targets.check_attribute(FACTOR, "sd:rate")


def test_only_things_that_hold_values_take_one() -> None:
    with pytest.raises(ValueError, match="has no attribute"):
        targets.check_attribute(FINDING, "sd:constant")
