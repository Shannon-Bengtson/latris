"""Map previews: one format an app draws any grid or shapes Latris holds with (docs/engineering/DATA.md →
"Map previews").

A preview is for drawing, never for measuring. It carries **values, not colours**: the numbers of one grid
slice coarsened to fit, or simplified shapes as GeoJSON with a value per feature, the range of those values
and a suggested kind of scale (``sequential``, or ``diverging`` around zero for a difference). The app
chooses the colours, so a colour control can be added later without changing the format.

- ``grid_preview`` makes one from any grid (an xarray ``Dataset``), and ``grid_series`` the series of one of
  its cells over time;
- ``shapes_preview`` makes one from any shapes (a geopandas ``GeoDataFrame``);
- ``step_map`` and ``step_series`` give them for what a step of a recipe made in its newest successful run.

**In latitude and longitude, for display only.** A preview is given in latitude and longitude, longitudes
from −180 to 180 (a grid stored from 0 to 360 comes out shifted; shapes across the antimeridian are split
there). A grid on a rotated pole, one in a projected coordinate system its ``grid_mapping`` defines, or one
whose latitude and longitude are two-dimensional coordinates is **resampled** onto a regular latitude and
longitude preview, and shapes in another system are **reprojected**: both for the preview alone, and ``how``
says so. The data itself is never reprojected. One whose place can't be worked out (no coordinate system,
or one that can't be read) gives no preview and says why (``MapPreview.unavailable``), and so does an empty
grid (no values along one of its dimensions).

**A stated cap.** A grid preview has at most ``MOST_CELLS`` values along a side, shapes at most
``MOST_FEATURES`` features, and either at most ``MOST_BYTES`` of JSON. A larger request is coarsened or
simplified further, never refused, and ``how`` says so.

**Nothing runs.** A preview is made only from stored data: a step's output that wasn't kept (a lazy grid
never computed) or isn't in this machine's store gives no preview and says what to do. Nothing here imports
a step's file, so a server can give one.

**A registered dataset has the same preview** (``dataset_map``, ``dataset_series``): a grid or shapes
dataset is read from the bytes it is registered with, as a step is handed them, so a dataset and a step that
passes it on unchanged give the same values and bounds.
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import Field

from latris.operations.shapes_view import Coordinates
from latris.schema._base import SchemaModel

if TYPE_CHECKING:
    from latris.schema.datasets import Dataset
    from latris.schema.recipes import Recipe, Step, StepRun

CELLS = 100  # the most values a grid preview has along a side, unless asked otherwise
MOST_CELLS = 400  # the cap: a request for more is coarsened to this, and says so
FEATURES = 2000  # the most features a shapes preview has, unless asked otherwise
MOST_FEATURES = 5000  # the cap
MOST_BYTES = 1_000_000  # the most JSON a preview's values or features take: beyond it, coarser or simpler
MOST_TIMES = 5000  # the most time steps listed by their value; a longer axis gives its first and last
FINENESS = 1000  # simplified outlines start within the layer's longer side divided by this
POINTS = 2000  # the most points a cell's series has
_SLAB = 4_000_000  # the most stored values read at once while a slice is coarsened

Cell = bool | int | float | str | None
ScaleKind = Literal["sequential", "diverging"]
LayerKind = Literal["grid", "shapes"]

# Words in a variable's name, long_name or standard_name that say its values are a difference.
_DIFFERENCE_WORDS = ("anomaly", "anomalies", "difference", "change", "delta", "diff")


class _Shown(SchemaModel):
    """A response-only shape: strict, and its fields with a default are always sent."""


class MapScale(_Shown):
    """The scale suggested for colouring: ``sequential`` from ``low`` to ``high`` for values, or ``diverging``
    around ``centre`` (zero) for a difference, ``low`` and ``high`` then as far either side of it. A
    suggestion: the app chooses the colours, and may choose another scale."""

    kind: ScaleKind
    low: float
    high: float
    centre: float | None = None


class MapBounds(_Shown):
    """Where a preview lies, in degrees: latitudes south to north, longitudes west to east (−180 to 180)."""

    west: float
    south: float
    east: float
    north: float


class MapCap(_Shown):
    """The most a preview holds: values along a side of a grid (``cells``) or ``features`` of shapes, and
    ``bytes`` of JSON for either."""

    cells: int | None = None
    features: int | None = None
    bytes: int


class MapTime(_Shown):
    """The time steps of a grid: the ``dimension``, how many there are (``count``), each one's value
    (``values``, None when there are more than can be listed: then ``first`` and ``last`` say how far it
    runs) and the one shown (``shown``, at ``shown_index`` from 0)."""

    dimension: str
    count: int
    first: Cell
    last: Cell
    values: list[Cell] | None
    shown: Cell
    shown_index: int


class GridLayer(_Shown):
    """One slice of a grid's variable across latitude and longitude, for drawing.

    ``values`` has a row for each of ``latitudes``, north to south, and a column for each of ``longitudes``,
    west to east (each the middle of its block when coarsened); a missing value is None. ``latitude`` and
    ``longitude`` name the coordinates the slice was drawn by: for a grid resampled for display (a rotated
    pole, a projection, two-dimensional coordinates) its two-dimensional coordinates, or else the
    dimensions of its own system (``rlat``, ``y``). ``stored`` is the slice's size in cells (rows, columns,
    along its own dimensions) and ``shown`` the preview's; ``coarsened_by`` how many stored cells each value
    is the mean of along each side. ``at`` is where every other dimension is fixed, and
    ``time`` the time steps, when the variable has them."""

    variable: str
    latitude: str
    longitude: str
    at: dict[str, Cell]
    time: MapTime | None = None
    latitudes: list[float]
    longitudes: list[float]
    values: list[list[float | None]]
    stored: list[int]
    shown: list[int]
    coarsened_by: list[int]


class GeoJSONGeometry(_Shown):
    """One geometry as GeoJSON writes it: its ``type`` and ``coordinates`` (longitude, latitude)."""

    type: Literal["Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"]
    coordinates: Coordinates


class GeoJSONCollection(_Shown):
    """A geometry collection as GeoJSON writes it: its member ``geometries`` (one inside it flattened into them)."""

    type: Literal["GeometryCollection"] = "GeometryCollection"
    geometries: list[GeoJSONGeometry]


class MapFeature(_Shown):
    """One feature as GeoJSON writes it (RFC 7946): ``id`` is its place in the layer, counted from 0;
    ``geometry`` is simplified (None when it has none); ``properties`` are its attributes."""

    type: Literal["Feature"] = "Feature"
    id: int
    geometry: Annotated[GeoJSONGeometry | GeoJSONCollection, Field(discriminator="type")] | None
    properties: dict[str, Cell]


class MapFeatures(_Shown):
    """A GeoJSON ``FeatureCollection`` in latitude and longitude."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[MapFeature]


class ShapesLayerPreview(_Shown):
    """Shapes, simplified, for drawing: ``geojson`` holds the first ``shown`` of the layer's ``of``
    features (``complete`` when that is every one), each outline within ``tolerance`` degrees of where it is
    stored (None when nothing was left out), ``points`` of their ``points_stored`` points. ``coordinate_system``
    is the layer's own: geographic, or the one its features were reprojected from for display (``how`` then
    says so). ``values`` has one per feature shown, from the column ``value``,
    when one was asked for (None for a feature without one)."""

    coordinate_system: str
    shown: int
    of: int
    complete: bool
    tolerance: float | None
    points: int
    points_stored: int
    value: str | None = None
    values: list[float | None] | None = None
    geojson: MapFeatures


class MapPreview(_Shown):
    """A map preview: a ``grid`` layer or a ``shapes`` layer, as the ``layer`` field says, for drawing.

    ``name`` is what is drawn (the grid's variable, the shapes' value column, or the layer when it has none)
    and ``units`` its units when known. ``range`` is the lowest and highest value shown, and ``scale`` the
    scale suggested for colouring them; there are no colours. ``how`` says, in words, how far the preview
    was coarsened or simplified, and when the cap made it coarser than asked. ``unavailable`` says why there
    is no preview (then ``grid`` and ``shapes`` are None)."""

    layer: LayerKind
    preview: Literal[True] = True
    name: str
    units: str | None = None
    unavailable: str | None = None
    how: str
    cap: MapCap
    bounds: MapBounds | None = None
    range: list[float] | None = None
    scale: MapScale | None = None
    grid: GridLayer | None = None
    shapes: ShapesLayerPreview | None = None


