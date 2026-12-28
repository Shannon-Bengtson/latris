"""Shapes as a kind of dataset and of step output (#371; docs/engineering/DATA.md → "Datasets", "The identity
of data", "Running a recipe"): registering a GeoPackage, GeoJSON, GeoParquet or a zipped shapefile, the
fingerprint, the extent (across the antimeridian too), and running steps that are handed and return shapes.
Nothing here is reprojected: a test holds the runner to that."""

from __future__ import annotations

import warnings
import zipfile
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box

from latris.operations import _shapes, _shapes_identity, data_access, datasets, recipes
from latris.operations._shapes_identity import ShapesTypeError, as_shapes, shapes_fingerprint
from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl
from latris.schema import StepRun

STEPS = '''
"""Steps for the regions. Plain functions: nothing here knows about Latris."""
import geopandas as gpd
import pandas as pd
import shapely


def larger(regions, *, least=0.0):
    """The regions whose population is above ``least``, in their order."""
    return regions[regions["population"] > least]


def renamed(regions):
    """Changes the layer it was handed in place, and returns it."""
    regions["name"] = regions["name"].str.upper()
    return regions


def areas(regions):
    """Each region's area in the layer's own units, as a table."""
    return pd.DataFrame({"id": regions["id"], "area": shapely.area(regions.geometry.values)})


def centres(regions):
    """Each region's centre: points, in the same coordinate system."""
    out = regions.copy()
    out["geometry"] = regions.geometry.representative_point()
    return out


def in_metres(regions):
    """Reprojected by the step, in its own code."""
    return regions.to_crs("EPSG:3857")


def only_geometries(regions):
    return regions.geometry


def two_geometries(regions):
    out = regions.copy()
    out["middle"] = regions.geometry.representative_point()
    return out


def unset(regions):
    return regions.rename(columns={"geometry": "outline"})


def as_they_are(regions):
    return regions


def scans(regions: "pyarrow.dataset.Dataset"):
    return regions.to_table().to_pandas()


def populated(regions):
    return [] if (regions["population"] > 0).all() else ["a region has nobody in it"]


def nobody(regions):
    return ["a region has nobody in it"]
'''


def regions(crs: str | None = "EPSG:4326") -> gpd.GeoDataFrame:
    """Three small regions with attributes of several types."""
    return gpd.GeoDataFrame(
        {"id": ["north", "south", "island"], "name": ["North", "South", "Island"],
         "population": [1200, 300, 0], "density": [1.5, None, 0.0],
         "surveyed": pd.to_datetime(["2020-01-01", "2021-06-01", None])},
        geometry=[box(10.0, 50.0, 12.0, 52.0), box(10.0, 48.0, 12.0, 50.0),
                  MultiPolygon([box(13.0, 49.0, 13.5, 49.5), box(13.6, 49.0, 14.0, 49.5)])],
        crs=crs)


def fiji() -> gpd.GeoDataFrame:
    """Islands on both sides of the antimeridian, each cut there as GeoJSON asks (RFC 7946, 3.1.9)."""
    return gpd.GeoDataFrame(
        {"id": ["taveuni", "vanua", "lau"]},
        geometry=[MultiPolygon([box(179.5, -17.0, 180.0, -16.5), box(-180.0, -17.0, -179.8, -16.5)]),
                  box(178.5, -17.0, 179.4, -16.2), box(-179.5, -19.0, -178.2, -17.5)],
        crs="EPSG:4326")


def write(layer: gpd.GeoDataFrame, folder: Path, fmt: str, stem: str = "regions") -> Path:
    """*layer* as a file of *fmt* in *folder*."""
    if fmt == "geoparquet":
        layer.to_parquet(folder / f"{stem}.geoparquet")
        return folder / f"{stem}.geoparquet"
    if fmt == "shapefile":
        parts = folder / f"{stem}-parts"
        parts.mkdir()
        with warnings.catch_warnings():  # a layer with no coordinate system is written with no .prj, as meant
            warnings.simplefilter("ignore")
            layer.to_file(parts / f"{stem}.shp", engine="pyogrio")
        with zipfile.ZipFile(folder / f"{stem}.zip", "w") as archive:
            for part in sorted(parts.iterdir()):
                archive.write(part, part.name)
        return folder / f"{stem}.zip"
    suffix, driver = {"gpkg": (".gpkg", "GPKG"), "geojson": (".geojson", "GeoJSON")}[fmt]
    # As they are: geopandas would otherwise turn every polygon of a mixed layer into a multi-polygon.
    layer.to_file(folder / f"{stem}{suffix}", driver=driver, engine="pyogrio", promote_to_multi=False)
    return folder / f"{stem}{suffix}"


def _base(base: Path) -> Path:
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="Who lives where?")
    datasets.add_dataset(write(regions(), base, "gpkg"), name="regions", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "shapes.py").write_text(STEPS, encoding="utf-8")
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _runs(root: Path) -> list[StepRun]:
    return list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))


def _recipe(root: Path, steps: list[dict], outputs: list[str], name: str = "who",
            reads: dict[str, str] | None = None) -> None:
    recipes.create_recipe(name, datasets=reads or {"regions": "regions"}, outputs=outputs, root=root, steps=steps)


