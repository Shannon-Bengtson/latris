---
title: Gridded Data
summary: Register a NetCDF file or a Zarr folder as a grid, run steps on it with xarray, and see what each step did to it.
place: data
---

## What a grid is

A grid is data on a lattice: temperature for every day at every latitude and longitude, say. It has variables (temperature), dimensions (time, latitude, longitude) and coordinates that say where and when each value is. Latris reads grids from NetCDF files and Zarr folders, and hands them to your steps as `xarray` objects.

Grids need a few more libraries than tables: `pip install "latris[grid]"`.

## Registering a grid

`latris data add tas.nc` (or a Zarr folder, `latris data add tas.zarr`) puts the bytes in the project's data store, outside git, and commits the registration, as for a table. For a grid the registration says what the file holds: its dimensions and their lengths, its variables and coordinates with their units, which coordinates are time, latitude and longitude, the calendar, the coordinate system and the extent. Latris reads these where the file follows the CF conventions, the common standard for climate and weather files.

What the file doesn't say is listed, never guessed: a variable with no units, a dimension with no coordinate, a time coordinate that names no calendar. `latris data add` prints these as "not found", and `latris data show <name>` shows them again. They are worth reading: a grid with no recognised latitude has statistics that aren't weighted by cell area.

A Zarr folder is many files. Each goes into the store, with one more object that lists them, so the folder is kept exactly and no file is stored twice.

## Calendars

Dates in the standard calendar reach your step as dates. Some climate models use other calendars: twelve months of thirty days (`360_day`), or no leap years (`noleap`). Latris doesn't convert those. The time coordinate reaches your step as the file has it, numbers such as "days since 2000-01-01", with the units and the calendar beside them, and the registration says so. If a step needs real dates from such a file, it converts them itself and hands numbers back.

## Steps on a grid

A step that reads a grid is handed an `xarray.Dataset`. A step that returns a `Dataset`, or a `DataArray` with a name, has made a grid. A step can also take a grid and return a table (a mean over each region, for instance), which is how gridded data reaches an analysis: analyses read tables.

```python
def to_celsius(temperature):
    """Air temperature in degrees Celsius, from kelvin."""
    out = temperature.copy()
    out["tas"] = temperature["tas"] - 273.15
    out["tas"].attrs = {**temperature["tas"].attrs, "units": "degC"}
    return out
```

A grid is handed over lazily: nothing is read from disk until your step, or Latris, needs the values, and then a piece at a time. So a grid larger than your computer's memory can pass through a recipe.

## Lazy grids, and keeping one

Because grids are lazy, a step usually returns a grid that hasn't been computed yet. Latris computes and stores it when it is for something: the step is one of the recipe's outputs, it has checks, or you marked it to be kept. Otherwise the grid is handed straight to the next step, and the run says the step's output was lazy: it has no fingerprint and no statistics, because nobody worked out its values for their own sake.

To look at a step in the middle of a recipe, mark it: `latris data step set <recipe> <step> --keep`. The next run computes it, stores it and records its statistics.

## Fingerprints and comparing

A grid's fingerprint is worked out from its values, its dimensions, its coordinates and its attributes. The same grid has the same fingerprint whether it came from NetCDF or Zarr, however it is split into pieces, and whether or not it is in memory. Any change gives another.

Two grids are compared at two levels. They are identical when their fingerprints match. They are equivalent when they have the same variables on the same dimensions and coordinates, and every value agrees to within a stated tolerance (one part in a billion unless you say otherwise). A grid whose latitudes run south to north, and the same grid with them north to south, are equivalent, not identical, and the comparison says why. When two grids differ, it says how many cells differ and where the largest differences are.

## Seeing what a step did

`latris data grid <recipe> <step>` shows the grid a step made the last time it ran successfully:

- each variable's statistics, over every cell. On a latitude and longitude grid the mean and the spread weight each cell by its area, since a cell near a pole covers less of the Earth than one at the equator; the view says which variables were weighted;
- a slice: one variable across latitude and longitude at one time. A large grid is coarsened to fit, each value the mean of a block of cells, and the slice says so;
- a series: that variable at one cell, along time;
- what changed, when the step reads one grid with the same dimensions and coordinates as its output: whether the two are identical, equivalent or different, how many cells changed, and the largest changes with where each one is. A step that reads several grids has them beside its output instead, even when one of them can no longer be shown (say its dataset was registered again since the run): the view names that one and why. A table or shapes the step also read doesn't count, unless that dataset was registered again since the run, when Latris can't tell what it held then.

`--at time=2001-01-02 --at lat=-30 --at lon=150` chooses the time of the slice and the cell of the series, at the nearest values the grid has. `--variable` chooses the variable. If you choose nothing, the view opens where the largest change is, so a change to a single cell in a large grid isn't averaged away in a coarsened picture.

