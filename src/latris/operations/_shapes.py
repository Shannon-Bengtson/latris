"""Shapes: reading a set of them (a GeoPackage, GeoJSON, GeoParquet, a zipped shapefile), saying what it
holds, and keeping one a step made in the data store (docs/engineering/DATA.md → "Datasets", "Seeing each
step").

Shapes are read with ``geopandas`` through ``pyogrio`` (GeoParquet through ``pyarrow``), into memory: a
``GeoDataFrame``. These come with ``latris[geo]``.

**What a step is handed** is the layer as its file gives it: its geometries with every coordinate as written,
its attributes with the types the reader gives them, its features in the file's order, and its coordinate
system. **Nothing is reprojected**, by a read, a write, a view or the runner: a layer in metres stays in
metres, and one that names no coordinate system is handed on with none. A step that needs another system
reprojects in its own code, where it is seen, reviewed and recorded. A file holds one layer: one with several
is refused, naming them.

**What the file says** (``describe``): how many features, their geometry types, the coordinate system and
the extent, in the layer's own coordinates. What it doesn't say is listed (``not_found``), never guessed.

**The extent** is the box around every geometry (west, south, east, north, the order STAC writes one). For a
layer in longitude and latitude whose features lie on both sides of the antimeridian, the box is taken across
it (its west greater than its east) when the features fit within half the globe that way and not as
written: Fiji is then a box a few degrees wide, not one round the world. Longitudes are compared as they are
written and never wrapped.

Shapes a step made are stored as GeoParquet (geometries as WKB), one object in the store.
"""

from __future__ import annotations

import importlib.util
import io
import warnings
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations import _shapes_identity as identity
from latris.repo import store
from latris.schema.shapes import ShapesColumn, ShapesInfo

if TYPE_CHECKING:
    import numpy as np

LIBRARIES = ("geopandas", "pyogrio", "shapely")  # what ``latris[geo]`` installs
SUFFIXES = {".gpkg": "gpkg", ".geojson": "geojson", ".geoparquet": "geoparquet"}
# What each format is called, and how its bytes start (GeoJSON is text: an object, after any white space).
_CALLED = {"gpkg": "a GeoPackage", "geojson": "GeoJSON", "geoparquet": "GeoParquet",
           "shapefile": "a shapefile in a .zip"}
_STARTS = {"gpkg": b"SQLite format 3\x00", "geoparquet": b"PAR1", "shapefile": b"PK"}
_NAMES_LAYERS = ("gpkg",)  # the formats whose layers have names of their own, kept in the file
HALF_WAY_ROUND = 180.0  # degrees of longitude
# Rows in each row group of stored shapes: pyarrow's own default, written out so stored bytes don't follow it.
ROW_GROUP_ROWS = 1024 * 1024


def require_shapes_libraries() -> None:
    missing = [name for name in LIBRARIES if importlib.util.find_spec(name) is None]
    if missing:  # a ValueError, so a command says it in words and a route answers 422, as for a grid
        raise ValueError(f"reading shapes needs {' and '.join(missing)}, which aren't installed: "
                         "pip install 'latris[geo]'")


def format_of(path: Path) -> str | None:
    """The format of a file of shapes, by its name: ``gpkg``, ``geojson``, ``geoparquet`` (also a
    ``.parquet`` file that says it holds geometry) or ``shapefile`` (a ``.zip`` holding a ``.shp``). None for
    anything else. ``ValueError`` for what is nearly one, saying what to give instead."""
    path = Path(path)
    if path.is_dir():
        return None
    suffix = path.suffix.lower()
    if suffix in SUFFIXES:
        return SUFFIXES[suffix]
    if suffix == ".shp":
        raise ValueError(f"{path.name} is one part of a shapefile, which is several files (.shp, .shx, .dbf and "
                         "usually .prj): put them in one .zip and register that")
    if suffix == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                inside = archive.namelist()
        except (zipfile.BadZipFile, OSError) as exc:
            raise ValueError(f"{path.name} can't be opened as a .zip ({exc})") from None
        if not any(name.lower().endswith(".shp") for name in inside):
            raise ValueError(f"{path.name} holds no shapefile (no .shp): the one .zip a dataset can be is a "
                             "shapefile with its parts")
        return "shapefile"
    if suffix == ".parquet":
        if not _says_geometry(path):
            raise ValueError(f"{path.name} is a Parquet file that doesn't say it holds geometry (it isn't "
                             "GeoParquet): a table is registered as a CSV or TSV file")
        return "geoparquet"
    return None


