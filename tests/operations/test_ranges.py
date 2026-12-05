"""One way to give any model type's value a range (``operations/ranges.py``; latris#151)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import formalisms, ranges
from latris.operations import uncertainty as unc
from latris.repo.layout import ProjectPaths
from latris.testing import build_example


def _manning(base: Path) -> Path:
    return build_example("equation_model", base / "manning")


@pytest.fixture
def manning(built_once) -> Path:
    return built_once(_manning)


def _entry(root: Path, label_id: str):
    return next(e for e in unc.load(ProjectPaths(root)).entries if e.target_id == label_id)


def test_every_type_with_an_uncertainty_problem_says_how_its_values_are_named():
    """A type the uncertainty analyses run on can have its values given ranges, through the same call."""
    missing = [f.model_type for f in formalisms.all_formalisms() if f.problem is not None and f.range_slot is None]
    assert missing == []


def test_a_median_and_error_factor_give_any_type_a_lognormal(manning):
    entry, _ = ranges.set_range("equation_model", "Channel width", "lognormal",
                                {"median": 8.0, "error_factor": 1.5}, rationale="surveyed", root=manning)
    assert entry.parameter_cell_id == "equation_model:value"
    assert entry.rationale == "median 8, error factor 1.5; surveyed"
    assert set(entry.params) == {"mean", "sd"}
    assert _entry(manning, entry.target_id).params == entry.params


def test_a_point_outside_the_range_is_refused_in_its_units(manning):
    with pytest.raises(ValueError, match=r"Channel width's current value 8 m lies outside .*values are in m"):
        ranges.set_range("equation_model", "Channel width", "uniform", {"min": 1, "max": 2}, root=manning)


def test_an_option_the_type_doesnt_read_is_refused(manning):
    with pytest.raises(ValueError, match="--strategy doesn't apply to a"):
        ranges.set_range("equation_model", "Channel width", "uniform", {"min": 7, "max": 9},
                         options=ranges.RangeOptions(strategy="A"), root=manning)


def test_a_dirichlet_goes_only_on_a_set_of_probabilities(manning):
    with pytest.raises(ValueError, match="a Dirichlet goes on a whole set of probabilities"):
        ranges.set_range("equation_model", "Channel width", "dirichlet", {"n": 10}, root=manning)


def test_a_type_without_ranges_is_refused(manning):
    with pytest.raises(ValueError, match="ranges are for"):
        ranges.set_range("mcda", "Channel width", "uniform", {"min": 7, "max": 9}, root=manning)


def test_clearing_takes_the_range_away_once(manning):
    ranges.set_range("equation_model", "Channel width", "uniform", {"min": 7, "max": 9}, root=manning)
    assert ranges.clear_range("equation_model", "Channel width", root=manning)
    with pytest.raises(ValueError, match="has no uncertainty range to clear"):
        ranges.clear_range("equation_model", "Channel width", root=manning)
