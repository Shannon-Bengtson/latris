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

**Latitude and longitude only.** A preview is given in latitude and longitude, longitudes from −180 to 180
(a grid stored from 0 to 360 comes out shifted). A grid or shapes in another coordinate system, or a grid
whose coordinates are two-dimensional, gives no preview yet and says why (``MapPreview.unavailable``); the
data itself is never reprojected. An empty grid (no values along one of its dimensions) gives none either.

**A stated cap.** A grid preview has at most ``MOST_CELLS`` values along a side, shapes at most
``MOST_FEATURES`` features, and either at most ``MOST_BYTES`` of JSON. A larger request is coarsened or
simplified further, never refused, and ``how`` says so.

**Nothing runs.** A preview is made only from stored data: a step's output that wasn't kept (a lazy grid
never computed) or isn't in this machine's store gives no preview and says what to do. Nothing here imports
a step's file, so a server can give one.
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
    west to east (each the middle of its block when coarsened); a missing value is None. ``stored`` is
    the slice's size in cells (rows, columns) and ``shown`` the preview's; ``coarsened_by`` how many stored
    cells each value is the mean of along each side. ``at`` is where every other dimension is fixed, and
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
    is the layer's own, which is geographic. ``values`` has one per feature shown, from the column ``value``,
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
    """Why *variable* of *grid* gives no preview in latitude and longitude, or None when it can."""
    from latris.operations import _grids

    lat, lon = found.get("latitude"), found.get("longitude")
    if lat in variable.dims and lon in variable.dims:
        return None
    two_d = [str(n) for n, c in grid.coords.items() if c.ndim >= 2 and _grids.axis_of(c) in ("latitude", "longitude")]
    if two_d:
        return (f"its latitude and longitude ({', '.join(sorted(two_d))}) are two-dimensional coordinates, not "
                "dimensions of their own: a preview of such a grid isn't made yet, and the data is never "
                "reprojected to make one")
    mapping = variable.attrs.get("grid_mapping") or variable.encoding.get("grid_mapping")
    if mapping is not None:
        named = grid[mapping].attrs.get("grid_mapping_name", mapping) if mapping in grid.variables else mapping
        return (f"it is in another coordinate system ({named}), not latitude and longitude: a preview of such a "
                "grid isn't made yet, and the data is never reprojected to make one")
    if lat in variable.dims or lon in variable.dims:
        return "it lies along only one of latitude and longitude, so there is no slice across both to draw"
    return ("no dimensions of its were recognised as latitude and longitude (by their units or standard_name), "
            "so where it lies isn't known: a grid in another coordinate system gives no preview yet, and the "
            "data is never reprojected to make one")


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
    names = sorted(str(n) for n in grid.data_vars)
    if not names:
        raise ValueError("the grid has no variables")
    if variable is None:
        return names[0]
    if variable not in names:
        raise ValueError(f"the grid has no variable {variable!r} (it has: {', '.join(names)})")
    return variable