def _wkb(layer: Any) -> list[bytes | None]:
    return list(shapely.to_wkb(np.asarray(layer.geometry.values), flavor="iso", byte_order=1))


# ── Registering ────────────────────────────────────────────────────────────────────────────────────────


def test_a_geopackage_is_registered_as_shapes_with_what_it_holds(root: Path) -> None:
    dataset = datasets.get_dataset("regions", root=root)
    assert (dataset.kind, dataset.format, dataset.grid) == ("shapes", "gpkg", None)
    # Everything shapes hold is said under ``shapes``, as a grid's is under ``grid``: the dataset's own rows
    # and columns are a table's, and stay empty so that nothing takes an attribute for a table's column.
    assert (dataset.rows, dataset.columns, dataset.schema_info) == (None, [], None)
    info = dataset.shapes
    assert info is not None
    # Its attributes, typed as a table's fingerprint types them; the geometry isn't one of them.
    assert [(c.name, c.type) for c in info.columns] == [
        ("id", "string"), ("name", "string"), ("population", "int64"), ("density", "float64"),
        ("surveyed", "datetime")]
    assert (info.features, info.geometry_column, info.layer) == (3, "geometry", "regions")
    assert info.geometry_types == {"MultiPolygon": 1, "Polygon": 2} and (info.missing, info.empty) == (0, 0)
    assert (info.coordinate_system, info.coordinate_system_name, info.geographic) == ("EPSG:4326", "WGS 84", True)
    assert info.extent == [10.0, 48.0, 14.0, 52.0] and not info.crosses_antimeridian and info.not_found == []
    # The shapes' own fingerprint, as a step is handed them, beside the fingerprint of the file's bytes.
    handed, _ = _shapes.read_file(data_access.dataset_bytes(dataset, root), "gpkg")
    assert info.fingerprint == shapes_fingerprint(handed) != dataset.fingerprint
    assert info.rules == _shapes_identity.RULES_TEXT
    assert store.has(root, dataset.fingerprint)


def test_an_attribute_of_shapes_is_not_offered_as_a_tables_column(root: Path) -> None:
    """What reads a dataset's columns reads a table's. So no factor is suggested from an attribute of shapes,
    an analysis isn't offered one to read, and a factor can't be bound to one: each would otherwise be
    offered here and refused where the data is loaded (shapes are reduced to a table in a step)."""
    from latris.operations import analysis_inputs, bindings, compose
    from latris.operations.nodes import add_node

    add_node("Population", root=root)
    assert compose.suggest_nodes_from_data(root=root) == []
    offered = analysis_inputs.choices("", root=root)["datasets"]
    assert offered == [{"name": "regions", "columns": []}]
    with pytest.raises(ValueError, match=r"regions has no column 'population' \(its columns: none\)"):
        bindings.bind("Population", "regions", "population", root=root)


def test_the_report_says_what_a_shapes_dataset_holds(root: Path) -> None:
    from latris.exporters import markdown

    row = next(line for line in markdown.render(ProjectPaths(root)).splitlines() if line.startswith("| regions |"))
    assert "| 3 features | 5 attributes |" in row


@pytest.mark.parametrize("fmt", ["gpkg", "geojson", "geoparquet", "shapefile"])
def test_each_format_is_read_with_its_geometries_attributes_and_coordinate_system(root: Path, tmp_path: Path,
                                                                                 fmt: str) -> None:
    layer = regions().drop(columns=["surveyed"])  # a shapefile keeps a date without its time
    dataset, sha = datasets.add_dataset(write(layer, tmp_path, fmt, "again"), root=root)
    assert sha and (dataset.kind, dataset.format, dataset.rows, dataset.columns) == ("shapes", fmt, None, [])
    handed, _ = _shapes.read_file(data_access.dataset_bytes(dataset, root), fmt)
    if fmt == "shapefile":  # whose writer turns each outer ring clockwise: the same squares, begun elsewhere
        assert handed.geometry.geom_equals(layer.geometry).all()
    else:
        assert _wkb(handed) == _wkb(layer)  # every coordinate as written, features in their order
    assert handed.crs == layer.crs and dataset.shapes is not None
    assert dataset.shapes.coordinate_system == "EPSG:4326" and dataset.shapes.extent == [10.0, 48.0, 14.0, 52.0]
    assert handed["id"].tolist() == ["north", "south", "island"]
    assert handed["population"].tolist() == [1200, 300, 0]
    assert dataset.shapes.features == 3
    assert [c.name for c in dataset.shapes.columns] == ["id", "name", "population", "density"]
    # GeoJSON has one kind of number, which its reader takes as the narrowest that holds the values.
    whole = "int32" if fmt == "geojson" else "int64"
    assert [c.type for c in dataset.shapes.columns] == ["string", "string", whole, "float64"]


