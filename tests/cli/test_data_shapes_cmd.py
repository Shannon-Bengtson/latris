"""``latris data add`` for shapes, ``data run`` on them, ``data shapes`` and ``data step try`` (#371), as a
person reads them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli import data_cmd
from latris.cli.app import app

pytest.importorskip("geopandas")
pytest.importorskip("pyogrio")

from tests.operations.test_shapes import fiji, regions, write  # noqa: E402 - only once the libraries are there

runner = CliRunner()

STEPS = '''
from shapely.geometry import box


def larger(regions, *, least=0):
    return regions[regions["population"] > least]


def moved(regions):
    regions.loc[regions["id"] == "island", "geometry"] = box(13.0, 49.0, 14.0, 49.6)
    return regions


def broken(regions):
    return regions.rename(columns={"geometry": "outline"})
'''

GRID_STEP = '''
def warmer(field, *, by=1.0):
    out = field.copy()
    out["tas"] = field["tas"] + by
    return out
'''


@pytest.fixture
def project(empty_project_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(empty_project_root)
    monkeypatch.setattr(data_cmd.console, "width", 200)  # wide enough that no line or table cell wraps
    write(regions(), tmp_path, "gpkg")
    write(fiji(), tmp_path, "geojson", "fiji")
    write(regions(crs=None).drop(columns=["surveyed"]), tmp_path, "shapefile", "bare")
    steps = empty_project_root / "data" / "steps"
    steps.mkdir(parents=True)
    (steps / "shapes.py").write_text(STEPS, encoding="utf-8")
    (steps / "grid.py").write_text(GRID_STEP, encoding="utf-8")
    return empty_project_root


def _ok(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, result.output
    return result.output


def _said(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code != 0, result.output
    return " ".join(result.output.split())


def test_shapes_are_registered_run_and_looked_at_from_the_command_line(project: Path, tmp_path: Path) -> None:
    added = _ok("data", "add", str(tmp_path / "regions.gpkg"))
    assert "added dataset regions: shapes: 3 features (1 MultiPolygon, 2 Polygon), 5 attributes" in added
    assert "not found" not in added
    bare = _ok("data", "add", str(tmp_path / "bare.zip"))
    assert "not found: a coordinate system: the file names none" in bare
    shown = _ok("data", "show", "regions")
    assert "coordinate system: WGS 84 (EPSG:4326)" in shown
    assert "extent (west, south, east, north): 10, 48, 14, 52" in shown and "the shapes' own fingerprint: sha256:" in shown
    assert "Attribute" in shown and "population" in shown and "layer regions" in shown
    across = _ok("data", "add", str(tmp_path / "fiji.geojson"))
    assert "added dataset fiji: shapes: 3 features (1 MultiPolygon, 2 Polygon), 1 attribute ·" in across
    assert "extent (west, south, east, north): 178.5, -19, -178.2, -16.2, across the antimeridian" in _ok("data", "show", "fiji")
    assert "coordinate system: none named" in _ok("data", "show", "bare")
    listed = json.loads(_ok("--json", "data", "list"))["result"]
    assert sorted((d["name"], d["kind"], d["format"], d["shapes"]["features"]) for d in listed) == [
        ("bare", "shapes", "shapefile", 3), ("fiji", "shapes", "geojson", 3), ("regions", "shapes", "gpkg", 3)]
    assert all((d["rows"], d["columns"]) == (None, []) for d in listed)  # a table's, as for a grid
    assert all(d["shapes"]["geometry_types"] == {"MultiPolygon": 1, "Polygon": 2} for d in listed)
    assert "shapes" in _ok("data", "list")

    _ok("data", "recipe", "new", "who")
    _ok("data", "recipe", "add-dataset", "who", "regions")
    _ok("data", "step", "add", "who", "larger", "--run", "steps/shapes.py:larger", "--input", "regions=regions",
        "--set", "least=100")
    _ok("data", "step", "add", "who", "moved", "--run", "steps/shapes.py:moved", "--input", "regions=regions")
    _ok("data", "recipe", "output", "who", "larger")
    _ok("data", "recipe", "output", "who", "moved")
    ran = _ok("data", "run", "who")
    assert "ran larger: shapes: 2 features (2 Polygon), 5 attributes · sha256:" in ran
    assert "reused larger: shapes: 2 features" in _ok("data", "run", "who")

    view = _ok("data", "shapes", "who", "larger")
    assert "matched by their 'id' column (the step names no key)" in view
    assert ("What changed (every feature): 3 features before, 2 after · 0 added · 1 removed · 0 changed "
            "(0 in geometry, 0 in attributes)") in view
    assert "rows removed (1; the first 1): id=island" in view
    assert "Output — shapes: 2 features (2 Polygon) (every feature)" in view
    assert "coordinate system: WGS 84 (EPSG:4326) · extent (west, south, east, north): 10, 48, 12, 52" in view
    assert "drawing (as stored): every feature (2), as they are stored. The geometries are in --json." in view
    moved = _ok("data", "shapes", "who", "moved")
    assert "0 added · 0 removed · 1 changed (1 in geometry, 0 in attributes)" in moved
    assert "Geometry changed (every feature): the first 1 of 1" in moved
    assert "MultiPolygon, 10 points" in moved and "Polygon, 5 points" in moved
    answer = json.loads(_ok("--json", "data", "shapes", "who", "moved", "--drawn", "1", "--sample", "2",
                            "--listed", "5"))["result"]
    assert answer["output"]["drawing"]["shown"] == 1 and answer["output"]["drawing"]["of"] == 3
    assert answer["output"]["drawing"]["geometries"][0]["type"] == "Polygon"
    assert answer["output"]["attributes"]["sample"]["shown"] == 2
    assert answer["change"]["geometry_changes"][0]["key"] == {"id": "island"}

    # Each kind of data is shown by its own command.
    assert "makes shapes, not a table: latris data shapes who larger" in _said("data", "view", "who", "larger")
    assert "drawn" in _said("data", "shapes", "who", "larger", "--drawn", "-1")


def test_trying_a_step_says_what_it_made_whatever_kind_it_made(project: Path, tmp_path: Path) -> None:
    """A draft that made shapes, one that made a grid and one that failed are each printed whole: the try of
    one that makes no table used to stop with an error before it said how to keep or discard it."""
    _ok("data", "add", str(tmp_path / "regions.gpkg"))
    _ok("data", "recipe", "new", "who")
    _ok("data", "recipe", "add-dataset", "who", "regions")
    tried = _ok("data", "step", "try", "who", "larger", "--run", "steps/shapes.py:larger", "--input", "regions=regions")
    assert "ran: shapes: 2 features (2 Polygon), 5 attributes" in tried  # the island has nobody on it
    assert "coordinate system: WGS 84 (EPSG:4326)" in tried and "population" in tried
    assert "Nothing is recorded or committed. Keep it: latris data step keep draft_" in tried
    answer = json.loads(_ok("--json", "data", "step", "try", "who", "larger", "--run", "steps/shapes.py:larger",
                            "--input", "regions=regions"))["result"]
    assert answer["view"] is None and answer["draft"]["output_type"] == "shapes" and answer["draft"]["rows"] is None
    assert answer["draft"]["shapes"]["features"] == 2 and answer["draft"]["grid"] is None
    kept = _ok("data", "step", "keep", answer["draft"]["id"])
    assert "larger" in kept

    failed = runner.invoke(app, ["data", "step", "try", "who", "broken", "--run", "steps/shapes.py:broken",
                                 "--input", "regions=regions"])
    said = " ".join(failed.output.split())
    assert failed.exit_code == 1 and not isinstance(failed.exception, AttributeError)
    assert "failed: ShapesTypeError: it returned a GeoDataFrame with no geometry column" in said
    assert "Nothing is recorded or committed" in said


def test_trying_a_grid_step_prints_its_grid(project: Path, tmp_path: Path) -> None:
    np = pytest.importorskip("numpy")
    xr = pytest.importorskip("xarray")
    pytest.importorskip("h5netcdf")
    grid = xr.Dataset({"tas": (("lat", "lon"), 280.0 + np.arange(6.0).reshape(2, 3))},
                      coords={"lat": ("lat", [-20.0, 20.0], {"units": "degrees_north"}),
                              "lon": ("lon", [0.0, 120.0, 240.0], {"units": "degrees_east"})})
    grid.to_netcdf(tmp_path / "tas.nc", engine="h5netcdf")
    _ok("data", "add", str(tmp_path / "tas.nc"), "--name", "tas")
    _ok("data", "recipe", "new", "heat")
    _ok("data", "recipe", "add-dataset", "heat", "tas")
    tried = _ok("data", "step", "try", "heat", "warm", "--run", "steps/grid.py:warmer", "--input", "field=tas")
    assert "ran: a grid of tas over lat 2, lon 3" in tried and "Output (every cell" in tried
    assert "Nothing is recorded or committed" in tried
