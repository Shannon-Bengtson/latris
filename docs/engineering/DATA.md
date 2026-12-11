# Data — design

*Status: proposed. Nothing on this page beyond "What exists" is built. The significant choices it
needs are listed at the end ("Decisions this needs"), each to be settled in its own `decision` issue
before the work that depends on it. The code is the truth for what exists: `schema/datasets.py`,
`schema/data_actions.py`, `schema/data_versions.py`, `operations/datasets.py`,
`operations/_data_engine.py`, `server/routes/datasets.py`.*

## What it is for

A model's numbers come from three places: a person's judgement, a source someone wrote, and data.
The first two already carry provenance a reviewer can follow. Data should too, all the way from the
file someone was given to the number a model uses: which file, which steps, which person decided
each one, and proof that each step did what it says.

That matters more now that an AI can write data-processing code in seconds. Code written for the
occasion is fast, but the person relying on it can't know it is right without reading it, and
nobody does. Latris's answer is a different division of labour.

## The AI bar

**An AI may choose the steps. It doesn't write the code that runs them** (or when it does, the
step says so: "Two tiers of step", below).

The steps are a fixed vocabulary of operations, each implemented once in Latris, specified in
words, and tested against independently computed results. An AI (or a person) composes them into a
recipe. So a reviewer has two separate questions, and only one is theirs:

- **Was this the right step?** (An area-weighted mean over each catchment, a three-day lag, dropping
  rows with no reading.) That is a modelling choice. It is recorded like any other, as AI-proposed
  and unchecked until a person reviews it.
- **Was the step done correctly?** That is Latris's to guarantee, once, for every recipe that uses
  the operation. The reviewer doesn't read code.

This is the same bar the model engines meet through the replications ([REPLICATIONS.md](REPLICATIONS.md)):
a fault tree's top-event probability is trusted because the engine reproduces published results, not
because someone read the model's arithmetic. Every data operation is held to it:

