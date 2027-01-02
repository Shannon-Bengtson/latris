# Data — design

*Status: agreed direction (2026-12-16), built in the stages at the end of this page, each with its
issues. Built so far: the store, with every dataset's bytes in it and its registration in git, and a remote that a
project's objects are pushed to and pulled from (`latris data push`, `pull`); one loader that
every analysis and test reads data through (`operations/data_access.py`), a dataset or a recipe's output; and for
tables the recipe, built by command (`latris data step`), the runner and the record of each step's run
(`latris data recipe`, `latris data run`), with a
step's checks and what the runner observed it read, and a table step's view (`latris data view`: its output, and
what it changed where its key matches rows), and each step's fingerprint over its four identities, with a stored
result reused when it matches; a failed check
stops the run until the step or the check changes, with no way for a person to accept it (decided in
[#421](https://github.com/Shannon-Bengtson/latris/issues/421)), and a step that opens a file it wasn't handed,
connects or starts a process is stopped when the runner sees it (not every read is seen: "What a step read:
observed, not guaranteed"); and grids: a NetCDF file or a Zarr folder registered as a dataset of kind `grid`, steps
that are handed and return `xarray` objects, a grid's own fingerprint, two grids compared as identical or
equivalent, lazy outputs, and a grid step's view (`latris data grid`; "Grids", below). What it replaced is in "What this replaced". The order of work is
[#373](https://github.com/Shannon-Bengtson/latris/issues/373).*

## The position

**Latris is where you prepare data for a model.** Each step is code: a person's, an AI's, or a
template's. Latris runs it, shows what it produced, records what ran on what, and ties the result to
the model and its review. Work done elsewhere can come in, marked as claimed rather than recorded.

Latris runs the processing; it doesn't prescribe it. There is no fixed set of operations to choose
from: a step is any Python function. That is what keeps this finite. The operations people need have
no end; the things Latris does around a step do:

| | |
|---|---|
| **Yes** | running steps; a record of each run; the identity of data and code; a view of every step's output; tests on steps; review; binding outputs to factors; the trace in the report; a small set of template steps |
| **No** | a general library of operations; managed compute or scheduling; a GIS; a data catalogue |
| **At first** | Python only; data that feeds a model |

**What a recorded step is, and isn't.** It is captured and reviewable: which code ran, on which data,
with which settings, in which environment, producing what, and who has looked at it. It is not
thereby correct ("A recorded step that was wrong", below) and not thereby reproducible ("The identity
of data"). Latris claims what the record supports and no more. As with models
([MODEL_TESTING.md](MODEL_TESTING.md)), it never calls data validated.

**Who it is for first.** Someone who doesn't read Python and has an AI write the steps. So a step has
to be reviewable by its behaviour (its views, checks and tests), not only by its code. The code is
always there to read.

## The shape

```
datasets ──▶ recipe: step ─▶ step ─▶ step ──▶ outputs ──bound to──▶ factors in the model
(provenance)        each step: a function, its run record, a view of its output, its tests, its review
```

One system handles all data: a table typed in by hand, a CSV, a gridded NetCDF field, a set of
polygons. Three data types have views and identities of their own: a **table** (pandas), a **grid**
(xarray) and **shapes** (geopandas).

## No data in git

Git holds what a person wrote or decided: recipes, step code, the registration of each dataset, run
records, bindings, tests. It never holds data. Data lives in a **store**:

- **Content-addressed.** An object is named by the fingerprint of its content, so the same bytes are
  stored once, and a name can't point at changed bytes.
- **Local, with an optional remote.** The local store sits beside the project, outside git:
  `.graph-tooling/store/objects/<first 2 hex>/<remaining 62 hex>`, written and read by `repo/store.py`
  alone, its folder in the project's `.gitignore`. A fingerprint is written `sha256:<64 hex>`. A remote
  is a folder, a bucket or any place a filesystem library can reach; `push` and `pull` copy the
  objects a project's commit refers to. It is named in `data/remote.yaml`, committed: a place, never
  a credential (a URL carrying a user name, a password, a query or a fragment is refused). A remote
  is laid out as the local store is, `objects/<first 2 hex>/<remaining 62 hex>` under its place. An
  object is checked against its fingerprint as it arrives on either side, and a changed one is never
  kept. Nothing under an object's name on a remote is ever removed or written in place (a remote is
  shared, and no filesystem library acts "only if unchanged"): a name is given only by moving a
  checked copy onto it. A part of an object that a failed move leaves there is told by its length,
  replaced by the next push and refused by a pull
  (`repo/store_remote.py`; that a part may be left on the kinds of place whose move isn't one step,
  rather than removed, was decided in [#425](https://github.com/Shannon-Bengtson/latris/issues/425)). "The objects a commit refers to" is one function,
  `operations/data_remote.needed_objects`, which each kind of file that names stored objects extends
  (the step run records, each naming its output's object, and the datasets' registrations, each naming its bytes and the earlier ones in its history);
  it reads the commit, never the working files, so an uncommitted edit sends no data anywhere. This is the pattern DVC and Git LFS use: a pointer in git,
  the bytes in an object store.
- **Fetched when read, and kept under a size.** `pull` fetches everything a commit needs, which a
  machine with little disk can't hold. So a run asks for the objects each step reads just before the
  step runs (`operations/data_remote.ensure`): the bytes of a registered dataset when the run first reads
  it, and the output of an earlier step. Which objects those are is each kind of data's to say ("A kind
  of data", below): one object for a table or a NetCDF file, and for a table dataset registered from a
  CSV or TSV file that a step asks for lazily also the Parquet copy of its table ("Datasets", below; one
  registered from a Parquet file has no copy, and its own file is the object); for a grid's folder its manifest and then
  every file the manifest names, so the whole folder is here before it is opened. One the local store
  lacks comes from the remote, checked
  against its fingerprint as it arrives, with nothing kept of one that arrived changed or in part. With
  no remote set, or when the remote lacks it too, the read fails as before, naming the object (a
  dataset by its name, its fingerprint and where it came from). The remote is opened as `push` and
  `pull` open it, so a shared project's is reached with the member's short-lived credential; with nobody
  signed in, that is a remote that can't be used, and the step fails saying to sign in. Reuse
  means what it did: a step whose fingerprint matches an earlier run is reused when its output is in
  the store with its bytes unchanged, and an output that isn't here is fetched for that; when the
  remote can't give it whole and unchanged, the step runs again. The run's answer lists what it
  fetched. The size is the
  machine's setting, the environment variable `LATRIS_STORE_LIMIT` (bytes, or a number with a unit such
  as `20GB`), never the project's: a commit can't say how much disk a machine has. Past it, before each
  step and when the run ends, the objects used longest ago are removed (`store.trim`; an object's
  modification time is when it was last used), never one the step about to run reads, never one the run
  still reads from (a grid is opened lazily and stays open while the run lasts, and a lazy grid made from
  it reads its files steps later; the copy a lazily read table is scanned from), and never one the
  remote doesn't hold, whichever commit refers to it: before an object is removed here, what the remote
  holds under its name is read and hashed, since the right length proves nothing, and the object goes
  only when that is it. So an object that was never pushed is never removed, nor one whose copy on the
  remote is a part or has changed; nothing is removed when no remote is set or it can't be reached; and
  the store stays over its limit rather than lose bytes; `data store status` shows the
  limit and the use. With no limit set nothing is ever removed. Only a run fetches or removes: a view
  (`data view`) has a route, and nothing reached through the API makes the server reach a remote
  ([#403](https://github.com/Shannon-Bengtson/latris/issues/403)), so a view of a table that isn't here
  says so and names `data pull`. A folder remote says each of its own failures (a full disk, a locked
  file, a folder that can't be made or read) as the remote's, naming it, as the URL remote does, and
  the command line prints a store error in words.
- **A version is a fingerprint.** A dataset that changes gets a new fingerprint, and its registration
  keeps the history. A derived output's version is the fingerprint of the step run that made it. A
  name ("as submitted") can be given to any of them.

- **A folder is a tree.** A Zarr folder, and a grid a step made, is many files. Each is an object, and one
  more object, the manifest, lists each file's path in the folder with its fingerprint and size; the
  manifest's fingerprint names the tree. It is read by setting the folder out again for as long as it is
  being read (links to the objects where the system allows them, copies where it doesn't). The commit names
  the manifest, and the files it lists are needed with it: `push` sends them, and `pull` fetches the
  manifests first and then what they list (`operations/data_remote.TREES`).

A project cloned without its data still opens, reads and reports. Only a run that needs missing bytes
stops, naming what is missing and where it came from. Bytes that don't match their fingerprint are
never used quietly.

**A shared project's remote needs no key.** A project shared through the collaboration service can
keep its objects with the service, at a place that ends with the project's id and is the same for
every member. Nobody holds a key to it: `data push` and `data pull` ask the service, as the person
`latris sync login` signed in, for a credential that reaches this project's objects only and lapses
soon, hand it to the filesystem library, and ask again shortly before it lapses
(`operations/data_remote_shared.py`, `repo/store_remote.RenewedRemote`). It is held in memory for
the length of the command: never written to the project, to disk or into the environment, and kept
out of every message. A remote is the service's when the project is shared (its id is in this copy's
git configuration) and the last part of the place is that id, which is told without a network, so
someone who isn't signed in is told to sign in, and someone who isn't a member to ask the project's
owner. The service's answer names the place too, and its credential is used only for exactly that
place. Every other remote is reached as before, with what the environment holds
([#380](https://github.com/Shannon-Bengtson/latris/issues/380)).

## Datasets

A dataset is the data a project starts from: a file or a folder registered with Latris. (A *source*
in Latris is a cited reference; a dataset can cite one.) It is registered by Latris, not opened by a step: where it came from, its fingerprint, when it
was retrieved, its licence and citation, and its metadata. The metadata follows the standards that
exist: Frictionless Table Schema for tables (columns, types, units, missing-value markers); the CF
conventions for grids (dimensions, units, calendar), read from the file where it follows them;
extent and coordinate system as STAC writes them for anything spatial.

A table registered from a CSV or TSV file is kept in the store twice: the bytes it was registered with, and a Parquet
copy of its table, made when it is registered and named on the registration with the table's
fingerprint (`table_stored_as`, `table_fingerprint`; `operations/_table_copy.py`). The copy is what a
step that asks for the dataset lazily scans (below, "A large table, lazily"), and it is one of the
objects the project needs, so `data push`, `data pull` and `data store status` carry it. It is made a
batch of rows at a time and fingerprinted from the copy itself, so registering a table doesn't hold
the whole of it (the paragraph after next says the one kind of table for which it still does). A new version of the dataset has a copy of its own; the earlier versions keep their bytes
alone.

**A column has one type, whatever the file's size.** The one loader reads a CSV or TSV file whole and
settles each column's type from all of its values: whole numbers when every value reads as one,
otherwise decimals when every value reads as a number, otherwise true and false when every value is
one of the two, otherwise text, each value as the file writes it (`007` stays `007`). So a column of
codes that is mostly numbers with some text (`1017`, `1018`, `A17`) is text, in a file of three rows
and in one of three million. pandas left to itself reads a large file in parts and joins them, which
gave such a column numbers and text at once, a column no fingerprint covers and no step could be
handed; the loader turns that off (`low_memory`, in `operations/_tables.py`), and pandas then holds
the file's text while it reads, about the file's size more memory than before
([#518](https://github.com/Shannon-Bengtson/latris/issues/518)). Dates aren't parsed: a column of
dates is text. Nobody states a column's type when registering; a step that wants another type makes it.

**The copy is the table the loader reads, or it isn't made.** Everything else reads a dataset's bytes
whole through the one loader; a batch's type
comes from its own values alone. So the file is read twice, first only to see what each column is in
each batch, and the copy is made only where that settles the type the whole read gives:

- whole numbers throughout;
- whole numbers with gaps, which pandas reads as whole numbers and then holds as decimals; each batch
  is read and converted the same way;
- whole numbers and decimals: decimals, and the second reading reads the column as decimals, so each
  value comes from the file's own text by the reader the whole read uses, however many digits it is
  written with (`-0` among decimals is -0.0, and among whole numbers with gaps 0.0);
- whole numbers none of which is below zero, some past the signed 64-bit range: unsigned whole
  numbers;
- true and false throughout;
- true and false with gaps, which pandas reads as mixed values: a table with such a column has no
  fingerprint and so no copy, and is registered from what the batches counted;
- text wherever some batch is text, whatever the other batches read as, since values that don't all
  read as numbers in part of a column don't in the whole of it (the second reading then reads that
  column as text, so a batch of numbers gives each as the file writes it).

Batches with no value at all fit a column of decimals or of text. A file whose rows have a field
more than its header (pandas takes the first as an index, which no table has) and a file with no
rows are registered the same way. Where a batch's type doesn't say enough (decimals so large that
one may be a whole number past the signed range; a column that looks unsigned; a zero or a number
past 2^53 in a column that may be whole numbers with gaps or decimals written whole, `3.0`), the
file is read once more between the two, those columns as text, to see.

**One kind of table is still read whole**
([#535](https://github.com/Shannon-Bengtson/latris/issues/535)): one with a column that holds a
whole number past the signed 64-bit range and isn't unsigned throughout. That is such a number
among text, among missing values, among numbers below zero or among decimals, and any whole number
too large for an unsigned 64-bit type. What pandas makes of such a column depends on what else it
holds and in what order (a missing value kept as the text the file writes it with, or not; Python
numbers, text or decimals), and differs from one pandas to the next, so no batch's own values
settle it. Such a dataset is registered from the whole table, as every table once was, and its copy
is that table, stored with its fingerprint: nothing has to be settled, and only then is the whole
table held. It stays so, by decision
([#553](https://github.com/Shannon-Bengtson/latris/issues/553)): such files are rare, the only cost
is memory while one is registered, and reading that column alone, or giving it a rule of its own in
the loader, would add a second way of reading or change what datasets already registered read as.

A table with no fingerprint at all (a column
of true and false with gaps) has no copy, and a step that asks
for it lazily is served as below. A
dataset registered before the copy existed has neither field and is read as it always was;
registering the same bytes again gives it the copy. That is not a new version, but it is a change to
the registration, so a person's check of the dataset is cleared and a sign-off about it reads as given
for an earlier state (PROVENANCE.md → "What a sign-off covers"). Where pyarrow
isn't installed (it comes with the `data` extra; reading a CSV file needs pandas alone) a table is
registered without a copy, in batches all the same: its rows and columns are counted from them.

**A Parquet file is kept as it is** ([#494](https://github.com/Shannon-Bengtson/latris/issues/494); `operations/_parquet_tables.py`).
A table that is already a Parquet file (`.parquet`; its `format` is `parquet`) is registered as that
file: its bytes go to the store unchanged and no copy is made, since the file can be read in part
itself. Its registration names the file's own object as the one a lazy step scans (`table_stored_as`
is its `fingerprint`), its columns come from the file's schema, its rows from the file's metadata,
and its table's fingerprint is read a column of a row group at a time, so registering never holds the
table whole. The table is read one way, whole by the loader and in part at registration, so the two
agree for any file:

- the columns are the file's, in the file's order. What pandas wrote beside the schema (which columns
  were an index) isn't read, so an index pandas wrote is a column like any other, as it is to a step
  that scans the file;
- a whole number or true/false column stays what it is where a value is missing (pandas' nullable
  types), and is the plain type where none is, as the same data read from CSV is; a date is a datetime
  at midnight; a dictionary column is a category; a duration is a timedelta (its registered column
  type is `string`, as for any column that is none of a column's listed types).

So the same table registered from CSV and from Parquet has one table fingerprint, wherever its types
survive CSV. What isn't one table is refused when it is registered, saying why: a file that can't be
opened as Parquet, a nested column (a list, a struct, a map), a column of a type a table's
fingerprint doesn't cover (a decimal, a time of day, bytes), two columns of one name, and a folder of
Parquet parts. A Parquet file that says it holds geometry is GeoParquet, and is shapes (below,
"Shapes").

**One run, one fingerprint for a dataset.** The registration's fingerprint is the table's as it read
where the copy was made, and a step handed the dataset whole records the table as it reads here.
They are the same table unless the two machines' pandas read the file's types differently. Where
they differ, a run in which one step reads the dataset whole and another lazily fails at the second
of them and says so, rather than record both. Registering the same file again there replaces the
copy with the table as it reads there, in a commit that isn't a new version (a person's check of the
dataset is cleared, as when it first gets a copy), and the run then succeeds.

A dataset made elsewhere (a notebook, a GIS, an existing pipeline) is registered the same way, with
what produced it. Its lineage is **claimed**: Latris has the person's word, not a record. This is the
`imported` origin a result computed elsewhere already has.

### Grids

A NetCDF file or a Zarr folder is registered as a dataset of kind `grid` (`latris data add`; the `grid`
extra: `xarray`, `zarr`, `h5netcdf` with `h5py`, `dask`). Its registration says what the file holds, read
where it follows the CF conventions (`schema/grids.py::GridInfo`; `operations/_grids.describe`): its
dimensions, its variables and coordinates with their units and standard names, which coordinates are time,
latitude, longitude and height (by units, `standard_name` or `axis`), the calendar, the coordinate system
(`latitude_longitude`, or the `grid_mapping_name` the file gives) and, in latitude and longitude, the extent
in the order STAC writes a bounding box. What the file doesn't say is listed in `not_found`, in words, and
never guessed: a variable without units, a dimension without a coordinate, a time coordinate naming no
calendar, no coordinate system. The registration also records the grid's own fingerprint ("The identity of
data"), so a run needn't read the file to know what it is handed.

How a grid is read is fixed, since the fingerprint is of what a step is handed: fill values are missing
values and packed numbers are unpacked; a time coordinate in the standard calendar is dates; a variable whose
units are a duration stays a number. **A calendar other than the standard one isn't decoded** (`360_day`,
`noleap`): decoding it needs a library the extra doesn't bring, so the coordinate stays as the file has it,
numbers with their `units` and `calendar`, the same on every machine, and `not_found` says so. A step that
needs those dates decodes them itself and hands numbers back: a grid holding Python objects has no
fingerprint and is refused.

### Shapes

A GeoPackage (`.gpkg`), a GeoJSON file (`.geojson`), a GeoParquet file (`.geoparquet`, or a `.parquet` file
that carries GeoParquet's metadata) or a shapefile given as one `.zip` of its parts is registered as a dataset
of kind `shapes` (`latris data add`; the `geo` extra: `geopandas`, `pyogrio`, `shapely`). Its registration
says what the file holds (`schema/shapes.py::ShapesInfo`; `operations/_shapes.describe`): how many features,
counted by their geometry's type; how many have no geometry and how many an empty one; the geometry column's
name; the coordinate system, as an authority's code where it is exactly one (`EPSG:4326`) and otherwise as
its definition, with its name; the extent, in the layer's own coordinates and in the order STAC writes a
bounding box; and each attribute column's name and type (`columns`), typed as a table's fingerprint types
a column, which is how a step is handed it. All of it is under `shapes`, as a grid's is under `grid`: the
dataset's own `rows` and `columns` are a table's and stay empty, so nothing that reads a table's columns (a
binding of a column to a factor, the data an analysis is offered, factors suggested from columns) takes an
attribute of shapes for one, to be refused where the data is loaded (decided in [#500](https://github.com/Shannon-Bengtson/latris/issues/500)). What the
file doesn't say is listed in `not_found`, in words, and never guessed: a
shapefile with no `.prj` names no coordinate system. The registration also records the shapes' own
fingerprint ("The identity of data").

One reader reads them (`operations/_shapes.read`), since the fingerprint is of what a step is handed: the
layer as its file gives it, each coordinate as written, the attributes with the types the reader gives them,
the features in the file's order. A file holds one layer of shapes: one with several is refused, naming
them, and a part of a shapefile on its own (`.shp`) and a `.zip` without one are each refused saying what
to give. A `.parquet` file that doesn't say it holds geometry isn't shapes at all: it is registered as a
table ("Datasets", above).

**Latris reprojects nothing.** Shapes are registered, handed to a step, stored, described and drawn in the
coordinate system they came in; a layer that names none is handed on with none. A step that needs another
system reprojects in its own code (`to_crs`), where the choice is seen, reviewed and recorded, and the view
then says the coordinate system changed. The one exception is a map preview, which reprojects the copy it
draws, for display alone, and says so ("Map previews"). A template that combines shapes with a grid, or two sets of shapes,
refuses when their coordinate systems differ, naming both ("Templates").

**The extent across the antimeridian.** For a layer in longitude and latitude whose features lie on both
sides of the antimeridian, the extent is taken across it (its west greater than its east, as STAC writes
such a box; `crosses_antimeridian`) when the features fit within half the globe that way and don't as
written: islands either side of 180° get a box a few degrees wide, not one round the world. Longitudes are
compared as written and never wrapped. A feature more than half the globe wide (an outline drawn across the
antimeridian and not cut there, as RFC 7946 asks) can't be told from one that really is that wide, so it is
read as written and `not_found` says so. That the extent is taken across the antimeridian, and not written
smallest to largest, was decided in [#501](https://github.com/Shannon-Bengtson/latris/issues/501).

## Steps

A step is a plain Python function in the project, committed with it. It takes data and settings and
returns data. Its docstring says in words what it does and which choices it makes. It uses no
decorator, Latris's or anyone else's, so the file runs without Latris.

### A recorded step that was wrong

An anomaly step written while designing this:

```python
def anomaly(temperature, climatology):
    """Daily temperature minus the day-of-year climatology.
    29 February uses the climatology for day 60 (the mean of all 29 Februaries in the baseline)."""
    doy = temperature.time.dt.dayofyear
    return temperature - climatology.sel(dayofyear=doy)
```

Day 60 is 29 February in a leap year and 1 March in any other, so from March on every day-of-year
mixes two calendar dates; the docstring says something the code doesn't do. On a series whose
temperature depends only on the calendar day (true anomaly: zero), it is wrong on 1,824 of 2,192 days,
by up to 0.11 K, and its mean is still zero. Grouping by month and day gives zero everywhere. So:

1. A docstring is a description, not a contract.
2. Recording a step doesn't make it right: the record would have been complete.
3. Views and summary statistics miss errors of meaning. A test with a known answer caught it.
4. Someone who can't read the code can't confirm the docstring; their review is of behaviour.

### Checks and tests

- **A check** is a condition on every run's output: nothing became missing, the units are as stated,
  every date found its climatology day, no row was duplicated by a join. A failed check stops the
  step's output being used. A step lists its checks in its recipe entry: a
  built-in one by name with its settings (`no-new-missing`, `rows-unchanged`, `key-unique`,
  `columns-present`, `in-range`), or a function under `data/steps/` that takes the output and returns a
  list of problems. A run records each check's result. A failed check marks the output as failed: the
  steps downstream don't run and nothing reads it, until the step or the check changes. A person can't
  accept a failure as a decision about that run: the founder settled that it stays as built
  ([#421](https://github.com/Shannon-Bengtson/latris/issues/421)).
- **A test** is the Test stage applied to a step ([MODEL_TESTING.md](MODEL_TESTING.md)): what to
  give the step, what to read from its output, and a criterion that holds or doesn't. The same kinds
  apply, because a step, like a model, turns inputs into outputs: `direction` and `monotonic` (more
  rainfall never lowers the catchment total), `magnitude` (a share stays between 0 and 1),
  `extreme-condition` and `limiting-case` (a temperature that depends only on the calendar day has an
  anomaly of zero: the test above). The same rules hold: a test is a target with its own provenance;
  a run stands only while the test and the step are as they were; a changed criterion is a different
  test; a failure a person accepts is a decision about it. The report says which steps have tests and
  which have none. A test says what the step is given (a small table written in it, a fixture file of the
  project, which for a grid is a NetCDF file, or a registered dataset), what is read from its output (a
  column's value at a key, or a column's statistic; of a grid, a variable's at its coordinates) and the
  criterion; MODEL_TESTING.md → "Tests of a step" has the format and the rules.

## The recipe

A recipe is a committed file that names each step, the function it runs, where each of its data
inputs comes from, and its settings. The CLI, the chat and an app write it; nobody has to by hand: the
same operations (`operations/recipe_edit.py`; `latris data recipe new`, `data step add` and the rest,
CLI_REFERENCE.md → "Recipes") build one a change at a time, each held to the recipe check before it is
written, and none runs a step, so each has a route.

```yaml
id: recipe_01J…
name: regional-anomaly
datasets:
  temperature: dataset_01J…            # a registered dataset, by its ID, under the name steps use
  basins: dataset_01J…
steps:
  - id: step_01J…
    name: climatology
    run: steps/climatology.py:daily_climatology
    inputs: {temperature: temperature}
    params: {baseline: [1991, 2020], feb29: own-day}
  - id: step_01J…
    name: anomaly
    run: steps/anomaly.py:anomaly
    inputs: {temperature: temperature, climatology: climatology}
  - id: step_01J…
    name: regional
    run: steps/zonal.py:area_weighted_mean
    inputs: {field: anomaly, zones: basins}
    key: [basin, time]
  - id: step_01J…
    name: regional_lag3
    run: steps/lag.py:lag
    inputs: {table: regional}
    params: {column: anomaly, by: basin, order: time, periods: 3, gap: refuse}
    key: [basin, time]
outputs: [regional, regional_lag3]
```

- **One file per recipe**, `data/recipes/<name>.yaml`; step code is under `data/steps/`, and `run`
  names a file there and a function in it. The recipe and each step have an ID, and each step carries
  the provenance fields every authored thing does.
- **A step has a name, unique in its recipe**: what other steps, bindings, tests and reviews refer
  to. One function can serve several steps.
- **`inputs` are data and `params` are settings.** The function's signature is the contract: its
  ordinary parameters are data inputs and its keyword-only parameters are settings. Every argument of
  the function is one or the other, or has a default; a recipe whose wiring doesn't fit the function
  is refused before anything runs, and `latris data recipe check` says why without running anything.
- **`key`** says what identifies a row (`id`, a feature). A view of what changed needs it.
- **`outputs`** are the steps whose results a full run keeps, and the ones that can be bound.
- A recipe is a graph: steps branch and join. A list is how one output's lineage is shown.

**A hand edit is a step.** Correcting a cell, adding a row: a step with the correction and its
reason, so it survives a refreshed dataset and the report can say what was changed by hand, and why.

## Running a recipe

The runner is Latris's own. It runs the steps an output needs, in order, and
writes a record for each. Ordering steps is the easy part; these are the hard ones.

### What ran: four identities

| Identity | Covers | Doesn't cover |
|---|---|---|
| **Data** | every input and output, by a fingerprint defined for its type | types Latris doesn't know |
| **Settings** | the step's `params`, exactly, and the checks it lists with theirs | |
| **Code** | the step's file and every project file it imports, directly or through others; the project's commit, and whether anything was uncommitted | code loaded dynamically; compiled libraries |
| **Environment** | the Python version, the platform, every installed package and its version | how those packages were built |

A step's **fingerprint** is the four together, with the version of the runner's own rules. A stored
result is reused only when the whole fingerprint matches.

How each is taken (`operations/step_identity.py`):

- **Data**: each input's fingerprint, worked out before the step runs, so a step downstream of a change
  runs again only when what it is handed changed.
- **Settings**: one canonical text (keys sorted, each number as Python writes it), so key order and how
  a number was written in YAML can't change it; `1` and `1.0` stay apart, since a function can tell
  them apart.
- **Code**: the step's file and its checks' files, then every file each imports, anywhere in it (inside
  a function too), when the import names a file or a package folder under `data/steps/`, followed
  through packages and relative imports. It is found by reading the imports (`ast`), never by running
  anything. Each file is fingerprinted by its text, with Windows line endings read as `\n`. The project's
  commit, and whether any of those files differed from it, are recorded beside the code but aren't part
  of the fingerprint: the run's own record is committed, so the commit moves on every run. What isn't
  covered is said once in words, and every record carries the sentence.
- **Environment**: the Python version and implementation, the operating system and machine, and every
  installed distribution by its normalised name with its version.
- **Rules**: a number, raised when what a fingerprint covers or how the runner makes a result changes;
  every result stored before is then run again once.

A step is reused when an earlier successful run of the same step has the same fingerprint and its
output is still in the store with its bytes unchanged. Nothing is appended for it, and the run says it
was reused. A step renamed since runs again, so a reused record names the step as it is now. Latris's
runner records the code, the environment and the rules for every run; the fingerprint is missing only
when an input couldn't be read, and a record without one (or another writer's that couldn't establish
it) is never reused. `--fresh` runs every step.

### The identity of data

A fingerprint needs one defined way of turning data into bytes, for each type: a table's columns,
types and values, in row and column order; a grid's variables with their dimensions, coordinates and
attributes; shapes' geometries and attributes, in feature order. Anything else gets a weak fingerprint
only: it can pass between steps, but can't be a recipe's output, be bound to a factor, or have a view
beyond a summary.

**A table's fingerprint** is defined once (`operations/_table_identity.py`). A step's record gives a
dataset it read the fingerprint of the dataset's table, not of the file it was registered from. That
fingerprint is worked out from the table when a step is handed it whole, and read from the dataset's
registration (`table_fingerprint`) when a step asks for it lazily and scans the copy: the same rules,
applied a column of a row group at a time when the dataset was registered
(`table_fingerprint_batched`), and so the same fingerprint.

Two results are compared at two levels, and a report says which was reached: **identical** (the
fingerprints match) or **equivalent** (the same structure, values within a stated tolerance). A replay
on another machine is expected to reach equivalent; identical is reported when it happens, never
promised.

**A grid's fingerprint** is defined once (`operations/_grid_identity.py`), over the grid's own attributes and
then every variable, coordinates and data variables alike, sorted by name: whether it is a coordinate, its
dimensions in their order with their lengths, its type, its attributes, and its values in the order its
dimensions give. Numbers are read a slab at a time along the first dimension, so a grid larger than memory
can be fingerprinted, and the slabs' sizes change nothing. The order variables or attributes were added in
isn't part of it; the file it came from, its chunks and its compression aren't either. The order of a
variable's dimensions is, and so is the order along a coordinate: a grid whose latitudes run south to north
and the same grid north to south have two fingerprints, and compare as equivalent.

**A comparison** (`_grid_identity.compare`) says which level two grids reach and where they differ most. They
are *identical* with one fingerprint. Otherwise their structure is held together first: the same variables,
each on the same dimensions, each dimension the same length, the coordinates holding the same values. A
coordinate holding the same values in another order, dimensions in another order and numbers of another
width are lined up, and said. Then every cell is set against its counterpart: two numbers are within the
tolerance when they differ by no more than the absolute tolerance plus the relative one times the larger of
their sizes (relative 1e-9 and absolute 0 unless stated otherwise; the answer states them); two missing
values are the same, and a missing value and a number are not. The answer counts the cells that differ at
all and those beyond the tolerance, and lists the largest differences with where each is.

**Shapes' fingerprint** is defined once (`operations/_shapes_identity.py`), over, in this order: the
coordinate system (the code or definition above; nothing for a layer that names none); the geometry column's
name; each feature's geometry, in feature order, as WKB (ISO, little-endian, every coordinate at full width,
no SRID), a feature with no geometry marked apart from one whose geometry is empty; and the attribute table,
every other column by the rules of a table's fingerprint. The file the shapes came from, its format, its
layer's name and where the geometry column sits among the others aren't part of it. Feature order is, and so
is the order of a geometry's points: the same polygon started from another corner has another fingerprint.
The coordinate system goes in by its authority's code where it is exactly one, which reads the same on every
machine, and by its definition (WKT) where it has none: a custom or local projection. The definition is
written by the installed projection library (PROJ), and another version of it can write the same system
differently, so a layer in a custom system can have another fingerprint on another machine, and the steps
that read it run again there: a run too many, never a wrong reuse. Refusing such layers was the alternative
(decided in [#499](https://github.com/Shannon-Bengtson/latris/issues/499)).
A format can still change what is read, and then the fingerprint with it: a column's type is part of a
table's fingerprint, and GeoJSON gives a whole-number column at the width its values need (`int32`) where a
GeoPackage or GeoParquet gives the `int64` that was written; a shapefile shortens column names and holds
dates without a time. So one layer saved as a GeoPackage and as GeoParquet has one fingerprint, and saved as
GeoJSON it can have another, which a test pins (`tests/operations/test_shapes.py`).
Nothing is reprojected, rounded or repaired on the way, so two layers that draw the same and differ in a
coordinate's last digit, or in their coordinate system, have two fingerprints. Shapes a step made are stored
as GeoParquet (geometries as WKB), one object, read back and fingerprinted again before the record is
written.

A lazy grid (dask) isn't computed until asked for. In a full run, a step whose output is never
computed for its own sake has no fingerprint or statistics, and its record says so; `keep` on the step
forces it. As built: a grid still lazy when its step returns it is computed, as it is written to the store,
when the step is an output of the recipe, is marked `keep` (`data step add --keep`, `data step set --keep`),
lists checks (a check needs the values) or is the draft being tried; its fingerprint and statistics are then
of what the store holds. Otherwise the record says `lazy`, the grid is handed on as it is, and the step that
reads it records, as that input's fingerprint, the fingerprint of the run that made it ("a derived output's
version is the fingerprint of the step run that made it", above). Such a step has nothing stored to reuse:
when its fingerprint matches an earlier run's it isn't run, unless a step that reads it has to run, and
then its function is called again, under the same watch, with no new record. A grid in memory when its step
returns it is always fingerprinted and stored. A stored grid is Zarr (format 3), a tree in the store. **Its
chunks are Latris's**, whatever chunks the step's grid had: at most a million values each, cut so that a
slice across the map at one time and one cell's series over time each read a few of them, and about as much
as each other (`_grids.stored_chunks`). A grid handed over a time step a chunk, as many NetCDF files are,
would otherwise make a ten-year daily series read 3650 chunks. The chunks don't touch the grid's
fingerprint, which is of its values.

### What a step read: observed, not guaranteed

Python's audit hook sees some reads and not others. Measured:

| How a step reads | Seen |
|---|---|
| `open()`, `pandas.read_csv`, `numpy.loadtxt`; starting a subprocess; a network connection | yes |
| a `multiprocessing` pool started by forking or through a fork server (Linux's defaults), or on Windows | yes |
| `pandas.read_parquet` (pyarrow); NetCDF through `h5netcdf` and `h5py`; a file read inside a child process | no |
| a `multiprocessing` pool started with `spawn` on Linux or macOS (macOS's default) | no |
| a Zarr store a step opens itself (`xarray.open_zarr`): its `zarr.json` and chunks are read with Python's own `open` | yes |
| shapes through `pyogrio` (GDAL), whatever the format: a shapefile, a zipped one, a GeoPackage, GeoJSON | no |
| dask's distributed scheduler started inside a step (`LocalCluster`, with threads or processes): its first reads of the machine, its connections and its worker processes | yes: it is stopped before it starts |
| a `distributed.Client` connecting to a scheduler already running elsewhere | yes: the connection is stopped |
| a file read by a task on a distributed worker that is a thread of the step's own process (when observing only) | yes |

Zarr's files are read with Python's own `open`, so those reads are seen: a step handed a grid stored as
Zarr may read that grid's own files (the files of its tree), and any other file of the store is stopped.
The rows for Zarr, `pyogrio` and dask's distributed scheduler were measured with zarr 3.5, pyogrio 0.13
(GDAL 3.12) and distributed 2026.11 on Linux ([#372](https://github.com/Shannon-Bengtson/latris/issues/372));
`tests/operations/test_observe.py` holds the `pyogrio` row. A step that wants dask's distributed scheduler
can't start one: the runner computes a lazy grid with dask's own threads. Python's own standard library as
one zip (`python313.zip`), which `sys.path` names whether or not it is there, is Python's own: the import
system's look into it is neither stopped nor noted. So a record states one of two things, and which:

- **Observed.** On a person's own machine the record lists the undeclared reads the runner saw, and
  says it cannot see them all. Evidence, not a guarantee, and not a security boundary. A file is
  written by its path from the project's folder; one outside the project by its file name alone,
  marked `outside`, since the record is committed and a full path would put a path of the machine
  into it (so two outside files with one name are one entry). A process is written by its program,
  without its arguments, which can carry a password.
- **Isolated.** Where the run happens with only the recipe's declared data present and no network,
  no step could have read anything from outside the run. Within the run, a step reading data that is
  another step's is caught only when the runner sees it (the table above).

The design makes the declared route the easy one: a step is handed loaded data and has no reason to
open a file. It is also the only one. **A step reads only what it is handed:** data comes in at the top
of a recipe, under `datasets:`, and reaches a step as an argument (a large table lazily, so only the
part a step uses is read). When the runner sees a step open a file for reading, connect to the network
or start a process, it stops the step on that call, so the file isn't read, the connection isn't made
and the process doesn't start. The step's record fails with what it did and what to do instead (for
a file: add it under `datasets:` at the top of the recipe and pass it in as an input), the steps after
it don't run, and the steps before it keep their records. A step that catches the error is stopped all
the same. There is no way to allow a read.

The runner listens only while the step's function runs, after its module and the imports at its top
have loaded (so a library that starts a process as it loads doesn't count), and again while a lazy grid the
step returned is computed as it is written to the store: that is the step's code running, so it is held to
the same rule, and what it reads joins what the step was seen to read (the files being written, in an empty
folder of the store's, are the writing's own). A step's own chart
function is held to the same rule while it draws ("A step's own chart", below), and what it may read is
what its step may, and the step's output. Allowed while it runs:

- its code and the project files it imports: what the import system loads (told by who opened the
  file, never by its name, so data kept in a file named `.py` or under `__pycache__` is a read), and
  the source of a loaded module of the project's steps folder read as text (a warning quoting a
  line); a file there that no module was loaded from is data, and a read;
- what libraries read for themselves: the Python installation and its packages, the system's
  shared read-only data (time zones, public certificates, locale, file types; not the private keys
  kept beside certificates), and the few device and kernel
  files that say what the machine is (how many processors, how much memory, what the process may use;
  `_PSEUDO` in `operations/_observe.py` names each). Not the rest of `/dev`, `/proc` and `/sys`: this
  process's environment, say, is stopped like any other file;
- the files of the step's own declared inputs, by their exact paths, for a table handed over lazily
  ([#396](https://github.com/Shannon-Bengtson/latris/issues/396)) and for a grid, which always is (a lazy
  grid an earlier step handed on is still read from what that step read, so those files too): an earlier
  step's output is its store object, and so is a dataset's bytes; a grid stored as Zarr is the files of its
  tree. Reading them isn't noted in the record either. Any other store
  object, another dataset's among them, is stopped like any other file;
- writing, and reading back a file the step itself made (created, or emptied) while it ran: scratch
  files are a library's business. An open to empty a file that failed made nothing: reading the file
  after is a read. Opening a file that was there to read and change it is a read.

Opening a folder reads no data and isn't stopped. Looking a name up on the network is stopped like a
connection: it asks the network, and the step gets the answer. Python pairing two sockets of its own is
no connection and is neither stopped nor noted: where the system has no socket pair (Windows),
`socket.socketpair` connects a socket to a listener it has just opened on the loopback address, as
asyncio's event loop does to wake itself (Zarr reads and writes a grid through one); on Linux and macOS
the same call raises no event at all. It is told by the code that connected (that function of Python's
`socket` module) and the address (the loopback one): any other connection, to the loopback address
included, is stopped. A file opened to read by a relative name
is stopped, whatever is at that name where the step runs: it may name a file in a folder the step
opened (`os.open(name, dir_fd=…)`), and the event doesn't say which folder. The message names it by
its file name alone. Not stopped: writing by a relative name, opening a folder (`O_DIRECTORY`), and
Python's own folder walks (`os.fwalk`, and `shutil.rmtree` removing a temporary folder with folders in
it), which open a folder by name to list or remove it. A scratch file to read back goes in a
temporary folder, named in full. The rule catches what the runner sees, which is not every read (the table above): on a
machine where the run isn't isolated, a read through a compiled library or inside a process started
in a way the runner doesn't see gets past it. An isolated run adds a wall around the whole run: nothing
from outside the recipe's data is there to read. The rule's arrival raised the runner's rules
(`step_identity.RULES`), so a result stored before it is run again once.

### A large table, lazily

A table read whole only to keep one year, one region or two columns wastes memory and time, and on a
machine with a memory limit it fails. So a step can be handed a table **lazily**. It asks in its
signature, where the rest of its contract is: the data input is annotated as a pyarrow dataset.

```python
import pyarrow.dataset as ds


def one_year(table: ds.Dataset, *, year):
    """One year's levels, read without the rest."""
    return table.to_table(columns=["year", "site", "level"], filter=ds.field("year") == year).to_pandas()
```

- **What it is handed** is a scan over the input's Parquet object in the store, and over nothing
  else: that one file, by its exact path. Only the columns the step selects and the row groups its
  filter can't rule out are read. A row group is skipped by the smallest and largest value it holds
  of each column, so a filter saves most on a table stored in the order it filters by.
- **What asks** is the annotation `pyarrow.dataset.Dataset` on an ordinary parameter, under whatever
  name the file imports it. An input with any other annotation, or none, is a pandas table of the
  step's own, as before. An annotation on a setting asks for nothing. The recipe file says nothing
  about it: its format is unchanged.
- **What it returns** is a table, like every step: the step turns what it read into pandas.
- **The record is unchanged by laziness.** An input's fingerprint is the whole table's, however
  little of it was read, and the output is fingerprinted and stored as any other. A step gives the
  same output fingerprint lazily and eagerly when it returns the same table. Turning what it read
  into pandas is the step's own code, so that is the step's to see to. A table Latris stored (a
  step's output, a CSV dataset's copy) comes out of pyarrow's `to_pandas()` as the table a step is
  handed whole. A file registered as Parquet is scanned as it is, and pyarrow's defaults differ from
  the table handed whole in three places ("Datasets", above): a whole number or true/false column
  with a missing value (decimals or Python objects by default), a date (Python dates by default) and
  an index pandas wrote (restored by default). A step that wants the table as it is handed whole
  says so in its conversion: `to_pandas(types_mapper=…, date_as_object=False, ignore_metadata=True)`.
- **A check sees the whole input.** A check that compares the output with an input
  (`rows-unchanged`, `no-new-missing`) is given the same facts of an input handed lazily as of one
  handed whole: its rows and each column's missing values (a null, or a NaN in a column of floats),
  counted from the scan a batch at a time before the step runs, so the whole table is never held
  at once. They are counted only when such a check compares with that input, since counting reads
  every row. The scan's own reads go through pyarrow, so the runner's listening sees none of them
  (above, "What a step read").
- **The object is checked first**, like any read from the store: its bytes are re-hashed against
  their fingerprint before the scan is opened. That reads the file in blocks and keeps none of it.
- **A dataset** registered from a CSV or TSV file is in the store as those bytes, which
  can't be read in part, and as a Parquet copy of its table, made when it was registered (above,
  "Datasets"). A step that asks for the dataset lazily scans that copy, and its input's fingerprint
  is the one on the registration: the runner reads no table to prepare it, and only such a step has
  the copy fetched from the remote; a run handed to a host's runner carries it to the step there too
  (below, "Where it runs"). The copy is kept while the run scans it, whatever the store's
  limit. A dataset whose registration names no copy (registered before copies were made, or a table
  with no fingerprint), or whose copy is neither here nor on the remote, is read whole
  through the one loader, its table put in the store as Parquet once a run, and that is scanned.
  Either copy isn't one of the step's own files (above): the scan reads it through pyarrow, which
  the runner doesn't see, but a step that opens the copy itself is stopped like any other store
  object.
- **A dataset registered from a Parquet file** has no copy: the scan is over the dataset's own
  object, the file it was registered with, and the input's fingerprint is the registration's, the
  same one a step handed the table whole records. Nothing is put in the store to prepare it. That
  object is the dataset's registered file, so it is one of the step's own files, as it is for any
  step that reads the dataset.
- **The library** is pyarrow's own dataset scan. pyarrow is in the `data` extra already, for the
  stored tables, so nothing joins it. Stored tables are written with the row group size pyarrow
  already used (`operations/data_kinds.py::ROW_GROUP_ROWS`), now written out, so their bytes are as
  they were.

Grids are lazy by another route (dask, above): a step that asks for a grid, a dataset's or another
step's, as a pyarrow dataset is refused, its record saying to leave the annotation off and be handed the
grid lazily as xarray. Lazy table outputs aren't built.

### A kind of data

A step is handed tables, grids and shapes and returns one of them. The runner
itself doesn't tell them apart. Each kind has one place, a `Kind` in `operations/data_kinds.py`, and the
runner asks it everything that differs:

| The runner asks | A table | A grid | Shapes |
|---|---|---|---|
| how a dataset or an earlier step's output is opened and handed over | pandas, a copy of the step's own; a scan over its stored object when asked for as a pyarrow dataset | xarray, lazily | geopandas, a copy of the step's own, in the coordinate system it came in; asking for a scan is refused |
| its fingerprint | the table's | the grid's; for a lazy one, that of the run that made it | the shapes' own, which a dataset's registration recorded |
| which files the step may read because of it | its stored object | the files of its tree, through lazy steps too | its stored object |
| which stored objects it needs here before it is opened, scanned or verified (fetched from the remote when they aren't) | its object | a NetCDF file's object; a folder's manifest and every file it names | its object: a dataset's bytes as registered, an output's GeoParquet |
| which stored objects it still reads from while the run lasts (never removed to make room) | the copy a dataset asked for lazily is scanned from | every object of each grid the run has opened | none: shapes are read into memory |
| what a built-in check compares with | its rows and missing values | nothing | nothing |
| whether a step returned one | whatever no other kind recognises | an xarray dataset | a geopandas `GeoDataFrame` (a `GeoSeries`, or one with no geometry column or two, is refused saying what to return) |
| how the output is fingerprinted, stored and described in the record | Parquet, read back | Zarr, read back; left uncomputed when lazy and for nothing, otherwise computed under the runner's watch on what the step reads | GeoParquet, read back; the record's `shapes` says its features, geometry types, coordinate system, extent and each attribute's statistics |
| what its checks are held on | the table | what the store holds; a built-in check is refused | the shapes; a built-in check is refused |
| whether a stored output is still there to reuse | its object | its tree | its object |

A kind also says how it is named in a sentence and which command shows a step's output of it (`Kind.said`,
`Kind.view`: "step X makes shapes, not a table: `latris data shapes …`"), and what a dataset or a run of it
holds in a line, for a prompt that proposes a step (`Kind.registered`, `Kind.recorded`).

So a new kind is one `Kind`, registered, with its name added to the two closed lists a file can say
(`Dataset.kind`, `StepRun.output_type`): the runner doesn't change
(`tests/operations/test_data_kinds.py` runs a recipe through a kind the runner has never heard of). How a
step asks for an input is the annotation on its parameter, which the runner reads and the kind
interprets.

The kind never reaches the remote itself: it names the objects (`Kind.dataset_stored`,
`Kind.output_stored`, `Kind.in_use`), and the runner has them fetched and kept ("No data in git" → "Fetched
when read, and kept under a size"; `tests/operations/test_data_remote_kinds.py`).

Handing a run to a host's runner (below, "Where it runs") asks a kind more: which objects of the store hold
an input or an output (`Kind.objects`: a table's one; a Zarr grid's manifest and every file it lists; a
NetCDF grid's one; shapes' one); which fields of a record only an output of that kind fills (`Kind.own`: a
table's rows and columns; a grid's description and whether it was left uncomputed; the description of
shapes); whether a record that came back
describes, whole, an output of that kind (`describes`: a lazy grid's names its run's fingerprint, nothing
stored and no statistics); and the check of an output that comes back (`accept`: a table or shapes read
back, a grid opened; fingerprinted and described again, and the record must name that fingerprint and give
that description). `data_kinds.described` puts the first three together: a record describes one output of one
kind, whole, or none at all. `data_kinds.agrees` is how a description that came back is compared with the
one worked out again: the same throughout, except that a mean or a standard deviation, which another
machine may add up in another order, may differ by rounding (`ROUNDING`). What is stored is the
description worked out again, not the one that came back.

### The record

One per step, per run: the four identities; the output's fingerprint, type, shape and statistics; the
checks; what the runner observed and whether the run was isolated; why it failed, when it did (a step the
read rule stopped says what it did and what to do instead); who ran it, where, when, for how
long. The record doesn't depend on Latris's runner having written it: another writer (an import from
a notebook or a pipeline) writes the same record, saying what it could and couldn't establish. It
follows OpenLineage where that fits.

### Where it runs

Running a recipe is the command line's: no route of Latris's own runs a project's step code, so a
server that hosts Latris for other people runs none unless whoever hosts it adds a way to, isolated. The
way to is a **runner the host supplies** (`operations/recipe_runner.py`, `server/recipe_runner.py`). The
library says what a runner is given and what it gives back, and nothing about how the isolation is done:
that is the host's.

**Supplying one.** A server plugin (the `latris.server_plugins` entry point group) calls
`register_runner(app, runner)`, once. A runner is anything with these five calls (`Runner`):

| Call | Given | Answers |
|---|---|---|
| `submit` | a run request, and a way to read the bytes of each object of its inputs by fingerprint | a run id, at once |
| `state` | the run id | `queued` (with its place, when it can tell), `running` (with the step), `finished`, `failed` (with why) or `cancelled` |
| `results` | the run id, once finished | each step's record, the fingerprint of each output asked for (a table's object; a grid's manifest), and the drawing of each step's own chart asked for |
| `output` | the run id and the fingerprint of an object of one of those outputs (a grid's manifest, or a file it lists) or of a drawing's figure | that object's bytes |
| `cancel` | the run id | the run's state afterwards |

**Only when one is supplied** does the server have routes that run a recipe, try a draft step, combine
steps into one, and keep a draft. The four that run something hand it to the runner and answer with the
run's id at once; no step runs in the server:

- `POST /api/data/recipes/{recipe}/run` (body: `output`), as `data run`;
- `POST /api/data/recipes/{recipe}/steps/{name}/try` (body: the options of `data step try`, and `code`,
  below);
- `POST /api/data/drafts/{draft}/try` (body: `sample` and `listed`), as `data step try <draft>`: a draft
  that is already there is tried in place ("A draft tried in place", below);
- `POST /api/data/recipes/{recipe}/steps/combine` (body: `steps`, the consecutive steps to replace, and the
  options of `data step combine`), as `data step combine` ("A combine is two runs", below);
- `GET /api/data/runs/{run_id}`: the run's state and, once it has finished, what the command would have
  answered (`result` for a run, `tried` for a try or a combine);
- `POST /api/data/runs/{run_id}/cancel`;
- `POST /api/data/drafts/{draft}/keep`: what `data step keep` answers, and refused as it refuses.
  Keeping runs nothing: it adds the tried step and commits. It is here because only such a server can
  try a draft, so only it has one to keep.

With none, none of these exists, and `data run`, `data step try`, `data step combine` and `data step keep`
stay commands with no route (`tests/test_operation_parity.py::NO_ROUTE`).

**A draft tried in place** (`recipe_runner.start_try_draft`). `POST /api/data/drafts/{draft}/try` hands the
runner the draft's own step, as `data step try <draft>` runs it on a person's own machine ("A draft step",
below), and is refused as that command refuses: a draft whose recipe, code or data changed since is
discarded, and a combined draft is tried with the combine route. The note of the run carries the draft, and
once the run is settled that draft has the run: its ID, the files copied in for it and its step are as they
were, so a draft an AI wrote (`POST /api/data/drafts`) stays `ai-proposed` with the call's `source_id`, and
`GET /api/data/drafts` lists one draft throughout. A draft whose code was sent with an earlier try is tried
with that code again. If the draft is kept or discarded while the run is with the runner, the run is
`failed` and brings nothing back; a try the runner couldn't carry out, or whose results are refused, leaves
the draft as it was.

**A combine is two runs** (`recipe_runner.start_combine`). `data step combine` runs the draft and, to
compare with, the steps it replaces as they are ("Combining steps", below). Where the host runs steps,
both go to the runner, each as a whole request of its own: the draft in place of the last of the steps,
as a try is handed over, and the recipe as it stands, asked for that last step's output. Every step of
each runs there; nothing is reused from an earlier run, as nothing is for any handed-over run, and no step
runs in the server. The route refuses what the command refuses, before anything is handed over (steps that
aren't consecutive, no `run` for steps that aren't all `set_cells` on one key); its body has no `code`:
the combined step's function is one the project holds, or the `set_cells` Latris writes. The two are one
run to whoever asked, under the id of the draft's: `queued` until either starts, `running` until both have
finished, and `failed` or `cancelled` as soon as either is, the other then being asked to stop; cancelling
stops both. The results of each are held to their own request, as below, and **both are taken or
neither**: nothing of either is stored unless both hold, and nothing at all when a step the draft replaces,
its code or its data changed while they ran. What is left is the draft `data step combine` leaves, saying
whether its output is identical to the steps' and, when not, the first difference; when the steps
themselves failed, it says there was nothing to compare with. The keep route keeps it only when the
outputs were identical, as the command does, and it is discarded when a step it replaces changes.

**A try can carry the step's code** (`operations/pending_code.py`). A client of such a server has no
way to put a file under `data/steps/`, and none is given one: the try's body takes `code`, the path of
the step's own file from `data/` (`file`, as `steps/clean.py`) and what it is to hold (`text`), for a new
step's new file or an edited version of a step's file. The text is held to the recipe check as the file
would be, goes to the runner in the run request as that file's text (so a step the draft reads that runs
the same file runs the same text), and is kept with the draft. **The project's file is written only when
the draft is kept**, and committed with the step; until then the working tree is as it was, and a
discarded draft leaves nothing. The draft's fingerprint covers the text and also what the project holds
at that file (nothing, for a new one), so a draft is discarded, not kept over it, when the file appears
or changes after the try. A keep that fails puts the file and the recipe back as they were, in the
working tree and in the index, and the draft still stands. Only the step's own file can
be sent, of at most `pending_code.MOST` bytes, never together with a template, and never through a link
or to a place outside `data/steps/`. The command line has no option for it: there the file is edited
where it is.

**A run request is self-contained** (`schema/hosted_runs.py::RunRequest`): the recipe; for a try, the
draft step; the text of every code file the run's steps use (their own, their checks', and each project
file those import); the steps whose own chart is asked for, with each chart function's code among the
code files ("A step's own chart is drawn there too", below); each dataset they read, named by the
fingerprint of its bytes, with its kind and format (a grid kept as a Zarr folder is a tree in the store:
its manifest's fingerprint names it, and the request lists every object of it, each file the manifest
lists, so the runner is given them all); the steps whose outputs are asked for; the commit, and who
asked. **A table that a step of the run asks for lazily** ("A large table, lazily", above) also carries
the copy of its table its registration names, when the project holds one: the dataset's input names the
copy and the table's fingerprint (`table_stored_as`, `table_fingerprint`, as the registration names
them), and the copy is among the objects the runner is given (unless it is the dataset's own object, a
Parquet file's). So the step is handed a scan of the copy wherever it runs, and the runner reads no
table to prepare it. Which steps ask is read from each step file's text, as the run reads it once the
file is loaded; a step the text reading misses is still run lazily, over a table the runner reads whole
and stores first, as a run here does for a dataset with no copy. A dataset no step asks for lazily, or one
with no copy here, is in the request as it always was, and the two fields are left out of it. A copy only
the project's remote holds isn't fetched to make the request, as the dataset's own bytes aren't: a
request is made by a route, and nothing a route reaches makes the server reach a remote (#403). What the run
records is the same either way, and the server holds it to the same input fingerprint, the table's. It names no
folder, machine or project, and making one runs and imports nothing. So where a run happens is the
runner's business: the same machine now, other machines or many workers later, with the same records.
`recipe_runner.run_request` carries a request out in an empty folder with Latris's own runner, given
only the request and its inputs' bytes: it is what a host's sandbox calls, and it holds each step to the
read rule there too. Each input's objects go into that folder's store, checked against their
fingerprints, and its kind opens it as it would in a project; a lazy grid one step hands on is handed to
the next there, and its record names the fingerprint of its run, as a run here records it. Every step of a handed-over run runs: a stored result is reused only where its
fingerprint matches, and a fingerprint covers the environment, which only the runner knows.

**A step's own chart is drawn there too** (`RunRequest.charts`, `RunResults.charts`;
[#550](https://github.com/Shannon-Bengtson/latris/issues/550)). A chart function is a project's code, so
where the host runs steps it runs in the host's runner, under the same isolation as the step, and never in
the server. What a runner is sent: the request of a run of a recipe names, under `charts`, each step of
the run that names a chart of its own ("A step's own chart", below), and its code files include each of
those charts' files and every project file they import, as text, beside the steps' own. A try and a combine
ask for no chart, as `data step try` draws none, and carry no chart's code; a request that asks for none
is written without the key. `run_request` draws each chart asked for after its step, as a run in a project
does: handed the step's output and the inputs it names, under the read rule, recorded as failed when it
raises, returns no figure, makes one over the size cap or does what the rule stops, the step's record
untouched either way. A chart that isn't asked for isn't drawn, and a runner doesn't count its missing
file against the recipe. Every chart asked for is drawn, as every step runs: nothing is reused there.

What a runner may return: beside the records, one drawing for each chart asked for whose step made an
output (`ChartRun`, the line a run here appends to `data/charts.jsonl`), its `run_id` naming its step's
record in the same results; and, through `output`, the bytes of each figure a drawing names. **The drawings
are held to checks of their own** (`recipe_runner._charts_checked`), after the records have held, and one
at a time: a drawing is taken only when

- it is of a step whose chart the request asked for, once, under the step's and the recipe's own ids and
  names, naming the chart function the step names;
- it names the record of that step in the same results, which succeeded, and gives the output and the
  inputs that record gives, and the environment it ran in;
- the code it names is the chart's as the request has it (its file and what it imports), whole and nothing
  more, each file matching the text that was sent, under the same rules as this Latris's
  (`step_charts.RULES`), and its fingerprint is the one its chart, output, inputs and code give, worked out
  again here;
- a drawing that succeeded names its figure and the figure's size, no more than the cap, and the figure's
  bytes come back, match their fingerprint, are as many as the drawing says and read as a JSON object (no
  more than the cap is ever read); one that failed says why and names no figure.

**A drawing that fails any of these is refused alone, with the reason, and the step's own result still
stands**: nothing of that drawing is stored or appended, the run's records and every other drawing are
taken as they would have been, and the run is `finished`. A runner that raises while giving a figure loses
that drawing and nothing else. The refusals are kept with the server's note of the run (`charts_refused`:
the step the drawing named and why), for a day, on that machine. The drawings taken are appended to
`data/charts.jsonl` in the commit that appends the run's records, their figures stored with the outputs,
and the run's answer lists them (`result.charts`); who asked, the commit, which of the chart's code was
uncommitted, each drawing's id and the id of its step's record are the server's to say. What stays the
runner's word: what the chart was seen to read, when it was drawn and for how long, why a failed one
failed, and what the figure shows. Every field of a drawing is one or the other:
`tests/operations/test_recipe_runner_charts.py::HELD` lists them, and fails on a field nobody placed. A
runner that returns no drawings (one that draws none) has its run recorded as it always was.

**A sandbox can learn which step is at work.** `run_request` returns only when the whole run has ended, so
a caller that wants to say more than `running` gives it `on_step`: a function called with a step's name
just before that step runs, once for each step the run reaches, in order (for a run that stops at a failed
step, the names up to and including that step). That is what a runner's `state` answers as the step of a
`running` run. It is told nothing about progress inside a step, and the run doesn't depend on it: a
function that raises changes neither the run nor its records.

**Nothing a runner returns is stored unchecked** (`recipe_runner.accept`). The first time the run's
state is asked for after it finishes, under the project's write lock, every record is held to being the
one a run of Latris's own would have written for the request, and every output asked for to having come
back with it:

- each record must be of a step the run needed, once, under the step's own ids, name and settings, handed
  the request's data or the output of an earlier record; only the last may have failed, and every step a
  record's step reads must have an earlier record that succeeded (a failed record too: a run can't stop at
  a step it never reached);
- each record must say what code its step runs, whole and nothing more: every file of the request the step
  runs (its own, its checks' and what they import), each matching the text that was sent. It must say what
  environment it ran in, under the same rules as this Latris's (`step_identity.RULES`: the runner runs the
  same Latris), and its fingerprint must be the one its step, inputs, code and environment give, worked
  out again here. A step that failed because an input couldn't be read names no input and has no
  fingerprint;
- a record that succeeded has no error, describes, whole, one output of one kind
  (`data_kinds.described`), and gives the result of each check its step lists, in order, each of them
  passed. A record that failed says why, and either describes no output at all (the step raised) or a
  whole one that a check then failed on (or whose checks couldn't be run: it then gives none of them);
- an output may be left uncomputed (a lazy grid, handed on in the runner) only by a step that succeeded
  and that the run was not to compute: not an output of the recipe, not marked `keep`, not held to checks,
  and not asked for (`Running.computes`, as the runner itself decides it);
- each output asked for must be there: a record of a step the request asked for either failed before it
  made anything, or the results hold its output under the fingerprint the record stores it as, every
  object of it matching its fingerprint (a grid's manifest and each file it lists), and the whole read as
  what its record describes (`Kind.accept`): a table, with the step's key, of the record's own fingerprint,
  rows, columns and each column's statistics; a grid, opened from its objects, of the record's own
  fingerprint, with the dimensions, coordinates, variables and statistics its record gives. Both are
  worked out again from what came back (`data_kinds.agrees` allows a mean or a standard deviation to
  differ by rounding and nothing else to differ), and what is stored is the description worked out here.
  So a run is never recorded as having made an output that didn't come back;
- only the outputs asked for are stored: a recipe's outputs (or the one asked for) and its steps marked
  `keep`; for a try, the draft's and those of the steps it reads, which its view shows. Any other is
  never read, and its record is kept without it (`stored_as` is empty: the store doesn't hold it);
- who asked, the commit, which of the code was uncommitted and each record's id are the server's to say,
  whatever the records say.

What stays the runner's word, since only it was there: the environment it ran in, what each step was seen
to read, when it ran and for how long, a failed step's error, what each check found, whether the run was
isolated (below), the description of an output nobody asked for (a lazy grid's structure among them),
and, as for any run, that the output is what the step's code makes of its inputs. Every field of a record
is one or the other: `tests/operations/test_recipe_runner.py::HELD` lists them, and fails on a field
nobody placed.

Results that fail any of this are refused whole: nothing is stored, and the run is `failed`, saying
what was wrong. An accepted run of a recipe is recorded as `data run` records one (its records appended
to `data/runs.jsonl`, the drawings of its steps' own charts to `data/charts.jsonl`, and both committed);
an accepted try leaves a draft, as `data step try` does, and nothing
else. A runner that raises, or answers with something that isn't an answer (a state of another run
among them), gives the route an error
(`502`, `runner_error`), and the run can be asked for again. The server keeps a note of each run it
handed over under `.graph-tooling/runs/`, on that machine only and never committed, until a day after
the run ends.

**What `isolated` means for a run.** One sandbox serves a whole run, all its steps, not one per step.
A runner that runs the recipe with only its declared data present and no network says so in its
results, and every record of the run is then marked `isolated` (a record that says otherwise is
refused). So `isolated` in a record means the run, not each step, could see nothing but the recipe's
data; inside the run the read rule still stops a step reaching for anything it wasn't handed.
`run_request` marks its records as its caller says: only the host knows what its sandbox is.

Wherever the CLI does: today a laptop, over a small working extent or everything it can hold. Where
heavy work runs is the runner's choice, not the step's: a step uses dask's default threads, and a step
that starts its own process pool or cluster is stopped by the read rule like any other process. A
runner that hands dask a cluster, or spreads steps over workers, is later work; the run request above
leaves room for it. Same recipe, same record. A **working run** computes, keeps and shows every step; a
**full run** computes and stores the outputs and the steps marked `keep`.

## Seeing each step

Views go by data type, not by operation.

| Type | The output | What changed, where rows, cells or features can be matched |
|---|---|---|
| Table | rows, columns, each column's statistics; charts (histogram, bar, line, scatter) | rows added and removed, cells changed, statistics before and after; input and output charted on the same bins, categories or axes |
| Grid | a map at a chosen time, a time series at a chosen cell, statistics (weighted by cell area on a latitude–longitude grid) | before, after and difference maps |
| Shapes | a map with the attribute table | features added, removed or changed |

- **A view of change needs something to match on**: a table's `key`, two grids' equal dimensions and
  coordinates, shapes' `id`. A sorted table has the same shape and every row has moved. Without a
  match, input and output are shown side by side and it isn't called a change.
- **Exact and sampled are kept apart.** Over the whole output: statistics, checks, how many rows or
  cells changed, the largest changes and where they are. Sampled, and labelled so: the maps and tables
  on a screen. A rare, local change a sampled map would miss is in the list of largest changes, and
  the view opens there.
- **A draft step**, a new or edited one, is run on the working extent and shown before it joins the
  recipe: kept or discarded. A step an AI writes arrives as a draft.
- **Each input is shown by its own kind's view.** A table's view of a step that read a grid or shapes
  names the input's kind and the command that shows it, and says so of a lazy grid nobody kept.
- **The same numbers reach the CLI and the chat**, so an AI that adds a step reads what it did.
- A step can declare its own view where the default isn't the one that makes it reviewable.

The library computes what a view shows and writes it as a file anyone can open; an app draws it its
own way.

**For grids this is `latris data grid <recipe> <step>`** (`operations/grid_view.py`; the route
`GET /api/data/recipes/{recipe}/steps/{step}/grid`), a command of its own so that the table view's answer
keeps one shape. It reads the newest successful run's record and the grids that run stored, and runs nothing:

- **Statistics** are the run's own, over every cell: for each variable its cells, how many are missing, its
  smallest and largest value, its mean and its standard deviation. On a latitude–longitude grid the mean and
  the spread weight each cell by its area: the band between the midpoints to the neighbouring latitudes (the
  outer ones reaching as far beyond their centre as the midpoint on their other side, never past a pole), as
  the difference of the sines of its edges, times the cell's width in longitude when the longitudes aren't
  evenly spaced (between the midpoints to its neighbours, read round the circle, the outer ones as for
  latitude). The record says which variables were weighted. The spread is the
  weighted population standard deviation.
- **A slice** is one variable across latitude and longitude at one time (across its last two dimensions where
  the grid doesn't say which those are), coarsened to fit a screen by taking the mean of each block of cells,
  and labelled as coarsened.
- **The series** is that variable at one cell along time, thinned beyond 2,000 points and labelled so.
- **The difference** is given where the step reads one grid that shares the output's dimensions and
  coordinates: the comparison above, with the largest changes and where they are. A step that reads several
  grids, or one of another shape, has what it read listed beside its output, and it isn't called a change.
  Several grids are side by side whether or not each can still be shown: one that can't (its dataset was
  registered again, its stored object is gone) is named with why, never dropped so that the other is called
  the one it read. An input known to be another kind of data, a table or shapes, doesn't count: known from the
  record of the step that made it, or from a dataset of that kind not registered again since the run (one
  registered again may have held a grid when the run read it).
- **The view opens on the largest change**: with no place chosen (`--at`), the slice is of the time, and the
  series at the cell, where the largest change is, so a change to one cell isn't averaged away unseen.

The names of the command, its options and the parts of its answer, the tolerance's default, the stored
format (Zarr 3) and the manifest's layout are as built, and are confirmed or changed at the pull request
("Decided since").

**For shapes this is `latris data shapes <recipe> <step>`** (`operations/shapes_view.py`; the route
`GET /api/data/recipes/{recipe}/steps/{step}/shapes`), a command of its own for the same reason. It reads the
newest successful run's record and the shapes that run stored, and runs nothing:

- **The layer** is the run's own record, over every feature: how many, counted by their geometry's type, how
  many have no geometry or an empty one, the coordinate system and the extent, in the layer's own coordinates.
- **The attributes** are shown as a table's view shows a table: each column's type and statistics over every
  feature, and a sample of rows (`--sample`).
- **The drawing** is the geometries of the first features (`--drawn`, in the layer's order), as GeoJSON
  geometries in the layer's own coordinates, simplified so that a screen can hold them: no outline moves
  further than a thousandth of the layer's longer side, counting a box across the antimeridian by its real
  width. It says how many features it holds of how many, how many points of the stored ones, the tolerance,
  and whether anything was left out (`simplified`, `complete`): it is for looking at, never for measuring. A
  drawing that leaves no point out says its geometries are as they are stored. Latris draws no map: an app
  does, from this. The defaults (the first 200 features, a thousandth of the longer side) were decided in
  [#502](https://github.com/Shannon-Bengtson/latris/issues/502); nothing stored depends on them.
- **The change** is given where the step reads one set of shapes and something says which feature is which:
  the step's `key`, or else a column named `id` that both have and that names each feature once. It counts
  the features added, removed and changed, and of the changed, how many in geometry and how many in their
  attributes. A geometry has changed when its stored bytes differ, the same test as the fingerprint's, so a
  point moved by less than the drawing's tolerance still counts; the first of those are listed with their
  geometry's type and number of points before and after (`--listed`). What changed in the attributes is a
  table's change, with its largest changes. A coordinate system the step changed is said; geometries are
  still compared as stored, each in its own system, so the count is of geometries with other stored
  coordinates (every one that has any, after a reprojection; none, when a system is named over the same
  coordinates) and never says that anything moved. A step that read several sets of shapes gets no change,
  whether or not each of them can still be shown: a change against whichever one is left would be against
  an arbitrary input.
- **Without a match** (no key and no `id`, an `id` that repeats, several sets of shapes read, or none), what
  the step read is listed beside its output and it isn't called a change. A key the step declares that
  doesn't name each feature once is refused, as a table's is. A table or a grid the step also read is listed
  as not shown here.

The view of a step that made another kind of data refuses with the command that shows it (`data view` of a
step that made shapes names `data shapes`), so each view's answer keeps one shape. The names of the command,
its options (`--sample` and `--listed` as `data view` has them; `--drawn`) and the parts of its answer, the
stored format (GeoParquet with WKB geometries) and the drawing's tolerance are as built, and are confirmed or
changed at the pull request ("Decided since").

**For tables this is `latris data view <recipe> <step>`** (`operations/step_view.py`; the route
`GET /api/data/recipes/{recipe}/steps/{step}/view`; `--html` for the file). It reads the newest successful
run's record and the tables that run stored, and runs nothing. What it settles that the list above leaves
open (the names of its options and of the parts of its answer, and how the largest changes are ranked, are
as built and are confirmed or changed at the pull request, as "Decided since" has it:
[#423](https://github.com/Shannon-Bengtson/latris/issues/423),
[#424](https://github.com/Shannon-Bengtson/latris/issues/424)):

- **The change is against one input.** A step that reads several tables has them side by side with its
  output.
- **The run's check results are part of the view** (`checks`, the record's own list): what each check
  the step lists found on the output shown. They are read from the record; no check is run again.
- **A key must identify a row of the output**, since that is what a step's `key` says: a key that names
  more than one is refused, with the duplicated keys named. A key that can't match the *input's* rows (no
  such column there, another type, more than one row with one key, as before a step that removes
  duplicates) gives side by side, saying why.
- **A cell is changed when its value is**: a missing value equals a missing one and nothing else; two
  numbers of one type are compared exactly at that type; a category is its value. A column's type
  changing is said on the column, not counted as a change to each cell.
- **Largest means the largest absolute difference between two numbers**, ranked over every changed cell
  of the whole table by the difference shown: exact for two whole numbers, however large. A change with no size (to or from a missing value, text, a date) is listed apart, in
  row order.
- **The input must be the table the run read**: a step's stored output with the recorded fingerprint, or
  the dataset when its fingerprint still matches. Otherwise the view shows the output alone and says why.
- **The sample is the first rows**, in the table's order.
- **The step's own chart is listed beside its output** (`own_chart`; none when the step names no chart),
  read from the drawings' records and running nothing. It is the drawing `data chart --own` gives, chosen
  the same way: of the run the recipe would reuse now, or else of the step's newest successful run
  (`run_id` says which). It gives the function as the recipe names it, its `state` (`made`, with the
  figure's fingerprint and size; `failed`, with why; `not_drawn`, when no drawing of that run's output is
  recorded yet), whether it is `current` (drawn by the chart's code as it is now, of a run the recipe would
  reuse) and whether the figure is `stored_here`, so an app asks only for a figure that is there. The
  standard charts aren't listed: `data chart` suggests one from the columns named.

**Charts are `latris data chart <recipe> <step> <column>...`** (`operations/charts.py`; the route
`GET /api/data/recipes/{recipe}/steps/{step}/chart`), from the same record and stored tables, running
nothing. A chart is **Plotly**'s: the library boils a table down to the numbers a chart needs and builds a
Plotly figure from those numbers alone, kept as Plotly's JSON, which an app shows with Plotly's browser
library (zoom, pan, hover, selection, hiding a series, a picture to download). The format is one, made
from any table (`chart_table`), so the same charts can serve a model's results later.

- **Four kinds**, suggested from the columns' types: a number, a histogram (counts over every row, on
  edges by one stated rule); a category, a bar (counts over every row, the 30 largest and the rest as one
  "other"); a time and numbers, a line (thinned beyond 2,000 points a series by keeping each stretch's
  lowest and highest point, so peaks and dips survive); two numbers, a scatter (every row up to 5,000,
  otherwise a sample that is the same each time). Another kind can be asked for where it fits: a line
  against a number, or against an ordered category in its order. Beside its input, a line's two sides must
  draw against the same kind of column, and two ordered categories must agree on their order: one axis is
  merged from both, or the chart is refused.
- **Exact, thinned and sampled are kept apart** here too: histogram and bar counts are over every row,
  and the figure carries a note saying which it is. The numbers travel beside the figure, so the command
  line and the chat read the same ones.
- **Input and output together** are summarised on the same bin edges, categories and axes and drawn in
  one figure, the input in grey, so they can be compared honestly.
- **Colours are an app's.** A figure carries no look of its own (an empty template) beyond the input's
  grey: it is data, not a picture, so colours and layout can change without recomputing anything. A
  table carries no units yet, so axes are titled with column names.

What it settles as built (the names of its options and of the parts of its answer, the bin rule, how a
bar's categories are ranked, the thinning and the sample) is confirmed or changed at the pull request, as
"Decided since" has it.

### A step's own chart

The four charts won't fit every step, so a step can come with **its own chart** (#401): a function under
`data/steps/`, written with Plotly by a person or an AI, so whoever reviews the step sees it the way that makes
it reviewable. The step names it as it names its function (`chart: steps/charts.py:levels`; `latris data step
set <recipe> <step> --chart FILE:FUNCTION`, `--clear-chart` to take it off). Its first parameter is handed the
step's output; each other ordinary parameter that names one of the step's inputs is handed that input, a copy
of its own; it has no settings. It returns a `plotly.graph_objects.Figure`. The recipe check reads its
signature from the file's text and refuses one that can't be called so (problem kind `chart`).

**A chart is kept in a file apart from the step's code.** A step's code is its file, its checks' files and
every project file those import ("each file is fingerprinted by its text"), so a chart in one of them
couldn't be changed without changing the step: the step would run again and its review would be cleared.
The recipe check refuses a chart there (the same problem kind), saying to move it to a file the step's code
doesn't import, so `data run` and `data step set --chart` refuse it too. The chart's file may import the
step's: that changes nothing about the step.

- **Drawn after the step, by the runner, under the step's rule** ("What a step read"): a chart that opens a
  file to read, connects or starts a process is stopped there, and what it was seen to read is recorded.
  Its code is loaded as a step's is.
- **A drawing has a record of its own** (decided in
  [#537](https://github.com/Shannon-Bengtson/latris/issues/537)): a `ChartRun` appended to `data/charts.jsonl`,
  committed with the run and never edited (written and committed as a run's record is). Its shape:
  the drawing's `id`; `step_id` and `step`, `recipe_id` and `recipe`, and `recipe_commit`; `run_id`, the run
  of the step whose output it drew, with that `output`'s fingerprint and the `inputs`' fingerprints; `chart`, the function
  as the recipe names it, and `code`, the fingerprints of its file and of every project file it imports;
  `succeeded`, with `figure` (the figure's object in the store) and `size` (its bytes), or `error` (why it
  failed); `observed`, what the runner saw it read and what the read rule stopped; `fingerprint` and `rules`,
  its identity; and who made it, where and when, as a run's record says them (`author`, `environment`,
  `started_at`, `duration_seconds`). The figure is Plotly's JSON, an object in the data store like a step's output, pushed and pulled
  with the rest. A step's records are untouched: reusing a step still appends nothing.
- **Its identity** is the step's output and inputs, by fingerprint, the chart function as named, and its code
  (its file and every project file it imports, taken as a step's code is), with the version of its rules
  (`step_charts.RULES`). Changing only the chart draws again from the stored output without running the step;
  an unchanged step and chart reuse the stored figure and append nothing. A failed drawing is never reused, as
  a failed step isn't: the next run draws again. `--fresh` draws every chart.
- **A chart that fails doesn't fail the step.** One that raises, returns anything but a figure, makes a figure
  larger than `step_charts.MOST_BYTES` (a megabyte of JSON: summarise before charting) or is stopped by the rule
  is recorded as failed, and the step's output stands and the run goes on.
- **Only of a table.** A step that made a grid or shapes has its drawing recorded as failed, saying so.
- **`latris data chart <recipe> <step> --own`** gives the figure its chart drew of the step as it stands,
  from the records and the store; it runs no function, so it has a route (the same as `data chart`'s). The
  step as it stands is the run a `data run` would reuse now (`recipes.standing_run`: the step's present
  fingerprint, looked up among its runs without running, loading or fetching anything), and the figure is
  the newest drawing with the identity a run would look for: that run's output and inputs and the chart's
  code as it is now. So it is the figure the last run drew or reused, which isn't always the newest line of
  the log: when the chart's code, or an input the output doesn't depend on, goes back to what it was, the
  run reuses the earlier figure and appends nothing, and `--own` gives that one (the answer's `run_id` is
  the run it was drawn of). Where no drawing has that identity (the chart was edited and the recipe not run
  since) it gives the newest drawing of that output by the chart the step names; where the step itself would
  run again, or that can't be told here, the newest drawing of its newest successful run's output. The answer is the one a standard chart has, with the figure in the same place
  (`chart.figure`, the same Plotly JSON; `chart.kind` is `own`), so one renderer draws both; `own` names the
  drawing. A drawing that failed is refused with why it failed, as one not yet made is.
- **A chart is a way of looking at a step, not part of what a review of it covers** (the founder,
  2026-12-29; "Trust"). The chart function and its code are not in the step's definition, so naming, changing
  or removing a step's chart leaves the step's `checked` and every sign-off standing, however the change is
  made: `data step set --chart` or `--clear-chart` alone clears nothing (and an AI agent's leaves the step's
  origin as it was), and neither does an edit to the chart's file or to the recipe by hand. A recipe's file
  has no `chart` key for a step that names none. Who drew a figure, where and when is on its own record.

Where a host runs the recipe, its runner draws the chart too, and what it returns is checked before it is
stored ("Where it runs" → "A step's own chart is drawn there too"). The step's view
says where its own chart stands (above, "For tables"). The names (`chart`, `data/charts.jsonl` and its keys, `--own`,
`--chart`, `--clear-chart`) and the size cap are as built, and are confirmed or changed at the pull request ("Decided
since").

**Map previews are `latris data map <recipe> <step>`** (`operations/map_preview.py`; the route `GET
/api/data/recipes/{recipe}/steps/{step}/map`), from the same record and the stored grid or shapes, running
nothing. A grid's view and a shapes view draw for a person; a map preview is the **one format** an app draws
any grid or shapes Latris holds with, so one map can show a step's output today and a model's results over
places or a grid later. It is made from any grid (an xarray `Dataset`, `grid_preview`) or shapes (a
`GeoDataFrame`, `shapes_preview`), by one function each, not only from a step's output.

**A registered dataset has the same preview**: `latris data map-dataset <dataset>` (`GET
/api/datasets/{dataset}/map`) for a grid or shapes dataset, and `latris data map-dataset-series <dataset>`
(`GET /api/datasets/{dataset}/map-series`) for a grid dataset's cell over time, with the options of `data map`
and `data map-series`. They read the bytes the dataset is registered with, as a step is handed them, so a
dataset and a step that passes it on unchanged give the same values and bounds; the answer names the
dataset and the fingerprint of those bytes where a step's names its run. A table dataset is refused, saying
which command shows it, and a dataset whose bytes aren't in this machine's store gives no preview and says so.
An app can then draw a dataset before any step has read it, and a step's dataset input beside its output.

- **Values, not colours.** A grid preview is the numbers of one slice of a variable across latitude and
  longitude, coarsened to a stated budget of values a side (missing ones marked), with their bounds, the
  variable's name and units, the time steps and the one shown. A shapes preview is simplified geometry as
  GeoJSON with each feature's attributes, and optionally a value per feature to colour by. Each carries the
  range of its values and a suggested scale: `sequential` for values, `diverging` around zero for a
  difference (a variable or column whose name, `long_name` or `standard_name` says it is an anomaly, a
  difference or a change). **Colours are the app's**, so a colour control and live adjustment of the scale
  can come later without changing the format.
- **Labelled as a preview**: `how` says how far it was coarsened or simplified, and that it is not for
  measuring. The range is over every cell of the slice, or every feature, not over what is drawn.
- **In latitude and longitude, longitudes from -180 to 180** (a grid stored from 0 to 360 comes out
  shifted; a feature wholly east of 180 is moved a turn west, and one across the antimeridian, whether it
  runs past 180 or jumps from 180 to -180, is cut there into two parts, as GeoJSON asks).
- **Reprojected or resampled for display only.** A preview is the one place Latris puts data into another
  coordinate system, and only the copy it draws; the data, the store, the runner and every view stay as
  they were ("Shapes"), and `how` says what was done. Shapes in a projected system are reprojected into
  latitude and longitude. A grid on a rotated pole (CF `rotated_latitude_longitude`, worked out by Latris),
  in a projected system its `grid_mapping` defines (through pyproj, which the `geo` extra brings), or with
  two-dimensional latitude and longitude coordinates is first coarsened along its own rows and columns as
  any grid is, then **resampled** onto as many regular latitudes and longitudes: each value the nearest
  block's where the system's transform is known, otherwise the mean of the blocks that fall in it (a gap
  inside the grid filled from its neighbours, never beyond its edge). The range is still over every
  stored cell. A grid whose place can't be worked out (no `grid_mapping` and no coordinates that say they
  are latitude and longitude, or a `grid_mapping` that can't be read) gives no preview and says why. So
  does an empty grid, one with no values along one of its dimensions: there is nothing to draw, and it
  says along which.
- **A stated cap**: at most 400 values a side, 5000 features, and about a megabyte of JSON. A larger
  request is coarsened or simplified further (then the last features left out), never refused, and says so.
- **From stored data only.** An output that wasn't kept (a lazy grid never computed) or isn't in this
  machine's store gives no preview and says what to do first; a preview never runs a step's code, so a
  server can give one.

`latris data map-series <recipe> <step> --latitude --longitude` (`GET …/map-series`) is a grid cell's values
over time, for the app to show beside the map: on a grid not in latitude and longitude, of the cell nearest
there in the grid's own coordinates. It reads only the chunks along that cell's place, a few on a stored
grid (above, "Grids"). Drawing, colour maps and tiles are an app's.

**A draft step is `latris data step try <recipe> <name>`** (`operations/recipe_drafts.py`): the options of
`data step add`, or `--replace <step>` for a new version of one. It holds the recipe with the draft in it to
the recipe check, runs the step on its inputs (the steps it reads reused when their stored output still
matches, run otherwise) and answers with the view above and the step's checks. Nothing of it is recorded or
committed and no report reads it: a draft is a file in `.graph-tooling/drafts/` on the machine that tried it.
`data step keep <draft>` adds it as it was tried, and `data step discard <draft>` removes it. A draft carries
the fingerprint of what it was tried against (the recipe, the code of the step and of every step it needs,
and the datasets they read), and is discarded when that changes, so what is kept is what was seen. One an AI
tried is `ai-proposed`, whoever keeps it. Trying runs the project's own code, so it has no route of the
server's own, and keeping goes with it: a server has routes that try a draft and keep one only when its host
supplies a runner ("Where it runs"; decided in
[#519](https://github.com/Shannon-Bengtson/latris/issues/519)); listing and discarding drafts always have
theirs. The whole input is the working extent
until a recipe can name a smaller one. The names of the commands, their options and routes and the draft's
file are as built, and are confirmed or changed at the pull request ("Decided since").

**An AI writes a draft from a description with `latris data step propose <recipe> <name> --description
TEXT`** (`operations/step_proposals.py`; [AI_LAYER.md](AI_LAYER.md) → "Writing a data step"), for the person
this is for first, who describes a step rather than writing it. The model is shown the step contract, the
templates and what the recipe can read, with their columns; it answers with a template and its settings, or a
function and its file. Latris reads the code without running it, holds the step to the recipe check and keeps
it as a draft that is `ai-proposed` and points at the AI call, with no run: nothing runs until a person tries
it (`latris data step try <draft>`, which runs that draft in place, so the step kept still says the AI wrote it
and which call; where the host runs steps, `POST /api/data/drafts/{draft}/try` does the same through its
runner: "Where it runs"), and a draft nobody has tried can't be kept. An answer that can't be used leaves no draft and no file, and
says why. It runs no project code, so it has a route.

### Combining steps

Recipes grow by small steps: many hand edits, several small transformations. **`latris data step combine
<recipe> <step> <step>… [--run <file>:<function>]`** (`operations/step_combine.py`) replaces a run of them
with one step, and says whether anything about the data changed by doing it. The steps named must be
consecutive: each but the first reads only the one before it, and only the last may be read by other steps,
be one of the recipe's outputs, be marked `keep` or have checks (anything else would be lost with it).
Steps that aren't consecutive can't be combined.

The combined step is a draft (above). It takes the last step's name, place, key, checks and `keep`, so whatever
read that step reads it, and it reads what the first step read. Its code is `--run`; when every named step runs
the `set_cells` template on the same key, `--run` can be left out and Latris writes the one `set_cells`
itself: every edit in order, a later edit of a cell taking the earlier one's place, each edit keeping its
rationale (its own, or its step's). The try runs both the draft and the named steps on the same inputs (each
reused when an earlier run still matches its fingerprint) and compares the fingerprints of their outputs:
the answer says whether they are **identical**, and when not, the first difference (a column, a column's
type, the number of rows, or a cell, named by its column and its row's key). Only two tables are compared that way: when
the outputs aren't both tables (a grid, shapes), the answer says that their fingerprints differ and what each is. The draft is discarded, as any draft is, when what it was
tried against changes, and also when the steps it replaces change (their code, what it imports, the data they
read), since the comparison was with them as they were. `data step keep` keeps a
combined draft only when they were identical, naming the difference otherwise; kept, the named steps are
replaced by the one, the evidence about them goes with them, and the commit says which steps it replaced (what
was argued about them stays: PROVENANCE.md → "Removal"). A combined step whose code is a template (the `set_cells` Latris
writes) comes with that template's tests, as a step added from it does ("Templates", below). Like trying, combining runs a project's
code, so it has no route of the server's own. A server whose host supplies a runner has one, on the terms of
trying and keeping there: `POST /api/data/recipes/{recipe}/steps/combine` hands both runs, the draft's and
the named steps', to that runner, and answers and refuses as the command does ("Where it runs" → "A combine
is two runs").

`data step propose <recipe> <name> --combine <step> --combine <step>…` has the AI write the one step: it is
shown each step's function, settings and code, the draft takes the last step's name, and nothing runs until
a person tries it with `data step combine … --run`, which checks it the same way.

## Trust

Evidence about a step, in separate dimensions, because they are separate claims:

| | Says | Doesn't say |
|---|---|---|
| **Integrity** | the inputs matched their fingerprints | that the inputs are right |
| **Execution** | recorded by the runner (observed or isolated); replayed elsewhere to identical or equivalent; or only claimed | that the code is correct |
| **Implementation** | an unmodified template with its tests; or the step's own tests and checks pass | that the tests cover every case |
| **Review** | a named person reviewed this step, by reading its code or by its behaviour | that it suits this model |
| **Acceptance** | a named person accepted this output for this purpose: bound to this factor, in this model, and why | that no better choice exists |
| **Origin** | who wrote it: a person, an AI, a template | anything about quality |

A review is of a step's definition: its code, settings, docstring, checks and key. An acceptance is of
an output as bound to a factor. When each stops standing is the one rule every sign-off in Latris follows,
written once in [PROVENANCE.md → "What a sign-off covers"](PROVENANCE.md#what-a-sign-off-covers): a
step is a thing a person made, an accepted output a thing that is computed. A different environment is
part of neither (or every upgrade would clear everything): the step is shown as reviewed under one set of
versions and run under another, and a replay settles whether it mattered.

**This is the provenance rule Latris has** ([PROVENANCE.md](PROVENANCE.md)), not a second one. A
step is a target (`latris provenance <recipe>/<step>`). A recipe's output is not one and has no address of its own
([#463](https://github.com/Shannon-Bengtson/latris/issues/463)): what is said about an output is said about
its step, and accepting it is a sign-off about its binding, which is a target (`latris provenance <binding ID>`). A step's origin and `checked` are the fields
every target carries; a change clears the check, as a change to a dataset does today. Acceptance is a
sign-off about a binding. "We took 1991–2020 as the baseline because…" is a decision about a step; a
reviewer's objection is a challenge. Integrity and execution are facts of a run, and live on its
record.

**How a review is kept** (`operations/step_review.py`, `schema/recipes.py::Review`). `latris mature review
<recipe>/<step> --how code|behaviour` writes the step's `checked`: who and when, `how` it was made,
`definition` (the fingerprint of the function it runs and its code, as a run identifies a step's code;
its settings and each check with its own; and its key) and `run_id` (the step's newest successful run as
it is defined now, when there is one; a review by behaviour needs one). The review stands while the step's
definition has that fingerprint. So `data step set` clears it in the file, and an edit to the step's file
in an editor, to a file it imports, or to the recipe by hand clears it just the same: it is read as no
longer standing, and so is a sign-off about the step. The step's name, what it reads and its rationale are
not its definition (a command that changes them still clears the check, as a change to anything does).
**Its own chart is not its definition either, and a change of the chart clears nothing** (the founder,
2026-12-29): a chart is a way of looking at a step, so naming, changing or removing one, by a command, in
the recipe's file or in the chart's code, leaves the review standing, and a sign-off about the step or
about a binding downstream of it too ("A step's own chart"). Who made each figure is on its record in
`data/charts.jsonl`.
The environment isn't either: the run the review names holds the versions it was made under, and when the
step's latest run used others, `latris provenance` and the report say which. The ladder places a step as it
places everything: proposed, checked, signed off.

## Binding outputs to factors

Each analysis is told its columns separately today: effect estimation matches columns to factors each
time, a test against data keeps its own map from factor to column, SD calibration another. A
**binding** says it once: this factor is measured by this column of this recipe output, in these
units. Analyses and tests read it; the units are checked against the factor's; it is what acceptance
is about; and the report traces it, **factor → output → steps and their review → datasets**, and says
which factors rest on data and which on judgement alone.

**As built** (`schema/bindings.py`, `operations/bindings.py`, `operations/_bindings.py`; the stored shape is SCHEMA_NOTES.md →
"Bindings"). `latris data bind <factor> <recipe>/<output> --column NAME [--units U]` makes one, of a
recipe's output or of a registered dataset; `data binding list` and `data binding remove` are the others. A
factor has one binding (one for each of its values, where `--attribute` names one, of a model type that
holds the factor: [#479](https://github.com/Shannon-Bengtson/latris/issues/479)), and binding a bound
factor changes that binding in place: it keeps its ID and what was recorded about it, and loses its check
and its acceptance ([#474](https://github.com/Shannon-Bengtson/latris/issues/474)). The readers, effect
estimation, SD calibration, BN learning and the tests against data, ask `_bindings.bound` for the data they
were given: a factor bound to a column of that data is read from it when no column is named, a named column
wins, and each says in its answer and its record which bindings it read. A bound column is read as it is:
units that differ and convert are not converted (decided in
[#473](https://github.com/Shannon-Bengtson/latris/issues/473), 2026-12-24: not for now).

A binding is a target, and acceptance is a sign-off about it. What the sign-off covers is
`_bindings.upstream`: the step that makes the output and every step upstream of it, each by its definition
(what a review covers, `step_review.definition`) and by what it reads, the datasets they start from by
their fingerprints, and whether the step is still an output. So it lapses on a change to any of them,
however made, as "Trust" says. `check integrity` reports a binding to a column the output no longer has.
The report lists each binding with how it stands, and then the trace
([#369](https://github.com/Shannon-Bengtson/latris/issues/369); `operations/data_trace.py`): for each factor,
whether it rests on data or on judgement alone, and for each binding, whether it is accepted and by whom, each
step back from the output (its docstring's first line, where its code came from and who wrote it, its review
and how it was made, its checks, its tests, and how its latest run was recorded: isolated, observed or
unobserved) and the datasets at the top (where each came from, its fingerprint, and that its lineage is
claimed), with what in the chain is unaccepted, unreviewed, untested, never run or failed named.
`latris data trace <factor>` gives the same as JSON.

## Templates

Latris ships a few starter steps, each with its tests, its checks and its choices written down. Using
one copies it into the project, so a project holds every line it runs and a later Latris can't change
it underneath. Its tests come with it (`step_templates/_tests.yaml`): they are written into the project's
test register as tests of the step it was added for, and `latris test run` runs them on the project's
copy ([MODEL_TESTING.md](MODEL_TESTING.md) → "Tests of a step"). A record says "from template X, version N, unmodified" by comparing code, or "edited
from", with the edit. A template claims a tested behaviour over the inputs it says it supports, and
nothing wider.

They live in `src/latris/step_templates/`, one file per template, and follow one convention, written
at the top of that package: one public function and its `TEMPLATE` name and `VERSION`; nothing imported
from Latris; data as ordinary arguments and settings keyword-only; the input never changed and the
output in the input's row order; a docstring that says every choice; a wrong or missing setting
refused with a `ValueError` that says what to give. The order-dependent ones (`lag`, `difference`,
`percent_change`, `cumulative_sum`, `rolling`, `fill_missing`) take `order` (required), `by` and
`every`: a value never comes from another group, two rows for one place and time are refused, and
without `every` a group whose spacing isn't constant is refused unless `gaps="by-position"` says
counting rows is meant. The result goes in the column `into` (each has a default name); another
column already in the table is refused there unless `overwrite=True`, and `into` naming the column read
replaces it. Dates and whole numbers in `order` match a step exactly (a column of integers at any
size, to the ends of its type); numbers with
fractions match within a billionth of the largest value, since 0.2 + 0.1 isn't exactly 0.3, and never
more than a thousandth of the step, so a missing step is a gap however large the values are; values
too large beside the step for floating-point numbers to tell steps apart are refused. Steps are taken
at full width (float64, int64) whatever number type the column has.

**A template describes its settings itself**, precisely enough for a screen to offer it as a form with
no code per template (`latris data template list` and `show`, and their routes). Each setting's annotation
is its type: `_Column` (the file's own name for `str`) is a column of the table the step reads and
`list[_Column]` several, `typing.Literal[...]` a choice among the values it lists, `bool`, `int`, `float` and `str`
a true-or-false, a whole number, a number and a text; a list, a mapping, `object`, or a setting that takes
one of two kinds is a `value`, anything YAML can write. The docstring ends with a `Settings:` list, one
item per setting, which gives its line of help and says `(required)` where it must be given.
`operations/_template_settings.py` reads both and keeps no list of its own; a setting whose annotation is
none of these, or that has no item, fails `tests/step_templates/test_settings.py`, which also holds
`(required)` and each choice to the template's code. A template's text changing raises its `VERSION`,
whether or not its behaviour changed: a project's copy is compared with the shipped text, and a copy of
the earlier text must read as another version, not as edited by the project.

The set stays small and grows when someone needs one. It starts with today's data operations (below)
and the four the first spatial example needs: a daily climatology, an anomaly, an area-weighted mean
over regions, a lag by place and time. All four are built. The first two (`climatology`, `anomaly`) take and
return grids, match days by month and day, never by day of the year, say what they do with 29 February
(a setting of each), and refuse a calendar other than the standard one, since Latris doesn't convert one
("Grids"). Each brings its tests into a project as the other templates do: a test hands the step a small
NetCDF file that ships with the template and is copied into the project beside its tests
(`tests/fixtures/`), and reads a variable of the grid the step makes
([#507](https://github.com/Shannon-Bengtson/latris/issues/507)). The anomaly's limiting case is the one
above. The lag is `lag`. The area-weighted mean over regions (`area_weighted_mean`;
[#372](https://github.com/Shannon-Bengtson/latris/issues/372)) takes a grid and shapes (`field`, `regions`)
and returns a table, a row for each region and time: each cell weighs by the area of its part inside the
region on the sphere, worked out in longitude and the sine of latitude, where a cell is a rectangle and
equal areas are equal; a missing value is left out with the rest weighted up, or makes the region's mean
missing (`missing`); a region not wholly over the grid is refused or averaged over the part that is
(`outside`). It averages a grid in latitude and longitude only. Its tests hand it a NetCDF file and a
GeoJSON file of regions, which a step test can be given as it is given a NetCDF one. It imports
`shapely` inside its function, the one library a template may (the geometries shapes are made of), so
listing the templates still needs none. The spatial worked example uses all four, end to end
([`SPATIAL_DATA.md`](../SPATIAL_DATA.md)).

**A template never reprojects, and never assumes two inputs share a coordinate system.** One that combines
shapes with a grid, or two sets of shapes, compares their coordinate systems first and refuses when they
differ, with a `ValueError` that names both and says to bring one into the other's in a step of its own. Latris reprojects nothing on the way to a step either ("Datasets" → "Shapes"), so what
a template is handed is what the file or the earlier step gave. The convention at the top of the package says
so; the area-weighted mean over regions is the first template it binds: a grid is in the system its CF grid
mapping says, a grid that names none is refused, and so is a variable to average that names none
while another does (its datum isn't guessed, nor taken from another variable's, as a registration lists it in
`not_found`; the step before says it, as the file was made), and regions in any other system than the
grid's are refused.

Today's operations that don't depend on row order are templates in `src/latris/step_templates/` too
(renaming, casting, filtering, sorting, filling with one value, rescaling, encoding, reshaping and the
rest), with a stated default for each choice the old engine left unsaid (which row `deduplicate`
keeps, the quantile method of `remove_outliers`, the `ddof` of `standardise`). Those that remove rows keep the rest in their order,
with their index. Hand edits (`set_cells`, `add_rows`, `remove_rows`) find a row by its key, never by
its position, so an edit still finds its row after rows before it are added, removed or sorted, and
each carries its rationale. Their settings use the library's words (`into` with `overwrite`,
`rationale`, `statistic`, `remove_`; the package's docstring lists them). A derived column has no
template: it is a step someone writes.

## What this replaced

The data system before schema version 9 held CSV and TSV files committed to git (`data/files/`), a set
of operations that rewrote a file in place, an action log that described itself as "informational, not a
replay mechanism" (`data/actions/`), and versions that were git commits (`data/versions.yaml`), with routes
to apply an operation, read the log, and make or restore a version. All data handling moved to the one
system above (#363), and that went:

- **Datasets** kept their name and moved into the store. Data left git: a dataset is a registration
  (`data/datasets.yaml`: its fingerprint, size, when it was retrieved, where it came from, the reference
  it is cited by, its columns, and the earlier fingerprints it has had), its bytes a store object.
- **The operations** became template steps ([#356](https://github.com/Shannon-Bengtson/latris/issues/356),
  [#357](https://github.com/Shannon-Bengtson/latris/issues/357)). Those that depend on order (`lag_lead`,
  `difference`, `rolling_window`, `pct_change`, `cumulative_sum`) worked on row order, neither sorting by
  time nor grouping by place, so in a table of stations by date one station's first lag was the previous
  station's last value. As templates they take the column to order by and the column to group by, and say
  what they do at a gap. The derived-column expression is a step someone writes.
- **Edits in place, the action log, and restore by checkout** went: a recipe is the definition, undo is
  removing a step, a version is a fingerprint. A page of a dataset's rows and a column's statistics stayed,
  read from the store.
- **The operations became commands**: a recipe is built and run from the command line
  ([#360](https://github.com/Shannon-Bengtson/latris/issues/360)), where before only `data add`, `list`,
  `show` and `remove` were commands and the rest were routes an app called.
- **Every reader goes through one loader** (`operations/data_access.py`): effect estimation, BN learning,
  SD calibration, survival fitting, impact and the tests against data no longer build a path to a data
  file, and each can name a recipe's output (`<recipe>/<output>`) wherever it names a dataset. A result
  records the fingerprint of each input it read, and reads as out of date once an input's current
  fingerprint differs.

This was a breaking change to stored projects, accepted: a project saved before schema version 9 is
refused at the door with what to do (SCHEMA_NOTES.md → "Schema version"). No attempt is made to turn an
old action log into a recipe.

## Stages

Each piece of work is an issue; [#373](https://github.com/Shannon-Bengtson/latris/issues/373) holds the order and what waits on what. A stage's commands go
into the worked example and its help topic with it.

| | Stage | Done looks like | Issues |
|---|---|---|---|
| 1 | **A store, and steps to run** | An object is named by its content's hash and kept outside git; every operation kept is a template with a test against an independently worked answer, and the order-dependent ones are right on a two-station table | [#355](https://github.com/Shannon-Bengtson/latris/issues/355), [#356](https://github.com/Shannon-Bengtson/latris/issues/356), [#357](https://github.com/Shannon-Bengtson/latris/issues/357) |
| 2 | **Recipes and the runner, for tables** | A recipe of several steps runs; changing a setting, a line of step code, or a package version each changes a step's fingerprint; an unchanged rerun is served from the store; a recipe whose wiring doesn't fit its functions is refused; each step has its record; a recipe is built by command; objects round-trip to a remote | [#358](https://github.com/Shannon-Bengtson/latris/issues/358), [#359](https://github.com/Shannon-Bengtson/latris/issues/359), [#360](https://github.com/Shannon-Bengtson/latris/issues/360), [#362](https://github.com/Shannon-Bengtson/latris/issues/362), [#361](https://github.com/Shannon-Bengtson/latris/issues/361) |
| 3 | **One system** | Registering a file puts its bytes in the store and a registration in git; no data file is tracked; every analysis reads through one loader and records the fingerprints it read; the old engine, action log, versions and their routes are gone (`cross-repo`) | [#363](https://github.com/Shannon-Bengtson/latris/issues/363) |
| 4 | **Seeing and reviewing each step** | For a table: the output view, the change view with a key, exact statistics and the largest changes; a draft step shown, then kept or discarded; a step is a provenance target; a step test of each kind that applies runs, and the calendar test above fails on the day-of-year anomaly | [#364](https://github.com/Shannon-Bengtson/latris/issues/364), [#365](https://github.com/Shannon-Bengtson/latris/issues/365), [#459](https://github.com/Shannon-Bengtson/latris/issues/459), [#367](https://github.com/Shannon-Bengtson/latris/issues/367) |
| 5 | **Bindings and the trace** | A model with bound factors; estimation, calibration and tests against data read the binding; the report shows factor → output → steps and their review → datasets | [#368](https://github.com/Shannon-Bengtson/latris/issues/368), [#369](https://github.com/Shannon-Bengtson/latris/issues/369) |
| 6 | **Grids and shapes** | Fingerprints and views for both ("Grids", "Shapes", "The identity of data", "Seeing each step") | [#370](https://github.com/Shannon-Bengtson/latris/issues/370), [#371](https://github.com/Shannon-Bengtson/latris/issues/371) |
| 7 | **The first whole case** | The spatial templates; one worked example from gridded fields and polygons to a bound table; the table of what the runner observes, completed | [#372](https://github.com/Shannon-Bengtson/latris/issues/372) |

## Decided since

- **The store is Latris's own**: small, content-addressed, over the filesystem, with remotes through
  a filesystem library. The on-disk format stays ours (SCHEMA_NOTES.md → "On-disk format is ours, by
  design").
- **Dependencies are optional extras**: `pyarrow` and `plotly` (for charts) with the data extra; a filesystem library for
  remotes; `xarray` with its readers for grids; `geopandas` with its readers for shapes.
- **The stored formats and command names** are written into each issue and confirmed, or changed, at
  its pull request.
- **Which operations become templates**: all of today's except the derived-column expression, which
  is a step someone writes.

## Considered and not taken

- **A fixed vocabulary of tested operations** that an AI composes but never writes. Every list of
  operations invites the next one, and mature tools already cover them.
- **A workflow library (Hamilton) as the runner.** It orders functions into a graph well; that is the
  easy part, and its harder features aren't needed yet. Steps stay plain functions, so this can be
  looked at again.
- **Small data committed, large data referenced.** Two rules where one will do.