def test_shapes_across_the_antimeridian_have_a_box_that_crosses_it(root: Path, tmp_path: Path) -> None:
    """Fiji lies on both sides of 180°. Its extent is a box a few degrees wide taken across the line, written
    as STAC and GeoJSON write one (west greater than east), not a box round the world; and its coordinates
    are stored and handed on exactly as written."""
    dataset, _ = datasets.add_dataset(write(fiji(), tmp_path, "geojson", "fiji"), root=root)
    info = dataset.shapes
    assert info is not None and info.crosses_antimeridian
    assert info.extent == [178.5, -19.0, -178.2, -16.2] and info.extent[0] > info.extent[2]
    assert info.not_found == []  # each feature is cut at the line, so nothing is in doubt
    _recipe(root, [{"name": "same", "run": "steps/shapes.py:as_they_are", "inputs": {"regions": "fiji"}}], ["same"],
            name="pacific", reads={"fiji": "fiji"})
    outcome, _ = recipes.run("pacific", root=root)
    run = outcome.runs[0]
    assert outcome.succeeded and run.shapes is not None and run.stored_as is not None
    assert run.shapes.extent == [178.5, -19.0, -178.2, -16.2] and run.shapes.crosses_antimeridian
    back = _shapes.from_store(root, run.stored_as)
    assert _wkb(back) == _wkb(fiji())  # no longitude wrapped, no polygon joined or cut
    assert run.output == shapes_fingerprint(as_shapes(fiji())) == info.fingerprint


def _bounds(*boxes: tuple[float, float, float, float]) -> np.ndarray:
    return np.array(boxes, dtype="float64").reshape(-1, 4)


def test_when_a_box_is_taken_across_the_antimeridian() -> None:
    # Both sides of the line, and within half the globe only across it: taken across.
    assert _shapes._box(_bounds((177, -18, 180, -16), (-180, -18, -178, -16)), True) == (
        [177.0, -18.0, -178.0, -16.0], True, 0)
    # Two points either side of the line.
    assert _shapes._box(_bounds((179, 0, 179, 0), (-179, 1, -179, 1)), True) == ([179.0, 0.0, -179.0, 1.0], True, 0)
    # It fits as written: as written.
    assert _shapes._box(_bounds((-10, 40, 5, 50), (20, 45, 30, 55)), True) == ([-10.0, 40.0, 30.0, 55.0], False, 0)
    # Round the world, with no half of it empty: as written, not a box from one gap to the next.
    world = _bounds(*[(lon, -5.0, lon + 5.0, 5.0) for lon in range(-175, 170, 15)])
    assert _shapes._box(world, True) == ([-175.0, -5.0, 160.0, 5.0], False, 0)
    # Longitudes written from 0 to 360 are left as they are.
    assert _shapes._box(_bounds((177, -18, 182, -16)), True) == ([177.0, -18.0, 182.0, -16.0], False, 0)
    # A part more than half the globe wide may be one that wasn't cut at the line: counted, never guessed.
    assert _shapes._box(_bounds((-179, -18, 179, -16)), True) == ([-179.0, -18.0, 179.0, -16.0], False, 1)
    # Coordinates that aren't longitudes are never taken across anything.
    assert _shapes._box(_bounds((177, -18, 180, -16), (-180, -18, -178, -16)), False) == (
        [-180.0, -18.0, 180.0, -16.0], False, 0)
    assert _shapes._box(_bounds((177, -18, 180, -16), (-180, -18, -178, -16)), None)[1] is False
    assert _shapes._box(_bounds(), True) == (None, False, 0)


def test_a_feature_that_was_not_cut_at_the_antimeridian_is_said_not_guessed(root: Path, tmp_path: Path) -> None:
    uncut = gpd.GeoDataFrame({"id": ["wide"]}, geometry=[box(-179.0, -18.0, 179.0, -16.0)], crs="EPSG:4326")
    dataset, _ = datasets.add_dataset(write(uncut, tmp_path, "geojson", "uncut"), root=root)
    assert dataset.shapes is not None and not dataset.shapes.crosses_antimeridian
    assert dataset.shapes.extent == [-179.0, -18.0, 179.0, -16.0]
    assert len(dataset.shapes.not_found) == 1 and "more than half the globe wide" in dataset.shapes.not_found[0]


def test_what_a_file_does_not_say_is_listed_not_guessed(root: Path, tmp_path: Path) -> None:
    """A shapefile with no .prj names no coordinate system: none is assumed, and the registration says so."""
    path = write(regions(crs=None).drop(columns=["surveyed"]), tmp_path, "shapefile", "bare")
    dataset, _ = datasets.add_dataset(path, root=root)
    info = dataset.shapes
    assert info is not None
    assert (info.coordinate_system, info.coordinate_system_name, info.geographic) == (None, None, None)
    assert info.extent == [10.0, 48.0, 14.0, 52.0] and not info.crosses_antimeridian
    assert len(info.not_found) == 1 and info.not_found[0].startswith("a coordinate system")


