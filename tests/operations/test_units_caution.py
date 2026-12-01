"""Units that parse but are very likely a slip get a warning (``_units.caution``): the model runs either
way, so nothing else would say that a result is wrong by many orders of magnitude."""

from __future__ import annotations

import pytest

from latris.operations._units import caution, cautions
from latris.operations.build import build_from_spec, load_spec
from latris.operations.init import init_project


@pytest.mark.parametrize("spec", ["megametre ** 3", "megameter**3", "Mm**3", "kilogram / Mm**3", "gigameter**3"])
def test_a_huge_length_cubed_is_probably_meant_as_litres(spec):
    said = caution(spec)
    assert said and "cube" in said and "liter" in said and spec in said


def test_a_huge_length_squared_is_probably_meant_as_an_area_unit():
    assert "hectare or kilometer**2" in (caution("megametre**2") or "")


@pytest.mark.parametrize("spec", ["megaliter", "ML", "gigaliter", "km**3", "hm**3", "m**3", "megameter",
                                  "microgram/liter", "dimensionless", "person/year", "not a unit"])
def test_ordinary_units_and_unknown_ones_say_nothing(spec):
    assert caution(spec) is None  # an unknown unit is the parser's to report, not this check's


def test_each_slip_is_said_once():
    assert len(cautions(["megametre ** 3", "liter", "megametre ** 3", ""])) == 1


def test_build_says_so_for_a_simulation_and_for_an_equation_model(tmp_path, git_identity):
    root = tmp_path / "m"
    init_project(root, statement="How much phosphorus is in the reservoir?")
    result = build_from_spec(load_spec("""
factors: [{label: Reservoir volume}]
sd:
  roles: [{node: Reservoir volume, role: constant}]
  constants: [{node: Reservoir volume, value: 30, units: megametre ** 3}]
"""), root=root)
    assert not result.notes  # it is applied: a warning, not a refusal
    assert len(result.info) == 1 and "megameter**3 is the volume of a cube 1,000 km on a side" in result.info[0]

    eq = tmp_path / "eq"
    init_project(eq, statement="What is the concentration?")
    result = build_from_spec(load_spec("""
factors: [{label: Volume}]
equation_model:
  values: [{node: Volume, role: input, value: 30, units: megametre ** 3}]
"""), root=eq)
    assert not result.notes and any("megaliter" in line for line in result.info)
