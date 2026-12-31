"""What each shipped template is handed in the tests that hold every template to the convention.

A table template takes one data argument, ``table``; a grid template takes grids (``field``, and the
``anomaly``'s ``climatology``), named as the runner hands them over (docs/engineering/DATA.md → "Grids"), and
the ``area_weighted_mean`` shapes beside its grid (``regions``, a GeoDataFrame: "Shapes").
"""

from __future__ import annotations

import inspect
from typing import Any

import pandas as pd


def data_arguments(function: Any) -> list[str]:
    return [p.name for p in inspect.signature(function).parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]


def is_grid_template(function: Any) -> bool:
    return data_arguments(function) != ["table"]


def small_grid() -> Any:
    """Two years of daily values on two cells: a leap year, so every calendar day has a climatology."""
    import numpy as np
    import xarray as xr

    times = pd.date_range("2000-01-01", "2001-12-31", freq="D")
    values = np.arange(len(times) * 2, dtype=float).reshape(len(times), 2)
    return xr.Dataset({"tas": (("time", "lat"), values, {"units": "K"})},
                      coords={"time": times, "lat": [-10.0, 10.0]})


def in_system(grid: Any, system: str = "EPSG:4326") -> Any:
    """*grid* naming its coordinate system as CF does: a variable ``crs`` holding the system's attributes,
    named in each other variable's ``grid_mapping``. The ``area_weighted_mean`` refuses a grid that names
    none, never assuming a datum (docs/engineering/DATA.md → "Templates")."""
    import pyproj
    import xarray as xr

    named = grid.copy()
    for name in list(named.data_vars):
        named[name].attrs["grid_mapping"] = "crs"
    named["crs"] = xr.DataArray(0, attrs=pyproj.CRS(system).to_cf())
    return named


def small_regions() -> Any:
    """One square region in longitude and latitude."""
    import geopandas as gpd
    import shapely

    return gpd.GeoDataFrame({"name": ["square"]}, geometry=[shapely.box(0.0, -10.0, 10.0, 10.0)], crs="EPSG:4326")


def handed(function: Any) -> list[Any]:
    """What *function* is handed for each of its data arguments: a small table, or small grids."""
    if not is_grid_template(function):
        return [pd.DataFrame({"a": [1.0, 2.0]})]
    grid = small_grid()
    key = (grid.time.dt.month * 100 + grid.time.dt.day).rename("month_day")
    made = {"field": in_system(grid) if "regions" in data_arguments(function) else grid, "climatology": grid.groupby(key).mean("time"), "regions": small_regions()}
    return [made[name] for name in data_arguments(function)]
