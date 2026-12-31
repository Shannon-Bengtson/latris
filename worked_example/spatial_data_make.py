"""The small synthetic data the spatial worked example ships with (``worked_example/spatial_data/``).

Two daily fields on a grid of one-degree cells, four years long, and two catchments drawn over it:

- ``temperature.nc``: air temperature ``tas`` in kelvin: a seasonal cycle, warmer to the north, with
  weather that moves in from the west, and a warm spell in the southern catchment late in 2003.
- ``rainfall.nc``: rainfall ``pr`` in mm per day: wetter in winter and to the south, never below zero.
- ``catchments.geojson``: two catchments, ``upper`` and ``lower``, whose outlines cut across cells.

Every value is worked out from the date and the cell by formulas written here, with no random numbers, so
the files are what this module says. ``python -m worked_example.spatial_data_make`` writes them again;
``tests/test_spatial_example.py`` holds the committed files to what it makes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).resolve().parent / "spatial_data"
LATITUDES = [-36.5, -35.5, -34.5, -33.5]
LONGITUDES = [145.5, 146.5, 147.5, 148.5]
FIRST, LAST = "2000-01-01", "2003-12-31"

CATCHMENTS = {  # outlines in longitude and latitude, drawn as a hand would: across cells, not along them
    "upper": [(145.3, -34.9), (146.8, -33.2), (148.6, -33.4), (148.9, -34.6), (147.1, -35.2)],
    "lower": [(145.2, -36.8), (145.4, -35.1), (147.1, -35.2), (148.9, -34.6), (148.7, -36.9)],
}

# WGS 84 as a CF grid mapping, written out here rather than asked of pyproj, so the committed files don't
# change with its version. A grid says its coordinate system: the area-weighted mean never assumes one.
WGS84 = {
    "grid_mapping_name": "latitude_longitude",
    "semi_major_axis": 6378137.0,
    "inverse_flattening": 298.257223563,
    "longitude_of_prime_meridian": 0.0,
    "crs_wkt": ('GEOGCRS["WGS 84",DATUM["World Geodetic System 1984",ELLIPSOID["WGS 84",6378137,298.257223563]],'
                'CS[ellipsoidal,2],AXIS["latitude",north,ANGLEUNIT["degree",0.0174532925199433]],'
                'AXIS["longitude",east,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4326]]'),
}


def _times() -> Any:
    import pandas as pd

    return pd.date_range(FIRST, LAST, freq="D")


def _cf(times: Any, variables: dict[str, Any]) -> Any:
    import xarray as xr

    for _dims, _values, attrs in variables.values():
        attrs["grid_mapping"] = "crs"
    variables = {**variables, "crs": ((), 0, dict(WGS84))}
    return xr.Dataset(variables, coords={
        "time": times,
        "lat": ("lat", LATITUDES, {"units": "degrees_north", "standard_name": "latitude"}),
        "lon": ("lon", LONGITUDES, {"units": "degrees_east", "standard_name": "longitude"}),
    }, attrs={"Conventions": "CF-1.8", "title": "Synthetic data for Latris's spatial worked example"})


def temperature() -> Any:
    import numpy as np

    times = _times()
    day = np.asarray(times.day_of_year, dtype=float)[:, None, None]
    n = np.arange(len(times), dtype=float)[:, None, None]
    lat = np.asarray(LATITUDES)[None, :, None]
    lon = np.asarray(LONGITUDES)[None, None, :]
    seasonal = 288.0 + 6.0 * np.cos(2 * np.pi * (day - 15) / 365.25) + 0.8 * (lat + 35.0)
    weather = 2.5 * np.sin(n / 3.7 - (lon - 145.0) / 2.0) * np.cos(n / 11.3)
    spell = np.where((n >= 1400) & (n < 1420) & (lat < -35.0), 4.0, 0.0)
    tas = np.round(seasonal + weather + spell, 2)
    return _cf(times, {"tas": (("time", "lat", "lon"), tas,
                               {"units": "K", "standard_name": "air_temperature"})})


def rainfall() -> Any:
    import numpy as np

    times = _times()
    day = np.asarray(times.day_of_year, dtype=float)[:, None, None]
    n = np.arange(len(times), dtype=float)[:, None, None]
    lat = np.asarray(LATITUDES)[None, :, None]
    lon = np.asarray(LONGITUDES)[None, None, :]
    wet = 2.0 - 1.2 * np.cos(2 * np.pi * (day - 15) / 365.25) - 0.4 * (lat + 35.0)
    storms = 3.0 * np.sin(n / 5.1 - (lon - 145.0) / 3.0) * np.sin(n / 17.9)
    pr = np.round(np.clip(wet + storms, 0.0, None), 2)
    return _cf(times, {"pr": (("time", "lat", "lon"), pr,
                              {"units": "mm d-1", "standard_name": "lwe_precipitation_rate"})})


def catchments() -> dict[str, Any]:
    """The catchments as GeoJSON, in longitude and latitude (RFC 7946)."""
    features = []
    for name, points in CATCHMENTS.items():
        ring = [list(p) for p in points] + [list(points[0])]
        features.append({"type": "Feature", "properties": {"catchment": name},
                         "geometry": {"type": "Polygon", "coordinates": [ring]}})
    return {"type": "FeatureCollection", "features": features}


GRIDS = {"temperature.nc": temperature, "rainfall.nc": rainfall}


def write(folder: Path = FOLDER) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, make in GRIDS.items():
        grid = make()
        encoding = {str(v): {"zlib": True, "complevel": 9} for v in grid.data_vars}
        encoding["time"] = {"units": "days since 2000-01-01", "calendar": "standard", "dtype": "int32"}
        grid.to_netcdf(folder / name, engine="h5netcdf", encoding=encoding)
    (folder / "catchments.geojson").write_text(json.dumps(catchments(), indent=1) + "\n", encoding="utf-8",
                                               newline="")


if __name__ == "__main__":
    write()