def test_features_without_a_geometry_and_with_an_empty_one_are_counted_apart(root: Path, tmp_path: Path) -> None:
    layer = gpd.GeoDataFrame({"id": ["a", "b", "c", "d"]},
                             geometry=[Point(1.0, 2.0), None, Polygon(), LineString([(0, 0), (1, 1)])],
                             crs="EPSG:4326")
    dataset, _ = datasets.add_dataset(write(layer, tmp_path, "geoparquet", "mixed"), root=root)
    info = dataset.shapes
    assert info is not None
    assert info.geometry_types == {"LineString": 1, "Point": 1, "Polygon": 1}
    assert (info.features, info.missing, info.empty) == (4, 1, 1)
    assert info.extent == [0.0, 0.0, 1.0, 2.0]


def test_nothing_is_reprojected_on_the_way_in_or_through_a_run(root: Path, tmp_path: Path) -> None:
    """A layer in metres is registered, handed to a step and stored in metres, every coordinate as written;
    its extent is in its own coordinates. The one way its coordinate system changes is a step that does it."""
    metres = regions().to_crs("EPSG:32633")  # UTM zone 33N
    dataset, _ = datasets.add_dataset(write(metres, tmp_path, "gpkg", "metres"), root=root)
    info = dataset.shapes
    assert info is not None and (info.coordinate_system, info.geographic) == ("EPSG:32633", False)
    assert info.extent == pytest.approx(list(metres.total_bounds), rel=0, abs=0)
    _recipe(root, [{"name": "same", "run": "steps/shapes.py:as_they_are", "inputs": {"regions": "metres"}},
                   {"name": "web", "run": "steps/shapes.py:in_metres", "inputs": {"regions": "same"}}],
            ["same", "web"], name="projected", reads={"metres": "metres"})
    outcome, _ = recipes.run("projected", root=root)
    assert outcome.succeeded
    same, web = outcome.runs
    assert same.shapes is not None and same.stored_as is not None and web.shapes is not None
    assert same.shapes.coordinate_system == "EPSG:32633" and same.output == info.fingerprint
    assert _wkb(_shapes.from_store(root, same.stored_as)) == _wkb(metres)
    assert web.shapes.coordinate_system == "EPSG:3857" and web.output != same.output  # the step's own doing


def test_files_that_are_nearly_shapes_are_refused_saying_what_to_give(root: Path, tmp_path: Path) -> None:
    layer = regions().drop(columns=["surveyed"])
    write(layer, tmp_path, "shapefile", "parts")
    with pytest.raises(ValueError, match=r"one part of a shapefile.*put them in one \.zip"):
        datasets.add_dataset(tmp_path / "parts-parts" / "parts.shp", root=root)
    with zipfile.ZipFile(tmp_path / "notes.zip", "w") as archive:
        archive.writestr("readme.txt", "nothing spatial")
    with pytest.raises(ValueError, match=r"notes\.zip holds no shapefile"):
        datasets.add_dataset(tmp_path / "notes.zip", root=root)
    (tmp_path / "text.gpkg").write_text("not a geopackage", encoding="utf-8")
    with pytest.raises(ValueError, match=r"text\.gpkg: it isn't a GeoPackage"):
        datasets.add_dataset(tmp_path / "text.gpkg", root=root)
    (tmp_path / "broken.geojson").write_text('{"type": "FeatureCollection", "features": [', encoding="utf-8")
    with pytest.raises(ValueError, match=r"broken\.geojson: it can't be read as GeoJSON"):
        datasets.add_dataset(tmp_path / "broken.geojson", root=root)
    # Nothing of a refused file reached the store or the register.
    assert [d.name for d in datasets.list_datasets(root=root)] == ["regions"]


def test_a_parquet_file_that_says_nothing_of_geometry_is_a_table_not_shapes(root: Path, tmp_path: Path) -> None:
    """It used to be refused as nearly shapes; a table can now be registered from a Parquet file (#494)."""
    pd.DataFrame({"a": [1]}).to_parquet(tmp_path / "plain.parquet")
    assert _shapes.format_of(tmp_path / "plain.parquet") is None
    plain, _ = datasets.add_dataset(tmp_path / "plain.parquet", root=root)
    assert (plain.kind, plain.format, plain.shapes) == ("table", "parquet", None)


def test_a_file_with_several_layers_is_refused_naming_them(root: Path, tmp_path: Path) -> None:
    path = tmp_path / "two.gpkg"
    regions().to_file(path, layer="regions", driver="GPKG", engine="pyogrio")
    fiji().to_file(path, layer="islands", driver="GPKG", engine="pyogrio")
    with pytest.raises(ValueError, match=r"two\.gpkg: it holds 2 layers \(.*islands.*\), and a dataset is one"):
        datasets.add_dataset(path, root=root)


def test_geojson_that_names_no_layer_is_read_and_registered_the_same_each_time(root: Path, tmp_path: Path) -> None:
    """Most GeoJSON names no layer, and the reader then makes a name up for each read: nothing of it is used
    or recorded."""
    text = ('{"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"id": "a", "n": 3}, '
            '"geometry": {"type": "Point", "coordinates": [151.2, -33.9]}}, {"type": "Feature", "properties": '
            '{"id": "b", "n": 5}, "geometry": {"type": "Point", "coordinates": [144.9, -37.8]}}]}')
    (tmp_path / "sites.geojson").write_text(text, encoding="utf-8")
    first, _ = datasets.add_dataset(tmp_path / "sites.geojson", root=root)
    assert first.shapes is not None and (first.rows, first.shapes.features, first.shapes.layer) == (None, 2, None)
    assert first.shapes.geometry_types == {"Point": 2} and first.shapes.coordinate_system == "EPSG:4326"
    again, sha = datasets.add_dataset(tmp_path / "sites.geojson", root=root)
    assert sha is None and again == first  # the same bytes: nothing to record
    # A GeoPackage's layer has a name of its own, which the registration keeps.
    assert datasets.get_dataset("regions", root=root).shapes.layer == "regions"  # type: ignore[union-attr]


