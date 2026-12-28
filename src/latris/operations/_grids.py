"""Grids: reading one (a NetCDF file, a Zarr folder), saying what it holds, its statistics, and keeping one
a step made in the data store (docs/engineering/DATA.md → "Datasets", "Seeing each step").

A grid is read with ``xarray``, lazily: nothing is in memory until a step or a statistic asks for it, and
then a chunk at a time (dask). NetCDF is read through ``h5netcdf`` (NetCDF-4) or ``scipy`` (the classic
format), told apart by the file's first bytes; Zarr through ``zarr``. These come with ``latris[grid]``.

**What a step is handed.** Fill values are missing values and packed numbers are unpacked, as CF says. A
time coordinate in the standard calendar is dates. One in another calendar (``360_day``, ``noleap``…) stays
as the file has it, numbers with their ``units`` and ``calendar`` attributes: decoding those needs a library
Latris doesn't require, and a step that needs dates decodes them itself. A variable whose units are a
duration (``days``) stays a number.

**What the file says** (``describe``) is read where it follows the CF conventions: units, standard names, the
calendar, which coordinates are latitude, longitude, time and height, and a ``grid_mapping``. What it doesn't
say is listed, never guessed.

**Statistics** (``summarise``) are over every cell, read a slab at a time. On a latitude–longitude grid the
mean and the standard deviation weight each cell by its area: the band between the midpoints to the
neighbouring latitudes, as a share of the sphere (the difference of the sines of its edges).

A grid a step made is stored as Zarr (format 3), each file an object and the folder a tree
(``repo/store.py``). **Its chunks are Latris's, not the step's** (``stored_chunks``): at most ``CHUNK_VALUES``
values each, cut so that one slice across the map and one cell's series over time each read a bounded
number of chunks, and about as much as each other, however the grid was chunked when the step returned it (one
time step a chunk, as many NetCDF files are, would make a ten-year daily series read 3650).
"""

from __future__ import annotations

import contextlib
import importlib.util
import math
import warnings
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations import _grid_identity as identity
from latris.repo import store
from latris.schema.grids import GridCoordinate, GridInfo, GridSummary, GridVariable, GridVariableSummary

if TYPE_CHECKING:
    import numpy as np

LIBRARIES = ("xarray", "zarr", "h5netcdf", "h5py", "dask")  # what ``latris[grid]`` installs; h5py is h5netcdf's backend
NETCDF_SUFFIXES = (".nc", ".nc4", ".netcdf", ".cdf")
STANDARD_CALENDARS = ("standard", "gregorian", "proleptic_gregorian")
CHUNK_VALUES = 1_000_000  # the most values in one chunk of a stored grid's variable
_LATITUDE_UNITS = {"degrees_north", "degree_north", "degree_n", "degrees_n", "degreen", "degreesn"}
_LONGITUDE_UNITS = {"degrees_east", "degree_east", "degree_e", "degrees_e", "degreee", "degreese"}


def require_grid_libraries() -> None:
    missing = [name for name in LIBRARIES if importlib.util.find_spec(name) is None]
    if missing:  # a ValueError, so a command says it in words and a route answers 422, as for a chart without Plotly
        raise ValueError(f"reading a grid needs {' and '.join(missing)}, which aren't installed: "
                         "pip install 'latris[grid]'")


def format_of(path: Path) -> str | None:
    """``"zarr"`` for a Zarr folder, ``"netcdf"`` for a NetCDF file (by its name or its first bytes), None
    for anything else."""
    path = Path(path)
    if path.is_dir():
        return "zarr" if any((path / name).is_file() for name in ("zarr.json", ".zgroup", ".zmetadata")) else None
    if path.suffix.lower() in NETCDF_SUFFIXES:
        return "netcdf"
    return "netcdf" if _netcdf_engine(path) is not None else None


def _netcdf_engine(path: Path) -> str | None:
    try:
        with open(path, "rb") as fh:
            start = fh.read(8)
    except OSError:
        return None
    if start.startswith(b"\x89HDF"):
        return "h5netcdf"
    if start.startswith(b"CDF"):
        return "scipy"
    return None


def _is_time(variable: Any) -> bool:
    units = str(variable.attrs.get("units", ""))
    return " since " in units


def _calendar_of(variable: Any) -> str | None:
    calendar = variable.attrs.get("calendar", variable.encoding.get("calendar"))
    return str(calendar).lower() if calendar is not None else None


