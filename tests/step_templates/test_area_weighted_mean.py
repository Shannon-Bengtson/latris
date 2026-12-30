"""The ``area_weighted_mean`` template: a grid's mean over each region, each cell weighted by the area of
its part inside the region (docs/engineering/DATA.md → "Templates"; latris#372).

The expected values are worked out here without the template: a cell between two latitudes has an area on
the sphere proportional to the difference of their sines times its width in longitude.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from latris.step_templates.area_weighted_mean import area_weighted_mean
from tests.step_templates._inputs import in_system

xr = pytest.importorskip("xarray")
gpd = pytest.importorskip("geopandas")
shapely = pytest.importorskip("shapely")


def _band(south: float, north: float) -> float:
    return math.sin(math.radians(north)) - math.sin(math.radians(south))


def _field(values: list[list[float]] | None = None, *, days: int = 2) -> object:
    """Cells of one degree from the equator north and the prime meridian east (two by two unless *values*
    says otherwise), each its own value on every day."""
    values = values or [[1.0, 2.0], [3.0, 4.0]]
    lat = [0.5 + i for i in range(len(values))]
    lon = [0.5 + j for j in range(len(values[0]))]
    times = pd.date_range("2001-03-01", periods=days, freq="D")
    data = np.array([values] * days, dtype=float)
    return in_system(xr.Dataset({"tas": (("time", "lat", "lon"), data, {"units": "K"})},
                                coords={"time": times, "lat": ("lat", lat, {"units": "degrees_north"}),
                                        "lon": ("lon", lon, {"units": "degrees_east"})}))


def _regions(**boxes: tuple[float, float, float, float]) -> object:
    return gpd.GeoDataFrame({"basin": list(boxes)}, geometry=[shapely.box(*b) for b in boxes.values()],
                            crs="EPSG:4326")


def _mean(table: pd.DataFrame, basin: str) -> float:
    values = table.loc[table["basin"] == basin, "tas"].unique()
    assert len(values) == 1  # the same on every day
    return float(values[0])


def test_each_cell_counts_by_its_area_on_the_sphere_and_its_share_inside() -> None:
    table = area_weighted_mean(_field(), _regions(all=(0, 0, 2, 2), half=(0, 0, 0.5, 2)), key="basin")
    south, north = _band(0, 1), _band(1, 2)
    assert _mean(table, "all") == pytest.approx((1 * south + 2 * south + 3 * north + 4 * north) /
                                                (2 * south + 2 * north), abs=1e-12)
    # Half of each western cell is inside: the halves weigh as the cells do.
    assert _mean(table, "half") == pytest.approx((1 * south + 3 * north) / (south + north), abs=1e-12)
    # A region over a quarter of one cell and the whole of its eastern neighbour.
    table = area_weighted_mean(_field(), _regions(odd=(0.75, 0, 2, 1)), key="basin")
    assert _mean(table, "odd") == pytest.approx((1 * 0.25 + 2 * 1.0) / 1.25, abs=1e-12)


def test_the_table_is_one_row_for_each_region_and_time_in_their_orders() -> None:
    table = area_weighted_mean(_field(days=3), _regions(b=(0, 0, 1, 1), a=(1, 1, 2, 2)), key="basin")
    assert list(table.columns) == ["basin", "time", "tas"]
    assert list(table["basin"]) == ["b"] * 3 + ["a"] * 3
    assert list(table["time"]) == list(pd.date_range("2001-03-01", periods=3)) * 2
    assert list(table["tas"]) == [1.0] * 3 + [4.0] * 3


def test_a_cell_s_edges_come_from_its_bounds_variable_when_the_grid_has_one() -> None:
    field = _field([[1.0], [3.0]])
    # The southern cell runs from the equator to 1.8°N, the northern from 1.8°N to 2°N.
    field = field.assign(lat_bnds=(("lat", "nv"), [[0.0, 1.8], [1.8, 2.0]]), lon_bnds=(("lon", "nv"), [[0.0, 1.0]]))
    field["lat"].attrs["bounds"] = "lat_bnds"
    field["lon"].attrs["bounds"] = "lon_bnds"
    table = area_weighted_mean(field, _regions(all=(0, 0, 1, 2)), key="basin")
    assert _mean(table, "all") == pytest.approx((1 * _band(0, 1.8) + 3 * _band(1.8, 2)) / _band(0, 2), abs=1e-12)


def test_near_a_pole_a_cell_weighs_less_and_no_edge_goes_past_the_pole() -> None:
    times = pd.date_range("2001-01-01", periods=1)
    field = in_system(xr.Dataset({"tas": (("time", "lat", "lon"), [[[1.0, 1.0], [5.0, 5.0]]])},
                                 coords={"time": times, "lat": [80.0, 89.0], "lon": [0.5, 1.5]}))
    # Edges halfway between (84.5) and half a step beyond: -> 75.5 and 93.5, clipped to 90.
    table = area_weighted_mean(field, _regions(cap=(0, 70, 1, 90)), key="basin", outside="ignore")
    south, north = _band(75.5, 84.5), _band(84.5, 90)
    assert _mean(table, "cap") == pytest.approx((1 * south + 5 * north) / (south + north), abs=1e-12)


def test_a_missing_value_is_left_out_or_makes_the_mean_missing_as_asked() -> None:
    field = _field()
    field["tas"][0, 0, 0] = np.nan  # the south-western cell on the first day
    regions = _regions(west=(0, 0, 1, 2))
    skipped = area_weighted_mean(field, regions, key="basin")
    assert list(skipped["tas"]) == [3.0, pytest.approx((1 * _band(0, 1) + 3 * _band(1, 2)) / _band(0, 2))]
    kept = area_weighted_mean(field, regions, key="basin", missing="missing")
    assert np.isnan(kept["tas"].iloc[0]) and not np.isnan(kept["tas"].iloc[1])
    field["tas"][0, :, 0] = np.nan
    assert np.isnan(area_weighted_mean(field, regions, key="basin")["tas"].iloc[0])


def test_a_region_outside_the_grid_is_refused_unless_asked_to_average_the_part_over_it() -> None:
    regions = _regions(over=(1, 0, 3, 1))  # half of it east of the grid's last cell
    with pytest.raises(ValueError, match=r"'over' is 50.0% outside the grid's cells"):
        area_weighted_mean(_field(), regions, key="basin")
    assert _mean(area_weighted_mean(_field(), regions, key="basin", outside="ignore"), "over") == 2.0
    far = _regions(far=(10, 10, 11, 11))
    assert area_weighted_mean(_field(), far, key="basin", outside="ignore")["tas"].isna().all()


def test_longitudes_are_compared_as_written_never_wrapped() -> None:
    field = _field().assign_coords(lon=[358.5, 359.5])
    with pytest.raises(ValueError, match="never wrapped"):
        area_weighted_mean(field, _regions(west=(-2, 0, 0, 2)), key="basin")


def test_regions_in_another_coordinate_system_are_refused_never_reprojected() -> None:
    regions = _regions(a=(0, 0, 1, 1)).set_crs("EPSG:3857", allow_override=True)
    with pytest.raises(ValueError, match=r"EPSG:3857.*EPSG:4326.*step of its own"):
        area_weighted_mean(_field(), regions, key="basin")
    with pytest.raises(ValueError, match="name no coordinate system"):
        area_weighted_mean(_field(), _regions(a=(0, 0, 1, 1)).set_crs(None, allow_override=True), key="basin")


def test_a_grid_that_names_no_coordinate_system_is_refused_never_taken_to_be_wgs_84() -> None:
    """What a grid file doesn't say is never guessed (docs/engineering/DATA.md → "Grids"), so regions on
    WGS 84 aren't averaged over a grid whose datum nobody stated (the batch's second review, latris#372)."""
    field = _field().drop_vars("crs")
    del field["tas"].attrs["grid_mapping"]
    with pytest.raises(ValueError, match=r"names no coordinate system.*grid_mapping attribute"):
        area_weighted_mean(field, _regions(a=(0, 0, 1, 1)), key="basin")
    # Said in a step of its own, as the message asks, it is averaged.
    table = area_weighted_mean(in_system(field), _regions(a=(0, 0, 1, 1)), key="basin")
    assert _mean(table, "a") == 1.0


