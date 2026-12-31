"""The grid fixture files the grid templates' own tests name (``step_templates/_fixtures/``; latris#507).

Each is a small NetCDF file made here, so what a shipped file holds is written down and can be made again:
``python -m tests.step_templates._fixtures`` writes them, and ``test_shipped_tests.py`` holds each shipped
file to holding exactly what its function makes.

Every one is built on the same field: a temperature that depends only on the calendar day (the month plus
a hundredth of the day, so 1 March is 3.01 in every year), on two cells, the second ten higher. Its true
climatology is itself and its true anomaly zero (docs/engineering/DATA.md → "A recorded step that was
wrong").

The ``area_weighted_mean``'s are apart: a field on four cells of one degree, each holding its own number
over three days, and two regions over it, one inside one cell and one over the western two cells, in a
GeoJSON file (``SHAPES``, written as GeoJSON and held to what it holds as Latris reads shapes).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

SHIPPED = Path(__file__).resolve().parents[2] / "src" / "latris" / "step_templates" / "_fixtures"
_LATITUDES = [-10.0, 10.0]


def _by_day(months: Any, days: Any) -> Any:
    """The temperature on each calendar day, at the two cells."""
    import numpy as np

    day = np.asarray(months, dtype=float) + np.asarray(days, dtype=float) / 100
    return np.round(np.stack([day, day + 10.0], axis=1), 2)


def field(first: str = "2000-01-01", last: str = "2005-12-31") -> Any:
    """Daily values over six years, two of them leap years."""
    import xarray as xr

    times = pd.date_range(first, last, freq="D")
    return xr.Dataset({"tas": (("time", "lat"), _by_day(times.month, times.day), {"units": "K"})},
                      coords={"time": times, "lat": ("lat", _LATITUDES, {"units": "degrees_north"})})


def day_climatology() -> Any:
    """The field's true climatology, as the ``climatology`` template shapes one: every calendar day,
    29 February included."""
    import xarray as xr

    year = pd.date_range("2000-01-01", "2000-12-31", freq="D")  # a leap year: every calendar day once
    return xr.Dataset(
        {"tas": (("month_day", "lat"), _by_day(year.month, year.day), {"units": "K"})},
        coords={"month_day": year.month * 100 + year.day, "lat": ("lat", _LATITUDES, {"units": "degrees_north"}),
                "month": ("month_day", year.month), "day": ("month_day", year.day)})


def regional_field() -> Any:
    """Four cells of one degree, from the equator and the prime meridian north and east: 1 and 2 along the
    southern row (west, east), 3 and 4 along the northern, the same on each of three days."""
    import xarray as xr

    from worked_example.spatial_data_make import WGS84

    times = pd.date_range("2000-01-01", periods=3, freq="D")
    values = [[[1.0, 2.0], [3.0, 4.0]]] * len(times)
    # The grid says its coordinate system (WGS 84), as CF does: the template never assumes one.
    return xr.Dataset({"tas": (("time", "lat", "lon"), values, {"units": "K", "grid_mapping": "crs"}),
                       "crs": ((), 0, dict(WGS84))},
                      coords={"time": times, "lat": ("lat", [0.5, 1.5], {"units": "degrees_north"}),
                              "lon": ("lon", [0.5, 1.5], {"units": "degrees_east"})})


def regions() -> Any:
    """``inside`` lies within the south-western cell; ``west`` covers the two western cells whole."""
    import geopandas as gpd
    import shapely

    return gpd.GeoDataFrame({"name": ["inside", "west"]},
                            geometry=[shapely.box(0.2, 0.2, 0.4, 0.4), shapely.box(0.0, 0.0, 1.0, 2.0)],
                            crs="EPSG:4326")


FIXTURES = {"climatology_field.nc": field, "anomaly_field.nc": field, "anomaly_climatology.nc": day_climatology,
            "area_weighted_mean_field.nc": regional_field}
SHAPES = {"area_weighted_mean_regions.geojson": regions}


def write(folder: Path = SHIPPED) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, make in FIXTURES.items():
        grid = make()
        encoding = {str(v): {"zlib": True, "complevel": 9} for v in grid.data_vars}
        if "time" in grid.coords:
            encoding["time"] = {"units": "days since 2000-01-01", "calendar": "standard", "dtype": "int32"}
        grid.to_netcdf(folder / name, engine="h5netcdf", encoding=encoding)
    for name, make in SHAPES.items():
        (folder / name).unlink(missing_ok=True)
        make().to_file(folder / name, driver="GeoJSON", engine="pyogrio")


if __name__ == "__main__":
    write()
