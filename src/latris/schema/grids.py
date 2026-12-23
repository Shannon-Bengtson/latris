"""Grids: what a gridded dataset's registration says, and what a step run says of a grid it made
(docs/engineering/DATA.md → "Datasets", "The identity of data", "Seeing each step").

A **grid** is gridded data: variables over named dimensions, with coordinates along them (a NetCDF file,
a Zarr folder; ``xarray`` in a step). Two things are stored about one:

- ``GridInfo``, on a dataset's registration: its dimensions, variables and coordinates with their units,
  its calendar and coordinate system, read from the file where it follows the CF conventions, and what the
  file doesn't say (``not_found``);
- ``GridSummary``, on a step's run record: the grid the step returned, with each variable's statistics
  over every cell when the grid was computed.

The grid's own fingerprint (``operations/_grid_identity.py``) is over its variables' values, dimensions,
coordinates and attributes, not over the bytes of the file that holds it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.fingerprint import Fingerprint


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


# What a coordinate measures, when the file says so the way CF does (its units, ``standard_name`` or ``axis``).
GridAxis = Literal["time", "latitude", "longitude", "vertical"]


class GridVariable(_Base):
    """One variable of a grid as its file describes it: the dimensions it lies along, in order, the type
    of its values as a grid's fingerprint names it, and its ``units``, ``standard_name`` and ``long_name``
    where the file gives them."""

    name: str
    dimensions: list[str] = Field(default_factory=list)
    type: str
    units: str | None = None
    standard_name: str | None = None
    long_name: str | None = None


class GridCoordinate(GridVariable):
    """A coordinate of a grid: a variable that says where or when along a dimension. ``axis`` is what it
    measures when the file says so as CF does; ``calendar`` is a time coordinate's; ``minimum`` and
    ``maximum`` are its smallest and largest value (a number, or an ISO date and time)."""

    axis: GridAxis | None = None
    calendar: str | None = None
    minimum: float | str | None = None
    maximum: float | str | None = None


class GridInfo(_Base):
    """What a gridded dataset holds, read from the file when it was registered.

    ``dimensions`` gives each dimension's length. ``calendar`` is the time coordinate's calendar.
    ``coordinate_system`` is CF's name for how positions are given (``latitude_longitude`` for a grid with a
    latitude and a longitude coordinate and no ``grid_mapping``; otherwise the ``grid_mapping_name`` the
    file gives), and ``extent`` its bounds in the order STAC writes a bounding box (west, south, east,
    north), when the grid is in latitude and longitude. ``conventions`` is the file's ``Conventions``
    attribute. ``not_found`` says, in words, each thing the file doesn't say that Latris looked for.
    ``fingerprint`` is the grid's own (its values, dimensions, coordinates and attributes), as a step is
    handed it; ``rules`` the version of the rules it was taken by."""

    dimensions: dict[str, int] = Field(default_factory=dict)
    variables: list[GridVariable] = Field(default_factory=list)
    coordinates: list[GridCoordinate] = Field(default_factory=list)
    calendar: str | None = None
    coordinate_system: str | None = None
    extent: list[float] | None = None
    conventions: str | None = None
    not_found: list[str] = Field(default_factory=list)
    fingerprint: Fingerprint
    rules: str


class GridVariableSummary(_Base):
    """One variable of a grid a step made, summarised over every cell.

    ``cells`` is how many values it holds and ``missing`` how many of them are missing. ``minimum``,
    ``maximum``, ``mean`` and ``std`` are given for numbers; ``area_weighted`` is True when the mean and the
    standard deviation weight each cell by its area (a variable on a latitude–longitude grid: a cell near a
    pole covers less of the Earth than one at the equator). The standard deviation is the weighted
    population one. All of them are None for a grid that was never computed (``GridSummary.computed``)."""

    name: str
    dimensions: list[str] = Field(default_factory=list)
    type: str
    units: str | None = None
    cells: int | None = None
    missing: int | None = None
    minimum: float | None = None
    maximum: float | None = None
    mean: float | None = None
    std: float | None = None
    area_weighted: bool = False


class GridSummary(_Base):
    """A grid a step returned: its dimensions and their lengths, its coordinates by name and its variables.

    ``computed`` is False for a lazy grid nobody asked for the values of (``StepRun.lazy``): its structure is
    known, its statistics aren't."""

    dimensions: dict[str, int] = Field(default_factory=dict)
    coordinates: list[str] = Field(default_factory=list)
    variables: list[GridVariableSummary] = Field(default_factory=list)
    computed: bool = True