def test_a_variable_that_names_no_coordinate_system_is_refused_even_when_another_names_one() -> None:
    """One variable's grid mapping is never taken for another's: a grid where ``tas`` names ``crs`` and
    ``pr`` names nothing is refused, naming ``pr`` (the batch's second review of #565, latris#372)."""
    field = _field()
    field["pr"] = field["tas"] * 2
    del field["pr"].attrs["grid_mapping"]
    assert "grid_mapping" in field["tas"].attrs
    with pytest.raises(ValueError, match=r"variable\(s\) pr name no grid mapping"):
        area_weighted_mean(field, _regions(a=(0, 0, 1, 1)), key="basin", variables=["tas", "pr"])
    # The variable that names one is still averaged alone, and both once each names it.
    table = area_weighted_mean(field, _regions(a=(0, 0, 1, 1)), key="basin", variables=["tas"])
    assert _mean(table, "a") == 1.0
    field["pr"].attrs["grid_mapping"] = "crs"
    table = area_weighted_mean(field, _regions(a=(0, 0, 1, 1)), key="basin", variables=["tas", "pr"])
    assert list(table.columns) == ["basin", "time", "tas", "pr"]
    # Two different mappings are still refused.
    field["crs2"] = field["crs"]
    field["pr"].attrs["grid_mapping"] = "crs2"
    with pytest.raises(ValueError, match="2 grid mappings"):
        area_weighted_mean(field, _regions(a=(0, 0, 1, 1)), key="basin", variables=["tas", "pr"])


