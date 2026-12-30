"""Map previews: one format for grid and shapes layers, carrying values, not colours (#399; docs/engineering/DATA.md
→ "Map previews")."""

from __future__ import annotations

import json
import math
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import xarray as xr
from shapely.geometry import Point, Polygon, box

from latris.operations import datasets, map_preview, recipes
from latris.repo.layout import ProjectPaths

STEPS = '''
def same(field):
    return field


def warmer(field):
    out = field.copy()
    out["tas"] = field["tas"] + 1.0
    return out


def difference(field):
    out = field.copy()
    out["tas"] = field["tas"] - field["tas"].mean()
    return out.rename({"tas": "tas_change"})


def no_rows(field):
    return field.isel(lat=slice(0, 0))


def no_columns(field):
    return field.isel(lon=slice(0, 0))


def as_table(field):
    return field["tas"].mean(["lat", "lon"]).to_dataframe().reset_index()


def larger(regions):
    return regions[regions["population"] > 0]
'''


def field() -> xr.Dataset:
    """Three days on a 4 × 8 grid, longitudes from 0 to 315: the value says where and when it is."""
    time, lat, lon = np.meshgrid(np.arange(3.0), np.arange(4.0), np.arange(8.0), indexing="ij")
    return xr.Dataset(
        {"tas": (("time", "lat", "lon"), 100 * time + 10 * lat + lon, {"units": "K"})},
        coords={"time": pd.date_range("2001-01-01", periods=3),
                "lat": ("lat", [-45.0, -15.0, 15.0, 45.0], {"units": "degrees_north"}),
                "lon": ("lon", np.arange(0.0, 360.0, 45.0), {"units": "degrees_east"})},
        attrs={"Conventions": "CF-1.8"},
    )


def regions() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"id": ["north", "south", "east"], "population": [1200.0, 300.0, 40.0]},
                            geometry=[box(10.0, 50.0, 12.0, 52.0), box(10.0, 48.0, 12.0, 50.0),
                                      box(12.0, 48.0, 13.0, 52.0)], crs="EPSG:4326")


