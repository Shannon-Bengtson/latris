"""Step template: the mean of a grid over each region, each cell weighted by its area inside the region."""

from __future__ import annotations

import math
import typing

import pandas as pd

TEMPLATE = "area_weighted_mean"
VERSION = 1

_Column = str

# --- shared: the same in every grid template (tests/step_templates check it) ---

# The calendars in which Latris hands a time coordinate over as dates (docs: "Gridded Data" → "Calendars").
_STANDARD = ("standard", "gregorian", "proleptic_gregorian")


def _grid(value: typing.Any, argument: str) -> None:
    """Refuse anything that isn't a grid (an xarray Dataset)."""
    if not (hasattr(value, "data_vars") and hasattr(value, "dims")):
        raise ValueError(f"Give {argument} as a grid (an xarray Dataset): got a {type(value).__name__}.")


def _times(grid: typing.Any, time: str, argument: str) -> typing.Any:
    """The time coordinate, refused unless it is dates in the standard calendar, each once."""
    if time not in grid.dims or time not in grid.coords:
        raise ValueError(f"{argument} has no time dimension {time!r} with a coordinate (its dimensions: "
                         f"{sorted(map(str, grid.dims))}). Give time: the name of its time dimension.")
    times = grid[time]
    calendar = times.encoding.get("calendar") or times.attrs.get("calendar")
    if times.dtype.kind != "M" or (calendar is not None and str(calendar).lower() not in _STANDARD):
        raise ValueError(f"{argument}'s time coordinate {time!r} isn't dates in the standard calendar (its "
                         f"calendar: {calendar or 'not given'}). This template supports the standard calendar "
                         "only: a 360_day or noleap calendar is refused, not converted.")
    if bool(times.isnull().any()):
        raise ValueError(f"{argument}'s time coordinate {time!r} has a missing date.")
    if bool(times.to_index().duplicated().any()):
        raise ValueError(f"{argument}'s time coordinate {time!r} holds a date more than once.")
    return times


def _variables(grid: typing.Any, variables: typing.Any, time: str) -> list[str]:
    """The variables to work on: those named, or every variable of numbers along time."""
    def numbers_along_time(name: str) -> bool:
        return time in grid[name].dims and grid[name].dtype.kind in "iuf"

    if variables is None:
        names = [str(n) for n in grid.data_vars if numbers_along_time(str(n))]
        if not names:
            raise ValueError(f"The grid has no variable of numbers along {time!r}. Give variables: the names of "
                             "the variables to work on.")
        return names
    if not isinstance(variables, list) or not variables or not all(isinstance(v, str) for v in variables):
        raise ValueError("Give variables as a list of the names of the grid's variables, as in [tas].")
    for name in variables:
        if name not in grid.data_vars:
            raise ValueError(f"The grid has no variable {name!r} (its variables: "
                             f"{sorted(map(str, grid.data_vars))}).")
        if not numbers_along_time(name):
            raise ValueError(f"The variable {name!r} isn't numbers along {time!r}.")
    return list(variables)


# --- end shared ---


_MISSING = ("skip", "missing")
_OUTSIDE = ("refuse", "ignore")
_SHORT = 1e-9  # a region's share outside the grid smaller than this is rounding, not outside


def _edges(grid: typing.Any, name: str, low: float | None, high: float | None) -> list[tuple[float, float]]:
    """The edges of the cells along the one-dimensional coordinate *name*, from its CF ``bounds`` variable
    when the grid has one, else halfway between neighbouring values, the two ends half a step beyond the
    last values; clipped to *low* and *high* (latitude's poles)."""
    values = [float(v) for v in grid[name].values]
    if len(values) != len(set(values)) or len(values) < 1:
        raise ValueError(f"The coordinate {name!r} must hold each value once.")
    rising = all(a < b for a, b in zip(values, values[1:], strict=False))
    if not rising and not all(a > b for a, b in zip(values, values[1:], strict=False)):
        raise ValueError(f"The coordinate {name!r} must run one way, rising or falling, to give cells edges.")
    bounds = grid[name].attrs.get("bounds")
    if bounds is not None and bounds in grid.variables:
        pairs = [[float(x) for x in row] for row in grid[bounds].values]
        if len(pairs) != len(values) or any(len(p) != 2 for p in pairs):
            raise ValueError(f"The bounds {bounds!r} of {name!r} aren't two edges for each value.")
        edges = [(min(p), max(p)) for p in pairs]
    else:
        if len(values) < 2:
            raise ValueError(f"The coordinate {name!r} has one value and no bounds variable: a cell's edges can't "
                             "be worked out from one value. Give the grid a CF bounds variable for it.")
        middles = [(a + b) / 2 for a, b in zip(values, values[1:], strict=False)]
        ends = [2 * values[0] - middles[0]] + middles + [2 * values[-1] - middles[-1]]
        edges = [(min(a, b), max(a, b)) for a, b in zip(ends, ends[1:], strict=False)]
    flat = []
    for a, b in edges:
        if low is not None:
            a, b = max(a, low), max(b, low)
        if high is not None:
            a, b = min(a, high), min(b, high)
        flat.append((a, b))
    return flat