def test_a_layer_is_picked_out_by_name_only_among_layers_that_are_not_shapes(tmp_path: Path) -> None:
    import sqlite3

    import pyogrio

    path = write(regions(), tmp_path, "gpkg", "mixed")
    # A second layer, of rows with no geometry: a GeoPackage may hold plain tables beside its shapes.
    pyogrio.write_dataframe(pd.DataFrame({"note": ["no geometry here"]}), path, layer="notes", driver="GPKG")
    assert sqlite3.connect(path).execute("select count(*) from gpkg_contents").fetchone()[0] == 2
    shapes, layer = _shapes.read_file(path, "gpkg")
    assert layer == "mixed" and len(shapes) == 3 and "note" not in shapes.columns


def test_a_geoparquet_file_named_parquet_is_shapes(root: Path, tmp_path: Path) -> None:
    regions().to_parquet(tmp_path / "named.parquet")
    dataset, _ = datasets.add_dataset(tmp_path / "named.parquet", root=root)
    assert (dataset.kind, dataset.format) == ("shapes", "geoparquet")


def test_an_analysis_is_told_shapes_are_not_a_table(root: Path) -> None:
    with pytest.raises(ValueError, match="dataset 'regions' is shapes.*a step that turns it into a table"):
        data_access.load("regions", root)