def _base(base: Path) -> Path:
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How warm is it?")
    field().to_netcdf(base / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(base / "tas.nc", name="tas", root=root)
    regions().to_file(base / "areas.geojson", driver="GeoJSON", engine="pyogrio")
    datasets.add_dataset(base / "areas.geojson", name="areas", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "maps.py").write_text(STEPS, encoding="utf-8")
    recipes.create_recipe("heat", datasets={"tas": "tas"}, outputs=["warm", "change", "table", "no-rows", "no-columns"], root=root, steps=[
        {"name": "passed", "run": "steps/maps.py:same", "inputs": {"field": "tas"}},
        {"name": "warm", "run": "steps/maps.py:warmer", "inputs": {"field": "passed"}},
        {"name": "change", "run": "steps/maps.py:difference", "inputs": {"field": "tas"}},
        {"name": "table", "run": "steps/maps.py:as_table", "inputs": {"field": "tas"}},
        {"name": "no-rows", "run": "steps/maps.py:no_rows", "inputs": {"field": "tas"}},
        {"name": "no-columns", "run": "steps/maps.py:no_columns", "inputs": {"field": "tas"}},
    ])
    recipes.create_recipe("places", datasets={"areas": "areas"}, outputs=["kept"], root=root, steps=[
        {"name": "kept", "run": "steps/maps.py:larger", "inputs": {"regions": "areas"}}])
    for recipe in ("heat", "places"):
        outcome, _ = recipes.run(recipe, root=root)
        assert outcome.succeeded, [r.error for r in outcome.runs]
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


# ── Grids ──────────────────────────────────────────────────────────────────────────────────────────────


def test_a_grid_from_0_to_360_comes_out_from_minus_180_to_180_north_first(root: Path) -> None:
    shown = map_preview.step_map("heat", "warm", at={"time": "2001-01-02"}, root=root)
    preview = shown.preview
    assert preview.layer == "grid" and preview.preview is True and preview.unavailable is None
    grid = preview.grid
    assert grid is not None
    assert grid.longitudes == [-180.0, -135.0, -90.0, -45.0, 0.0, 45.0, 90.0, 135.0]
    assert grid.latitudes == [45.0, 15.0, -15.0, -45.0]
    # The value at (lat, lon) on day 1 is 100 + 10·row + column + 1 (warmed), with lon 180 the stored column 4.
    stored = field()["tas"].isel(time=1) + 1.0
    for i, lat in enumerate(grid.latitudes):
        for j, lon in enumerate(grid.longitudes):
            assert grid.values[i][j] == float(stored.sel(lat=lat, lon=lon % 360).item())
    assert preview.bounds is not None
    assert (preview.bounds.west, preview.bounds.east, preview.bounds.south, preview.bounds.north) == (
        -180.0, 157.5, -60.0, 60.0)
    assert grid.time is not None and grid.time.count == 3 and grid.time.shown_index == 1
    assert grid.time.values == ["2001-01-01", "2001-01-02", "2001-01-03"] and grid.time.shown == "2001-01-02"
    assert preview.name == "tas" and preview.units == "K"
    assert preview.range == [float(stored.min()), float(stored.max())]
    assert preview.scale is not None and preview.scale.kind == "sequential" and preview.scale.centre is None
    assert "−180 to 180" in preview.how and "preview" in preview.how
    assert shown.run_id is not None


def test_a_difference_gives_a_diverging_scale_centred_on_zero(root: Path) -> None:
    preview = map_preview.step_map("heat", "change", root=root).preview
    assert preview.scale is not None and preview.scale.kind == "diverging" and preview.scale.centre == 0.0
    assert preview.range is not None
    reach = max(abs(preview.range[0]), abs(preview.range[1]))
    assert (preview.scale.low, preview.scale.high) == (-reach, reach)
    # Any grid: the caller can say so too.
    said = map_preview.grid_preview(field(), difference=True).scale
    assert said is not None and said.kind == "diverging" and said.centre == 0.0
    assert map_preview.grid_preview(field()).scale.kind == "sequential"  # type: ignore[union-attr]


def test_a_grid_much_larger_than_the_cap_stays_under_it_and_says_so() -> None:
    rows, cols = 1200, 2400
    big = xr.Dataset(
        {"v": (("lat", "lon"), np.random.default_rng(0).normal(size=(rows, cols)))},
        coords={"lat": ("lat", np.linspace(-89.95, 89.95, rows), {"units": "degrees_north"}),
                "lon": ("lon", np.linspace(-179.95, 179.95, cols), {"units": "degrees_east"})})
    preview = map_preview.grid_preview(big, cells=100_000)
    grid = preview.grid
    assert grid is not None
    assert max(grid.shown) <= map_preview.MOST_CELLS
    assert len(json.dumps(grid.values, separators=(",", ":"))) <= map_preview.MOST_BYTES  # as served
    assert grid.stored == [rows, cols] and grid.coarsened_by[0] > 1 and grid.coarsened_by[1] > 1
    assert "the cap is 400" in preview.how and "coarsened" in preview.how
    # The range is over every cell, not over the block means drawn.
    values = big["v"].values
    assert preview.range == [float(values.min()), float(values.max())]
    assert preview.cap.cells == map_preview.MOST_CELLS and preview.cap.bytes == map_preview.MOST_BYTES


def test_a_grid_whose_axes_dont_say_they_are_its_systems_gives_no_preview_and_says_why() -> None:
    projected = xr.Dataset(
        {"v": (("y", "x"), np.ones((3, 4)), {"grid_mapping": "crs"}),
         "crs": ((), 0, {"grid_mapping_name": "lambert_conformal_conic"})},
        coords={"x": ("x", [0.0, 1e3, 2e3, 3e3], {"units": "m"}), "y": ("y", [0.0, 1e3, 2e3], {"units": "m"})})
    preview = map_preview.grid_preview(projected, variable="v")
    assert preview.grid is None and preview.range is None
    assert "lambert_conformal_conic" in (preview.unavailable or "")
    assert "x and y" in (preview.unavailable or "") and "never reprojected" in (preview.unavailable or "")
    with pytest.raises(ValueError, match="No series by latitude and longitude"):
        map_preview.grid_series(projected, variable="v", latitude=0.0, longitude=0.0)


def _drawn(preview: map_preview.MapPreview) -> np.ndarray:
    assert preview.grid is not None
    return np.array([[np.nan if v is None else v for v in row] for row in preview.grid.values])


# The rotated pole of the EURO-CORDEX grids.
POLE = {"grid_mapping_name": "rotated_latitude_longitude", "grid_north_pole_latitude": 39.25,
        "grid_north_pole_longitude": -162.0}


def rotated(pole: dict[str, object] = POLE, middle: float = 0.0) -> xr.Dataset:
    """Two days on a rotated-pole grid of half a degree, its rotated longitudes around *middle* (180: a grid
    whose rotated longitudes run from 0 to 360), each cell's value its geographic latitude on the first day
    and its longitude on the second: worked out by pyproj, apart from Latris."""
    import pyproj

    rlat, rlon = np.arange(-10.0, 10.01, 0.5), np.arange(middle - 15.0, middle + 15.01, 0.5)
    to_lon_lat = pyproj.Transformer.from_crs(pyproj.CRS.from_cf(pole), "EPSG:4326", always_xy=True)
    lon, lat = to_lon_lat.transform(*np.meshgrid(rlon, rlat))
    return xr.Dataset(
        {"tas": (("time", "rlat", "rlon"), np.stack([lat, lon]), {"grid_mapping": "rotated_pole", "units": "K"}),
         "rotated_pole": ((), 0, pole)},
        coords={"time": pd.date_range("2001-01-01", periods=2),
                "rlat": ("rlat", rlat, {"standard_name": "grid_latitude", "units": "degrees"}),
                "rlon": ("rlon", rlon, {"standard_name": "grid_longitude", "units": "degrees"})})


# Rotated longitudes from 0 to 360 (around 180) with the grid's longitudes turned half a turn more lie on
# the same place as those around 0.
@pytest.mark.parametrize(("turned", "middle"), [(0.0, 0.0), (25.0, 0.0), (180.0, 180.0), (205.0, 180.0)])
def test_a_rotated_pole_grid_gives_a_latitude_and_longitude_preview_labelled_resampled(
        turned: float, middle: float) -> None:
    pole = {**POLE, "north_pole_grid_longitude": turned}
    grid = rotated(pole, middle)
    preview = map_preview.grid_preview(grid)  # the first variable that isn't the coordinate system
    assert preview.unavailable is None and preview.name == "tas" and preview.grid is not None
    assert "resampled for display only" in preview.how and "rotated pole" in preview.how
    assert "the data itself is not reprojected" in preview.how
    assert preview.grid.stored == [41, 61] and preview.grid.latitude == "rlat"
    # Each value drawn is the latitude, then the longitude, of a stored cell near where it is drawn.
    lats = np.array(preview.grid.latitudes)
    lons = np.array(preview.grid.longitudes)
    assert (np.diff(lats) < 0).all() and (np.diff(lons) > 0).all()
    by_lat = _drawn(preview)
    by_lon = _drawn(map_preview.grid_preview(grid, at={"time": "2001-01-02"}))
    drawn = np.isfinite(by_lat)
    assert drawn.mean() > 0.4  # the rotated grid fills much of its box (less when its longitudes are turned)
    assert np.nanmax(np.abs(by_lat - lats[:, None])) < 0.75
    assert np.nanmax(np.abs(by_lon - lons[None, :])) < 1.25
    # The range is over every stored cell, not what is drawn.
    assert preview.range == [float(grid["tas"][0].min()), float(grid["tas"][0].max())]
    assert grid["tas"].dims == ("time", "rlat", "rlon")  # nothing reprojected the data


def test_a_grid_in_a_projected_coordinate_system_gives_a_preview_labelled_reprojected() -> None:
    import pyproj

    lcc = {"grid_mapping_name": "lambert_conformal_conic", "standard_parallel": [30.0, 60.0],
           "longitude_of_central_meridian": 10.0, "latitude_of_projection_origin": 50.0}
    x, y = np.arange(-1e6, 1e6 + 1, 5e4), np.arange(-8e5, 8e5 + 1, 5e4)
    lon, _ = pyproj.Transformer.from_crs(pyproj.CRS.from_cf(lcc), "EPSG:4326", always_xy=True).transform(
        *np.meshgrid(x, y))
    projected = xr.Dataset(
        {"v": (("y", "x"), lon, {"grid_mapping": "crs"}), "crs": ((), 0, lcc)},
        coords={"x": ("x", x, {"standard_name": "projection_x_coordinate", "units": "m"}),
                "y": ("y", y, {"standard_name": "projection_y_coordinate", "units": "m"})})
    preview = map_preview.grid_preview(projected)
    assert preview.unavailable is None and preview.grid is not None and preview.bounds is not None
    assert "reprojected for display only" in preview.how and "lambert_conformal_conic" in preview.how
    assert "the data itself is not reprojected" in preview.how
    drawn = _drawn(preview)
    assert np.isfinite(drawn).mean() > 0.6
    assert np.nanmax(np.abs(drawn - np.array(preview.grid.longitudes)[None, :])) < 0.75  # a cell is ~0.7°
    assert lon.min() - 1.0 < preview.bounds.west <= lon.min() and lon.max() <= preview.bounds.east < lon.max() + 1.0


def test_a_grid_with_two_dimensional_coordinates_gives_a_preview_labelled_resampled() -> None:
    lat2, lon2 = np.meshgrid(np.arange(10.0, 30.0, 0.5), np.arange(100.0, 130.0, 0.5), indexing="ij")
    lat2 = lat2 + 0.2 * (lon2 - 100.0)  # leaning: no row is one latitude
    curvilinear = xr.Dataset(
        {"v": (("y", "x"), lat2)},
        coords={"lat": (("y", "x"), lat2, {"units": "degrees_north"}),
                "lon": (("y", "x"), lon2, {"units": "degrees_east"})})
    preview = map_preview.grid_preview(curvilinear)
    assert preview.unavailable is None and preview.grid is not None
    assert "resampled for display only" in preview.how and "two-dimensional latitude and longitude" in preview.how
    assert preview.grid.latitude == "lat" and preview.grid.longitude == "lon"
    drawn = _drawn(preview)
    assert np.isfinite(drawn).mean() > 0.5
    assert np.nanmax(np.abs(drawn - np.array(preview.grid.latitudes)[:, None])) < 1.0


def test_two_dimensional_coordinates_with_missing_values_draw_only_the_cells_they_place() -> None:
    lat2, lon2 = np.meshgrid(np.arange(10.0, 30.0, 0.5), np.arange(100.0, 130.0, 0.5), indexing="ij")
    values = lat2.copy()
    lat2[-6:, -6:] = np.nan  # a corner whose place isn't known, with values far from the rest
    values[-6:, -6:] = 999.0
    curvilinear = xr.Dataset({"v": (("y", "x"), values)},
                             coords={"lat": (("y", "x"), lat2, {"units": "degrees_north"}),
                                     "lon": (("y", "x"), lon2, {"units": "degrees_east"})})
    preview = map_preview.grid_preview(curvilinear, cells=20)  # coarsened, so a block mixes both
    drawn = _drawn(preview)
    assert preview.unavailable is None and np.nanmax(drawn) < 100.0
    assert np.nanmax(np.abs(drawn - np.array(preview.grid.latitudes)[:, None])) < 1.5  # type: ignore[union-attr]
    nowhere = curvilinear.assign_coords(lat=(("y", "x"), np.full_like(lat2, np.nan), {"units": "degrees_north"}))
    unplaced = map_preview.grid_preview(nowhere)
    assert unplaced.grid is None and "have no values" in (unplaced.unavailable or "")


@pytest.mark.parametrize("middle", [0.0, 180.0])
def test_a_cell_series_of_a_rotated_grid_is_of_the_cell_nearest_there(middle: float) -> None:
    grid = rotated({**POLE, "north_pole_grid_longitude": middle}, middle)
    centre = grid["tas"].isel(time=slice(0, 2), rlat=20, rlon=30).values  # the middle cell: its latitude, longitude
    latitude, longitude = float(centre[0]) + 0.2, float(centre[1]) - 0.2
    series = map_preview.grid_series(grid, latitude=latitude, longitude=longitude)
    assert abs(series.cell_latitude - latitude) < 0.5 and abs(series.cell_longitude - longitude) < 0.75
    # The cell's own values are its latitude and longitude, worked out by pyproj.
    assert series.values == pytest.approx([series.cell_latitude, series.cell_longitude])


@pytest.mark.parametrize("dim", ["lat", "lon", "time"])
def test_a_grid_with_no_values_along_a_dimension_gives_no_preview_and_says_why(dim: str) -> None:
    preview = map_preview.grid_preview(field().isel({dim: slice(0, 0)}))
    assert preview.grid is None and preview.bounds is None and preview.range is None
    assert preview.how == "no preview" and preview.name == "tas" and preview.units == "K"
    assert f"is empty: it has no values along {dim}" in (preview.unavailable or "")
    # Asking for a place along it is answered the same way, not with an error.
    again = map_preview.grid_preview(field().isel({dim: slice(0, 0)}), at={"time": "2001-01-02"})
    assert again.unavailable == preview.unavailable


@pytest.mark.parametrize("dim", ["lat", "lon"])
def test_a_cell_series_of_a_grid_with_no_cells_is_refused_saying_why(dim: str) -> None:
    with pytest.raises(ValueError, match=f"No series by latitude and longitude.*no values along {dim}"):
        map_preview.grid_series(field().isel({dim: slice(0, 0)}), latitude=0.0, longitude=0.0)


def test_a_cell_series_of_a_grid_with_no_time_steps_is_an_empty_series() -> None:
    series = map_preview.grid_series(field().isel(time=slice(0, 0)), latitude=14.0, longitude=-136.0)
    assert series.points == [] and series.values == [] and not series.thinned
    assert (series.cell_latitude, series.cell_longitude) == (15.0, -135.0)


@pytest.mark.parametrize(("step", "dim"), [("no-rows", "lat"), ("no-columns", "lon")])
def test_a_steps_empty_grid_gives_no_preview_through_the_routes(root: Path, step: str, dim: str) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    shown = map_preview.step_map("heat", step, root=root)
    assert shown.preview.grid is None and shown.run_id is not None
    assert f"no values along {dim}" in (shown.preview.unavailable or "")
    client = TestClient(create_app(project_root=root))
    answer = client.get(f"/api/data/recipes/heat/steps/{step}/map")
    assert answer.status_code == 200, answer.text
    preview = answer.json()["preview"]
    assert preview["layer"] == "grid" and preview["grid"] is None and preview["how"] == "no preview"
    assert f"is empty: it has no values along {dim}" in preview["unavailable"]
    # A cell's series is refused as any other request that can't be met, not answered with a server error.
    series = client.get(f"/api/data/recipes/heat/steps/{step}/map-series", params={"latitude": 0, "longitude": 0})
    assert 400 <= series.status_code < 500, series.text
    assert f"no values along {dim}" in series.text


def test_a_lazy_output_never_computed_gives_no_preview_and_runs_nothing(root: Path) -> None:
    before = (ProjectPaths(root).root / "data" / "runs.jsonl").read_bytes()
    steps = ProjectPaths(root).data_steps_dir / "maps.py"
    steps.write_text("raise SystemExit('a preview imported the step file')\n", encoding="utf-8")
    shown = map_preview.step_map("heat", "passed", root=root)
    assert shown.preview.grid is None
    assert "lazy grid that was never computed" in (shown.preview.unavailable or "")
    assert "run the recipe" in (shown.preview.unavailable or "")
    # The run is still named when its output can't be drawn.
    assert shown.run_id is not None and shown.ran_at is not None
    # A step's code never runs, and no run is recorded.
    assert (ProjectPaths(root).root / "data" / "runs.jsonl").read_bytes() == before
    assert map_preview.step_map("heat", "warm", root=root).preview.grid is not None
    with pytest.raises(ValueError, match="lazy grid"):
        map_preview.step_series("heat", "passed", latitude=0.0, longitude=0.0, root=root)


def test_a_cell_series_runs_along_time_at_the_nearest_cell(root: Path) -> None:
    shown = map_preview.step_series("heat", "warm", latitude=14.0, longitude=-136.0, root=root)
    series = shown.series
    assert (series.cell_latitude, series.cell_longitude) == (15.0, -135.0)
    assert series.points == ["2001-01-01", "2001-01-02", "2001-01-03"]
    stored = field()["tas"].sel(lat=15.0, lon=225.0) + 1.0
    assert series.values == [float(v) for v in stored.values]
    # The same cell, asked for from 0 to 360.
    again = map_preview.step_series("heat", "warm", latitude=14.0, longitude=224.0, root=root).series
    assert again.values == series.values


def test_a_table_step_has_no_map(root: Path) -> None:
    with pytest.raises(ValueError, match="makes a table.*latris data view"):
        map_preview.step_map("heat", "table", root=root)


def test_step_show_says_which_kind_of_data_a_steps_run_made(root: Path) -> None:
    """An app asks which view shows a step before it asks for one: `data step show` names
    the kind of data the step's newest successful run made, and nothing for a step that never ran."""
    from fastapi.testclient import TestClient

    from latris.operations import recipe_edit
    from latris.server.app import create_app

    client = TestClient(create_app(project_root=root))
    shown = {s: client.get(f"/api/data/recipes/{r}/steps/{s}").json()["output_type"]
             for r, s in (("heat", "warm"), ("heat", "table"), ("places", "kept"))}
    assert shown == {"warm": "grid", "table": "table", "kept": "shapes"}
    recipe_edit.add_step("heat", "again", run="steps/maps.py:same", inputs={"field": "tas"}, root=root)
    assert client.get("/api/data/recipes/heat/steps/again").json()["output_type"] is None


# ── Shapes ─────────────────────────────────────────────────────────────────────────────────────────────


def test_a_value_column_becomes_each_features_value(root: Path) -> None:
    preview = map_preview.step_map("places", "kept", value="population", root=root).preview
    shapes = preview.shapes
    assert preview.layer == "shapes" and shapes is not None
    assert shapes.value == "population" and shapes.values == [1200.0, 300.0, 40.0]
    assert preview.range == [40.0, 1200.0]
    assert preview.scale is not None and preview.scale.kind == "sequential"
    collection = shapes.geojson.model_dump(mode="json")
    assert collection["type"] == "FeatureCollection"
    first = collection["features"][0]
    assert first["type"] == "Feature" and first["id"] == 0 and first["geometry"]["type"] == "Polygon"
    assert first["properties"] == {"id": "north", "population": 1200.0}
    assert preview.bounds is not None and (preview.bounds.west, preview.bounds.north) == (10.0, 52.0)
    with pytest.raises(ValueError, match="not numbers"):
        map_preview.step_map("places", "kept", value="id", root=root)


def test_shapes_in_a_projected_system_are_reprojected_for_display_only() -> None:
    layer = regions().to_crs("EPSG:3857")
    preview = map_preview.shapes_preview(layer)
    assert preview.unavailable is None and preview.shapes is not None and preview.bounds is not None
    assert preview.shapes.coordinate_system == "EPSG:3857"
    assert "reprojected for display only, from EPSG:3857" in preview.how
    assert (preview.bounds.west, preview.bounds.south, preview.bounds.east, preview.bounds.north) == pytest.approx(
        (10.0, 48.0, 13.0, 52.0))
    assert layer.crs.to_string() == "EPSG:3857"  # the layer itself is as it was
    assert map_preview.shapes_preview(regions().set_crs(None, allow_override=True)).unavailable


@pytest.mark.parametrize("ring", [
    [(170.0, -10.0), (190.0, -10.0), (190.0, 10.0), (170.0, 10.0)],  # running past 180
    [(170.0, -10.0), (-170.0, -10.0), (-170.0, 10.0), (170.0, 10.0)],  # jumping from 180 to -180
])
def test_shapes_across_the_antimeridian_are_split_there(ring: list[tuple[float, float]]) -> None:
    from shapely.geometry import shape

    layer = gpd.GeoDataFrame({"v": [1.0]}, geometry=[Polygon(ring)], crs="EPSG:4326")
    preview = map_preview.shapes_preview(layer)
    assert preview.shapes is not None and "split there" in preview.how
    geometry = preview.shapes.geojson.features[0].geometry
    assert geometry is not None and geometry.type == "MultiPolygon"
    drawn = shape(geometry.model_dump(mode="json"))
    west, south, east, north = drawn.bounds
    assert (west, south, east, north) == (-180.0, -10.0, 180.0, 10.0)
    assert drawn.area == pytest.approx(20.0 * 20.0)  # the two parts, not one stretched round the globe
    parts = sorted(drawn.geoms, key=lambda p: p.bounds[0])
    assert parts[0].bounds == (-180.0, -10.0, -170.0, 10.0) and parts[1].bounds == (170.0, -10.0, 180.0, 10.0)


def test_a_shape_spanning_most_of_the_globe_is_not_split() -> None:
    band = Polygon([(-170.0, -5.0), (0.0, -5.0), (170.0, -5.0), (170.0, 5.0), (0.0, 5.0), (-170.0, 5.0)])
    preview = map_preview.shapes_preview(gpd.GeoDataFrame({"v": [1.0]}, geometry=[band], crs="EPSG:4326"))
    assert preview.shapes is not None and "split" not in preview.how
    assert preview.shapes.geojson.features[0].geometry.type == "Polygon"  # type: ignore[union-attr]


def test_shapes_east_of_180_come_out_from_minus_180_to_180() -> None:
    layer = gpd.GeoDataFrame({"v": [1.0]}, geometry=[Point(200.0, 10.0)], crs="EPSG:4326")
    preview = map_preview.shapes_preview(layer)
    assert preview.shapes is not None
    geometry = preview.shapes.geojson.features[0].geometry
    assert geometry is not None and geometry.model_dump(mode="json") == {"type": "Point", "coordinates": [-160.0, 10.0]}


def test_shapes_over_the_cap_are_simplified_further_never_refused() -> None:
    angles = np.linspace(0.0, 2 * np.pi, 400, endpoint=False)
    rings = [Polygon(np.c_[i + 0.4 * np.cos(angles), 0.4 * np.sin(angles)]) for i in range(-170, 170, 2)]
    layer = gpd.GeoDataFrame({"n": np.arange(len(rings) * 40, dtype=float)}, geometry=rings * 40, crs="EPSG:4326")
    preview = map_preview.shapes_preview(layer, features=1_000_000)
    shapes = preview.shapes
    assert shapes is not None
    features = shapes.geojson.model_dump(mode="json")["features"]
    assert len(json.dumps(features, separators=(",", ":"))) <= map_preview.MOST_BYTES  # as served
    assert shapes.shown <= map_preview.MOST_FEATURES and shapes.points < shapes.points_stored
    assert "the cap is 5000" in preview.how and "simplified" in preview.how


def test_a_collection_and_a_feature_without_geometry_are_still_geojson() -> None:
    from shapely.geometry import GeometryCollection, LineString

    nested = GeometryCollection([Point(1.0, 2.0), GeometryCollection([LineString([(0.0, 0.0), (1.0, 1.0)])])])
    layer = gpd.GeoDataFrame({"v": [1.0, 2.0]}, geometry=[nested, None], crs="EPSG:4326")
    features = map_preview.shapes_preview(layer).shapes.geojson.model_dump(mode="json")["features"]  # type: ignore[union-attr]
    assert features[0]["geometry"] == {"type": "GeometryCollection", "geometries": [
        {"type": "Point", "coordinates": [1.0, 2.0]}, {"type": "LineString", "coordinates": [[0.0, 0.0], [1.0, 1.0]]}]}
    assert features[1]["geometry"] is None and features[1]["properties"] == {"v": 2.0}


def test_a_stored_grid_is_chunked_so_a_cells_series_and_a_slice_each_read_few_chunks(tmp_path: Path) -> None:
    """Ten years of days, handed over a day a chunk (as many NetCDF files are): stored, a cell's series
    reads a bounded number of chunks, and so does a slice across the map, not every chunk."""
    import time as clock

    from latris.operations import _grids
    from latris.operations.init import init_project

    root = tmp_path / "proj"
    init_project(root, statement="How warm is it?")
    days = 3650
    lat, lon = np.linspace(-87.5, 87.5, 36), np.linspace(-177.5, 177.5, 72)
    grid = xr.Dataset(
        {"tas": (("time", "lat", "lon"), np.random.default_rng(1).normal(size=(days, 36, 72)).astype("float32"))},
        coords={"time": pd.date_range("2001-01-01", periods=days),
                "lat": ("lat", lat, {"units": "degrees_north"}), "lon": ("lon", lon, {"units": "degrees_east"})},
    ).chunk({"time": 1})
    stored_as = _grids.to_store(root, grid)
    with _grids.from_store(root, stored_as) as (kept, _):
        tas = kept["tas"]
        every = math.prod(len(c) for c in tas.chunks)
        series_reads = tas.isel(lat=10, lon=20).data.npartitions
        slice_reads = tas.isel(time=100).data.npartitions
        assert series_reads <= 32 and slice_reads <= 32 and max(series_reads, slice_reads) < every
        assert days / series_reads >= 100  # not one time step a chunk any more
        started = clock.monotonic()
        series = map_preview.grid_series(kept, latitude=12.5, longitude=22.5)
        assert clock.monotonic() - started < 10.0
    assert series.how.startswith("thinned") and len(series.values) == days // 2
    assert (series.cell_latitude, series.cell_longitude) == (12.5, 22.5)
    assert series.values == pytest.approx(grid["tas"][::2, 20, 40].values.astype("float64").tolist())


@pytest.mark.parametrize(("shape", "along"), [((3650, 721, 1440), 0), ((3650, 36, 72), 0), ((10, 10), None),
                                               ((5_000_000,), 0), ((0, 5), None)])
def test_stored_chunks_hold_at_most_their_cap_and_balance_a_series_with_a_slice(
        shape: tuple[int, ...], along: int | None) -> None:
    from latris.operations import _grids

    chunks = _grids.stored_chunks(shape, along)
    assert len(chunks) == len(shape) and all(1 <= c <= max(1, n) for c, n in zip(chunks, shape, strict=True))
    assert math.prod(chunks) <= _grids.CHUNK_VALUES or chunks == tuple(max(1, n) for n in shape)
    if along is not None and len(shape) > 1:
        series = shape[along] * math.prod(c for i, c in enumerate(chunks) if i != along)
        across = chunks[along] * math.prod(n for i, n in enumerate(shape) if i != along)
        assert max(series, across) <= 4 * min(series, across)  # about as costly as each other


# ── A registered dataset ───────────────────────────────────────────────────────────────────────────────


def _kept(root: Path) -> None:
    """Keep what the step that passes the grid on unchanged makes, so there is a stored output to compare."""
    from latris.operations import recipe_edit

    recipe_edit.set_step("heat", "passed", keep=True, root=root)
    assert recipes.run("heat", root=root)[0].succeeded


def test_a_grid_dataset_gives_the_preview_a_step_that_passes_it_on_gives(root: Path) -> None:
    _kept(root)
    for options in ({}, {"at": {"time": "2001-01-03"}, "cells": 2}):
        of_step = map_preview.step_map("heat", "passed", root=root, **options).preview
        shown = map_preview.dataset_map("tas", root=root, **options)
        assert of_step.grid is not None and shown.preview == of_step  # the same values, bounds, times and words
    dataset = datasets.get_dataset("tas", root)
    assert (shown.dataset, shown.dataset_id, shown.fingerprint) == ("tas", dataset.id, dataset.fingerprint)
    series = map_preview.dataset_series("tas", latitude=14.0, longitude=-136.0, root=root)
    assert series.series == map_preview.step_series("heat", "passed", latitude=14.0, longitude=-136.0, root=root).series
    assert series.series.values == [float(v) for v in field()["tas"].sel(lat=15.0, lon=225.0).values]
    assert series.fingerprint == dataset.fingerprint
    with pytest.raises(ValueError, match="nothing"):
        map_preview.dataset_map("tas", variable="nothing", root=root)


def test_a_shapes_dataset_gives_the_preview_a_step_that_passes_it_on_gives(root: Path) -> None:
    of_step = map_preview.step_map("places", "kept", value="population", root=root).preview
    shown = map_preview.dataset_map("areas", value="population", root=root)
    assert of_step.shapes is not None and of_step.shapes.shown == 3 and shown.preview == of_step
    # With no value column the layer is named for what is drawn: the dataset here, the step there.
    plain = map_preview.dataset_map("areas", features=2, root=root).preview
    of_step = map_preview.step_map("places", "kept", features=2, root=root).preview
    assert plain.name == "areas" and of_step.name == "kept"
    assert plain.how == of_step.how.replace("a preview of kept", "a preview of areas") and "first 2 of 3" in plain.how
    assert plain.model_dump(exclude={"name", "how"}) == of_step.model_dump(exclude={"name", "how"})
    with pytest.raises(ValueError, match="shapes, not a grid"):
        map_preview.dataset_series("areas", latitude=0.0, longitude=0.0, root=root)


def test_a_table_dataset_has_no_map_and_says_which_command_shows_it(root: Path, tmp_path: Path) -> None:
    pd.DataFrame({"site": ["a", "b"], "level": [1.0, 2.0]}).to_csv(tmp_path / "levels.csv", index=False)
    datasets.add_dataset(tmp_path / "levels.csv", name="levels", root=root)
    with pytest.raises(ValueError, match="dataset 'levels' is a table, which has no map: latris data show levels"):
        map_preview.dataset_map("levels", root=root)
    with pytest.raises(ValueError, match="is a table"):
        map_preview.dataset_series("levels", latitude=0.0, longitude=0.0, root=root)
    with pytest.raises(ValueError, match="Dataset not found: 'nowhere'"):  # as `data show` refuses one
        map_preview.dataset_map("nowhere", root=root)


@pytest.mark.parametrize(("name", "layer"), [("tas", "grid"), ("areas", "shapes")])
def test_a_dataset_whose_bytes_arent_in_the_store_gives_no_preview_and_says_why(root: Path, name: str,
                                                                                 layer: str) -> None:
    from tests.store_objects import remove_object

    dataset = datasets.get_dataset(name, root)
    remove_object(root, dataset.fingerprint)
    shown = map_preview.dataset_map(name, root=root)
    preview = shown.preview
    assert preview.layer == layer and preview.grid is None and preview.shapes is None and preview.how == "no preview"
    assert f"the data store doesn't hold the bytes of dataset {name!r}" in (preview.unavailable or "")
    assert "latris data pull" in (preview.unavailable or "") and shown.fingerprint == dataset.fingerprint
    if layer == "grid":
        with pytest.raises(ValueError, match="doesn't hold the bytes of dataset 'tas'"):
            map_preview.dataset_series(name, latitude=0.0, longitude=0.0, root=root)


def test_a_datasets_map_reads_no_step_file_and_records_nothing_through_the_routes(root: Path) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    paths = ProjectPaths(root)
    (paths.data_steps_dir / "maps.py").write_text("raise SystemExit('a preview imported the step file')\n",
                                                  encoding="utf-8")
    before = (paths.root / "data" / "runs.jsonl").read_bytes()
    client = TestClient(create_app(project_root=root))
    answer = client.get("/api/datasets/tas/map", params={"at": "time=2001-01-02"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["preview"] == map_preview.dataset_map(
        "tas", at={"time": "2001-01-02"}, root=root).preview.model_dump(mode="json")
    shapes = client.get("/api/datasets/areas/map", params={"value": "population"})
    assert shapes.status_code == 200 and shapes.json()["preview"]["shapes"]["shown"] == 3
    series = client.get("/api/datasets/tas/map-series", params={"latitude": 14, "longitude": -136})
    assert series.status_code == 200 and series.json()["series"]["cell_longitude"] == -135.0
    refused = client.get("/api/datasets/areas/map-series", params={"latitude": 0, "longitude": 0})
    assert refused.status_code == 422 and "not a grid" in refused.text
    assert (paths.root / "data" / "runs.jsonl").read_bytes() == before


def test_a_datasets_map_reads_to_a_person_as_a_steps_does(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from latris.cli import data_cmd
    from latris.cli.app import app

    monkeypatch.chdir(root)
    monkeypatch.setattr(data_cmd.console, "width", 200)  # wide enough that no line wraps
    runner = CliRunner()
    shown = runner.invoke(app, ["data", "map-dataset", "tas", "--at", "time=2001-01-02"])
    assert shown.exit_code == 0, shown.output
    assert "Map preview of dataset tas (grid)" in shown.output and datasets.get_dataset("tas", root).fingerprint in shown.output
    assert "4 × 8 values of 4 × 8 cells" in shown.output and "2001-01-02 shown, of 3" in shown.output
    series = runner.invoke(app, ["data", "map-dataset-series", "tas", "--latitude", "14", "--longitude", "-136"])
    assert series.exit_code == 0, series.output
    assert "Series of tas along time at the cell at 15 latitude, -135 longitude — dataset tas" in series.output
    refused = runner.invoke(app, ["data", "map-dataset-series", "areas", "--latitude", "0", "--longitude", "0"])
    assert refused.exit_code != 0 and "not a grid" in refused.output