1. **Specified in words.** What it does, including the cases people get wrong: missing values,
   the edges of a window, unsorted or irregular time, groups (places), ties, units, the calendar,
   cell areas on a latitude–longitude grid. The same text is the operation's help, its description
   to an AI (the chat connector, the CLI's `--help`), and its sentence in the report: described once
   (ARCHITECTURE.md → "Operations, described once").
2. **Typed parameters.** Each operation has its own parameter model, validated before it runs. A
   wrong or missing parameter is refused with a message, never defaulted silently.
3. **Tested against an independent computation.** Expected values computed another way (by hand
   for small cases, by a second implementation or a published reference for the spatial ones), plus
   property tests on the numeric ones (`tests/properties.py`) and the weekly mutation report.
4. **Checked as it runs.** Each step records what it did to the data: rows and columns before and
   after, values made missing, units in and out, the coordinate system. A step that does something
   its specification doesn't expect (a join that duplicates rows, a lag across a gap in time) says
   so in the recipe instead of passing it on.
5. **Versioned meaning.** A recipe records the latris version that ran each step. Changing what an
   operation computes is a change of what a number means, decided like any other (CLAUDE.md → "What
   an agent decides alone").

**Two tiers of step.** Some step will always be missing, and people (and AIs) will write code for
it. Forcing that work out of Latris altogether would end the record at Latris's edge, and the record
is the point. So a recipe holds two kinds of step, both recorded, told apart wherever a step is shown:

- **Operations**, held to the bar above: the implementation is trusted. Formulas over columns run in
  the restricted expression sandbox (`_safe_expr`) and are operations too.
- **Recorded external steps**: code run outside Latris (a script, a notebook cell, a pipeline). Latris
  keeps the code itself (readable, and hashed), the hashes of what went in and what came out, who ran
  it and with what, and marks the step unverified until a person has read it: the same rule as an
  estimate made outside (`analyse record-estimate`). Latris doesn't run it; a re-run that gives
  different bytes is reported as one.

The report says which tier each number rests on: "two operations and one reviewed script".

## What exists

- **`Dataset`** (`data/datasets.yaml`): a name, a location, columns (`ColumnSpec`: name, dtype, role,
  description), a licence. `source_type` (`file | url | database | api | synthetic`) and
  `storage_policy` (`committed | external | lfs`) are in the schema, but only `file` and `committed`
  are ever written: an upload copies a CSV or TSV into `data/files/` and commits it.
- **Operations** (`DataActionKind`, `_data_engine.py`): cleaning, transforms, feature
  engineering, reshaping, row and cell edits. Each rewrites the file in place and commits; an action
  log (`data/actions/<id>.yaml`) records it, and says of itself that it is "informational, not a
  replay mechanism".
- **Versions** (`data/versions.yaml`): a named snapshot is a git commit; restoring checks the file
  out from that commit.
- **Readers**: BN learning, SD calibration, effect estimation, survival fitting, impact, and the
  tests against data read a dataset by id. `AnalysisRun` records `input_dataset_ids` and the model
  commit.

What falls short, and why this page exists:

- **Not described once.** Only `data list`, `data show`, `data remove` (and `data add`) are commands.
  The operations, versions and restores are routes the app calls (`server/routes/datasets.py`),
  outside `@operation`: an agent, the CLI and the chat connector can't prepare data at all.
- **Below the AI bar.** Parameters are an untyped `dict`. `lag_lead`, `difference` and
  `rolling_window` work on row order: they neither sort by time nor group by place, so in a table of
  stations by date the first lag of one station is the previous station's last value. A rolling
  window takes `min_periods=1`, so its first values are means of fewer readings, unannounced.
  `standardize` divides by the sample standard deviation, stated nowhere.
- **Edits in place.** What a dataset *is* (a source and the steps applied to it) is lost; only what
  it has become is kept. Undo is a git checkout.
- **Runs don't pin data.** `AnalysisRun` has no data hash: a run is reproducible only because the data
  happens to sit in the same commit. Once data lives outside git, it isn't.
- **Tables only.** No grids, geometries, coordinate systems or time dimension.

## Sources

A source is a manifest entry, small and committed; its bytes may or may not be.

| Field | Holds |
|---|---|
| `kind` | `table` (CSV, TSV, Parquet), `field` (a gridded variable: NetCDF, Zarr, GeoTIFF), `features` (vector: GeoPackage, GeoJSON, GeoParquet, a shapefile uploaded as a `.zip` of its parts) |
| `storage` | `committed`: small, its bytes in git under `data/files/`, as today. `referenced`: a path or URL, the bytes outside git |
| `content_hash` | sha256 of the bytes; for a chunked store, a hash per chunk, so a check needn't read everything |
| metadata | tables: columns, types, units, missing-value markers. Fields: dimensions, variables, units, the calendar. Anything spatial: coordinate system, extent, time range |
| `source`, `licence` | where it came from and on what terms, cited like any other evidence |

**Standards rather than our own words.** The on-disk format stays ours (SCHEMA_NOTES.md →
"On-disk format is ours, by design"), but its metadata maps field for field onto Frictionless Table
Schema and Data Package for tables, CF conventions for gridded variables, and STAC's extent and
coordinate-system fields for anything spatial. A CF-compliant NetCDF file documents itself when it is
registered; a `datapackage.json` can be read or written.

**Git keeps what a person wrote or decided; bytes from elsewhere are referenced by hash.** The rule
that already holds for PDFs (SCHEMA_NOTES.md → "PDF storage policy"). Small data a person authors in
Latris (a table of expert scores) stays committed: "clone it and it runs" is worth keeping, and an edit
to it is a modelling decision. Anything above a size limit is refused for committing and registered as
referenced instead. A model whose referenced bytes are missing still opens; only a run that needs them
stops, naming the source, its hash and where it comes from. Bytes found but different from the hash
are never used quietly.

## Recipes

A derived dataset is its inputs (by hash) and an ordered list of steps; the steps are the operations
above. The action log becomes the definition of the data rather than its history.

- **Undo** removes or switches off a step. **A version** is the recipe at a commit: small in git
  whatever the size of the data.
- **A cell edit** is a patch step with its reason, so a hand correction survives re-running against a
  refreshed source, and the report can say "three values corrected by hand, and why".
- **The result** is cached under the hash of the inputs and the recipe, outside git; any reader gets
  the same bytes for the same recipe. Every `AnalysisRun` records the hashes it read.
- **Lineage** is a graph: sources, derivations, and the analyses that read them.

Existing projects keep working: a committed dataset becomes a source, and its current file the
starting point of a recipe whose steps begin from the change.

### Seeing each step

Writing a step is the part an AI does fastest; checking it is the part only the person can. So the
data at every step of a recipe can be looked at, and every step shows what it changed:

- **The data as of any step**: a table's rows, a field's map at a chosen time, features on a map with
  their attributes, each with summary statistics (for a grid on latitude and longitude, weighted by
  cell area).
- **What the step changed**, by kind. A table: rows and columns added or removed, the cells changed,
  each column's statistics before and after. A field: before, after and their difference as maps (the
  first two on one colour scale, the difference on a diverging one), the statistics before and after,
  the time series at a chosen cell before and after, and any change of shape: a dimension added or
  collapsed, units changed. Features: those added, removed, or whose geometry or attributes changed.
- **The step's own checks** (the bar, point 4) at the head of its change: "this step made 3% of the
  values missing", "this join matched 412 of 430 places".
- **A draft step** is applied and shown with its change before it joins the recipe; kept or discarded.
  An AI's proposed step arrives as a draft, so the person sees what it does before accepting it.

The change is an operation like any other (described once), so the command line and the chat get it
as numbers: an AI that adds a step reads what the step did, and says so. Take an anomaly: one step
computes a daily climatology (its baseline years and its treatment of 29 February stated), the next
subtracts it; the second step's change shows the raw temperature, the anomaly, and their difference
(the climatology), and its statistics show the mean moving from about 14 °C to about 0.

Every view is computed on a preview (below), never the whole data, so looking costs the same whatever
the size.

## From grids and features to the model's table

Most models read a table: one row per place and time. A few operations bridge the other kinds to it,
each a recipe step under the bar like any other:

- **zonal summary**: a field over polygons gives one row per place and time; the statistic is stated
  (mean, sum, area-weighted mean, share above a threshold);
- **sample at points**: a field at stations gives a row per station and time;
- **flatten**: a field on its own cells, under a mask (land only, a region), gives a row per cell and
  time;
- **time features**: lag, rolling window, difference and distributed lag, all by place and by time,
  never by row order; a gap in time is a gap, not the previous row;
- **neighbour lag**: `W·x`, each place's mean over its neighbours. The neighbour definition (grid
  contiguity, k nearest, a distance band, catchment adjacency) is a source of its own, with its
  reasoning, since it is a modelling choice someone can challenge;
