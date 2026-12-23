"""A grid's fingerprint, defined once, and how two grids compare (docs/engineering/DATA.md → "The identity of data").

A grid is an ``xarray.Dataset``: variables over named dimensions, with coordinates. Its fingerprint is over
what it holds and nothing else: not the file it was read from, how it is chunked, or whether it is in memory.
So a grid read from NetCDF, the same grid read back from Zarr and the same grid built in a step have one
fingerprint, and any change to a value, a name, a dimension, a coordinate or an attribute gives another.

**What goes in, in a fixed order:** the grid's own attributes; then every variable, coordinates and data
variables alike, sorted by name, each with whether it is a coordinate, its dimensions in its own order with
their lengths, its type, its attributes, and its values in the order its dimensions give. The order the
variables or the attributes were added in isn't part of it. The order of a variable's dimensions is, and so
is the order of the values along a coordinate: a grid whose latitudes run south to north and the same grid
with them north to south are two grids with two fingerprints, which ``compare`` reports as equivalent.

What "the same" means here:

- **A type** is ``bool``, a sized integer or float (``int16``, ``float32``), ``datetime``, ``timedelta`` or
  ``string``. Complex numbers and other Python objects have none: ``GridTypeError`` names the variable.
- **A missing number** is ``NaN``, whichever ``NaN`` it is.
- **A date or duration** is the instant it names, counted in the coarsest of seconds, milliseconds,
  microseconds and nanoseconds that holds every value of the variable exactly.
- **An attribute** is its value as JSON holds it: a numpy number is the number, an array a list.

**In chunks.** A numeric variable's values are read a slab at a time along its first dimension, so a grid
larger than memory can be fingerprinted; the slabs' sizes don't change the result. Dates, durations and
text are read in slabs too (dates and durations twice more, since their unit is that of all their values).

``compare`` sets two grids against each other at two levels: **identical** (one fingerprint) or
**equivalent** (the same variables on the same dimensions and coordinates, values within a stated
tolerance), and says where the largest differences are.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from latris.schema.fingerprint import fingerprint_from_hex

if TYPE_CHECKING:
    import numpy as np

RULES = b"latris-grid/1\n"  # the version of these rules: part of every fingerprint
RULES_TEXT = RULES.decode("ascii").strip()

SLAB_CELLS = 4_000_000  # about how many values are read at a time
RELATIVE_TOLERANCE = 1e-9  # within which two numbers are the same for "equivalent", unless asked otherwise
_UNITS = ("ns", "us", "ms", "s")  # finest first; each is 1000 of the one before


class GridTypeError(TypeError):
    """A value isn't a grid, or a variable's type isn't one a grid's fingerprint covers."""


def is_grid(value: Any) -> bool:
    """Whether *value* is an ``xarray`` ``Dataset`` or ``DataArray``, without importing xarray for anything else."""
    module = type(value).__module__ or ""
    return module.split(".")[0] == "xarray" and type(value).__name__ in ("Dataset", "DataArray")


def as_grid(value: Any) -> Any:
    """*value* as a grid: an ``xarray.Dataset`` whose variables, dimensions and attributes are named with text.

    A ``DataArray`` with a name becomes a dataset of that one variable; one without a name is refused, since
    nothing would say what its values are. Anything else is refused, saying what it was."""
    import xarray as xr

    if isinstance(value, xr.DataArray):
        if not isinstance(value.name, str) or not value.name:
            raise GridTypeError("it returned an xarray DataArray with no name: name it "
                                "(array.rename('temperature')) or return a Dataset")
        value = value.to_dataset()
    if not isinstance(value, xr.Dataset):
        word = type(value).__name__
        raise GridTypeError(f"it returned {'an' if word[:1].lower() in 'aeiou' else 'a'} {word}, not a grid "
                            "(an xarray Dataset or DataArray)")
    other = [n for n in [*value.variables, *value.dims] if not isinstance(n, str)]
    if other:
        raise GridTypeError(f"a variable or dimension is named {other[0]!r}, which isn't text: name each with text")
    if not value.data_vars:
        raise GridTypeError("its grid has no variables, only coordinates: a grid holds at least one variable")
    return value


def is_lazy(grid: Any) -> bool:
    """Whether any variable of *grid* is still to be computed (dask-backed), not held in memory."""
    return any(_chunked(variable) for variable in grid.variables.values())


def _chunked(variable: Any) -> bool:
    return getattr(variable, "chunks", None) is not None


def type_of(variable: Any) -> str:
    """The variable's type as the fingerprint names it; ``GridTypeError`` when it has none."""
    kind = variable.dtype.kind
    if kind == "b":
        return "bool"
    if kind in "iuf":
        return str(variable.dtype.name)
    if kind == "M":
        return "datetime"
    if kind == "m":
        return "timedelta"
    if kind in "US" or kind == "T":
        return "string"
    if kind == "O":
        if _chunked(variable):
            raise GridTypeError(f"variable {variable.name!r} holds Python objects that aren't computed yet: "
                                "give it numbers, dates or text in the step")
        values = variable.values.ravel().tolist()
        if all(isinstance(v, str) or v is None for v in values):
            return "string"
        odd = next(v for v in values if not isinstance(v, str) and v is not None)
        hint = (" Dates in a calendar other than the standard one travel as numbers with their units and "
                "calendar attributes: leave them as they were handed over, or encode them before returning"
                if type(odd).__module__.split(".")[0] == "cftime" else "")
        raise GridTypeError(f"variable {variable.name!r} holds Python objects ({type(odd).__name__}): give it "
                            f"numbers, dates or text in the step.{hint}")
    raise GridTypeError(f"variable {variable.name!r} has type {variable.dtype}, which a grid's fingerprint "
                        "doesn't cover")