def open_grid(path: Path, fmt: str) -> Any:
    """The grid at *path* (a file's or a folder's), lazily, as a step is handed it (the module says how
    times are read). Close it when done. ``ValueError`` in words when it can't be read as *fmt*."""
    import xarray as xr

    require_grid_libraries()

    def read(**how: Any) -> Any:
        if fmt == "zarr":
            with warnings.catch_warnings():  # a folder without consolidated metadata is read all the same
                warnings.simplefilter("ignore", RuntimeWarning)
                return xr.open_zarr(path, chunks={}, decode_timedelta=False, **how)
        engine = _netcdf_engine(Path(path))
        if engine is None:
            raise ValueError("it isn't a NetCDF file (neither NetCDF-4 nor the classic format)")
        return xr.open_dataset(path, engine=engine, chunks={}, decode_timedelta=False, **how)

    try:
        raw = read(decode_times=False)
        other = {name: False for name, variable in raw.variables.items()
                 if _is_time(variable) and (_calendar_of(variable) or "standard") not in STANDARD_CALENDARS}
        if len(other) == sum(1 for v in raw.variables.values() if _is_time(v)):
            return raw  # no time to decode: the grid as first read
        raw.close()
        return read(decode_times={**{str(n): True for n in raw.variables}, **other})
    except (OSError, KeyError, ValueError, TypeError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith("it isn't"):
            raise
        raise ValueError(f"it can't be read as {'a Zarr folder' if fmt == 'zarr' else 'a NetCDF file'} "
                         f"({type(exc).__name__}: {exc})") from None


# ── What a grid says about itself (CF) ─────────────────────────────────────────────────────────────────


def _attr(variable: Any, name: str) -> str | None:
    value = variable.attrs.get(name, variable.encoding.get(name) if name in ("units", "calendar") else None)
    return str(value) if value is not None and str(value) != "" else None


def axis_of(variable: Any) -> str | None:
    """What a coordinate measures, when it says so as CF does: by its units, its ``standard_name`` or its ``axis``."""
    units = (_attr(variable, "units") or "").lower()
    standard = (_attr(variable, "standard_name") or "").lower()
    axis = (_attr(variable, "axis") or "").upper()
    if units in _LATITUDE_UNITS or standard == "latitude":
        return "latitude"
    if units in _LONGITUDE_UNITS or standard == "longitude":
        return "longitude"
    if variable.dtype.kind == "M" or " since " in units or standard == "time" or axis == "T":
        return "time"
    if axis == "Z" or "positive" in variable.attrs:
        return "vertical"
    return None


def axes(grid: Any) -> dict[str, str]:
    """Each dimension that a one-dimensional coordinate of its own says is time, latitude, longitude or
    height: ``{"latitude": "lat", …}``, by what it measures."""
    out: dict[str, str] = {}
    for dim in grid.sizes:
        if dim in grid.coords and grid[dim].ndim == 1:
            axis = axis_of(grid[dim])
            if axis is not None and axis not in out:
                out[axis] = str(dim)
    return out


def _range(variable: Any) -> tuple[Any, Any]:
    import numpy as np

    if variable.size == 0 or variable.dtype.kind not in "iufM":
        return None, None
    values = np.asarray(variable.values)
    present = (values[~np.isnat(values)] if variable.dtype.kind == "M"
               else values[np.isfinite(values.astype("float64"))])
    if present.size == 0:
        return None, None
    return identity.cell(present.min()), identity.cell(present.max())


def _coordinates(grid: Any, not_found: list[str]) -> tuple[list[GridCoordinate], str | None]:
    """Each coordinate as a registration records it, and the calendar of the first time coordinate."""
    coordinates: list[GridCoordinate] = []
    calendar = None
    for name in sorted(grid.coords):
        variable = grid[name]
        axis = axis_of(variable)
        low, high = _range(variable) if variable.ndim <= 1 else (None, None)
        own_calendar = None
        if axis == "time":
            own_calendar = _calendar_of(variable)
            if own_calendar is None:
                not_found.append(f"time coordinate {name} names no calendar: the standard one is taken")
                own_calendar = "standard"
            elif own_calendar not in STANDARD_CALENDARS:
                not_found.append(f"time coordinate {name} is in the {own_calendar} calendar, which isn't decoded: "
                                 f"a step is handed its numbers ({_attr(variable, 'units')})")
            calendar = calendar or own_calendar
        coordinates.append(GridCoordinate(
            name=name, dimensions=[str(d) for d in variable.dims], type=identity.type_of(variable),
            units=_attr(variable, "units"), standard_name=_attr(variable, "standard_name"),
            long_name=_attr(variable, "long_name"), axis=axis, calendar=own_calendar,  # type: ignore[arg-type]
            minimum=low, maximum=high,
        ))
    return coordinates, calendar


def _variables(grid: Any, mappings: list[str], not_found: list[str]) -> list[GridVariable]:
    variables: list[GridVariable] = []
    for name in sorted(grid.data_vars):
        variable = grid[name]
        variables.append(GridVariable(
            name=name, dimensions=[str(d) for d in variable.dims], type=identity.type_of(variable),
            units=_attr(variable, "units"), standard_name=_attr(variable, "standard_name"),
            long_name=_attr(variable, "long_name"),
        ))
        if name not in mappings and variable.dtype.kind in "iuf" and _attr(variable, "units") is None:
            not_found.append(f"variable {name} has no units")
    return variables


def _system(grid: Any, found: dict[str, str], mappings: list[str], not_found: list[str],
            ) -> tuple[str | None, list[float] | None]:
    """The coordinate system's name, and the extent of a grid in latitude and longitude."""
    system = None
    extent = None
    if mappings:
        named = [str(grid[m].attrs.get("grid_mapping_name", "")) for m in mappings if m in grid.variables]
        system = next((n for n in named if n), None)
        if system is None:
            not_found.append(f"the grid mapping {mappings[0]} has no grid_mapping_name")
    elif "latitude" in found and "longitude" in found:
        system = "latitude_longitude"
    else:
        not_found.append("no latitude and longitude coordinates were recognised (by their units or standard_name) "
                         "and no grid_mapping is named: the coordinate system isn't known, and statistics aren't "
                         "weighted by cell area")
    if "latitude" in found and "longitude" in found:
        south, north = _range(grid[found["latitude"]])
        west, east = _range(grid[found["longitude"]])
        if None not in (south, north, west, east):
            extent = [float(west), float(south), float(east), float(north)]
    return system, extent


def describe(grid: Any, fingerprint: str) -> GridInfo:
    """What *grid* holds, as a registration records it, with what it doesn't say."""
    found = axes(grid)
    not_found: list[str] = []
    coordinates, calendar = _coordinates(grid, not_found)
    mappings = sorted({str(v.attrs["grid_mapping"]) for v in grid.data_vars.values() if "grid_mapping" in v.attrs})
    variables = _variables(grid, mappings, not_found)
    for dim in sorted(grid.sizes):
        if dim not in grid.coords:
            not_found.append(f"dimension {dim} has no coordinate: its values are known by their position alone")
    system, extent = _system(grid, found, mappings, not_found)
    if not any(c.axis == "time" for c in coordinates):
        not_found.append("no time coordinate was recognised")
    conventions = grid.attrs.get("Conventions")
    if conventions is None:
        not_found.append("no Conventions attribute says which conventions the file follows")
    return GridInfo(
        dimensions={str(d): int(n) for d, n in grid.sizes.items()}, variables=variables, coordinates=coordinates,
        calendar=calendar, coordinate_system=system, extent=extent,
        conventions=str(conventions) if conventions is not None else None, not_found=not_found,
        fingerprint=fingerprint, rules=identity.RULES_TEXT,
    )


# ── Statistics ─────────────────────────────────────────────────────────────────────────────────────────


def area_weights(latitudes: np.ndarray) -> np.ndarray:
    """Each latitude's share of the sphere's area, for cells centred on *latitudes* (degrees): the band
    between the midpoints to its neighbours, the first and last reaching as far beyond their centre as the
    midpoint on their other side, never past a pole. One latitude alone weighs 1."""
    import numpy as np

    lat = np.asarray(latitudes, dtype="float64")
    if lat.size < 2:
        return np.ones(lat.shape, dtype="float64")
    middle = (lat[:-1] + lat[1:]) / 2.0
    edges = np.concatenate([[lat[0] - (middle[0] - lat[0])], middle, [lat[-1] + (lat[-1] - middle[-1])]])
    edges = np.clip(edges, -90.0, 90.0)
    return np.abs(np.diff(np.sin(np.deg2rad(edges))))


def _finite(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def longitude_widths(longitudes: np.ndarray) -> np.ndarray:
    """Each longitude's width in degrees, for cells centred on *longitudes*: from the midpoint to the
    neighbour on one side to the midpoint to the one on the other, the first and last reaching as far beyond
    their centre as the midpoint on their other side. Read round the circle, so a grid that crosses 180°
    (170, 180, -170) is three cells of 10°. One longitude alone is 1."""
    import numpy as np

    lon = np.unwrap(np.asarray(longitudes, dtype="float64"), period=360.0)
    if lon.size < 2:
        return np.ones(lon.shape, dtype="float64")
    middle = (lon[:-1] + lon[1:]) / 2.0
    edges = np.concatenate([[lon[0] - (middle[0] - lon[0])], middle, [lon[-1] + (lon[-1] - middle[-1])]])
    return np.abs(np.diff(edges))


Weights = list[tuple["np.ndarray", int]]  # each a dimension's weights and that dimension's place


def _weights_for(grid: Any, variable: Any) -> Weights | None:
    """A cell's area on a latitude–longitude grid, as the weights along the variable's latitude dimension
    (the band of the sphere between the cell's edges) and, when the longitudes aren't evenly spaced, along
    its longitude dimension (each cell's width): each with that dimension's place among the variable's
    dimensions. None when the variable isn't on such a grid."""
    import numpy as np

    found = axes(grid)
    lat, lon = found.get("latitude"), found.get("longitude")
    if lat is None or lon is None or lat not in variable.dims or lon not in variable.dims:
        return None
    if grid[lat].ndim != 1 or grid[lon].ndim != 1:
        return None
    values = np.asarray(grid[lat].values, dtype="float64")
    longitudes = np.asarray(grid[lon].values, dtype="float64")
    if not np.isfinite(values).all() or (np.abs(values) > 90).any() or not np.isfinite(longitudes).all():
        return None
    dims = list(variable.dims)
    weights: Weights = [(area_weights(values), dims.index(lat))]
    widths = longitude_widths(longitudes)
    # Evenly spaced, or no longitudes at all (no cells, nothing to weigh): the same factor in every cell.
    if widths.size and not np.allclose(widths, widths[0], rtol=1e-9, atol=0.0):
        weights.append((widths, dims.index(lon)))
    return weights


def summarise(grid: Any, *, computed: bool = True, cells: int = identity.SLAB_CELLS) -> GridSummary:
    """The grid's dimensions, coordinates and variables; with each numeric variable's statistics over every
    cell when *computed*, read a slab at a time (which computes a lazy grid)."""
    import numpy as np

    variables: list[GridVariableSummary] = []
    for name in sorted(grid.data_vars):
        variable = grid[name].variable
        summary = GridVariableSummary(name=name, dimensions=[str(d) for d in variable.dims],
                                      type=identity.type_of(grid[name]), units=_attr(variable, "units"))
        if computed:
            summary.cells = int(variable.size)
        if computed and variable.dtype.kind in "iufb":
            weights = _weights_for(grid, variable)
            total = count = 0.0
            sum_x = sum_xx = 0.0
            shift: float | None = None
            low, high, present_cells = math.inf, -math.inf, 0
            for _, (values, w) in slabs_with_weights(variable, weights, cells):
                x = values.astype("float64")
                ok = ~np.isnan(x)
                present_cells += int(np.count_nonzero(ok))
                if not ok.any():
                    continue
                kept = x[ok]
                low, high = min(low, float(kept.min())), max(high, float(kept.max()))
                if shift is None:
                    shift = float(kept.flat[0])
                wk = np.broadcast_to(w, x.shape)[ok] if w is not None else np.ones(kept.shape)
                total += float(wk.sum())
                count += kept.size
                with np.errstate(invalid="ignore", over="ignore"):  # an infinite value has no mean: None
                    sum_x += float((wk * (kept - shift)).sum())
                    sum_xx += float((wk * (kept - shift) ** 2).sum())
            summary.missing = int(variable.size) - present_cells
            summary.area_weighted = weights is not None
            if count and total > 0:
                mean = sum_x / total
                spread = sum_xx / total - mean * mean
                summary.minimum, summary.maximum = _finite(low), _finite(high)
                summary.mean = _finite(mean + (shift or 0.0))
                summary.std = _finite(math.sqrt(max(spread, 0.0))) if math.isfinite(spread) else None
        elif computed:
            values = np.asarray(variable.values)
            missing = np.isnat(values) if values.dtype.kind in "Mm" else np.array([v is None for v in values.ravel()])
            summary.missing = int(np.count_nonzero(missing))
        variables.append(summary)
    return GridSummary(dimensions={str(d): int(n) for d, n in grid.sizes.items()},
                       coordinates=sorted(str(c) for c in grid.coords), variables=variables, computed=computed)


def slabs_with_weights(
    variable: Any, weights: Weights | None, cells: int,
) -> Iterator[tuple[int, tuple[np.ndarray, np.ndarray | None]]]:
    """Each slab of *variable* with its cells' weights, the product of each dimension's (*weights*), shaped
    to broadcast over the slab (cut to the slab along the first dimension)."""
    for start, block in identity.slabs(variable, cells):
        if weights is None:
            yield start, (block, None)
            continue
        product = None
        for own, axis in weights:
            part = own[start:start + block.shape[0]] if axis == 0 else own
            shape = [1] * block.ndim
            shape[axis] = part.size
            product = part.reshape(shape) if product is None else product * part.reshape(shape)
        yield start, (block, product)


# ── In the store ───────────────────────────────────────────────────────────────────────────────────────


def to_store(
    root: Path, grid: Any, *, watch: Callable[[Path], contextlib.AbstractContextManager[Any]] | None = None,
) -> str:
    """Store *grid* as Zarr and return its tree's fingerprint. A lazy grid is computed chunk by chunk as it
    is written, so one larger than memory can be stored. *watch*, when given, is held while the grid is
    computed and written, given the empty folder it is written into, and not while that folder goes into
    the store: the runner listens there to what a lazy grid's computation reads, since that is the step's
    own code running."""
    require_grid_libraries()
    with store.scratch_folder(root) as folder:
        target = folder / "grid.zarr"
        with watch(folder) if watch is not None else contextlib.nullcontext():
            chunked, encoding = _in_stored_chunks(grid.drop_encoding())
            chunked.to_zarr(target, mode="w", zarr_format=3, consolidated=False, encoding=encoding)
        return store.put_tree(root, target)


def stored_chunks(shape: tuple[int, ...], along: int | None = None) -> tuple[int, ...]:
    """The chunks a variable of *shape* is stored in, at most ``CHUNK_VALUES`` values each. Start from the
    whole variable and halve one side at a time (rounding up). With *along* (the place of its time
    dimension), the side halved is the one that keeps reading one cell's series along it and reading one
    slice across the rest about as costly as each other: time when a slice would read more, otherwise the
    longest other side. Without it, the longest side. So neither a map nor a series reads every chunk."""
    full = [max(1, n) for n in shape]
    chunks = list(full)
    others = [i for i in range(len(chunks)) if i != along]
    while math.prod(chunks) > CHUNK_VALUES:
        if along is None or not others:
            side = max(range(len(chunks)), key=lambda i: chunks[i])
        else:
            series = full[along] * math.prod(chunks[i] for i in others)
            across = chunks[along] * math.prod(full[i] for i in others)
            wide = max(others, key=lambda i: chunks[i])
            side = along if (across > series and chunks[along] > 1) or chunks[wide] == 1 else wide
        chunks[side] = math.ceil(chunks[side] / 2)
    return tuple(chunks)


def _in_stored_chunks(grid: Any) -> tuple[Any, dict[str, dict[str, tuple[int, ...]]]]:
    """*grid* with each data variable's dask chunks made ``stored_chunks`` (a lazy grid stays lazy), and the
    encoding that stores each in them."""
    time = axes(grid).get("time")
    encoding: dict[str, dict[str, tuple[int, ...]]] = {}
    for name, variable in grid.data_vars.items():
        if variable.ndim == 0:
            continue
        along = variable.dims.index(time) if time in variable.dims else None
        chunks = stored_chunks(tuple(int(n) for n in variable.shape), along)
        encoding[str(name)] = {"chunks": chunks}
        if variable.chunks is not None:
            grid[name] = variable.chunk(dict(zip(variable.dims, chunks, strict=True)))
    return grid, encoding


@contextlib.contextmanager
def from_store(root: Path, stored_as: str, *, fmt: str = "zarr") -> Iterator[tuple[Any, tuple[Path, ...]]]:
    """A stored grid, lazily, for as long as the block lasts, and the files it is read from: a tree (a Zarr
    folder) or one object (a NetCDF file). Its bytes are checked against their fingerprints first: changed
    bytes are never used quietly."""
    if fmt == "zarr":
        store.verify_tree(root, stored_as)
        with store.opened_tree(root, stored_as) as (folder, files):
            grid = open_grid(folder, "zarr")
            try:
                yield grid, files
            finally:
                grid.close()
    else:
        store.verify(root, stored_as)
        file = store.path(root, stored_as)
        grid = open_grid(file, "netcdf")
        try:
            yield grid, (file,)
        finally:
            grid.close()
