"""Map previews: one format for grid and shapes layers, carrying values, not colours (#399; docs/engineering/DATA.md
→ "Map previews")."""

from __future__ import annotations

import json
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


def test_a_grid_in_a_projected_coordinate_system_gives_no_preview_and_says_why() -> None:
    projected = xr.Dataset(
        {"v": (("y", "x"), np.ones((3, 4)), {"grid_mapping": "crs"}),
         "crs": ((), 0, {"grid_mapping_name": "lambert_conformal_conic"})},
        coords={"x": ("x", [0.0, 1e3, 2e3, 3e3], {"units": "m"}), "y": ("y", [0.0, 1e3, 2e3], {"units": "m"})})
    preview = map_preview.grid_preview(projected, variable="v")
    assert preview.grid is None and preview.range is None
    assert "lambert_conformal_conic" in (preview.unavailable or "")
    assert "never reprojected" in (preview.unavailable or "")


def test_a_grid_with_two_dimensional_coordinates_gives_no_preview_and_says_why() -> None:
    lat2, lon2 = np.meshgrid([10.0, 20.0], [100.0, 110.0, 120.0], indexing="ij")
    curvilinear = xr.Dataset(
        {"v": (("y", "x"), np.ones((2, 3)))},
        coords={"lat": (("y", "x"), lat2, {"units": "degrees_north"}),
                "lon": (("y", "x"), lon2, {"units": "degrees_east"})})
    preview = map_preview.grid_preview(curvilinear)
    assert preview.grid is None and "two-dimensional" in (preview.unavailable or "")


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
    """An app asks which view shows a step before it asks for one (latris-app#332): `data step show` names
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


def test_shapes_not_in_latitude_and_longitude_give_no_preview_and_are_not_reprojected() -> None:
    preview = map_preview.shapes_preview(regions().to_crs("EPSG:3857"))
    assert preview.shapes is None and "EPSG:3857" in (preview.unavailable or "")
    assert map_preview.shapes_preview(regions().set_crs(None, allow_override=True)).unavailable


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