class MapCellSeries(_Shown):
    """One grid cell's values over time: the cell nearest the ``latitude`` and ``longitude`` asked for
    (``cell_latitude``, ``cell_longitude``, from −180 to 180), the time ``along`` which it runs, each time
    step (``points``) and the value there (None when missing). ``thinned`` is True when only every few of
    them are given, and ``how`` says so."""

    variable: str
    units: str | None = None
    latitude: float
    longitude: float
    cell_latitude: float
    cell_longitude: float
    at: dict[str, Cell]
    along: str
    points: list[Cell]
    values: list[float | None]
    thinned: bool
    how: str


class StepMap(_Shown):
    """The map preview of what a step made in its newest successful run. ``run_id`` and ``ran_at`` always
    name that run, also when its output can't be drawn (a lazy output never computed, one not in this
    machine's store), which ``preview.unavailable`` then says. ``failed_since`` is the error of a newer run
    that failed."""

    recipe: str
    step: str
    step_id: str
    run_id: str | None = None
    ran_at: datetime | None = None
    failed_since: str | None = None
    preview: MapPreview


class StepMapSeries(_Shown):
    """A grid cell's series over time, from what a step made in its newest successful run (``run_id``)."""

    recipe: str
    step: str
    step_id: str
    run_id: str
    ran_at: datetime
    series: MapCellSeries


class DatasetMap(_Shown):
    """The map preview of a registered grid or shapes dataset, from the bytes it is registered with now
    (``fingerprint``). ``preview.unavailable`` says so when those bytes aren't in this machine's store."""

    dataset: str
    dataset_id: str
    fingerprint: str
    preview: MapPreview


class DatasetMapSeries(_Shown):
    """A grid cell's series over time, from a registered grid dataset's current bytes (``fingerprint``)."""

    dataset: str
    dataset_id: str
    fingerprint: str
    series: MapCellSeries


# ── Numbers and scales ─────────────────────────────────────────────────────────────────────────────────


def _number(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def _says_difference(name: str, attrs: dict[str, Any]) -> bool:
    words = " ".join([name, str(attrs.get("long_name", "")), str(attrs.get("standard_name", ""))]).lower()
    tokens = {t for t in words.replace("-", "_").replace(" ", "_").split("_") if t}
    return any(w in tokens for w in _DIFFERENCE_WORDS)


def scale_for(low: float | None, high: float | None, difference: bool) -> MapScale | None:
    """The scale suggested for values from *low* to *high*: diverging around zero for a difference (as far
    either side as the larger of the two lies from zero), otherwise sequential. None with no values."""
    if low is None or high is None:
        return None
    if difference:
        reach = max(abs(low), abs(high))
        return MapScale(kind="diverging", low=-reach, high=reach, centre=0.0)
    return MapScale(kind="sequential", low=low, high=high)


def _longitude(values: Any) -> Any:
    """Longitudes from −180 to 180: ones that run past 180 (from 0 to 360) are shifted by a turn, 180 itself
    then becoming −180."""
    import numpy as np

    values = np.asarray(values, dtype="float64")
    if not (values > 180.0).any():
        return values
    return np.mod(values + 180.0, 360.0) - 180.0


def _size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), allow_nan=False))


# ── Grids ──────────────────────────────────────────────────────────────────────────────────────────────


def _not_lat_lon(grid: Any, variable: Any, found: dict[str, str]) -> str | None:
    """Why *variable* of *grid* isn't on a latitude and longitude grid of its own dimensions, or None when it
    is. (``_placed`` then says whether it can be resampled onto one for display.)"""
    from latris.operations import _grids

    lat, lon = found.get("latitude"), found.get("longitude")
    if lat in variable.dims and lon in variable.dims:
        return None
    two_d = [str(n) for n, c in grid.coords.items() if c.ndim >= 2 and _grids.axis_of(c) in ("latitude", "longitude")]
    if two_d:
        return (f"its latitude and longitude ({', '.join(sorted(two_d))}) are two-dimensional coordinates, not "
                "dimensions of their own")
    mapping = _mapping(grid, variable)
    if mapping is not None:
        named = mapping.attrs.get("grid_mapping_name", mapping.name)
        return f"it is in another coordinate system ({named}), not latitude and longitude"
    if lat in variable.dims or lon in variable.dims:
        return "it lies along only one of latitude and longitude, so there is no slice across both to draw"
    return ("no dimensions of its were recognised as latitude and longitude (by their units or standard_name), "
            "and it names no coordinate system (a grid_mapping), so where it lies isn't known; the data is "
            "never reprojected to make a preview")


def _mapping(grid: Any, variable: Any) -> Any:
    """The variable of *grid* that *variable*'s ``grid_mapping`` names (CF), or None."""
    name = variable.attrs.get("grid_mapping") or variable.encoding.get("grid_mapping")
    if name is None:
        return None
    name = str(name).split(":")[0].strip()
    return grid[name] if name in grid.variables else None


# ── Grids on another system: where each cell lies, for display ─────────────────────────────────────────

# What a one-dimensional coordinate of a grid on a rotated pole or a projection says it measures (CF).
_ACROSS = {"grid_longitude": "x", "projection_x_coordinate": "x", "grid_latitude": "y",
           "projection_y_coordinate": "y"}


class _Placed:
    """Where the cells of a grid not on latitude and longitude lie, for drawing it: the dimensions its slice
    lies along (``rows``, ``cols``), and either the coordinate system's transforms (``forward`` from the
    grid's own x and y to longitude and latitude, ``inverse`` back), or its two-dimensional ``latitudes``
    and ``longitudes`` (names of coordinates). ``said`` is how ``how`` names what was done; ``periodic``
    that its x is a longitude, which comes round after a turn (a rotated pole)."""

    def __init__(self, rows: str, cols: str, said: str, *, forward: Any = None, inverse: Any = None,
                 latitudes: str | None = None, longitudes: str | None = None, periodic: bool = False) -> None:
        self.rows, self.cols, self.said, self.periodic = rows, cols, said, periodic
        self.forward, self.inverse = forward, inverse
        self.latitudes, self.longitudes = latitudes, longitudes


def _rotation(mapping: Any, centre: float = 0.0) -> tuple[Any, Any]:
    """The transforms of a rotated pole (CF ``rotated_latitude_longitude``): from rotated longitude and
    latitude to geographic, and back, in degrees, the rotated longitudes given back within half a turn of
    *centre* (the middle of the grid's own, so a grid whose rotated longitudes run from 0 to 360 is read in
    its own convention). The pole of the rotated grid lies at
    ``grid_north_pole_longitude`` and ``grid_north_pole_latitude``; ``north_pole_grid_longitude`` turns the
    rotated longitudes. Worked out here, so a rotated grid needs nothing beyond the ``grid`` extra."""
    import numpy as np

    pole_lon = math.radians(float(mapping.attrs["grid_north_pole_longitude"]))
    tilt = math.radians(90.0 - float(mapping.attrs["grid_north_pole_latitude"]))
    turn = float(mapping.attrs.get("north_pole_grid_longitude", 0.0))
    about_z = np.array([[math.cos(pole_lon), math.sin(pole_lon), 0.0],
                        [-math.sin(pole_lon), math.cos(pole_lon), 0.0], [0.0, 0.0, 1.0]])
    about_y = np.array([[math.cos(tilt), 0.0, -math.sin(tilt)], [0.0, 1.0, 0.0],
                        [math.sin(tilt), 0.0, math.cos(tilt)]])
    rotate = about_y @ about_z  # geographic to rotated

    def turned(matrix: Any, lon: Any, lat: Any) -> tuple[Any, Any]:
        lon, lat = np.radians(np.asarray(lon, dtype="float64")), np.radians(np.asarray(lat, dtype="float64"))
        point = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
        out = np.tensordot(matrix, point, 1)
        return (np.degrees(np.arctan2(out[1], out[0])), np.degrees(np.arcsin(np.clip(out[2], -1.0, 1.0))))

    # The rotated grid's longitude 0 is the meridian of its pole's far side: half a turn from the vector's.
    def forward(x: Any, y: Any) -> tuple[Any, Any]:
        return turned(rotate.T, np.asarray(x, dtype="float64") + 180.0 - turn, y)

    def inverse(lon: Any, lat: Any) -> tuple[Any, Any]:
        x, y = turned(rotate, lon, lat)
        return centre + np.mod(x + turn - centre, 360.0) - 180.0, y

    return forward, inverse