def test_without_the_libraries_registering_says_what_to_install(root: Path, tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    path = write(regions(), tmp_path, "gpkg", "again")
    monkeypatch.setattr(_shapes.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(ValueError, match=r"aren't installed: pip install 'latris\[geo\]'"):
        datasets.add_dataset(path, root=root)


def test_changed_shapes_under_the_same_name_are_a_new_version(root: Path, tmp_path: Path) -> None:
    before = datasets.get_dataset("regions", root=root)
    moved = regions()
    moved.loc[0, "population"] = 1300
    dataset, sha = datasets.add_dataset(write(moved, tmp_path, "gpkg"), name="regions", root=root)
    assert sha and dataset.shapes is not None and before.shapes is not None
    assert dataset.shapes.fingerprint != before.shapes.fingerprint
    assert [h.fingerprint for h in dataset.history] == [before.fingerprint]


# ── The fingerprint ────────────────────────────────────────────────────────────────────────────────────


def test_the_fingerprint_is_over_geometries_attributes_order_and_coordinate_system() -> None:
    base = shapes_fingerprint(as_shapes(regions()))
    assert base == shapes_fingerprint(as_shapes(regions())) and base.startswith("sha256:")

    def changed(change: Any) -> str:
        layer = regions()
        out = change(layer)
        return shapes_fingerprint(as_shapes(layer if out is None else out))

    moved = lambda g: g.set_geometry([box(10.0, 50.0, 12.0, 52.000001), *g.geometry[1:]])  # noqa: E731
    other_start = lambda g: g.set_geometry(  # noqa: E731 - the same square, begun from another corner
        [Polygon([(10, 50), (12, 50), (12, 52), (10, 52)]), *g.geometry[1:]])
    fingerprints = {
        "as it is": base,
        "a coordinate moved": changed(moved),
        "a ring begun elsewhere": changed(other_start),
        "features in another order": changed(lambda g: g.iloc[[1, 0, 2]]),
        "an attribute's value": changed(lambda g: g.assign(population=[1200, 301, 0])),
        "an attribute's name": changed(lambda g: g.rename(columns={"name": "label"})),
        "another coordinate system": changed(lambda g: g.set_crs("EPSG:4283", allow_override=True)),
        "no coordinate system": changed(lambda g: g.set_crs(None, allow_override=True)),
        "the geometry column's name": changed(lambda g: g.rename_geometry("outline")),
        "a missing geometry": changed(lambda g: g.set_geometry([None, *g.geometry[1:]], crs=g.crs)),
        "an empty geometry": changed(lambda g: g.set_geometry([Polygon(), *g.geometry[1:]], crs=g.crs)),
    }
    assert len(set(fingerprints.values())) == len(fingerprints), fingerprints
    # What it isn't over: the index, or where the geometry column stands among the others.
    assert changed(lambda g: g.set_axis(["x", "y", "z"])) == base
    assert changed(lambda g: g[["geometry", *[c for c in g.columns if c != "geometry"]]]) == base


@pytest.mark.parametrize("fmt", ["gpkg", "geoparquet"])
def test_the_fingerprint_is_not_of_the_file(tmp_path: Path, fmt: str) -> None:
    """The same shapes from two files of one format have one fingerprint, whatever the files' bytes."""
    layer = regions()
    first, _ = _shapes.read_file(write(layer, tmp_path, fmt, "one"), fmt)
    second, _ = _shapes.read_file(write(layer, tmp_path, fmt, "two"), fmt)
    assert shapes_fingerprint(first) == shapes_fingerprint(second)


def test_two_formats_agree_where_they_hold_the_same(tmp_path: Path) -> None:
    """One layer as a GeoPackage and as GeoParquet has one fingerprint. As GeoJSON it has another, and only
    because GeoJSON gives a whole-number column at the width its values need: a column's type is part of a
    table's fingerprint (DATA.md → "The identity of data")."""
    layer = regions()
    read = {fmt: _shapes.read_file(write(layer, tmp_path, fmt), fmt)[0] for fmt in ("gpkg", "geoparquet", "geojson")}
    assert shapes_fingerprint(read["gpkg"]) == shapes_fingerprint(read["geoparquet"])
    assert (str(read["gpkg"]["population"].dtype), str(read["geojson"]["population"].dtype)) == ("int64", "int32")
    assert shapes_fingerprint(read["geojson"]) != shapes_fingerprint(read["gpkg"])
    widened = read["geojson"].astype({"population": "int64"})
    assert shapes_fingerprint(widened) == shapes_fingerprint(read["gpkg"])


def test_what_is_not_shapes_is_refused_saying_what_it_was() -> None:
    layer = regions()
    with pytest.raises(ShapesTypeError, match="it returned a GeoSeries"):
        as_shapes(layer.geometry)
    with pytest.raises(ShapesTypeError, match="it returned a DataFrame, not shapes"):
        as_shapes(pd.DataFrame({"a": [1]}))
    with pytest.raises(ShapesTypeError, match="no geometry column"):
        as_shapes(layer.rename(columns={"geometry": "outline"}))
    with pytest.raises(ShapesTypeError, match="a second geometry column \\('middle'\\)"):
        as_shapes(layer.assign(middle=layer.geometry.boundary))
    with pytest.raises(ShapesTypeError, match="a column is named 7"):
        as_shapes(layer.rename(columns={"name": 7}))
    assert _shapes_identity.is_shapes(layer) and _shapes_identity.is_shapes(layer.geometry)
    assert not _shapes_identity.is_shapes(pd.DataFrame({"a": [1]}))
    # A named index becomes columns, as for a table, and the geometry stays the geometry.
    indexed = as_shapes(layer.set_index("id"))
    assert list(indexed.columns)[0] == "id" and indexed.geometry.name == "geometry" and indexed.crs == layer.crs


# ── Running ────────────────────────────────────────────────────────────────────────────────────────────


def test_a_step_is_handed_shapes_and_its_output_is_stored_as_geoparquet(root: Path) -> None:
    _recipe(root, [{"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"},
                    "params": {"least": 100.0}}], ["larger"])
    outcome, sha = recipes.run("who", root=root)
    assert outcome.succeeded and sha
    run = outcome.runs[0]
    registered = datasets.get_dataset("regions", root=root)
    handed, _ = _shapes.read_file(data_access.dataset_bytes(registered, root), "gpkg")
    expected = as_shapes(handed[handed["population"] > 100.0])
    assert (run.output_type, run.rows, run.columns, run.grid, run.lazy) == ("shapes", None, [], None, False)
    assert run.output == shapes_fingerprint(expected) == outcome.outputs["larger"]
    assert run.inputs == {"regions": registered.shapes.fingerprint}  # type: ignore[union-attr]
    # Stored as GeoParquet: one object, which reads back as the shapes that were fingerprinted.
    assert run.stored_as is not None and store.has(root, run.stored_as)
    back = gpd.read_parquet(store.path(root, run.stored_as))
    assert _wkb(back) == _wkb(expected) and back.crs == expected.crs
    assert back["id"].tolist() == ["north", "south"]
    # Its record says what the layer holds, and each attribute's statistics over every feature.
    summary = run.shapes
    assert summary is not None
    assert (summary.features, summary.geometry_types, summary.coordinate_system) == (2, {"Polygon": 2}, "EPSG:4326")
    assert summary.extent == [10.0, 48.0, 12.0, 52.0] and summary.geometry_column == "geometry"
    columns = {c.name: c for c in summary.columns}
    assert list(columns) == ["id", "name", "population", "density", "surveyed"]
    assert (columns["population"].minimum, columns["population"].maximum, columns["population"].mean) == (300, 1200, 750)
    assert (columns["density"].missing, columns["id"].distinct) == (1, 2)
    assert run.observed is not None and run.observed.seen == []


def test_the_shapes_a_step_is_handed_are_its_own_to_change(root: Path) -> None:
    _recipe(root, [{"name": "loud", "run": "steps/shapes.py:renamed", "inputs": {"regions": "regions"}},
                   {"name": "same", "run": "steps/shapes.py:as_they_are", "inputs": {"regions": "regions"}}],
            ["loud", "same"])
    outcome, _ = recipes.run("who", root=root)
    loud, same = outcome.runs
    assert outcome.succeeded and loud.stored_as and same.stored_as
    assert _shapes.from_store(root, loud.stored_as)["name"].tolist() == ["NORTH", "SOUTH", "ISLAND"]
    assert _shapes.from_store(root, same.stored_as)["name"].tolist() == ["North", "South", "Island"]


def test_a_step_reads_another_steps_shapes_and_can_return_a_table(root: Path) -> None:
    _recipe(root, [{"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"}},
                   {"name": "centres", "run": "steps/shapes.py:centres", "inputs": {"regions": "larger"}},
                   {"name": "areas", "run": "steps/shapes.py:areas", "inputs": {"regions": "larger"}}],
            ["centres", "areas"])
    outcome, _ = recipes.run("who", root=root)
    assert outcome.succeeded
    larger, centres, areas = outcome.runs
    assert centres.inputs == {"regions": larger.output} == areas.inputs
    assert centres.shapes is not None and centres.shapes.geometry_types == {"Point": 2}
    assert (areas.output_type, areas.rows, areas.shapes) == ("table", 2, None)
    assert data_access.load("who/areas", root).table["area"].tolist() == [4.0, 4.0]
    with pytest.raises(ValueError, match="recipe output 'who/centres' is shapes"):
        data_access.load("who/centres", root)
    # A second run reuses what the store holds: nothing runs.
    again, _ = recipes.run("who", root=root)
    assert again.succeeded and sorted(again.reused) == ["areas", "centres", "larger"] and len(_runs(root)) == 3