def _sine(latitude: float) -> float:
    """The sine of a latitude in degrees: where it lies in an equal-area map."""
    return math.sin(math.radians(latitude))


def _weighted(values: typing.Any, weights: list[float], along: str, missing: str) -> typing.Any:
    """The mean of *values* along *along*, each weighted by its own of *weights*."""
    weight = values.isel({d: 0 for d in values.dims if d != along}, drop=True).copy(data=weights)
    if missing == "skip":
        return (values.fillna(0) * weight).sum(along) / (values.notnull() * weight).sum(along)
    return (values * weight).sum(along, skipna=False) / sum(weights)


def _grid_system(field: typing.Any, names: list[str], regions_crs: typing.Any) -> typing.Any:
    """The grid's coordinate system, as the regions' coordinate-system class reads it: the CF grid mapping
    its variables name. A grid that names none is refused, and so is a variable that names none while
    another does: what the file doesn't say is never guessed."""
    unnamed = [n for n in names if "grid_mapping" not in field[n].attrs]
    if unnamed and len(unnamed) < len(names):
        raise ValueError(f"The variable(s) {', '.join(unnamed)} name no grid mapping, while the others to average "
                         "do: what the file doesn't say of a variable is never guessed from another. Name its "
                         "coordinate system in each variable's grid_mapping attribute, in a step of its own, or "
                         "average only the variables that name one.")
    mappings = sorted({str(field[n].attrs["grid_mapping"]) for n in names if "grid_mapping" in field[n].attrs})
    if len(mappings) > 1:
        raise ValueError(f"The variables name {len(mappings)} grid mappings ({', '.join(mappings)}): average the "
                         "variables of one grid mapping in each step.")
    system = type(regions_crs)
    if not mappings:
        raise ValueError("The grid names no coordinate system: none of its variables names a CF grid mapping, so "
                         "its latitudes and longitudes could be on any datum, and nothing is assumed. Say the "
                         "grid's coordinate system in a step of its own, as it was made: add a variable holding "
                         "the system's CF attributes (pyproj.CRS(...).to_cf(), e.g. of EPSG:4326 for WGS 84) and "
                         "name it in each variable's grid_mapping attribute.")
    if mappings[0] not in field.variables:
        raise ValueError(f"The grid mapping {mappings[0]!r} its variables name isn't in the grid.")
    attrs = dict(field[mappings[0]].attrs)
    if attrs.get("grid_mapping_name") != "latitude_longitude":
        mapping = attrs.get("grid_mapping_name") or "unnamed"
        raise ValueError(f"The grid is in the {mapping} grid mapping: this template averages a grid in latitude and "
                         "longitude only.")
    try:
        return system.from_cf(attrs)
    except Exception as exc:  # noqa: BLE001 - whatever the coordinate-system library says of the mapping
        raise ValueError(f"The grid mapping {mappings[0]!r} doesn't say a coordinate system that can be read "
                         f"({exc}).") from None


def _labels(field: typing.Any, regions: typing.Any, key: typing.Any, names: list[str],
            axes: tuple[str, str]) -> list[typing.Any]:
    """The regions' names, once the key is a name no other column of the table has and names each once."""
    kept = [str(d) for d in field[names].dims if d not in axes] + [str(n) for n in names]
    if str(key) in kept:
        raise ValueError(f"The key {key!r} is also the name of a column of the table, the "
                         f"{'variable averaged' if str(key) in map(str, names) else 'dimension kept'} "
                         f"{key!r}: give the regions' names a column of another name (rename it in a step "
                         "of its own).")
    labels = list(regions[key])
    if any(label is None or label != label for label in labels):
        raise ValueError(f"A region has no {key!r}: every region is named.")
    if len(set(labels)) != len(labels):
        raise ValueError(f"A region is named more than once in {key!r}: each name once.")
    return labels