def _projection(mapping: Any) -> tuple[Any, Any, str]:
    """The transforms of the coordinate system *mapping* defines (CF), through pyproj, and its name.
    ``ValueError`` saying why when it can't be read or pyproj isn't installed."""
    try:
        import pyproj
    except ImportError:
        raise ValueError("drawing a grid in a projected coordinate system needs pyproj, which the geo extra "
                         "installs (pip install 'latris[geo]')") from None
    try:
        crs = pyproj.CRS.from_cf(dict(mapping.attrs))
        to_lonlat = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        from_lonlat = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    except pyproj.exceptions.CRSError as exc:
        raise ValueError(f"its grid_mapping doesn't define a coordinate system that can be read ({exc})") from None
    return to_lonlat.transform, from_lonlat.transform, crs.name


def _placed(grid: Any, variable: Any) -> _Placed:
    """Where *variable*'s cells lie, when its grid isn't on latitude and longitude: by its ``grid_mapping``
    when that names a rotated pole or a coordinate system that can be read and two dimensions of its are
    that system's x and y, otherwise by two-dimensional latitude and longitude coordinates over two of its
    dimensions. ``ValueError`` saying why when neither is there."""
    from latris.operations import _grids

    mapping = _mapping(grid, variable)
    why = None
    if mapping is not None:
        across: dict[str, str] = {}
        for dim in variable.dims:
            if dim in grid.coords and grid[dim].ndim == 1:
                said = _ACROSS.get(str(grid[dim].attrs.get("standard_name", "")).lower()) or {
                    "X": "x", "Y": "y"}.get(str(grid[dim].attrs.get("axis", "")).upper())
                if said is not None and said not in across:
                    across[said] = str(dim)
        kind = str(mapping.attrs.get("grid_mapping_name", ""))
        if "x" in across and "y" in across:
            try:
                if kind == "rotated_latitude_longitude":
                    import numpy as np

                    xs = np.asarray(grid[across["x"]].values, dtype="float64")
                    forward, inverse = _rotation(mapping, float(np.nanmin(xs) + np.nanmax(xs)) / 2)
                    pole = (f"pole at {float(mapping.attrs['grid_north_pole_latitude']):g}° latitude, "
                            f"{float(mapping.attrs['grid_north_pole_longitude']):g}° longitude")
                    return _Placed(across["y"], across["x"], f"resampled for display only, from a grid on a rotated "
                                   f"pole ({pole}),", forward=forward, inverse=inverse, periodic=True)
                forward, inverse, name = _projection(mapping)
                named = kind or str(mapping.name)
                if name and name not in ("undefined", "unknown", named):
                    named = f"{named}: {name}"
                return _Placed(across["y"], across["x"], f"reprojected for display only, from its coordinate "
                               f"system ({named}),", forward=forward, inverse=inverse)
            except (KeyError, ValueError, TypeError) as exc:
                why = (f"its grid_mapping lacks {exc}" if isinstance(exc, KeyError) else str(exc))
        else:
            why = (f"its grid_mapping is {kind or mapping.name}, but no two of its dimensions say they are that "
                   "system's x and y (by standard_name or axis)")
    lat = lon = None
    for name, coord in grid.coords.items():
        if coord.ndim == 2 and set(coord.dims) <= set(variable.dims):
            axis = _grids.axis_of(coord)
            if axis == "latitude" and lat is None:
                lat = grid[name]
            elif axis == "longitude" and lon is None:
                lon = grid[name]
    if lat is not None and lon is not None and lat.dims == lon.dims:
        import numpy as np

        if not (np.isfinite(np.asarray(lat.values, dtype="float64"))
                & np.isfinite(np.asarray(lon.values, dtype="float64"))).any():
            raise ValueError(f"its two-dimensional latitude and longitude ({lat.name}, {lon.name}) have no "
                             "values, so where its cells lie isn't known")
        return _Placed(str(lat.dims[0]), str(lat.dims[1]), "resampled for display only, from its "
                       f"two-dimensional latitude and longitude ({lat.name}, {lon.name}),",
                       latitudes=str(lat.name), longitudes=str(lon.name))
    raise ValueError(why or "where its cells lie can't be worked out")


def _nearest(centres: Any, wanted: Any) -> Any:
    """The place in *centres* (any order) of the one nearest each of *wanted*."""
    import numpy as np

    order = np.argsort(centres, kind="stable")
    ordered = np.asarray(centres, dtype="float64")[order]
    after = np.clip(np.searchsorted(ordered, wanted), 0, len(ordered) - 1)
    before = np.clip(after - 1, 0, len(ordered) - 1)
    closer = np.where(np.abs(ordered[before] - wanted) <= np.abs(ordered[after] - wanted), before, after)
    return order[closer]


def _filled(values: Any, covered: Any) -> Any:
    """*values* with each cell no stored cell fell in given the mean of its neighbours when they lie on both
    sides of it (left and right, or above and below): the gaps a resampling leaves inside a grid, never
    beyond its edge."""
    import numpy as np

    out = values.copy()
    padded = np.pad(values, 1, constant_values=np.nan)
    has = np.pad(covered, 1, constant_values=False)
    left, right, up, down = has[1:-1, :-2], has[1:-1, 2:], has[:-2, 1:-1], has[2:, 1:-1]
    inside = ~covered & ((left & right) | (up & down))
    with np.errstate(invalid="ignore"):
        around = np.stack([padded[1:-1, :-2], padded[1:-1, 2:], padded[:-2, 1:-1], padded[2:, 1:-1]])
        count = np.isfinite(around).sum(axis=0)
        mean = np.where(count > 0, np.nansum(around, axis=0) / np.maximum(count, 1), np.nan)
    out[inside] = mean[inside]
    return out


def _onto_lat_lon(grid: Any, placed: _Placed, values: Any, by: tuple[int, int]) -> tuple[Any, Any, Any, MapBounds]:
    """The block means *values* of a slice (coarsened *by* along its rows and columns) drawn onto a regular
    latitude and longitude grid of as many cells: its latitudes (north to south), longitudes (west to east),
    values (NaN where nothing lies) and bounds."""
    import numpy as np

    n_rows, n_cols = values.shape
    if placed.forward is not None:
        xs = np.asarray(grid[placed.cols].values, dtype="float64")
        ys = np.asarray(grid[placed.rows].values, dtype="float64")
        cx, cy = np.asarray(_centres(xs, by[1])), np.asarray(_centres(ys, by[0]))
        x_edges, y_edges = _edges(np.sort(xs)), _edges(np.sort(ys))
        ex = np.concatenate([[x_edges[0]], np.sort(cx), [x_edges[1]]])
        ey = np.concatenate([[y_edges[0]], np.sort(cy), [y_edges[1]]])
        mesh_x, mesh_y = np.meshgrid(ex, ey)
        lon, lat = (np.asarray(v, dtype="float64") for v in placed.forward(mesh_x, mesh_y))
    else:
        assert placed.latitudes is not None and placed.longitudes is not None
        lat = np.asarray(grid[placed.latitudes].transpose(placed.rows, placed.cols).values, dtype="float64")
        lon = _longitude(grid[placed.longitudes].transpose(placed.rows, placed.cols).values)
    ok = np.isfinite(lon) & np.isfinite(lat)
    west, east = float(lon[ok].min()), float(lon[ok].max())
    south, north = max(-90.0, float(lat[ok].min())), min(90.0, float(lat[ok].max()))
    step_lat, step_lon = (north - south) / n_rows or 1.0, (east - west) / n_cols or 1.0
    latitudes = north - step_lat * (np.arange(n_rows) + 0.5)
    longitudes = west + step_lon * (np.arange(n_cols) + 0.5)
    if placed.inverse is not None:
        mesh_lon, mesh_lat = np.meshgrid(longitudes, latitudes)
        x, y = (np.asarray(v, dtype="float64") for v in placed.inverse(mesh_lon, mesh_lat))
        inside = (np.isfinite(x) & np.isfinite(y) & (x >= x_edges[0]) & (x <= x_edges[1])
                  & (y >= y_edges[0]) & (y <= y_edges[1]))
        x, y = np.where(inside, x, cx[0]), np.where(inside, y, cy[0])
        shown = np.where(inside, values[_nearest(cy, y), _nearest(cx, x)], np.nan)
    else:
        block_lat = _block_means(_block_means(lat, 0, by[0]), 1, by[1]).ravel()
        block_lon = _block_means(_block_means(lon, 0, by[0]), 1, by[1]).ravel()
        placed_at = np.isfinite(block_lat) & np.isfinite(block_lon)  # a block whose place is missing isn't drawn
        rows = np.clip(((north - block_lat[placed_at]) / step_lat).astype("int64"), 0, n_rows - 1)
        cols = np.clip(((block_lon[placed_at] - west) / step_lon).astype("int64"), 0, n_cols - 1)
        flat = values.ravel()[placed_at]
        finite = np.isfinite(flat)
        total, count = np.zeros((n_rows, n_cols)), np.zeros((n_rows, n_cols))
        covered = np.zeros((n_rows, n_cols), dtype=bool)
        covered[rows, cols] = True
        np.add.at(total, (rows[finite], cols[finite]), flat[finite])
        np.add.at(count, (rows[finite], cols[finite]), 1.0)
        with np.errstate(invalid="ignore", divide="ignore"):
            shown = _filled(np.where(count > 0, total / count, np.nan), covered)
    return latitudes, longitudes, shown, MapBounds(west=west, south=south, east=east, north=north)