def test_the_grid_s_own_mapping_is_its_coordinate_system() -> None:
    field = in_system(_field().drop_vars("crs"), "EPSG:4283")  # GDA94, in latitude and longitude
    with pytest.raises(ValueError, match="EPSG:4326.*GDA94"):
        area_weighted_mean(field, _regions(a=(0, 0, 1, 1)), key="basin")
    table = area_weighted_mean(field, _regions(a=(0, 0, 1, 1)).to_crs("EPSG:4283"), key="basin")
    assert list(table.columns) == ["basin", "time", "tas"]
    field["crs"].attrs = {"grid_mapping_name": "lambert_conformal_conic"}
    with pytest.raises(ValueError, match="latitude and longitude only"):
        area_weighted_mean(field, _regions(a=(0, 0, 1, 1)), key="basin")


@pytest.mark.parametrize(("regions", "settings", "phrase"), [
    (None, {}, "Give key"),
    ("table", {"key": "basin"}, "as shapes"),
    ("ok", {"key": "nope"}, "no column 'nope'"),
    ("twice", {"key": "basin"}, "more than once"),
    ("line", {"key": "basin"}, "is a LineString"),
    ("ok", {"key": "basin", "missing": "drop"}, "Give missing"),
    ("ok", {"key": "basin", "outside": "clip"}, "Give outside"),
    ("ok", {"key": "basin", "latitude": "y"}, "no dimension 'y'"),
    ("ok", {"key": "basin", "variables": ["pr"]}, "no variable 'pr'"),
])
def test_what_it_can_t_do_is_refused_saying_what_to_give(regions: str | None, settings: dict, phrase: str) -> None:
    made = {
        None: _regions(a=(0, 0, 1, 1)),
        "table": pd.DataFrame({"basin": ["a"]}),
        "ok": _regions(a=(0, 0, 1, 1)),
        "twice": gpd.GeoDataFrame({"basin": ["a", "a"]}, geometry=[shapely.box(0, 0, 1, 1)] * 2, crs="EPSG:4326"),
        "line": gpd.GeoDataFrame({"basin": ["a"]}, geometry=[shapely.LineString([(0, 0), (1, 1)])],
                                 crs="EPSG:4326"),
    }[regions]
    with pytest.raises(ValueError, match=phrase):
        area_weighted_mean(_field(), made, **settings)