The statistics, the counts and the list of largest changes are over the whole grid. Only the slice and the series are cut down for the screen, and they are labelled as such.

## A map preview

`latris data map <recipe> <step>` gives a map preview of a step's grid: what an app draws it with. It is one slice of a variable across latitude and longitude, coarsened to at most `--cells` values along a side (100 unless you say), with its bounds, its units, the time steps and the one shown, the range of its values and a suggested scale: sequential for values, or diverging around zero for a difference (a variable whose name says it is an anomaly, a difference or a change). It carries numbers, not colours: the app colours them. Longitudes stored from 0 to 360 come out from -180 to 180. `--variable` and `--at` choose the variable and where its other dimensions are fixed, as for the view.

A grid dataset has the same preview before any step has read it: `latris data map-dataset <dataset>`, with the same options, and `latris data map-dataset-series <dataset> --latitude LAT --longitude LON` for one cell over time. They read the file as it was registered and run nothing.

A preview has a cap (400 values a side, about a megabyte): a larger request is coarsened further, never refused, and says so. A grid on a rotated pole, in a projected coordinate system its `grid_mapping` describes (that needs pyproj, from `latris[geo]`), or with two-dimensional latitude and longitude is resampled onto regular latitudes and longitudes for the preview alone, and the preview says so: the grid itself is never reprojected. One whose place can't be worked out gives no preview and says why. A preview is made only from what is stored, so a lazy grid nobody kept gives none until the step is kept and run. `latris data map-series <recipe> <step> --latitude 15 --longitude 120` gives the values over time at the nearest cell. A grid a step made is stored in chunks that keep both quick: a slice across the map and a cell's series each read a few of them, even on years of daily values.

In the app, select a step that made a grid on the recipe and switch the centre to **Data**: the grid is on a map. **Input**, **Output** and **What changed** switch between the grid the step read (when it read another step's, which has a preview; a dataset has none yet), the grid it made, and the output less the input, cell by cell, when Latris compared the two and both previews are of the same cells, not coarsened (otherwise it says why). The slider moves through the time steps, and a click on a cell shows its values over time beside the map. A step that made shapes shows them the same way; under **What changed** its features are coloured added, changed or removed by the step's key, as `latris data shapes` lists them, and a click on a feature shows its attributes.

## Templates for grids

Three of the starter steps Latris ships work on grids (`latris data template show climatology`):

- `climatology`: the mean of each variable on each calendar day over the baseline years you give (`--set first_year=1991 --set last_year=2020`), at every cell. Days are matched by month and day, so 1 March is 1 March in a leap year and in any other. `leap_day` says what is done with 29 February: its own day (the default), counted as 28 February, or left out.
- `anomaly`: each value minus its climatology on the same calendar day, with the field and the climatology as its two inputs (`--input field=tas --input climatology=normal`). `leap_day` says whether a 29 February is matched to the climatology's 29 February, its 28 February, or left missing.
- `area_weighted_mean`: the mean of each variable over each region of a set of shapes, at every time, as a table with a row for each region and time (`--input field=anomaly --input regions=basins --set key=basin`, where `key` is the attribute naming each region). Each cell counts by the area of its part inside the region on the sphere, so a cell near a pole counts for less and a cell half inside counts half. `missing` says whether a missing value is left out (the rest of the region weighted up; the default) or makes the region's mean missing; `outside` whether a region not wholly over the grid is refused (the default) or averaged over the part that is. It takes a grid in latitude and longitude that says its coordinate system (a CF grid mapping its variables name), and refuses a grid that says none, or a variable that says none while another does, rather than assume one, and regions in another coordinate system rather than reproject either.

The climatology and the anomaly refuse a calendar other than the standard one rather than convert it, and the anomaly refuses a field and a climatology whose cells differ, or a day the climatology doesn't have, rather than leave values missing. Like the other templates, each brings tests of its own into your project (`latris test list`). They hand the step a small NetCDF file, copied into `tests/fixtures/` with them, in which the temperature depends only on the calendar day: its climatology is itself and its anomaly is zero, and a step that matched days by day of the year would fail. The area-weighted mean's are handed a grid of four cells and a GeoJSON file of regions, and check two cells weighed by their areas against a number worked out by hand.

The three, with `lag`, take two daily fields and a set of catchments to a table of each catchment's anomalies and their lags, bound to a model's factors: the spatial worked example does it end to end (`docs/SPATIAL_DATA.md` in the Latris repository).

## What isn't here yet

Regridding and reprojection are steps you write. Polygons and other shapes are a kind of data of their own (see the Shapes topic). A draft step that makes a grid (`latris data step try`) shows its statistics, not the full view.