def _checked(field: typing.Any, regions: typing.Any, key: typing.Any, variables: typing.Any, time: typing.Any,
             latitude: typing.Any, longitude: typing.Any, missing: typing.Any, outside: typing.Any,
             ) -> tuple[list[str], list[typing.Any]]:
    """The variables to average and the regions' names, once every setting and input is as it must be."""
    if missing not in _MISSING:
        raise ValueError(f"Give missing as skip or missing: got {missing!r}.")
    if outside not in _OUTSIDE:
        raise ValueError(f"Give outside as refuse or ignore: got {outside!r}.")
    for setting, value in (("time", time), ("latitude", latitude), ("longitude", longitude)):
        if not isinstance(value, str) or not value:
            raise ValueError(f"Give {setting} as the name of the grid's {setting} dimension.")
    _grid(field, "field")
    if not (hasattr(regions, "geometry") and hasattr(regions, "crs")):
        raise ValueError(f"Give regions as shapes (a GeoDataFrame): got a {type(regions).__name__}.")
    if key is None:
        raise ValueError("Give key: the column of the regions naming each region.")
    if key not in regions.columns or key == regions.geometry.name:
        raise ValueError(f"The regions have no column {key!r} (their columns: "
                         f"{sorted(str(c) for c in regions.columns if c != regions.geometry.name)}).")
    _times(field, time, "field")
    names = _variables(field, variables, time)
    for axis in (latitude, longitude):
        if axis not in field.dims or axis not in field.coords or field[axis].ndim != 1:
            raise ValueError(f"The grid has no dimension {axis!r} with a coordinate of its own (its dimensions: "
                             f"{sorted(map(str, field.dims))}). Give latitude and longitude: their names.")
    for name in names:
        if latitude not in field[name].dims or longitude not in field[name].dims:
            raise ValueError(f"The variable {name!r} isn't on {latitude!r} and {longitude!r}.")
    labels = _labels(field, regions, key, names, (latitude, longitude))
    if regions.crs is None:
        raise ValueError("The regions name no coordinate system, and the grid is in latitude and longitude: say "
                         "the regions' coordinate system in a step of its own (set_crs), as it was made.")
    system = _grid_system(field, names, regions.crs)
    if not regions.crs.equals(system, ignore_axis_order=True):
        raise ValueError(f"The regions are in {regions.crs.to_string()} ({regions.crs.name}) and the grid in "
                         f"{system.to_string()} ({system.name}): bring one into the other's in a step of its own. "
                         "Nothing is reprojected here.")
    return names, labels


def _overlaps(label: typing.Any, shape: typing.Any, cells: list[typing.Any], tree: typing.Any, cover: typing.Any,
              outside: str) -> list[tuple[int, float]]:
    """Each cell the region overlaps, by its number, with the area of the overlap in longitude and sine of
    latitude; the region refused when it isn't a polygon or isn't wholly over the grid, as *outside* says."""
    import shapely

    def equal_area(points: typing.Any) -> typing.Any:
        out = points.copy()
        out[:, 1] = [_sine(y) for y in points[:, 1]]
        return out

    if shape is None or shape.is_empty:
        raise ValueError(f"The region {label!r} has no geometry.")
    if shape.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError(f"The region {label!r} is a {shape.geom_type}: a region is a polygon or a multipolygon.")
    region = shapely.transform(shape, equal_area)
    total = region.area
    inside = [int(i) for i in tree.query(region)]
    weights = [shapely.intersection(cells[i], region).area for i in inside]
    kept = [(i, w) for i, w in zip(inside, weights, strict=True) if w > 0]
    covered = shapely.intersection(region, cover).area
    short = 1 - covered / total if total > 0 else 1.0
    if outside == "refuse" and short > _SHORT:
        raise ValueError(f"The region {label!r} is {short:.1%} outside the grid's cells: give outside=ignore to "
                         "average it over the part over the grid, or bring the two together in a step of "
                         "its own (longitudes are compared as written, never wrapped).")
    return kept