def _resampled(grid: Any, data: Any, name: str, placed: _Placed, found: dict[str, str], at: dict[str, str] | None,
               cells: int) -> tuple[list[str], MapBounds, float | None, float | None, GridLayer]:
    """A preview's words, bounds, range and layer for a slice of *data* on a grid not in latitude and
    longitude (``_placed``): the slice coarsened to the budget a slab at a time, as ``grid_preview`` does,
    and its block means drawn onto as many regular latitudes and longitudes, for display only."""
    from latris.operations import _grid_identity as identity

    rows, cols = placed.rows, placed.cols
    fixed = _fixed(grid, data, at, (rows, cols))
    time = found.get("time")
    sliced = data.isel(fixed).transpose(rows, cols)
    n_rows, n_cols = (int(n) for n in sliced.shape)
    side = min(cells, MOST_CELLS)
    by = (max(1, math.ceil(n_rows / side)), max(1, math.ceil(n_cols / side)))
    over_bytes = False
    while True:
        values, low, high = _coarsened(sliced, rows, by)
        latitudes, longitudes, drawn, bounds = _onto_lat_lon(grid, placed, values, by)
        shown = [[_number(v) for v in row] for row in drawn.tolist()]
        if _size(shown) <= MOST_BYTES or (by[0] >= n_rows and by[1] >= n_cols):
            break
        over_bytes = True
        factor = math.sqrt(_size(shown) / MOST_BYTES) * 1.1
        by = (min(n_rows, max(by[0] + 1, math.ceil(by[0] * factor))),
              min(n_cols, max(by[1] + 1, math.ceil(by[1] * factor))))
    each = "each the nearest value" if placed.inverse is not None else "each the mean of the values within it"
    said = [f"a preview of {name}, not for measuring",
            f"{placed.said} onto {len(shown)} × {len(shown[0]) if shown else 0} regular latitudes and longitudes "
            f"({each}); the data itself is not reprojected"]
    said.append(f"first coarsened from {n_rows} × {n_cols} cells: each value the mean of up to {by[0]} × {by[1]} "
                f"cells ({rows} × {cols})" if by != (1, 1) else f"from every cell ({n_rows} × {n_cols})")
    if cells > MOST_CELLS:
        said.append(f"{cells} values a side were asked for and the cap is {MOST_CELLS}")
    if over_bytes:
        said.append(f"coarsened further to keep its values under {MOST_BYTES} bytes")
    said.append("the range is over every cell of the slice")
    layer = GridLayer(
        variable=name, latitude=placed.latitudes or rows, longitude=placed.longitudes or cols,
        at={d: identity.label(grid, d, i) for d, i in fixed.items() if d != time},
        time=_times(grid, time, fixed[time]) if time in fixed else None,
        latitudes=[float(v) for v in latitudes], longitudes=[float(v) for v in longitudes], values=shown,
        stored=[n_rows, n_cols], shown=[len(shown), len(shown[0]) if shown else 0], coarsened_by=list(by),
    )
    return said, bounds, low, high, layer


def _empty(variable: Any, besides: tuple[str, ...] = ()) -> str | None:
    """Why *variable* has nothing to draw: the dimensions it has no values along (*besides* aside), or None
    when it has a value along each."""
    none = [str(d) for d, n in variable.sizes.items() if n == 0 and str(d) not in besides]
    if not none:
        return None
    return f"variable {variable.name!r} is empty: it has no values along {', '.join(none)}, so there is nothing to draw"


def _block_means(values: Any, axis: int, size: int) -> Any:
    from latris.operations import grid_view

    return grid_view._block_means(values, axis, size)


def _centres(values: Any, size: int) -> list[float]:
    """The middle of each block of *size* along sorted coordinate *values*."""
    out = []
    for start in range(0, len(values), size):
        block = values[start:start + size]
        out.append(float((block[0] + block[-1]) / 2))
    return out


def _edges(values: Any) -> tuple[float, float]:
    """The outer edges of cells centred on sorted *values*: half a cell beyond the first and the last."""
    if len(values) < 2:
        return float(values[0]), float(values[0])
    return (float(values[0] - (values[1] - values[0]) / 2), float(values[-1] + (values[-1] - values[-2]) / 2))