def plain(value: Any) -> Any:
    """An attribute's value as JSON holds it: numpy numbers as numbers, arrays and tuples as lists, bytes as
    text; a mapping's keys as text."""
    import numpy as np

    if isinstance(value, np.ndarray):
        return [plain(v) for v in value.tolist()]
    if isinstance(value, np.generic):
        return plain(value.item())
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    if isinstance(value, bool | int | float | str) or value is None:
        return value
    return str(value)


def _canonical(value: Any) -> str:
    return json.dumps(plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=True)


def _text(digest: Any, text: str) -> None:
    raw = text.encode("utf-8")
    digest.update(struct.pack("<Q", len(raw)))
    digest.update(raw)


def slabs(variable: Any, cells: int = SLAB_CELLS) -> Iterator[tuple[int, np.ndarray]]:
    """The variable's values as numpy arrays, a slab at a time along its first dimension: each slab's first
    index and its values. A variable with no dimensions is one slab."""
    import numpy as np

    if variable.ndim == 0 or variable.shape[0] == 0:
        yield 0, np.asarray(variable.values)
        return
    per_index = max(1, math.prod(variable.shape[1:]))
    step = max(1, cells // per_index)
    first = variable.dims[0]
    for start in range(0, variable.shape[0], step):
        yield start, np.asarray(variable.isel({first: slice(start, start + step)}).values)


def _number_bytes(values: np.ndarray) -> bytes:
    """Numbers little-endian at their own width, in the order their dimensions give; every NaN as one NaN."""
    import numpy as np

    target = values.dtype.newbyteorder("<")
    out = np.ascontiguousarray(values, dtype=target)
    if values.dtype.kind == "f":
        missing = np.isnan(out)
        if missing.any():
            out = out.copy()
            out[missing] = np.array(np.nan, dtype=target)
    return out.tobytes()


def _instants(variable: Any, cells: int = SLAB_CELLS) -> Iterator[bytes]:
    """Dates or durations as whole counts of the coarsest unit that holds them all, and that unit; a missing
    one (NaT) is said by a mask and counted as zero. Read a slab at a time, in three passes (the unit, the
    mask, the counts), so the bytes are the same as for the whole variable read at once."""
    import numpy as np

    unit = np.datetime_data(variable.dtype)[0]
    if unit not in _UNITS:
        raise GridTypeError(f"variable {variable.name!r} counts time in {unit!r}; use seconds or finer")

    def counted(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        missing = np.isnat(values)
        counts = values.astype("int64").astype("<i8")
        counts[missing] = 0
        return missing, counts

    finer = _UNITS.index(unit)
    coarsest, anything = len(_UNITS) - 1, False
    for _, values in slabs(variable, cells):
        missing, counts = counted(np.asarray(values))
        anything = anything or not missing.all()
        steps = 0
        while finer + steps < coarsest and not (counts % 1000 ** (steps + 1)).any():
            steps += 1
        coarsest = finer + steps
    if not anything:
        coarsest = len(_UNITS) - 1  # every value missing: counted in seconds
    shrink = 1000 ** (coarsest - finer)
    yield _UNITS[coarsest].encode("ascii") + b"\n"
    for _, values in slabs(variable, cells):
        yield counted(np.asarray(values))[0].astype("uint8").tobytes()
    for _, values in slabs(variable, cells):
        yield (counted(np.asarray(values))[1] // shrink).tobytes()


def _strings(variable: Any, cells: int = SLAB_CELLS) -> Iterator[bytes]:
    """Text, each value its length and its UTF-8 bytes (a missing one, length -1), a slab at a time."""
    for _, values in slabs(variable, cells):
        for value in values.ravel().tolist():
            if value is None:
                yield struct.pack("<q", -1)
                continue
            raw = (value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)).encode("utf-8")
            yield struct.pack("<q", len(raw))
            yield raw


def grid_fingerprint(grid: Any, *, cells: int = SLAB_CELLS) -> str:
    """The fingerprint (``sha256:<64 hex>``) of a grid ``as_grid`` gave. Computes a lazy grid's values, a
    slab at a time."""
    digest = hashlib.sha256(RULES)
    _text(digest, _canonical(dict(grid.attrs)))
    names = sorted(grid.variables)
    digest.update(struct.pack("<Q", len(names)))
    for name in names:
        variable = grid[name].variable
        kind = type_of(grid[name])
        _text(digest, name)
        _text(digest, "coordinate" if name in grid.coords else "variable")
        digest.update(struct.pack("<Q", variable.ndim))
        for dim, size in zip(variable.dims, variable.shape, strict=True):
            _text(digest, dim)
            digest.update(struct.pack("<Q", size))
        _text(digest, kind)
        _text(digest, _canonical(dict(variable.attrs)))
        if kind in ("datetime", "timedelta"):
            parts: Any = _instants(grid[name], cells)
        elif kind == "string":
            parts = _strings(grid[name], cells)
        else:
            parts = (_number_bytes(block) for _, block in slabs(variable, cells))
        for part in parts:
            digest.update(part)
    return fingerprint_from_hex(digest.hexdigest())


# ── Comparing two grids ────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Difference:
    """One cell where two grids differ: the variable, where (each dimension's coordinate value, or its
    index where the dimension has no coordinate), the two values and the second minus the first (None when
    one of them is missing)."""

    variable: str
    where: dict[str, Any]
    before: float | None
    after: float | None
    difference: float | None


@dataclass
class Comparison:
    """How two grids compare. ``level`` is ``identical`` (one fingerprint), ``equivalent`` (the same
    variables on the same dimensions and coordinates, every value within the tolerance) or ``different``.

    ``structure`` says, in words, each way the two aren't the same shape of thing (then nothing more is
    compared). ``aligned`` says what was lined up before values were set against each other (a coordinate
    in another order, dimensions in another order, numbers of another width). ``cells_compared`` and
    ``cells_changed`` count the cells of the data variables, and how many differ at all;
    ``beyond_tolerance`` how many differ by more than the tolerance. ``largest`` lists the largest
    differences between two numbers, largest first; ``other_changes`` counts the cells that differ with no
    size (to or from a missing value, text, dates)."""

    level: str
    explanation: str
    relative_tolerance: float
    absolute_tolerance: float
    structure: list[str] = field(default_factory=list)
    aligned: list[str] = field(default_factory=list)
    cells_compared: int = 0
    cells_changed: int = 0
    beyond_tolerance: int = 0
    other_changes: int = 0
    largest: list[Difference] = field(default_factory=list)


def label(grid: Any, dim: str, index: int) -> Any:
    """What says where *index* is along *dim*: the coordinate's value there, or the index itself."""
    if dim in grid.coords and grid[dim].ndim == 1:
        return cell(grid[dim].values[index])
    return int(index)


def cell(value: Any) -> Any:
    """One value as JSON holds it: a missing one is None, a date or duration its ISO text."""
    import numpy as np

    if isinstance(value, np.ndarray) and value.ndim == 0:
        value = value[()]
    if isinstance(value, np.datetime64):
        return None if np.isnat(value) else str(np.datetime_as_string(value, unit="auto"))
    if isinstance(value, np.timedelta64):
        return None if np.isnat(value) else str(value)
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        if math.isnan(value):
            return None
        return value if math.isfinite(value) else ("inf" if value > 0 else "-inf")
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value if isinstance(value, bool | int | str) or value is None else str(value)


def _number(value: Any) -> float | None:
    number = float(value)
    return number if math.isfinite(number) else None


def _same_values(a: Any, b: Any) -> bool:
    import numpy as np

    x, y = np.asarray(a.values), np.asarray(b.values)
    if x.shape != y.shape:
        return False
    if x.dtype.kind in "iufb" and y.dtype.kind in "iufb":
        return bool(np.array_equal(x, y, equal_nan=x.dtype.kind == "f" or y.dtype.kind == "f"))
    return bool(np.array_equal(x, y))


def _line_up(a: Any, b: Any) -> tuple[Any | None, list[str], list[str]]:
    """*b* arranged as *a* is, with what was done in words; or None and each way their structures differ."""
    import numpy as np

    structure: list[str] = []
    aligned: list[str] = []
    only_a = sorted(set(a.variables) - set(b.variables))
    only_b = sorted(set(b.variables) - set(a.variables))
    if only_a:
        structure.append(f"only the first has {', '.join(only_a)}")
    if only_b:
        structure.append(f"only the second has {', '.join(only_b)}")
    for name in sorted(set(a.variables) & set(b.variables)):
        if (name in a.coords) != (name in b.coords):
            structure.append(f"{name} is a coordinate in one and a variable in the other")
        elif set(a[name].dims) != set(b[name].dims):
            structure.append(f"{name} lies along ({', '.join(a[name].dims)}) in the first and "
                             f"({', '.join(b[name].dims)}) in the second")
    for dim in sorted(set(a.sizes) & set(b.sizes)):
        if a.sizes[dim] != b.sizes[dim]:
            structure.append(f"dimension {dim} has {a.sizes[dim]} values in the first and {b.sizes[dim]} in the second")
    if structure:
        return None, structure, aligned
    for dim in sorted(a.sizes):
        if dim not in a.coords or dim not in b.coords or a[dim].ndim != 1 or _same_values(a[dim], b[dim]):
            continue
        ours, theirs = np.asarray(a[dim].values), np.asarray(b[dim].values)
        if len(set(theirs.tolist())) == len(theirs) and sorted(ours.tolist()) == sorted(theirs.tolist()):
            b = b.sel({dim: ours})
            aligned.append(f"coordinate {dim} holds the same values in another order: the second was put in the "
                           "first's order")
    for name in sorted(a.variables):
        if a[name].dims != b[name].dims:
            aligned.append(f"{name}'s dimensions are in another order ({', '.join(b[name].dims)}): compared as "
                           f"({', '.join(a[name].dims)})")
        if a[name].dtype != b[name].dtype:
            aligned.append(f"{name} is {a[name].dtype} in the first and {b[name].dtype} in the second")
    for name in sorted(a.coords):
        if not _coordinates_match(a[name], b[name].transpose(*a[name].dims)):
            structure.append(f"coordinate {name} holds other values")
    return (None if structure else b), structure, aligned


def _integers_differ(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Which of two arrays of whole numbers (or booleans) differ, exactly, whatever their widths."""
    import numpy as np

    if np.result_type(x, y).kind in "iub":
        return np.asarray(x != y)
    return np.asarray(x.astype(object) != y.astype(object), dtype=bool)  # int64 against uint64: no common type


def _integer_gap(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """How far apart two arrays of whole numbers are, as float64 from the exact difference: a gap of one is
    one, however large the numbers, so it is compared with the tolerance and never lost in rounding."""
    import numpy as np

    common = np.result_type(x, y)
    if common.kind not in "iub":  # int64 against uint64
        return np.abs(y.astype(object) - x.astype(object)).astype("float64")
    if common.kind == "b":
        return (x != y).astype("float64")
    # Modulo 2**64 the difference is exact, and its size fits in an unsigned 64-bit number.
    ux = x.astype(common).astype("int64" if common.kind == "i" else "uint64").view("uint64")
    uy = y.astype(common).astype("int64" if common.kind == "i" else "uint64").view("uint64")
    larger = (y > x) if common.kind == "u" else (y.astype("int64") > x.astype("int64"))
    return np.where(larger, uy - ux, ux - uy).astype("float64")


def _coordinates_match(a: Any, b: Any) -> bool:
    import numpy as np

    x, y = np.asarray(a.values), np.asarray(b.values)
    if x.dtype.kind in "iuf" and y.dtype.kind in "iuf":
        return bool(np.allclose(x.astype("float64"), y.astype("float64"), rtol=RELATIVE_TOLERANCE, atol=0.0,
                                equal_nan=True))
    return _same_values(a, b)


def compare(
    first: Any, second: Any, *, relative_tolerance: float = RELATIVE_TOLERANCE,
    absolute_tolerance: float = 0.0, listed: int = 10, cells: int = SLAB_CELLS,
    fingerprints: tuple[str | None, str | None] = (None, None),
) -> Comparison:
    """Set *second* against *first* (both from ``as_grid``): identical, equivalent or different, and where
    the largest differences are.

    Two numbers are within the tolerance when they differ by no more than ``absolute_tolerance +
    relative_tolerance × the larger of their sizes``; two missing values are the same, and a missing value
    and a number are not. Text and dates are the same or they aren't. *fingerprints* are the two grids'
    when the caller has them already. Reads both a slab at a time."""
    import numpy as np

    said: dict[str, Any] = {"relative_tolerance": relative_tolerance, "absolute_tolerance": absolute_tolerance}
    one = fingerprints[0] or grid_fingerprint(first, cells=cells)
    two = fingerprints[1] or grid_fingerprint(second, cells=cells)
    if one == two:
        return Comparison(level="identical", explanation="The two grids have one fingerprint: the same variables, "
                          "dimensions, coordinates, attributes and values.", **said)
    lined, structure, aligned = _line_up(first, second)
    if lined is None:
        return Comparison(level="different", structure=structure, explanation="The two grids aren't the same "
                          f"shape of thing, so their values aren't compared: {'; '.join(structure)}.", **said)
    done = Comparison(level="equivalent", explanation="", aligned=aligned, **said)
    top: list[tuple[float, Difference]] = []
    for name in sorted(first.data_vars):
        a = first[name].variable
        b = lined[name].variable.transpose(*a.dims)
        numeric = a.dtype.kind in "iufb" and b.dtype.kind in "iufb"
        for (start, x), (_, y) in zip(slabs(a, cells), slabs(b, cells), strict=True):
            done.cells_compared += int(x.size)
            if not numeric:
                differs = x != y
                if x.dtype.kind in "Mm" and y.dtype.kind in "Mm":
                    differs &= ~(np.isnat(x) & np.isnat(y))
                count = int(np.count_nonzero(differs))
                done.cells_changed += count
                done.other_changes += count
                done.beyond_tolerance += count
                continue
            xf, yf = x.astype("float64"), y.astype("float64")
            with np.errstate(invalid="ignore"):
                limit = absolute_tolerance + relative_tolerance * np.maximum(np.abs(xf), np.abs(yf))
                if x.dtype.kind in "iub" and y.dtype.kind in "iub":
                    # Whole numbers are told apart exactly: as float64, 2**53 and 2**53 + 1 are one number.
                    gone = np.zeros(x.shape, dtype=bool)
                    differs = _integers_differ(x, y)
                    gap = _integer_gap(x, y)
                else:
                    gone = np.isnan(xf) != np.isnan(yf)
                    gap = np.abs(yf - xf)
                    differs = (xf != yf) & ~(np.isnan(xf) & np.isnan(yf))
                # An infinity against anything else is beyond any tolerance: there the limit is infinite too.
                beyond = differs & ((gap > limit) | np.isinf(xf) | np.isinf(yf))
            beyond = (beyond & ~np.isnan(gap)) | gone
            done.cells_changed += int(np.count_nonzero(differs))
            done.other_changes += int(np.count_nonzero(gone))
            done.beyond_tolerance += int(np.count_nonzero(beyond))
            sized = np.where(np.isnan(gap), -1.0, gap).ravel()
            if listed and sized.size and sized.max() > 0:
                keep = min(listed, sized.size)
                for flat in np.argpartition(sized, -keep)[-keep:]:
                    if sized[flat] <= 0:
                        continue
                    index = [int(i) for i in np.unravel_index(int(flat), x.shape)] if x.ndim else []
                    if index:
                        index[0] += start
                    where = {dim: label(first, dim, i) for dim, i in zip(a.dims, index, strict=True)}
                    top.append((float(sized[flat]), Difference(
                        variable=name, where=where, before=_number(xf.ravel()[flat]), after=_number(yf.ravel()[flat]),
                        difference=_number(yf.ravel()[flat] - xf.ravel()[flat]))))
                top = sorted(top, key=lambda item: -item[0])[:listed]
    done.largest = [d for _, d in top]
    if done.beyond_tolerance:
        done.level = "different"
        done.explanation = (f"{done.beyond_tolerance} of {done.cells_compared} cells differ by more than the "
                            f"tolerance (relative {relative_tolerance:g}, absolute {absolute_tolerance:g}).")
    else:
        how = ("no value differs" if not done.cells_changed
               else f"{done.cells_changed} of {done.cells_compared} cells differ, none by more than the tolerance "
                    f"(relative {relative_tolerance:g}, absolute {absolute_tolerance:g})")
        why = "; ".join(aligned) or "an attribute, a coordinate's type or the order of something differs"
        done.explanation = (f"The same variables on the same dimensions and coordinates, and {how}. "
                            f"Not identical: {why}.")
    return done