def test_the_inputs_are_not_changed_and_a_lazy_field_gives_the_same_table() -> None:
    pytest.importorskip("dask")
    field, regions = _field(), _regions(all=(0, 0, 2, 2))
    before, shapes_before = field.copy(deep=True), regions.copy()
    eager = area_weighted_mean(field, regions, key="basin")
    lazy = area_weighted_mean(field.chunk({"time": 1}), regions, key="basin")
    pd.testing.assert_frame_equal(eager, lazy)
    assert field.identical(before) and regions.equals(shapes_before)


def test_the_whole_sphere_weighs_as_its_area() -> None:
    """On a global grid of 30° cells, the mean of a field equal to each cell's latitude band is that band's
    area-weighted mean: the sum of weights is the sphere's, whatever the cells' sizes."""
    lat = np.arange(-75.0, 90.0, 30.0)
    values = [[float(row)] * 12 for row in range(len(lat))]
    field = in_system(xr.Dataset({"tas": (("time", "lat", "lon"), [values])},
                                 coords={"time": pd.date_range("2001-01-01", periods=1), "lat": lat,
                                         "lon": np.arange(15.0, 360.0, 30.0)}))
    table = area_weighted_mean(field, _regions(globe=(0, -90, 360, 90)), key="basin")
    bands = [_band(a - 15, a + 15) for a in lat]
    assert _mean(table, "globe") == pytest.approx(sum(i * w for i, w in enumerate(bands)) / sum(bands), abs=1e-12)


def test_a_time_coordinate_that_isn_t_dates_in_the_standard_calendar_once_each_is_refused() -> None:
    """As in the other grid templates (the convention at the top of the package): the second review of the
    piece found this one didn't check (latris#372)."""
    regions = _regions(a=(0, 0, 1, 1))
    other = _field().assign_coords(time=[0, 1])
    other["time"].attrs = {"units": "days since 2001-01-01", "calendar": "360_day"}
    with pytest.raises(ValueError, match="standard calendar"):
        area_weighted_mean(other, regions, key="basin")
    twice = _field().assign_coords(time=pd.to_datetime(["2001-03-01", "2001-03-01"]))
    with pytest.raises(ValueError, match="more than once"):
        area_weighted_mean(twice, regions, key="basin")
    gap = _field().assign_coords(time=pd.to_datetime(["2001-03-01", None]))
    with pytest.raises(ValueError, match="missing date"):
        area_weighted_mean(gap, regions, key="basin")
    with pytest.raises(ValueError, match="no time dimension 'when'"):
        area_weighted_mean(_field(), regions, key="basin", time="when")


def test_no_regions_give_the_same_columns_and_no_rows() -> None:
    field = _field(days=3)
    regions = _regions(a=(0, 0, 1, 1))
    some = area_weighted_mean(field, regions, key="basin")
    none = area_weighted_mean(field, regions.iloc[:0], key="basin")
    assert len(none) == 0
    assert list(none.columns) == list(some.columns)
    assert dict(none.dtypes) == dict(some.dtypes)


@pytest.mark.parametrize(("column", "what"), [("tas", "variable averaged"), ("time", "dimension kept")])
@pytest.mark.parametrize("rows", [1, 0])
def test_a_key_named_like_a_column_of_the_table_is_refused_with_regions_and_with_none(
        column: str, what: str, rows: int) -> None:
    regions = _regions(a=(0, 0, 1, 1)).rename(columns={"basin": column}).iloc[:rows]
    with pytest.raises(ValueError, match=f"The key '{column}' is also the name of a column of the table, the {what}"):
        area_weighted_mean(_field(), regions, key=column)
