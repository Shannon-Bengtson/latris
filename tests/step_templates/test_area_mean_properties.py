"""Properties of the ``area_weighted_mean`` template (latris#372), on generated grids and regions.

For a region that is a box in longitude and latitude, the area of its overlap with a cell on the sphere is
known exactly: the overlap's width in longitude times the difference of the sines of its edges' latitudes.
So the template is checked against that formula, worked out here without geometry, on grids of cells of
one degree anywhere on the globe, with missing values; and the mean stays between the smallest and the
largest value it averages, and moves with a linear change of the field. Settings: ``tests/properties.py``.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from latris.step_templates.area_weighted_mean import area_weighted_mean
from tests.properties import PROPERTY
from tests.step_templates._inputs import in_system

xr = pytest.importorskip("xarray")
gpd = pytest.importorskip("geopandas")
shapely = pytest.importorskip("shapely")

values = st.one_of(st.floats(min_value=-100.0, max_value=100.0, allow_nan=False), st.just(float("nan")))


@st.composite
def cases(draw) -> tuple[object, tuple[float, float, float, float]]:
    """A grid of one-degree cells (two to four each way, starting at a whole degree) holding a value, or
    none, at each cell on one day, and a box wholly over it, its edges anywhere."""
    rows, columns = draw(st.integers(2, 4)), draw(st.integers(2, 4))
    south = draw(st.integers(-90, 90 - rows))
    west = draw(st.integers(-180, 180 - columns))
    data = [[draw(values) for _ in range(columns)] for _ in range(rows)]
    field = in_system(xr.Dataset({"tas": (("time", "lat", "lon"), [data])},
                                 coords={"time": pd.date_range("2001-01-01", periods=1),
                                         "lat": [south + 0.5 + i for i in range(rows)],
                                         "lon": [west + 0.5 + j for j in range(columns)]}))
    x0, x1 = sorted(draw(st.floats(west, west + columns, allow_nan=False)) for _ in range(2))
    y0, y1 = sorted(draw(st.floats(south, south + rows, allow_nan=False)) for _ in range(2))
    assume(x1 - x0 > 1e-3 and y1 - y0 > 1e-3)
    return field, (x0, y0, x1, y1)


def _exact(field: object, box: tuple[float, float, float, float]) -> float:
    """The mean over the box, each cell weighted by its overlap's area on the sphere, missing cells left out."""
    x0, y0, x1, y1 = box
    total = weight = 0.0
    for i, lat in enumerate(field["lat"].values):
        south, north = max(lat - 0.5, y0), min(lat + 0.5, y1)
        if north <= south:
            continue
        band = math.sin(math.radians(north)) - math.sin(math.radians(south))
        for j, lon in enumerate(field["lon"].values):
            width = min(lon + 0.5, x1) - max(lon - 0.5, x0)
            value = float(field["tas"].values[0, i, j])
            if width > 0 and not math.isnan(value):
                total += value * width * band
                weight += width * band
    return total / weight if weight > 0 else float("nan")


def _mean(field: object, box: tuple[float, float, float, float]) -> float:
    regions = gpd.GeoDataFrame({"name": ["box"]}, geometry=[shapely.box(*box)], crs="EPSG:4326")
    return float(area_weighted_mean(field, regions, key="name")["tas"].iloc[0])


@PROPERTY
@given(cases())
def test_the_mean_is_the_exact_area_weighted_mean_on_the_sphere(case) -> None:
    field, box = case
    expected, got = _exact(field, box), _mean(field, box)
    if math.isnan(expected):
        assert math.isnan(got)
    else:
        assert got == pytest.approx(expected, rel=1e-9, abs=1e-9)


@PROPERTY
@given(cases())
def test_the_mean_lies_between_the_values_it_averages(case) -> None:
    field, box = case
    got = _mean(field, box)
    assume(not math.isnan(got))
    data = field["tas"].values
    present = data[~np.isnan(data)]
    assert present.min() - 1e-9 <= got <= present.max() + 1e-9


@PROPERTY
@given(cases(), st.floats(-10.0, 10.0, allow_nan=False), st.floats(-50.0, 50.0, allow_nan=False))
def test_a_linear_change_of_the_field_changes_the_mean_the_same_way(case, scale: float, shift: float) -> None:
    field, box = case
    got = _mean(field, box)
    assume(not math.isnan(got))
    changed = field.copy(deep=True)
    changed["tas"] = field["tas"] * scale + shift
    assert _mean(changed, box) == pytest.approx(got * scale + shift, rel=1e-9, abs=1e-6)