def _says_geometry(path: Path) -> bool:
    try:
        import pyarrow.parquet as pq

        return b"geo" in (pq.read_schema(path).metadata or {})
    except Exception:  # noqa: BLE001 - not a Parquet file pyarrow can read, or no pyarrow: not GeoParquet here
        return False


def _starts_as(data: bytes, fmt: str) -> bool:
    if fmt == "geojson":
        return data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"{"
    return data.startswith(_STARTS[fmt])


def read(data: bytes, fmt: str) -> tuple[Any, str | None]:
    """The shapes that *data* holds, read as *fmt*, and the name the file gives their layer (a GeoPackage's;
    None for a format whose layers have no name of their own). As a step is handed them (the module says
    how). ``ValueError`` in words when the bytes aren't *fmt*, can't be read, or hold no layer of shapes or
    several."""
    require_shapes_libraries()
    called = _CALLED[fmt]
    if not _starts_as(data, fmt):
        raise ValueError(f"it isn't {called} (its bytes don't start as one does)")
    with warnings.catch_warnings():  # the store's objects have no file extension, which GDAL remarks on
        warnings.simplefilter("ignore")
        try:
            if fmt == "geoparquet":
                import geopandas as gpd

                return identity.as_shapes(gpd.read_parquet(io.BytesIO(data))), None
            import pyogrio

            layers = [(str(name), kind) for name, kind in pyogrio.list_layers(io.BytesIO(data))]
            spatial = [name for name, kind in layers if kind is not None]
            if len(spatial) != 1:
                raise ValueError(
                    f"it holds no layer with geometries (it has: {', '.join(n for n, _ in layers) or 'no layers'})"
                    if not spatial else
                    f"it holds {len(spatial)} layers ({', '.join(spatial)}), and a dataset is one: save the "
                    "layer you mean as a file of its own")
            # Named only when the file has other layers to tell it from: a file of one layer is read as it is,
            # since the name GDAL gives the layer of a file that names none is made up for each read.
            chosen = {"layer": spatial[0]} if len(layers) > 1 else {}
            frame = pyogrio.read_dataframe(io.BytesIO(data), use_arrow=False, **chosen)
            return identity.as_shapes(frame), (spatial[0] if fmt in _NAMES_LAYERS else None)
        except identity.ShapesTypeError as exc:
            raise ValueError(f"it can't be read as shapes: {str(exc).removeprefix('it returned ')}") from None
        except ValueError as exc:
            if str(exc).startswith("it holds"):
                raise
            raise ValueError(f"it can't be read as {called} ({type(exc).__name__}: {exc})") from None
        except Exception as exc:  # noqa: BLE001 - whatever the reader raises on bytes it can't read
            raise ValueError(f"it can't be read as {called} ({type(exc).__name__}: {exc})") from None


def read_file(path: Path, fmt: str) -> tuple[Any, str | None]:
    """``read`` of a file's bytes."""
    return read(Path(path).read_bytes(), fmt)


# ── What a layer holds ──────────────────────────────────────────────────────────────────────────────


def _box(bounds: np.ndarray, geographic: bool | None) -> tuple[list[float] | None, bool, int]:
    """The extent of geometries whose parts have *bounds* (rows of west, south, east, north), whether it is
    taken across the antimeridian, and how many parts are more than half the globe wide (a geographic layer's
    only): the module says when the box crosses."""
    import numpy as np

    bounds = bounds[~np.isnan(bounds).any(axis=1)]
    if not len(bounds):
        return None, False, 0
    west, east = float(bounds[:, 0].min()), float(bounds[:, 2].max())
    south, north = float(bounds[:, 1].min()), float(bounds[:, 3].max())
    as_written = [west, south, east, north]
    if not geographic:
        return as_written, False, 0
    wide = int(((bounds[:, 2] - bounds[:, 0]) > HALF_WAY_ROUND).sum())
    if west < -HALF_WAY_ROUND or east > HALF_WAY_ROUND or east - west <= HALF_WAY_ROUND:
        return as_written, False, wide  # longitudes on another range, or it fits as written
    # The widest stretch of longitude no part touches: the box is what lies outside it.
    spans = np.unique(bounds[:, [0, 2]], axis=0)  # sorted by west, then east
    reach = np.maximum.accumulate(spans[:, 1])
    gaps = spans[1:, 0] - reach[:-1]
    if not len(gaps) or gaps.max() < HALF_WAY_ROUND:
        return as_written, False, wide  # no half of the globe is empty: it doesn't fit across either
    at = int(np.argmax(gaps))
    return [float(spans[at + 1, 0]), south, float(reach[at]), north], True, wide