def test_changed_bytes_of_stored_shapes_are_never_used(root: Path) -> None:
    """As for a table (``test_recipes.py``): a stored object that no longer matches its fingerprint isn't
    reused, isn't handed to the next step, and isn't shown."""
    import os
    import stat

    from latris.operations import shapes_view

    _recipe(root, [{"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"}},
                   {"name": "areas", "run": "steps/shapes.py:areas", "inputs": {"regions": "larger"}}], ["areas"])
    first, _ = recipes.run("who", root=root)
    assert first.succeeded and first.runs[0].stored_as is not None
    obj = store.path(root, first.runs[0].stored_as)
    os.chmod(obj, stat.S_IRUSR | stat.S_IWUSR)
    obj.write_bytes(b"not the shapes")
    with pytest.raises(ValueError, match="can't be shown.*Run the recipe again"):
        shapes_view.view_shapes("who", "larger", root=root)
    # The step runs again and puts the same bytes; the store keeps what is there, and reading it back finds
    # it changed: the step fails, saying which object, and the step after it is handed nothing.
    second, _ = recipes.run("who", root=root)
    assert [(r.step, r.succeeded) for r in second.runs] == [("larger", False)]
    assert "failed verification" in (second.runs[0].error or "") and first.runs[0].stored_as in (second.runs[0].error or "")


@pytest.mark.parametrize(("function", "why"), [
    ("only_geometries", "it returned a GeoSeries"),
    ("two_geometries", "a second geometry column ('middle')"),
    ("unset", "no geometry column"),
])
def test_a_step_that_returns_what_is_not_shapes_fails_saying_why(root: Path, function: str, why: str) -> None:
    _recipe(root, [{"name": "odd", "run": f"steps/shapes.py:{function}", "inputs": {"regions": "regions"}}], ["odd"])
    outcome, _ = recipes.run("who", root=root)
    run = outcome.runs[0]
    assert not outcome.succeeded and why in (run.error or "")
    assert (run.output, run.stored_as, run.shapes) == (None, None, None)


def test_shapes_cannot_be_asked_for_as_a_pyarrow_dataset(root: Path) -> None:
    _recipe(root, [{"name": "scan", "run": "steps/shapes.py:scans", "inputs": {"regions": "regions"}}], ["scan"])
    outcome, _ = recipes.run("who", root=root)
    assert not outcome.succeeded
    assert "dataset 'regions' is shapes, and shapes can't be handed as a pyarrow dataset" in (outcome.runs[0].error or "")


def test_a_check_of_shapes_is_a_function_handed_them(root: Path) -> None:
    _recipe(root, [{"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"},
                    "checks": [{"run": "steps/shapes.py:populated"}]},
                   {"name": "all", "run": "steps/shapes.py:as_they_are", "inputs": {"regions": "regions"},
                    "checks": [{"run": "steps/shapes.py:nobody"}]}], ["larger", "all"])
    outcome, _ = recipes.run("who", root=root)
    larger, everything = outcome.runs
    assert larger.succeeded and [c.passed for c in larger.checks] == [True]
    assert not everything.succeeded and everything.checks[0].problems == ["a region has nobody in it"]
    assert everything.shapes is not None and everything.stored_as is not None  # kept, to be looked at


def test_a_built_in_check_is_refused_on_shapes(root: Path) -> None:
    _recipe(root, [{"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"},
                    "checks": [{"check": "rows-unchanged"}]}], ["larger"])
    outcome, _ = recipes.run("who", root=root)
    problems = outcome.runs[0].checks[0].problems
    assert not outcome.succeeded and "the step returned shapes" in problems[0]


