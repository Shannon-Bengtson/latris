# From gridded fields and regions to a bound table

A walk-through of the first whole spatial case: daily gridded fields and a set of regions, made into a
table of each region's anomalies and their lags, bound to factors of a model, with every step recorded,
tested and traced. Every command below is run, with its output, in the spatial worked example
([`worked_example/spatial_example.py`](../worked_example/spatial_example.py); its transcript is
[`worked_example/spatial_example_output.md`](../worked_example/spatial_example_output.md)). The design
behind it is [DATA.md](engineering/DATA.md). Grids need the `grid` extra and shapes the `geo` extra:
`pip install 'latris[data,grid,geo]'`.

## The data

The example ships its data, small and synthetic, in `worked_example/spatial_data/`
(`spatial_data_make.py` beside it says how each value is made): daily air temperature and rainfall as
NetCDF files on a grid of one-degree cells over four years, and two catchments as a GeoJSON file, their
outlines drawn across the cells. Each is registered as a dataset:

```bash
latris data add temperature.nc --name temperature
latris data add rainfall.nc --name rainfall
latris data add catchments.geojson --name catchments
latris data show catchments
```

A grid's registration says what the file holds (its variables, coordinates, calendar, coordinate system
and extent) and the shapes' says how many features of which geometry, their coordinate system and their
attributes; each lists what the file doesn't say. The bytes go to the data store, never into git.

## The recipe

Each field goes through three templates, which Latris copies into the project when a step uses one:

| Step | Template | What it does |
|---|---|---|
| `heat_normal` | `climatology` | the mean of each calendar day, by month and day, over the baseline years |
| `heat_anomaly` | `anomaly` | each day's value minus its calendar day's climatology |
| `heat_by_catchment` | `area_weighted_mean` | the anomaly's mean over each catchment, a row for each catchment and day |
| `heat_lagged` | `lag` | the anomaly three days before, within each catchment |

and the same for the rainfall, without the lag. The steps are added by command:

```bash
latris data recipe new catchments-climate
latris data recipe add-dataset catchments-climate temperature   # and rainfall, catchments
latris data step add catchments-climate heat_normal --template climatology \
  --input field=temperature --set first_year=2000 --set last_year=2003
latris data step add catchments-climate heat_anomaly --template anomaly \
  --input field=temperature --input climatology=heat_normal --keep
latris data step add catchments-climate heat_by_catchment --template area_weighted_mean \
  --input field=heat_anomaly --input regions=catchments --set key=catchment --key catchment --key time
latris data step add catchments-climate heat_lagged --template lag --input table=heat_by_catchment \
  --set column=tas --set order=time --set by=catchment --set periods=3 --set every=1D
latris data recipe output catchments-climate heat_lagged
latris data run catchments-climate
```

**The area-weighted mean** (`latris data template show area_weighted_mean` gives its whole docstring)
weighs each cell by the area of the part of it inside the region, on the sphere: a cell near a pole
counts for less than one at the equator, and a cell half inside counts half. It works the area out in
longitude and the sine of latitude, where a cell is exactly a rectangle and equal areas on the sphere are
equal. What it does at the edges is a setting: a missing value is left out and the rest of the region
weighted up (`missing=skip`) or makes the region's mean missing (`missing=missing`); a region not wholly
over the grid is refused (`outside=refuse`) or averaged over the part that is (`outside=ignore`).
Longitudes are compared as written, so regions from -180 to 180 over a grid from 0 to 360 are outside
it. It refuses regions in another coordinate system than the grid's rather than reproject either: that
is a step of its own, where the choice can be seen. The grid must say its coordinate system, as a CF grid
mapping (the example's fields name WGS 84); one that says none is refused, never assumed to be WGS 84.

## Looking, testing, binding, tracing

- `latris data map catchments-climate heat_anomaly --at time=2003-11-15` previews the anomaly on one day,
  and `latris data grid` gives its statistics over every cell, a slice and a cell's series; the
  climatologies are handed on uncomputed, so there is nothing stored to look at until a step is marked
  `--keep`. `latris data view catchments-climate heat_lagged` shows the table and the lag it added.
- Every template brings its own tests into the project, with small fixture files of its own: the
  area-weighted mean's include two cells weighed by their areas on the sphere against a number worked
  out by hand. `latris test run` runs them on the project's copy of each template's code.
- A binding says which column of which output measures a factor:
  `latris data bind "Earlier heat" catchments-climate/heat_lagged --column tas_lag3 --units K`.
- `latris data trace "Earlier heat"` follows the factor back through every step, with where its code
  came from and its tests, to the datasets and their fingerprints, and ends with what still needs a
  person: the steps' reviews, the datasets' checks and the binding's acceptance.