def layer_facts(shapes: Any) -> tuple[dict[str, Any], int]:
    """What ``ShapesLayer`` says of *shapes* (``as_shapes`` gave them), and how many parts of a geographic
    layer are more than half the globe wide."""
    import numpy as np
    import shapely

    geometries = np.asarray(shapes.geometry.values)
    missing = shapely.is_missing(geometries)
    empty = shapely.is_empty(geometries) & ~missing
    names = shapely.get_type_id(geometries[~missing])
    types = {shapely.GeometryType(int(code)).name: int(count)
             for code, count in zip(*np.unique(names, return_counts=True), strict=True)}
    crs = shapes.crs
    geographic = None if crs is None else bool(crs.is_geographic)
    parts = shapely.get_parts(geometries[~missing & ~empty])
    extent, crosses, wide = _box(shapely.bounds(parts).reshape(-1, 4), geographic)
    return {
        "features": len(shapes), "geometry_column": str(shapes.geometry.name),
        "geometry_types": {_TYPE_NAMES.get(name, name): types[name] for name in sorted(types)},
        "missing": int(missing.sum()), "empty": int(empty.sum()),
        "coordinate_system": identity.coordinate_system(crs),
        "coordinate_system_name": None if crs is None else str(crs.name),
        "geographic": geographic, "extent": extent, "crosses_antimeridian": crosses,
    }, wide


# shapely's names for the types, as GeoJSON and geopandas write them.
_TYPE_NAMES = {"POINT": "Point", "LINESTRING": "LineString", "LINEARRING": "LinearRing", "POLYGON": "Polygon",
               "MULTIPOINT": "MultiPoint", "MULTILINESTRING": "MultiLineString", "MULTIPOLYGON": "MultiPolygon",
               "GEOMETRYCOLLECTION": "GeometryCollection"}


def describe(shapes: Any, fingerprint: str, layer: str | None = None) -> ShapesInfo:
    """What *shapes* hold, for a dataset's registration: the layer and each attribute column's name and
    type. *fingerprint* is their own (``_shapes_identity.shapes_fingerprint``)."""
    from latris.operations._table_identity import column_type

    facts, wide = layer_facts(shapes)
    not_found: list[str] = []
    if facts["coordinate_system"] is None:
        not_found.append("a coordinate system: the file names none, so nothing says what its coordinates mean")
    if wide:
        not_found.append(f"whether {'the feature' if wide == 1 else f'the {wide} parts'} more than half the "
                         "globe wide cross the antimeridian: they aren't cut there, as GeoJSON asks, so they "
                         "are read as written")
    attributes = identity.attributes(shapes)
    columns = [ShapesColumn(name=str(name), type=column_type(attributes[name])) for name in attributes.columns]
    return ShapesInfo(**facts, columns=columns, layer=layer, not_found=not_found, fingerprint=fingerprint,
                      rules=identity.RULES_TEXT)


# ── The store ───────────────────────────────────────────────────────────────────────────────────────


def to_store(root: Path, shapes: Any, fingerprint: str) -> str:
    """Store *shapes* as GeoParquet and return the object's fingerprint, having read them back: what the
    store gives the next step must be the shapes that were fingerprinted."""
    buffer = io.BytesIO()
    shapes.to_parquet(buffer, index=False, geometry_encoding="WKB", row_group_size=ROW_GROUP_ROWS)
    stored_as = store.put_bytes(root, buffer.getvalue())
    try:
        back = identity.shapes_fingerprint(from_store(root, stored_as))
    except identity.ShapesTypeError:
        back = None
    if back != fingerprint:
        raise ValueError("its shapes don't read back from the store as they were written: give each attribute "
                         "column a plain type in the step (GeoParquet doesn't keep a category of numbers or of "
                         "true and false), and a coordinate system GeoParquet can write")
    return stored_as


def from_store(root: Path, stored_as: str) -> Any:
    """Stored shapes, their bytes checked against their fingerprint first: changed bytes are never used
    quietly."""
    import geopandas as gpd

    store.verify(root, stored_as)
    return identity.as_shapes(gpd.read_parquet(store.path(root, stored_as)))