def test_what_an_ai_is_shown_of_a_recipe_says_what_each_kind_of_data_holds(root: Path) -> None:
    """A proposal for a step is written knowing that an input is shapes, and what its attributes are."""
    from latris.operations import step_proposals

    _recipe(root, [{"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"}},
                   {"name": "areas", "run": "steps/shapes.py:areas", "inputs": {"regions": "larger"}},
                   {"name": "later", "run": "steps/shapes.py:as_they_are", "inputs": {"regions": "larger"}}],
            ["larger", "areas"])
    assert recipes.run("who", root=root)[0].succeeded
    lines = step_proposals.sources(ProjectPaths(root), recipes.get_recipe("who", root))
    assert lines[0] == (
        "- dataset regions: shapes (a geopandas.GeoDataFrame): 3 features (1 MultiPolygon, 2 Polygon), coordinate "
        "system WGS 84, geometry column geometry; attributes: id (string), name (string), population (int64), "
        "density (float64), surveyed (datetime)")
    assert lines[1].startswith("- step larger (steps/shapes.py:larger, reads regions=regions): shapes (a "
                               "geopandas.GeoDataFrame): 2 features (2 Polygon)")
    assert lines[2].endswith("2 rows; columns: id (string), area (float64)")
    assert lines[3].endswith("not run yet, so its columns aren't known")


def test_an_area_in_degrees_asked_for_under_a_program_of_ones_own_is_stopped_and_reprojected_first_it_runs(
        root: Path) -> None:
    """geopandas warns that an area of shapes in longitude and latitude is likely wrong, and builds the warning
    by reading the source of every running program file (``inspect.stack()``). Under the ``latris`` command
    those are all Python's own or the step's, and the step runs with the warning printed. Under a program whose
    file is neither (a script that calls Latris; this test), the read is one a step may not make, and the step
    is stopped. Held here as it is, so that a change to either side is noticed; a step that converts first
    asks for nothing geopandas warns about, wherever it runs. The help page says so."""
    steps = ProjectPaths(root).data_steps_dir
    (steps / "sized.py").write_text(
        "import pandas as pd\n\n\n"
        "def in_degrees(regions):\n    return pd.DataFrame({'id': regions['id'], 'area': regions.area})\n\n\n"
        "def in_metres(regions):\n    metres = regions.to_crs('EPSG:3857')\n"
        "    return pd.DataFrame({'id': regions['id'], 'area': metres.area, 'x': metres.centroid.x})\n",
        encoding="utf-8")
    _recipe(root, [{"name": "degrees", "run": "steps/sized.py:in_degrees", "inputs": {"regions": "regions"}}],
            ["degrees"], name="degrees")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        stopped, _ = recipes.run("degrees", root=root)
    assert not stopped.succeeded
    assert "A step reads only what it is handed" in (stopped.runs[-1].error or "")
    _recipe(root, [{"name": "metres", "run": "steps/sized.py:in_metres", "inputs": {"regions": "regions"}}],
            ["metres"], name="metres")
    ran, _ = recipes.run("metres", root=root)
    assert ran.succeeded, ran.runs[-1].error
    assert ran.runs[-1].rows == 3


# ── The project's remote ───────────────────────────────────────────────────────────────────────────────


def test_shapes_are_pushed_and_fetched_when_a_step_reads_or_reuses_them(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dataset of shapes and the shapes a step made are each one object of the store: the remote carries
    them, and a clone's run fetches what it reads (#379), as it does a table's."""
    from latris.operations import data_remote
    from latris.operations.commit import auto_commit
    from latris.repo import git

    monkeypatch.delenv("LATRIS_STORE_LIMIT", raising=False)
    auto_commit(root, subject="Steps", paths=[ProjectPaths(root).data_steps_dir / "shapes.py"])
    data_remote.set_remote("../remote", root=root)
    _recipe(root, [{"name": "larger", "run": "steps/shapes.py:larger", "inputs": {"regions": "regions"}},
                   {"name": "areas", "run": "steps/shapes.py:areas", "inputs": {"regions": "larger"}}],
            ["larger", "areas"])
    here, _ = recipes.run("who", root=root)
    assert here.succeeded
    registered = datasets.get_dataset("regions", root=root).fingerprint
    larger, areas = (run.stored_as for run in here.runs)
    assert larger is not None and areas is not None
    assert {registered, larger, areas} <= set(data_remote.needed_objects(root))
    assert data_remote.push(root=root).ok

    clone = root.parent / "clone"  # beside the project, so the remote is beside it too
    git.clone(str(root), clone)
    assert not store.has(clone, registered) and not store.has(clone, larger)
    there, _ = recipes.run("who", root=clone)  # nothing was pulled
    assert there.succeeded and there.reused == ["larger", "areas"]
    # What the run reads is fetched as it is asked for: the dataset's bytes, then each output it reuses, since
    # reuse still means the output is in the store, unchanged.
    assert there.fetched == [registered, larger, areas]
    store.verify(clone, larger)
    again, _ = recipes.run("who", fresh=True, root=clone)
    assert again.succeeded, again.runs[-1].error
    assert again.fetched == [] and again.outputs == here.outputs