def area_weighted_mean(
    field: typing.Any,
    regions: typing.Any,
    *,
    key: _Column | None = None,
    variables: list[str] | None = None,
    time: str = "time",
    latitude: str = "lat",
    longitude: str = "lon",
    missing: typing.Literal["skip", "missing"] = "skip",
    outside: typing.Literal["refuse", "ignore"] = "refuse",
) -> typing.Any:
    """The mean of each variable of a grid over each region, at every time, as a table: one row for each
    region and time, in the regions' order and then the grid's.

    Choices made: each cell counts by the area of the part of it inside the region, on the sphere, so a cell
    is weighted both by its area (a cell near a pole is smaller than one at the equator) and by its share
    inside the region (a cell half in counts half). The area is worked out in longitude and the sine of
    latitude, in which equal areas on the sphere are equal: a cell is exactly a rectangle there, and a
    region's edges are taken as straight between its points there too, which for an outline with points
    close together, as most are, is the same as straight in longitude and latitude. A cell's edges come from
    the grid's CF ``bounds`` variable of the coordinate when it has one, else halfway between neighbouring
    values, the outermost half a step beyond the last value, and never beyond a pole.

    A missing value is ``missing``: ``skip`` (left out, and the other cells' weights scaled up to make the
    whole, so the mean is of the cells with a value; missing only when every cell of the region is) or
    ``missing`` (any missing cell in the region makes the region's mean missing at that time). A region not
    wholly over the grid's cells is ``outside``: ``refuse`` (refused, naming it and how much is outside) or
    ``ignore`` (averaged over the part over the grid; missing when no part is). Longitudes are compared as
    written, never wrapped: regions from -180 to 180 over a grid from 0 to 360 are partly outside it. No
    regions give a table with the same columns and no rows.

    The grid must be in latitude and longitude, and say in which coordinate system: the CF grid mapping
    its variables name (a grid that names none is refused, never taken to be on WGS 84 or any other
    datum, and so is a variable to average that names none while another does; say it in a step of its
    own). The regions' coordinate system must be the same one;
    anything else is refused, never reprojected (bring one into the other's in a step of its own). Each
    region is a polygon or multipolygon with a geometry, named by its ``key``, each name once. The other
    dimensions of a variable besides latitude and longitude (time, a height) become columns. The time
    coordinate must be dates in the standard calendar, each once, as in the other grid templates: any other
    calendar is refused, not converted, and so are a missing or repeated date. Every value is
    computed here, a lazy grid included, since a table holds numbers.

    The result has the column ``key``, then a column for each of the other dimensions, then one for each
    variable averaged, each in the field's units; a ``key`` named like one of those columns is refused.

    Settings:

    - ``key`` (required): the column of the regions naming each region, as in basin.
    - ``variables``: the variables to average, as a list; every variable of numbers along time when left out.
    - ``time``: the name of the time dimension.
    - ``latitude``: the name of the latitude dimension.
    - ``longitude``: the name of the longitude dimension.
    - ``missing``: what a missing value does: left out, the rest of the region weighted up, or the region's
      mean missing.
    - ``outside``: what is done with a region not wholly over the grid: refused, or averaged over the part
      that is.
    """
    names, labels = _checked(field, regions, key, variables, time, latitude, longitude, missing, outside)

    import shapely  # the geometries the regions are made of: installed wherever shapes are read

    lat_edges = _edges(field, latitude, -90.0, 90.0)
    lon_edges = _edges(field, longitude, None, None)
    cells = [shapely.box(w, _sine(s), e, _sine(n)) for s, n in lat_edges for w, e in lon_edges]
    tree = shapely.STRtree(cells)
    grid_cover = shapely.union_all(cells)
    stacked = "cell"
    while stacked in field.dims or stacked in field.variables:
        stacked += "_"
    flat = field[names].stack({stacked: (latitude, longitude)}).reset_coords(drop=True)
    flat = flat.drop_vars([c for c in flat.coords if stacked in flat[c].dims])
    blank = field[names].isel({latitude: 0, longitude: 0}, drop=True).reset_coords(drop=True)

    # Every region's mean of every variable goes into one grid, a variable each, so that a lazy field is
    # computed once for all of them; the table is then cut from it region by region.
    frame = blank.copy()
    placed: list[tuple[typing.Any, dict[str, str]]] = []
    for number, (label, shape) in enumerate(zip(labels, regions.geometry, strict=True)):
        kept = _overlaps(label, shape, cells, tree, grid_cover, outside)
        columns = {}
        for name in names:
            if kept:
                values = flat[name].isel({stacked: [i for i, _ in kept]})
                mean = _weighted(values, [w for _, w in kept], stacked, missing)
            else:
                mean = blank[name] * float("nan")
            column = f"{number}\0{name}"  # no variable of the grid has a name like it
            frame[column] = mean
            columns[column] = name
        placed.append((label, columns))
    if not placed:  # no regions: no rows, and the columns a table of regions would have
        empty = {key: regions[key].iloc[:0].reset_index(drop=True)}
        for dim in blank.dims:
            empty[str(dim)] = pd.Series(blank[dim].values[:0] if dim in blank.coords else [], dtype=(
                blank[dim].dtype if dim in blank.coords else "int64"))
        for name in names:
            empty[name] = pd.Series([], dtype=float)
        return pd.DataFrame(empty)
    frame = frame.drop_vars(names)
    whole = frame.compute().to_dataframe()  # one pass over a lazy field, for every region and variable
    tables = []
    for label, columns in placed:
        table = whole[list(columns)].rename(columns=columns).reset_index()
        table.insert(0, key, [label] * len(table))
        tables.append(table)
    return pd.concat(tables, ignore_index=True)