def _coarsened(sliced: Any, rows: str, by: tuple[int, int]) -> tuple[Any, float | None, float | None]:
    """The block means of a 2-D slice (rows, columns), read a slab of rows at a time, and the lowest and
    highest finite value of every stored cell of it."""
    import numpy as np

    n_rows, n_cols = sliced.shape
    step = max(by[0], (max(1, _SLAB // max(n_cols, 1)) // by[0]) * by[0])
    parts, low, high = [], math.inf, -math.inf
    for start in range(0, n_rows, step):
        values = np.asarray(sliced.isel({rows: slice(start, start + step)}).values, dtype="float64")
        finite = values[np.isfinite(values)]
        if finite.size:
            low, high = min(low, float(finite.min())), max(high, float(finite.max()))
        parts.append(_block_means(_block_means(values, 0, by[0]), 1, by[1]))
    return (np.concatenate(parts, axis=0) if parts else np.empty((0, 0)), _number(low) if low <= high else None,
            _number(high) if low <= high else None)


def _times(grid: Any, dim: str, index: int) -> MapTime:
    from latris.operations import _grid_identity as identity

    count = grid.sizes[dim]
    return MapTime(dimension=dim, count=count, first=identity.label(grid, dim, 0),
                   last=identity.label(grid, dim, count - 1),
                   values=[identity.label(grid, dim, i) for i in range(count)] if count <= MOST_TIMES else None,
                   shown=identity.label(grid, dim, index), shown_index=index)


def _fixed(grid: Any, variable: Any, at: dict[str, str] | None, keep: tuple[str, ...]) -> dict[str, int]:
    """Where each dimension of *variable* other than *keep* is fixed: at the place *at* names, else the first."""
    from latris.operations import grid_view

    chosen = at or {}
    for dim in chosen:
        if dim not in grid.sizes:
            raise ValueError(f"the grid has no dimension {dim!r} (it has: {', '.join(map(str, grid.sizes))})")
    return {str(d): (grid_view._index(grid, str(d), chosen[str(d)]) if str(d) in chosen else 0)
            for d in variable.dims if str(d) not in keep}


def _variable(grid: Any, variable: str | None) -> str:
    """*variable*, checked to be the grid's, or by default its first by name that isn't a coordinate
    system (the variable another's ``grid_mapping`` names holds only that system's parameters)."""
    names = sorted(str(n) for n in grid.data_vars)
    if not names:
        raise ValueError("the grid has no variables")
    if variable is None:
        systems = {str(m).split(":")[0].strip() for v in grid.data_vars.values()
                   for m in [v.attrs.get("grid_mapping") or v.encoding.get("grid_mapping")] if m is not None}
        return next((n for n in names if n not in systems), names[0])
    if variable not in names:
        raise ValueError(f"the grid has no variable {variable!r} (it has: {', '.join(names)})")
    return variable


def grid_preview(
    grid: Any, *, variable: str | None = None, at: dict[str, str] | None = None, cells: int = CELLS,
    difference: bool | None = None,
) -> MapPreview:
    """A map preview of one slice of *variable* of *grid* (default: its first by name that isn't a
    coordinate system) across latitude and longitude, every other dimension fixed at the place *at* names
    (``{"time": "2001-01-02"}``, the nearest coordinate value) or the first. *cells* is the most values
    along a side; past ``MOST_CELLS``, or past ``MOST_BYTES`` of values, it is coarsened further and says
    so. *difference* says the values are a difference, so the scale suggested is diverging around zero;
    None tells it from the variable's name, ``long_name`` or ``standard_name`` (an anomaly, a difference, a
    change). Reads the slice a slab at a time, never the whole grid. A grid on a rotated pole, in a
    projected system or with two-dimensional latitude and longitude is coarsened the same way along its own
    rows and columns and then resampled onto as many regular latitudes and longitudes, for display only,
    and ``how`` says so. A variable with no values along one of its dimensions, or one whose place can't be
    worked out, gives no preview and says why. ``ValueError`` for a variable or a place that isn't the
    grid's."""
    import numpy as np

    from latris.operations import _grids

    if cells < 1:
        raise ValueError(f"cells is {cells}: give a number from 1")
    name = _variable(grid, variable)
    data = grid[name]
    units = _grids._attr(data, "units")
    cap = MapCap(cells=MOST_CELLS, bytes=MOST_BYTES)
    found = _grids.axes(grid)
    why = _not_lat_lon(grid, data, found)
    placed = None
    if why is not None:
        try:
            placed = _placed(grid, data)
        except ValueError as exc:
            return MapPreview(layer="grid", name=name, units=units, how="no preview", cap=cap,
                              unavailable=f"No map preview: {why}, and {exc}; the data is never reprojected to "
                                          "make one.")
    if data.dtype.kind not in "iufb":
        return MapPreview(layer="grid", name=name, units=units, cap=cap, how="no preview",
                          unavailable=f"No map preview: variable {name!r} holds {data.dtype}, not numbers.")
    empty = _empty(data)
    if empty is not None:
        return MapPreview(layer="grid", name=name, units=units, cap=cap, how="no preview",
                          unavailable=f"No map preview: {empty}.")
    is_difference = _says_difference(name, dict(data.attrs)) if difference is None else difference
    if placed is not None:
        said, bounds, low, high, layer = _resampled(grid, data, name, placed, found, at, cells)
        return MapPreview(layer="grid", name=name, units=units, how="; ".join(said), cap=cap, bounds=bounds,
                          range=None if low is None or high is None else [low, high],
                          scale=scale_for(low, high, is_difference), grid=layer)
    lat, lon = found["latitude"], found["longitude"]
    fixed = _fixed(grid, data, at, (lat, lon))
    time = found.get("time")
    sliced = data.isel(fixed).transpose(lat, lon)

    latitudes = np.asarray(grid[lat].values, dtype="float64")
    longitudes = _longitude(grid[lon].values)
    shifted = bool((np.asarray(grid[lon].values, dtype="float64") > 180.0).any())
    lat_order = np.argsort(-latitudes, kind="stable")  # north to south
    lon_order = np.argsort(longitudes, kind="stable")  # west to east
    if not (np.array_equal(lat_order, np.arange(len(latitudes)))):
        sliced = sliced.isel({lat: lat_order})
    if not (np.array_equal(lon_order, np.arange(len(longitudes)))):
        sliced = sliced.isel({lon: lon_order})
    latitudes, longitudes = latitudes[lat_order], longitudes[lon_order]
    n_rows, n_cols = len(latitudes), len(longitudes)

    side = min(cells, MOST_CELLS)
    by = (max(1, math.ceil(n_rows / side)), max(1, math.ceil(n_cols / side)))
    values, low, high = _coarsened(sliced, lat, by)
    shown = [[_number(v) for v in row] for row in values.tolist()]
    over_bytes = False
    while _size(shown) > MOST_BYTES and (by[0] < n_rows or by[1] < n_cols):
        over_bytes = True
        factor = math.sqrt(_size(shown) / MOST_BYTES) * 1.1
        by = (min(n_rows, max(by[0] + 1, math.ceil(by[0] * factor))),
              min(n_cols, max(by[1] + 1, math.ceil(by[1] * factor))))
        values, low, high = _coarsened(sliced, lat, by)
        shown = [[_number(v) for v in row] for row in values.tolist()]

    coarsened = by != (1, 1)
    said = [f"a preview of {name}, not for measuring"]
    said.append(f"coarsened from {n_rows} × {n_cols} cells to {len(shown)} × {len(shown[0]) if shown else 0}: "
                f"each value is the mean of up to {by[0]} × {by[1]} cells (latitude × longitude)"
                if coarsened else f"every cell ({n_rows} × {n_cols})")
    if cells > MOST_CELLS:
        said.append(f"{cells} values a side were asked for and the cap is {MOST_CELLS}")
    if over_bytes:
        said.append(f"coarsened further to keep its values under {MOST_BYTES} bytes")
    if shifted:
        said.append("longitudes stored from 0 to 360 are given from −180 to 180")
    said.append("the range is over every cell of the slice")
    south_edge, north_edge = _edges(latitudes[::-1])
    west_edge, east_edge = _edges(longitudes)
    from latris.operations import _grid_identity as identity

    return MapPreview(
        layer="grid", name=name, units=units, how="; ".join(said), cap=cap,
        bounds=MapBounds(west=max(-180.0, west_edge), south=max(-90.0, south_edge), east=min(180.0, east_edge),
                         north=min(90.0, north_edge)),
        range=None if low is None or high is None else [low, high], scale=scale_for(low, high, is_difference),
        grid=GridLayer(
            variable=name, latitude=lat, longitude=lon,
            at={d: identity.label(grid, d, i) for d, i in fixed.items() if d != time},
            time=_times(grid, time, fixed[time]) if time in fixed else None,
            latitudes=_centres(latitudes, by[0]), longitudes=_centres(longitudes, by[1]), values=shown,
            stored=[n_rows, n_cols], shown=[len(shown), len(shown[0]) if shown else 0], coarsened_by=list(by),
        ),
    )


def grid_series(
    grid: Any, *, latitude: float, longitude: float, variable: str | None = None, at: dict[str, str] | None = None,
) -> MapCellSeries:
    """The values over time of *variable* of *grid* (default: its first by name that isn't a coordinate
    system) at the cell nearest *latitude* and *longitude* (either from −180 to 180 or 0 to 360), every
    other dimension fixed where *at* says or at the first. A grid not in latitude and longitude that a
    preview resamples (``_placed``) gives the series of the cell nearest there in its own coordinates.
    ``ValueError`` when where its cells lie can't be worked out, it has no time, or it has no cells to
    choose from (no time steps gives an empty series)."""
    import numpy as np

    from latris.operations import _grid_identity as identity
    from latris.operations import _grids

    name = _variable(grid, variable)
    data = grid[name]
    found = _grids.axes(grid)
    why = _not_lat_lon(grid, data, found)
    placed = None
    if why is not None:
        try:
            placed = _placed(grid, data)
        except ValueError as exc:
            raise ValueError(f"No series by latitude and longitude: {why}, and {exc}") from None
    if data.dtype.kind not in "iufb":
        raise ValueError(f"variable {name!r} holds {data.dtype}, not numbers")
    time = found.get("time")
    if time is None or time not in data.dims:
        raise ValueError(f"variable {name!r} has no time dimension, so it has no series over time")
    empty = _empty(data, besides=(time,))
    if empty is not None:
        raise ValueError(f"No series by latitude and longitude: {empty}")
    if not -90.0 <= latitude <= 90.0:
        raise ValueError(f"latitude is {latitude}: give one from -90 to 90")
    wanted = float(_longitude([longitude])[0]) if longitude <= 360.0 else longitude
    if not -180.0 <= wanted <= 180.0:
        raise ValueError(f"longitude is {longitude}: give one from -180 to 180, or 0 to 360")
    if placed is None:
        lat, lon = found["latitude"], found["longitude"]
        latitudes = np.asarray(grid[lat].values, dtype="float64")
        longitudes = _longitude(grid[lon].values)
        i = int(np.nanargmin(np.abs(latitudes - latitude)))
        turn = np.abs(longitudes - wanted)
        j = int(np.nanargmin(np.minimum(turn, 360.0 - turn)))
        cell_lat, cell_lon = float(latitudes[i]), float(longitudes[j])
    else:
        lat, lon = placed.rows, placed.cols
        i, j, cell_lat, cell_lon = _cell(grid, placed, latitude, wanted)
    fixed = _fixed(grid, data, at, (lat, lon, time))
    values = np.asarray(data.isel({**fixed, lat: i, lon: j}).values, dtype="float64")
    every = max(1, math.ceil(values.size / POINTS))
    places = list(range(0, values.size, every))
    how = (f"every value along {time} ({values.size})" if every == 1
           else f"thinned: every {every}th of {values.size} values along {time}")
    return MapCellSeries(
        variable=name, units=_grids._attr(data, "units"), latitude=latitude, longitude=longitude,
        cell_latitude=cell_lat, cell_longitude=cell_lon,
        at={d: identity.label(grid, d, k) for d, k in fixed.items()}, along=time,
        points=[identity.label(grid, time, k) for k in places],
        values=[_number(v) for v in values[places].tolist()], thinned=every > 1, how=how,
    )


def _cell(grid: Any, placed: _Placed, latitude: float, longitude: float) -> tuple[int, int, float, float]:
    """The place (row, column) of the cell of a grid not in latitude and longitude nearest *latitude* and
    *longitude*, and where that cell lies."""
    import numpy as np

    if placed.inverse is not None:
        x, y = (float(np.asarray(v, dtype="float64").ravel()[0]) for v in placed.inverse([longitude], [latitude]))
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f"latitude {latitude}, longitude {longitude} has no place in the grid's coordinate system")
        xs = np.asarray(grid[placed.cols].values, dtype="float64")
        ys = np.asarray(grid[placed.rows].values, dtype="float64")
        apart = np.abs(xs - x)
        if placed.periodic:
            apart = np.minimum(np.mod(apart, 360.0), 360.0 - np.mod(apart, 360.0))
        i, j = int(np.nanargmin(np.abs(ys - y))), int(np.nanargmin(apart))
        lon, lat = placed.forward([xs[j]], [ys[i]])
        return i, j, float(np.asarray(lat).ravel()[0]), float(_longitude(np.asarray(lon).ravel())[0])
    assert placed.latitudes is not None and placed.longitudes is not None
    lats = np.radians(np.asarray(grid[placed.latitudes].transpose(placed.rows, placed.cols).values, dtype="float64"))
    lons = np.radians(np.asarray(grid[placed.longitudes].transpose(placed.rows, placed.cols).values, dtype="float64"))
    there, here = math.radians(latitude), math.radians(longitude)
    apart = (np.sin((lats - there) / 2) ** 2
             + np.cos(lats) * math.cos(there) * np.sin((lons - here) / 2) ** 2)  # haversine, up to a constant
    row, col = (int(k) for k in np.unravel_index(int(np.nanargmin(apart)), apart.shape))
    return row, col, float(np.degrees(lats[row, col])), float(_longitude([np.degrees(lons[row, col])])[0])


# ── Shapes ─────────────────────────────────────────────────────────────────────────────────────────────


def _geographic(shapes: Any) -> tuple[str | None, str | None, bool]:
    """The layer's coordinate system by name, why it gives no preview (None when it can), and whether it is
    to be reprojected into latitude and longitude to be drawn (a system that isn't geographic)."""
    crs = shapes.crs
    if crs is None:
        return None, ("the layer doesn't say its coordinate system, so where it lies isn't known: no map "
                      "preview, and the data is never reprojected to make one"), False
    named = crs.to_string()
    return named, None, not crs.is_geographic


def _in_lat_lon(geometries: Any, system: str | None) -> Any:
    """*geometries* (a ``GeoSeries``) reprojected into latitude and longitude, to be drawn; or why they can't be."""
    try:
        return geometries.to_crs("EPSG:4326")
    except (RuntimeError, ValueError) as exc:  # pyproj's errors (ProjError, CRSError) are RuntimeErrors
        return (f"the layer is in {system}, which can't be reprojected into latitude and longitude for display "
                f"({exc})")


def _reprojected_said(system: str | None, reproject: bool) -> list[str]:
    return ([f"reprojected for display only, from {system} into latitude and longitude (EPSG:4326); the data "
             "itself is not reprojected"] if reproject else [])


def _wrapped_said(moved: int, split: int) -> list[str]:
    said = []
    if moved:
        said.append(f"{moved} {'feature' if moved == 1 else 'features'} lying east of 180° given from −180 to 180")
    if split:
        said.append(f"{split} {'feature' if split == 1 else 'features'} across the antimeridian split there, "
                    "each part drawn on its own side")
    return said


def _wrapped(geometries: Any) -> tuple[Any, int, int]:
    """Geometries with longitudes from −180 to 180, and how many were moved and how many split. One lying
    wholly east of 180 is moved a turn west. One across the antimeridian, stored either running past 180
    or jumping from near 180 to near −180, is cut there and its eastern part moved a turn west, so it draws
    as two parts that meet at the edge of the map rather than one stretched across the whole of it. A
    geometry that spans more than half the globe either way (one round a pole) is left as it is."""
    import numpy as np
    import shapely

    out = np.array(geometries, dtype=object)
    moved = split = 0
    west_turn = np.array([360.0, 0.0])
    for place, geometry in enumerate(out):
        if geometry is None or shapely.is_empty(geometry):
            continue
        west, _, east, _ = shapely.bounds(geometry).tolist()
        if west > 180.0:
            out[place], moved = shapely.transform(geometry, lambda xy: xy - west_turn), moved + 1
            continue
        if geometry.geom_type in ("Point", "MultiPoint"):
            continue
        whole = geometry
        if east <= 180.0 and east - west > 180.0:  # jumps across: unwrap the western longitudes
            unwrapped = shapely.transform(geometry, lambda xy: np.where(xy[:, :1] < 0.0, xy + west_turn, xy))
            u_west, _, u_east, _ = shapely.bounds(unwrapped).tolist()
            if u_east - u_west >= 180.0:
                continue
            whole, west, east = unwrapped, u_west, u_east
        if not west < 180.0 < east:
            continue
        near = shapely.intersection(whole, shapely.box(west - 1.0, -91.0, 180.0, 91.0))
        far = shapely.transform(shapely.intersection(whole, shapely.box(180.0, -91.0, east + 1.0, 91.0)),
                                lambda xy: xy - west_turn)
        out[place], split = shapely.union(near, far), split + 1
    return out, moved, split


def _value_column(shapes: Any, value: str | None) -> tuple[list[float | None] | None, float | None, float | None]:
    import numpy as np
    import pandas as pd

    if value is None:
        return None, None, None
    if value not in shapes.columns or value == shapes.geometry.name:
        names = [str(c) for c in shapes.columns if c != shapes.geometry.name]
        raise ValueError(f"the shapes have no column {value!r} (they have: {', '.join(names) or 'none'})")
    column = shapes[value]
    if not (pd.api.types.is_numeric_dtype(column) and not pd.api.types.is_bool_dtype(column)):
        raise ValueError(f"column {value!r} holds {column.dtype}, not numbers, so it can't colour the features")
    numbers = np.asarray(column, dtype="float64")
    finite = numbers[np.isfinite(numbers)]
    return ([_number(v) for v in numbers.tolist()], float(finite.min()) if finite.size else None,
            float(finite.max()) if finite.size else None)


def _bounds(geometries: Any) -> MapBounds | None:
    """The box round every geometry that has coordinates, or None when none has."""
    import numpy as np
    import shapely

    present = [g for g in geometries if g is not None and not shapely.is_empty(g)]
    if not present:
        return None
    west, south, east, north = shapely.total_bounds(np.asarray(present, dtype=object)).tolist()
    return MapBounds(west=west, south=south, east=east, north=north)


def _geometry(text: str | None) -> GeoJSONGeometry | GeoJSONCollection | None:
    """A geometry as GeoJSON writes it, a collection's members (those of a collection inside it among them)
    flattened into one list."""
    if text is None:
        return None
    geometry = json.loads(text)
    if geometry["type"] != "GeometryCollection":
        return GeoJSONGeometry(type=geometry["type"], coordinates=geometry["coordinates"])

    def members(collection: dict[str, Any]) -> list[GeoJSONGeometry]:
        out: list[GeoJSONGeometry] = []
        for part in collection.get("geometries", []):
            out.extend(members(part) if part["type"] == "GeometryCollection"
                       else [GeoJSONGeometry(type=part["type"], coordinates=part["coordinates"])])
        return out

    return GeoJSONCollection(geometries=members(geometry))


def _features(stored: Any, properties: list[dict[str, Cell]], tolerance: float | None,
              count: int) -> tuple[list[MapFeature], int]:
    """The first *count* features, simplified to within *tolerance* (None: as stored), and their points."""
    import shapely

    if count == 0:
        return [], 0
    simpler = stored[:count] if tolerance is None else shapely.simplify(stored[:count], tolerance,
                                                                       preserve_topology=True)
    made = [MapFeature(id=row, geometry=_geometry(text), properties=properties[row])
            for row, text in enumerate(shapely.to_geojson(simpler).tolist())]
    return made, int(shapely.get_num_coordinates(simpler).sum())


def _fitted(stored: Any, properties: list[dict[str, Cell]], tolerance: float | None,
            wanted: int) -> tuple[list[MapFeature], int, float | None, int, bool]:
    """The features under the byte cap: simplified further (the tolerance four times larger, up to six times),
    then the last ones left out. The features, their points, the tolerance, how many, and whether the cap
    made it coarser than asked."""
    count, further = wanted, 0
    made, points = _features(stored, properties, tolerance, count)
    while count and _size([f.model_dump(mode="json") for f in made]) > MOST_BYTES:
        if tolerance is not None and further < 6:
            tolerance, further = tolerance * 4, further + 1
        else:
            count = count // 2
        made, points = _features(stored, properties, tolerance, count)
    return made, points, tolerance, count, bool(further) or count < wanted


def shapes_preview(
    shapes: Any, *, value: str | None = None, features: int = FEATURES, difference: bool | None = None,
    name: str | None = None,
) -> MapPreview:
    """A map preview of *shapes* (a ``GeoDataFrame``): its first *features* features, simplified, as GeoJSON
    with their attributes, in latitude and longitude. *value* names a numeric column to colour them by: its
    values come with the range and a suggested scale (diverging around zero when *difference*, or when None
    and the column's name says it is a difference). Past ``MOST_FEATURES``, or past ``MOST_BYTES`` of JSON,
    the outlines are simplified further, and then the last features left out, and ``how`` says so. *name*
    is what to call the layer when there is no *value*."""
    import numpy as np
    import shapely

    from latris.operations import _shapes_identity as identity
    from latris.operations import step_view

    if features < 1:
        raise ValueError(f"features is {features}: give a number from 1")
    called = value or name or "shapes"
    cap = MapCap(features=MOST_FEATURES, bytes=MOST_BYTES)
    values, low, high = _value_column(shapes, value)
    system, why, reproject = _geographic(shapes)
    if why is not None:
        return MapPreview(layer="shapes", name=called, unavailable=f"No map preview: {why}.", how="no preview",
                          cap=cap)
    total = len(shapes)
    wanted = min(features, MOST_FEATURES, total)
    drawn = _in_lat_lon(shapes.geometry.iloc[:wanted], system) if reproject else shapes.geometry.iloc[:wanted]
    if isinstance(drawn, str):
        return MapPreview(layer="shapes", name=called, how="no preview", cap=cap,
                          unavailable=f"No map preview: {drawn}.")
    stored, moved, split = _wrapped(np.asarray(drawn.values))
    properties = step_view._rows(step_view._plain(identity.attributes(shapes).head(wanted)))
    bounds = _bounds(stored)
    longer = 0.0 if bounds is None else max(bounds.east - bounds.west, bounds.north - bounds.south)
    made, points, tolerance, count, capped = _fitted(stored, properties, longer / FINENESS if longer > 0 else None,
                                                     wanted)
    points_stored = int(shapely.get_num_coordinates(stored[:count]).sum()) if count else 0
    if points >= points_stored:
        tolerance = None  # nothing was left out
    said = [f"a preview of {called}, not for measuring",
            f"every feature ({total})" if count == total
            else f"the first {count} of {total} features, in the layer's order",
            "outlines as they are stored" if tolerance is None
            else f"simplified: {points} points, each outline within {tolerance:.6g} degrees of where it is stored"]
    if features > MOST_FEATURES and total > MOST_FEATURES:
        said.append(f"{features} features were asked for and the cap is {MOST_FEATURES}")
    if capped:
        said.append(f"simplified further to keep it under {MOST_BYTES} bytes"
                    + (", leaving the last features out" if count < wanted else ""))
    said[1:1] = _reprojected_said(system, reproject)
    said.extend(_wrapped_said(moved, split))
    if value is not None:
        said.append(f"the range of {value} is over every feature")
    is_difference = bool(value) and (_says_difference(value or "", {}) if difference is None else difference)
    return MapPreview(
        layer="shapes", name=called, how="; ".join(said), cap=cap, bounds=bounds,
        range=None if low is None or high is None else [low, high],
        scale=scale_for(low, high, is_difference) if value else None,
        shapes=ShapesLayerPreview(
            coordinate_system=system or "", shown=count, of=total, complete=count == total, tolerance=tolerance,
            points=points, points_stored=points_stored, value=value,
            values=values[:count] if values is not None else None, geojson=MapFeatures(features=made),
        ),
    )


# ── A step's output ────────────────────────────────────────────────────────────────────────────────────


def _newest(runs: list[StepRun], recipe: Recipe, step: Step) -> tuple[StepRun | None, str | None, str | None]:
    """The newest successful run of *step*, the error of a failed run after it, and why it has nothing
    stored to draw (None when it has). ``ValueError`` for a step that never ran or made a table."""
    from latris.operations import data_kinds

    own = [r for r in runs if r.step_id == step.id]
    done = [r for r in own if r.succeeded]
    if not done:
        raise ValueError(
            f"step {step.name!r} of recipe {recipe.name!r} has no run to draw"
            + (f" (its last run failed: {own[-1].error})" if own else "")
            + f": run the recipe first (latris data run {recipe.name})")
    newest = done[-1]
    later = own[own.index(newest) + 1:]
    failed = (later[-1].error or "it failed") if later and not later[-1].succeeded else None
    made = data_kinds.of_record(newest)
    if newest.output_type not in ("grid", "shapes"):
        raise ValueError(f"step {step.name!r} of recipe {recipe.name!r} makes {made.said}, which has no map: "
                         f"latris {made.view} {recipe.name} {step.name}")
    if newest.lazy or not newest.stored_as:
        return newest, failed, (
            f"step {step.name!r} returned a lazy {newest.output_type} that was never computed, so nothing is "
            "stored to draw, and a preview never runs a step's code. Mark it keep "
            f"(latris data step set {recipe.name} {step.name} --keep) or make it an output, and run the recipe "
            "first")
    return newest, failed, None


def _found(recipe: str, step: str, root: Path | None) -> tuple[Path, Recipe, Step, list[StepRun]]:
    from latris.operations import recipes, step_view
    from latris.repo.project import require_project

    paths = require_project(root)
    found = recipes.get_recipe(recipe, paths.root)
    return paths.root, found, step_view._step(found, step), recipes.list_runs(root=paths.root)


def _missing(stored_as: str, exc: Exception, what: str = "the step's output",
             again: str = "run the recipe again") -> str:
    from latris.repo import store

    if isinstance(exc, store.MissingObjectError):
        return (f"the data store doesn't hold {what} ({stored_as}): it was stored on another machine, "
                "or removed to keep the store under its limit (latris data pull fetches what the project's "
                "remote holds)")
    return f"{what} can't be read ({exc}): {again}"


def step_map(
    recipe: str, step: str, *, variable: str | None = None, at: dict[str, str] | None = None, cells: int = CELLS,
    value: str | None = None, features: int = FEATURES, root: Path | None = None,
) -> StepMap:
    """The map preview of what *step* of *recipe* made in its newest successful run: a grid's slice
    (``grid_preview``: *variable*, *at*, *cells*) or shapes (``shapes_preview``: *value*, *features*). A
    lazy output never computed, or one not in this machine's store, gives no preview and says what to do.
    ``NotFoundError`` for a recipe or step that isn't there; ``ValueError`` for a step that never ran, made
    a table, or a name that isn't its output's. Reads the run's record and the stored data; runs no step."""
    from latris.operations import _grids, _shapes
    from latris.repo import store

    root_path, found, wanted, runs = _found(recipe, step, root)
    run, failed, why = _newest(runs, found, wanted)
    assert run is not None
    kind: LayerKind = "grid" if run.output_type == "grid" else "shapes"
    head = {"recipe": found.name, "step": wanted.name, "step_id": wanted.id, "run_id": run.id,
            "ran_at": run.started_at, "failed_since": failed}
    cap = MapCap(cells=MOST_CELLS, bytes=MOST_BYTES) if kind == "grid" else MapCap(features=MOST_FEATURES,
                                                                                   bytes=MOST_BYTES)

    def none(said: str) -> StepMap:
        return StepMap(**head, preview=MapPreview(layer=kind, name=variable or value or wanted.name, cap=cap,
                                                  how="no preview", unavailable=f"No map preview: {said}."))

    if why is not None:
        return none(why)
    stored_as = run.stored_as or ""
    if kind == "grid":
        _grids.require_grid_libraries()
        try:
            with _grids.from_store(root_path, stored_as) as (grid, _):
                return StepMap(**head, preview=grid_preview(grid, variable=variable, at=at, cells=cells))
        except (store.StoreError, OSError) as exc:
            return none(_missing(stored_as, exc))
    _shapes.require_shapes_libraries()
    try:
        shapes = _shapes.from_store(root_path, stored_as)
    except (store.StoreError, OSError) as exc:
        return none(_missing(stored_as, exc))
    return StepMap(**head, preview=shapes_preview(shapes, value=value, features=features, name=wanted.name))


def step_series(
    recipe: str, step: str, *, latitude: float, longitude: float, variable: str | None = None,
    at: dict[str, str] | None = None, root: Path | None = None,
) -> StepMapSeries:
    """The series over time of the grid cell nearest *latitude* and *longitude*, from the grid *step* of
    *recipe* made in its newest successful run (``grid_series``). ``ValueError`` for a step whose output
    isn't a stored grid, saying what to do. Reads the run's record and the stored grid; runs no step."""
    from latris.operations import _grids
    from latris.repo import store

    root_path, found, wanted, runs = _found(recipe, step, root)
    run, _, why = _newest(runs, found, wanted)
    assert run is not None
    if run.output_type != "grid":
        raise ValueError(f"step {wanted.name!r} of recipe {found.name!r} makes shapes, not a grid: a series over "
                         "time is a grid cell's")
    if why is not None:
        raise ValueError(why)
    _grids.require_grid_libraries()
    stored_as = run.stored_as or ""
    try:
        with _grids.from_store(root_path, stored_as) as (grid, _):
            series = grid_series(grid, latitude=latitude, longitude=longitude, variable=variable, at=at)
    except (store.StoreError, OSError) as exc:
        raise ValueError(_missing(stored_as, exc)) from None
    return StepMapSeries(recipe=found.name, step=wanted.name, step_id=wanted.id, run_id=run.id,
                         ran_at=run.started_at, series=series)


# ── A registered dataset ───────────────────────────────────────────────────────────────────────────────


def _dataset(dataset: str, root: Path | None) -> tuple[Path, Dataset]:
    """The project and the registered grid or shapes dataset *dataset* names. ``ValueError`` for a table,
    saying which command shows it."""
    from latris.operations import datasets
    from latris.repo.project import require_project
    from latris.schema.datasets import KIND_SAID

    paths = require_project(root)
    found = datasets.get_dataset(dataset, paths.root)
    if found.kind not in ("grid", "shapes"):
        raise ValueError(f"dataset {found.name!r} is {KIND_SAID[found.kind]}, which has no map: "
                         f"latris data show {found.name}")
    return paths.root, found


def _dataset_missing(found: Dataset, exc: Exception) -> str:
    return _missing(found.fingerprint, exc, f"the bytes of dataset {found.name!r}",
                    f"register the file again (latris data add <file> --name {found.name})")


def dataset_map(
    dataset: str, *, variable: str | None = None, at: dict[str, str] | None = None, cells: int = CELLS,
    value: str | None = None, features: int = FEATURES, root: Path | None = None,
) -> DatasetMap:
    """The map preview of a registered grid or shapes dataset, as ``step_map`` gives a step's: a grid's slice
    (``grid_preview``: *variable*, *at*, *cells*) or shapes (``shapes_preview``: *value*, *features*), read
    as a step is handed them. A dataset whose bytes aren't in this machine's store gives no preview and says
    what to do. ``ValueError`` for a dataset that isn't registered, a table, or a name that isn't the
    dataset's. Reads the registration and the stored bytes; runs nothing."""
    from latris.operations import _grids, _shapes
    from latris.repo import store

    root_path, found = _dataset(dataset, root)
    kind: LayerKind = "grid" if found.kind == "grid" else "shapes"
    head = {"dataset": found.name, "dataset_id": found.id, "fingerprint": found.fingerprint}
    cap = MapCap(cells=MOST_CELLS, bytes=MOST_BYTES) if kind == "grid" else MapCap(features=MOST_FEATURES,
                                                                                   bytes=MOST_BYTES)

    def none(exc: Exception) -> DatasetMap:
        said = _dataset_missing(found, exc)
        return DatasetMap(**head, preview=MapPreview(layer=kind, name=variable or value or found.name, cap=cap,
                                                     how="no preview", unavailable=f"No map preview: {said}."))

    if kind == "grid":
        _grids.require_grid_libraries()
        try:
            with _grids.from_store(root_path, found.fingerprint, fmt=found.format) as (grid, _):
                return DatasetMap(**head, preview=grid_preview(grid, variable=variable, at=at, cells=cells))
        except (store.StoreError, OSError) as exc:
            return none(exc)
    _shapes.require_shapes_libraries()
    try:
        store.verify(root_path, found.fingerprint)
        shapes, _ = _shapes.read_file(store.path(root_path, found.fingerprint), found.format)
    except (store.StoreError, OSError) as exc:
        return none(exc)
    return DatasetMap(**head, preview=shapes_preview(shapes, value=value, features=features, name=found.name))


def dataset_series(
    dataset: str, *, latitude: float, longitude: float, variable: str | None = None,
    at: dict[str, str] | None = None, root: Path | None = None,
) -> DatasetMapSeries:
    """The series over time of the grid cell nearest *latitude* and *longitude*, from a registered grid
    dataset (``grid_series``), as ``step_series`` gives a step's. ``ValueError`` for a dataset that isn't a
    grid, or whose bytes aren't in this machine's store, saying what to do. Runs nothing."""
    from latris.operations import _grids
    from latris.repo import store

    root_path, found = _dataset(dataset, root)
    if found.kind != "grid":
        raise ValueError(f"dataset {found.name!r} is shapes, not a grid: a series over time is a grid cell's")
    _grids.require_grid_libraries()
    try:
        with _grids.from_store(root_path, found.fingerprint, fmt=found.format) as (grid, _):
            series = grid_series(grid, latitude=latitude, longitude=longitude, variable=variable, at=at)
    except (store.StoreError, OSError) as exc:
        raise ValueError(_dataset_missing(found, exc)) from None
    return DatasetMapSeries(dataset=found.name, dataset_id=found.id, fingerprint=found.fingerprint, series=series)