- **join back**: a table of results onto features, for a map.

A time lag and a neighbour lag combine (`W·L²·x`: the neighbours' value two steps earlier). Only
lagged neighbours are offered at first: a value that depends on its neighbours' value at the same time
needs solving rather than computing, and is biased when fitted as if it didn't.

**Honest uncertainty on flattened data.** Rows from neighbouring cells and consecutive days aren't
independent. A fit that treats a million of them as a million observations reports intervals far too
narrow. Estimation from such a table uses standard errors clustered by place or block, or
block cross-validation, and states the effective sample size.

## Binding factors to data

A stored binding says that a factor is measured by a column (or a variable) of a source, in stated
units: *Turbidity* is `turbidity_ntu` in the derived table. Then the units are checked against the
factor's, estimation, calibration and the tests against data stop asking which column, and the report
can show which factors have data behind them and which rest on judgement alone.

## Scale

A daily global quarter-degree field is about a million cells by 1,800 days: around 1.9 billion values,
7.6 GB in float32, per variable; hourly is 24 times that. It stays tractable because the operations
are local:

- **Steps stream.** A lag needs the last few time steps and a neighbour lag a one-cell border, so a
  recipe runs chunk by chunk (`xarray` with `dask`) in bounded memory.
- **Fits sample.** Correlated rows carry little more information than a spatially blocked sample of
  them; for a linear fit the sums `XᵀX` and `Xᵀy` accumulate exactly, chunk by chunk.
- **Units are checked once.** A formula's dimensions are checked symbolically; the arrays it then
  runs on carry no units.
- **A working extent.** A model is built, fitted and checked on a working extent (one basin, one
  year) where every step is quick.
- **Previews.** A viewer, and every step's change, is served a sample of rows, a coarsened grid for
  one time step, simplified geometry; never the data itself.

**Running at full scale is not Latris's.** Anyone with hourly global data already has a pipeline
(xarray, dask, CDO, a cluster), and an AI will write more of them. Latris doesn't compete with it: the
full-extent run is a recorded external step, its code, inputs and outputs hashed, and its outputs
referenced as a source.

## Order of work

| | What | Needs |
|---|---|---|
| 0 | Data operations and versions under `@operation` (command, route and chat tool); typed parameters | nothing new: parity with the rest of Latris |
| 1 | Each operation brought to the bar: its specification, independent tests; lags and windows by place and time | 0 |
| 2 | Sources: `kind`, `committed` or `referenced`, content hash, standard metadata; runs pin data hashes | decision 1 |
| 3 | Recipes replace edits in place; the cache; lineage | decision 2 |
| 4 | Seeing each step: the data as of a step, what a step changed, draft steps; recorded external steps | 3 |
| 5 | Fields and features: register, read their metadata, previews and their changes | 4, decision 3 |
| 6 | The bridging operations and factor binding, built against a real spatial problem | 5, decision 4 |
| 7 | The equation model on fields: time and neighbour lags in formulas | 6 |

Steps 0 to 4 are worth doing for tables alone: every project with a CSV gets reproducible runs,
undo that isn't a checkout, its data steps in the command line and the chat, each step's effect shown,
and lineage in the report. Step 6 waits for someone's real problem rather than an imagined one.

Deliberately not built: a richer palette of buttons for authoring steps. People will ask for steps in
the chat; a step's form is generated from its typed parameters, and the effort goes into seeing and
reviewing steps instead.

## Decisions this needs

Each is a `decision` issue before the work that depends on it:

1. **The manifest**: its fields, the size limit for committed data, and how closely it follows
   Frictionless, CF and STAC.
2. **Recipes replace edits in place**: a change to stored data and the end of a behaviour (restore by
   checkout).
3. **Dependencies**, as an optional extra: `pyarrow` for Parquet; `xarray`, a NetCDF reader
   (`netCDF4` or `h5netcdf`), `zarr`, `fsspec` and (for chunked previews) `dask` for fields;
   `pyogrio` and `shapely` for features.
4. **The binding of a factor to data**: its schema, and how its units are reconciled.