def grid_preview(
    grid: Any, *, variable: str | None = None, at: dict[str, str] | None = None, cells: int = CELLS,
    difference: bool | None = None,
) -> MapPreview:
    """A map preview of one slice of *variable* of *grid* (default: its first by name) across latitude and
    longitude, every other dimension fixed at the place *at* names (``{"time": "2001-01-02"}``, the nearest
    coordinate value) or the first. *cells* is the most values along a side; past ``MOST_CELLS``, or past
    ``MOST_BYTES`` of values, it is coarsened further and says so. *difference* says the values are a
    difference, so the scale suggested is diverging around zero; None tells it from the variable's name,
    ``long_name`` or ``standard_name`` (an anomaly, a difference, a change). Reads the slice a slab at a
    time, never the whole grid. A variable with no values along one of its dimensions gives no preview and
    says so. ``ValueError`` for a variable or a place that isn't the grid's."""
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
    if why is not None:
        return MapPreview(layer="grid", name=name, units=units, unavailable=f"No map preview: {why}.",
                          how="no preview", cap=cap)
    if data.dtype.kind not in "iufb":
        return MapPreview(layer="grid", name=name, units=units, cap=cap, how="no preview",
                          unavailable=f"No map preview: variable {name!r} holds {data.dtype}, not numbers.")
    lat, lon = found["latitude"], found["longitude"]
    empty = _empty(data)
    if empty is not None:
        return MapPreview(layer="grid", name=name, units=units, cap=cap, how="no preview",
                          unavailable=f"No map preview: {empty}.")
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
    is_difference = _says_difference(name, dict(data.attrs)) if difference is None else difference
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
    """The values over time of *variable* of *grid* (default: its first by name) at the cell nearest
    *latitude* and *longitude* (either from −180 to 180 or 0 to 360), every other dimension fixed where *at*
    says or at the first. ``ValueError`` when the grid isn't in latitude and longitude, has no time, or has
    no cells to choose from (no time steps gives an empty series)."""
    import numpy as np

    from latris.operations import _grid_identity as identity
    from latris.operations import _grids

    name = _variable(grid, variable)
    data = grid[name]
    found = _grids.axes(grid)
    why = _not_lat_lon(grid, data, found)
    if why is not None:
        raise ValueError(f"No series by latitude and longitude: {why}")
    if data.dtype.kind not in "iufb":
        raise ValueError(f"variable {name!r} holds {data.dtype}, not numbers")
    lat, lon, time = found["latitude"], found["longitude"], found.get("time")
    if time is None or time not in data.dims:
        raise ValueError(f"variable {name!r} has no time dimension, so it has no series over time")
    empty = _empty(data, besides=(time,))
    if empty is not None:
        raise ValueError(f"No series by latitude and longitude: {empty}")
    if not -90.0 <= latitude <= 90.0:
        raise ValueError(f"latitude is {latitude}: give one from -90 to 90")
    latitudes = np.asarray(grid[lat].values, dtype="float64")
    longitudes = _longitude(grid[lon].values)
    wanted = float(_longitude([longitude])[0]) if longitude <= 360.0 else longitude
    if not -180.0 <= wanted <= 180.0:
        raise ValueError(f"longitude is {longitude}: give one from -180 to 180, or 0 to 360")
    i = int(np.nanargmin(np.abs(latitudes - latitude)))
    turn = np.abs(longitudes - wanted)
    j = int(np.nanargmin(np.minimum(turn, 360.0 - turn)))
    fixed = _fixed(grid, data, at, (lat, lon, time))
    values = np.asarray(data.isel({**fixed, lat: i, lon: j}).values, dtype="float64")
    every = max(1, math.ceil(values.size / POINTS))
    places = list(range(0, values.size, every))
    how = (f"every value along {time} ({values.size})" if every == 1
           else f"thinned: every {every}th of {values.size} values along {time}")
    return MapCellSeries(
        variable=name, units=_grids._attr(data, "units"), latitude=latitude, longitude=longitude,
        cell_latitude=float(latitudes[i]), cell_longitude=float(longitudes[j]),
        at={d: identity.label(grid, d, k) for d, k in fixed.items()}, along=time,
        points=[identity.label(grid, time, k) for k in places],
        values=[_number(v) for v in values[places].tolist()], thinned=every > 1, how=how,
    )


# ── Shapes ─────────────────────────────────────────────────────────────────────────────────────────────


def _geographic(shapes: Any) -> tuple[str | None, str | None]:
    """The layer's coordinate system by name, and why it gives no preview (None when it is geographic)."""
    crs = shapes.crs
    if crs is None:
        return None, ("the layer doesn't say its coordinate system, so where it lies isn't known: no map "
                      "preview, and the data is never reprojected to make one")
    named = crs.to_string()
    if not crs.is_geographic:
        return named, (f"it is in another coordinate system ({named}), not latitude and longitude: a preview of "
                       "such a layer isn't made yet, and the data is never reprojected to make one")
    return named, None


def _shifted(geometries: Any) -> tuple[Any, int]:
    """Geometries lying wholly east of 180 moved a turn west, so their longitudes run from −180 to 180; and
    how many were moved. One across 180 is left as it is (shapes across the antimeridian come later)."""
    import numpy as np
    import shapely

    bounds = shapely.bounds(geometries)
    east = np.nan_to_num(bounds[:, 0], nan=-np.inf) > 180.0
    if not east.any():
        return geometries, 0
    moved = np.array(geometries, dtype=object)
    moved[east] = shapely.transform(moved[east], lambda xy: xy - np.array([360.0, 0.0]))
    return moved, int(east.sum())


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
    system, why = _geographic(shapes)
    if why is not None:
        return MapPreview(layer="shapes", name=called, unavailable=f"No map preview: {why}.", how="no preview",
                          cap=cap)
    total = len(shapes)
    wanted = min(features, MOST_FEATURES, total)
    stored, moved = _shifted(np.asarray(shapes.geometry.values[:wanted]))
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
    if moved:
        said.append(f"{moved} {'feature' if moved == 1 else 'features'} lying east of 180° given from −180 to 180")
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


def _missing(stored_as: str, exc: Exception) -> str:
    from latris.repo import store

    if isinstance(exc, store.MissingObjectError):
        return (f"the data store doesn't hold the step's output ({stored_as}): it was stored on another machine, "
                "or removed to keep the store under its limit (latris data pull fetches what the project's "
                "remote holds)")
    return f"the step's output can't be read ({exc}): run the recipe again"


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
