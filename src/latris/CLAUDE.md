# Python package — latris

## Layer discipline

`schema/` → `repo/` → `operations/` → `cli/` (strict dependency
direction — never import upward; `tests/test_layering.py` holds it, and
fails on a new import of another package's private name or a new import
cycle inside `operations/`; ARCHITECTURE.md → "The layers, as enforced"). `ai/` and `diff/` sit beside
operations. `exporters/` reads schema, repo and operations (read-only,
imported lazily inside functions; an exporter never mutates).
`exporters/md.py` is a leaf of pure Markdown helpers: the formalism
plugins in `operations/formalisms/` render their report sections with
it, never with an exporter's private helpers. `server/` is at the same
layer as `cli/` (both consume `operations/`).

## Seven chokepoints

All access to these concerns goes through exactly one file:

- `repo/git.py` — every subprocess/git call, and every git command: nothing
  outside `repo/` calls `run_git`
- `repo/yaml_io.py` — every YAML read/write (atomic via .tmp +
  os.replace; thread-safe via per-call YAML instances in server)
- `repo/layout.py` — every path, via the frozen `ProjectPaths`
  dataclass
- `operations/commit.py` — every commit (`auto_commit`), plus
  batch grouping via `ContextVar`
- `schema/ids.py` — every ID (ULID-based, prefix-resolvable)
- `operations/provenance.py` — every provenance entry (evidence,
  assumption, decision, exclusion, question, challenge, sign-off, a
  contribution to a session):
  `new_entry` constructs one, `append` / `save_entries` write its file in
  `provenance/`. Nothing else does either
  (`tests/operations/test_one_writer.py`)
- `repo/store.py` — the data store, `.graph-tooling/store/`: content-addressed
  objects outside git (docs/engineering/DATA.md → "No data in git"); nothing
  else reads or writes its folder (`tests/repo/test_store.py`). Its remote
  (`repo/store_remote.py`: a folder, or a URL through the optional `fsspec`)
  reads and writes only the remote's place. A shared project whose remote is the
  collaboration service's is opened with a short-lived credential the service
  gives the signed-in member (`operations/data_remote_shared.open_for`, which
  anything that opens a project's remote calls; never written anywhere).
  Which objects a project needs is
  `operations/data_remote.needed_objects`, read from the current commit: a new
  kind of file that refers to stored objects adds one function to `REFERRERS`
  there (it is handed a `Committed`, never the working files), and `data push`,
  `data pull` and `data store status` then cover it. A run fetches the objects a
  step reads (a dataset's bytes, an earlier step's output; each kind of data says which objects those are,
  `Kind.dataset_stored` and `Kind.output_stored` in `operations/data_kinds.py`, a grid's folder being its
  manifest and every file it names) when they aren't here (`data_remote.ensure`) and keeps the store
  under `LATRIS_STORE_LIMIT` (`data_remote.make_room`, which removes only what
  the remote holds, read and hashed there first); nothing a route reaches calls either (#403)

## Adding a new feature (end-to-end trace)

1. Pydantic model in `schema/` — with round-trip YAML test
2. Operation in `operations/` — returns `(model, commit_sha)`;
   ends with `auto_commit()`
3. Its declaration in `operations/specs/<group>.py` (a `data` command's in
   the module of its group in `operations/specs/data/`, bar the bindings and
   the trace, in `specs/_data_bindings.py` and `_data_trace.py` beside it; a
   new group of data commands is a new module there, imported by its
   `__init__`) — `@operation(name,
   cli=, route=, step=, output=, mutates=, examples=)` over an inputs model
   (`Arg`/`Opt` give the CLI form; `RouteOnly` a field only the route takes), returning `Done(result, sha)` for a
   change. The CLI command and the route are built from it
   (`cli/_spec.py`, `server/routes/_spec.py`); the group's CLI module adds
   only how the result reads to a person. A command that can't be an
   operation (it reads this machine, holds a key) is hand-written with
   `@handle_cli_errors` and listed in `NOT_OPERATIONS` with why
4. Its place: `step=` on the declaration (`operations/places.py`); rerun
   `python scripts/gen_cli_index.py`. `tests/test_operation_parity.py`
   runs its examples through both surfaces and compares the JSON
5. Test in `tests/` — `tmp_path` + `git_identity` fixture
6. Add to `worked_example/worked_example.py` (see root CLAUDE.md)

## Adding a model type (formalism)

One module in `operations/formalisms/` declaring a `Formalism`, plus
the central entries: `ModelTypeSpec` (schema/model_types.py; its `values`
are the values its factors and links hold, which entries name as
`<type>:<value>`), the
`BuildSpec` field and a model per analysis kind in the `SpecAnalysis` union
(schema/build_spec.py), the
foundations entry, the help topic, and the module's name in
`operations/formalisms/_order.py`. `tests/operations/test_formalisms.py`
names anything missing, and `tests/test_new_formalism.py` adds a type through
those places alone and uses it: if it fails, shared code has grown a per-type
table. Declare how shared code should treat the type (fields
on `Formalism`) and its chat surface (`ResultKind.tool`, `Formalism.chat_ops`)
rather than branching on its name in shared code — `test_no_type_branches.py`
fails if you do, and `test_no_type_tables.py` if you key a table by it or default to it. Full list in ARCHITECTURE.md → "Adding a formalism".

Every result kind and chat op declares its `step` in the workflow structure (`schema/workflow.py`: the
stages, steps and tracks every surface groups by, and the areas that group stages and tracks). Place it by the rules in
`docs/engineering/WORKFLOW_STRUCTURE.md`, never by its name; `tests/operations/test_workflow_declarations.py`
pins the classification. Nothing else spells a stage or step name: read them from the registry.

## Tests of the model

The Test stage's register is `operations/model_tests.py` (`tests/tests.yaml`, runs appended to
`tests/runs.jsonl`); a test's state is worked out from its latest run, never stored. A kind of test is
a `Kind` registered in `operations/test_kinds/`: its step of the Test stage, which model types can
have one (read from the type's `Formalism`, never its name), what its criterion must say, how it runs
and how it reads. A new kind is one registration; the register, CLI (`latris test`), routes
(`/api/tests`) and report section pick it up. A kind a person writes declares the options of `test add` and `test edit` a test of it takes (`Kind.options`, a `test_kinds.Options`, by the inputs' field names); `operations/specs/test.py` builds `test kinds`' `test_schema` and `edit_schema` from it (each option's title and `x-input` are `OPTION_FORMS` there) and refuses any other option. A verification kind is `automatic` (Latris adds it when
tests run; nobody writes one), and a model type has it by declaring `Formalism.verification[kind]`: the
gap types of its own structure check that the test reads, or a function that runs the model (`reproduces` and `convergence` are the exception: every type with result kinds has them, declared in the kind's module; they re-run recorded results through `analysis_replay.compute`, which records nothing). A behaviour kind reads the type's predictor; a type with none that declares `Formalism.signs_propagate` has `direction` alone, read from its links' signs. A test can start from a saved scenario (`Setup.scenario`; each scenario store's `inputs` says what it sets). A kind whose criterion is a source's result `cites`: the test names a reference, recorded as evidence on its `criterion`, never as a field of the test. A model type can have tests against data by declaring `Formalism.data_tester`: a module with `MEASURES`, `observations`, `check` and `evaluate(paths, data, target_id, held_out)` (its outputs at a dataset's held-out rows; fitting for a test happens inside it and writes nothing; `operations/test_kinds/data.py` owns the splits, the measures and the interval). `refutation` is structural too (`add_test(refutation=…)`). What test results feed (the report's untested outputs and tested range, `predict`'s `testing` block, a sign-off's `tests`, a finding's failed tests) is `operations/test_state.py`. A kind that reads the model's structure, not an output, is `structural` (`implied-independence`, for a type declaring `Formalism.implies_independences`): its test names factors through `add_test(independence=…)`. A kind nobody writes says where it comes from instead (`Kind.comes_with`): `library-check`, a library model's checks added to the project started from it (`model_tests.add_library_checks`), each reading the latest recorded result of its analysis and never running one. Tests against outcomes are the prediction register (`provenance/predictions.yaml`); `operations/outcomes.py` records an outcome and scores it. A test can be of a step of a recipe instead of a model (`ModelTest.subject`, `add_test(step=…)`; `model_type` is then `""`): `operations/step_tests.py` says which kinds a step can have (`KINDS`; any other is refused with why), what the step is given and what is read from its output, runs the step's function as the runner does (under `_observe`), and fingerprints what a run stood on (the step's definition as `step_review.definition` reads it, plus a fixture file's bytes or a dataset's version). The register calls it through `_words`, `_prepare` and `_run`, never a kind's own functions, for a test with a subject. Running one executes project code: `run_tests` runs step tests only with `steps=True`, which `latris test run` on the command line alone passes (`ctx.surface == "cli"`), so no route, build or other caller runs a step. A template's own tests are data (`step_templates/_tests.yaml`, one list per template; `tests/step_templates/test_shipped_tests.py` holds each to passing) and `recipe_edit.template_tests` writes them with the step that is added from it, copying in the fixture files they name (`step_tests.template_fixtures`, from `step_templates/_fixtures/`). A fixture file that is NetCDF hands the step a grid, one that is GeoJSON or a GeoPackage hands it shapes (`step_tests._shapes_file`), and of a grid the step makes a test reads a variable at its coordinates (`step_tests._grid_reading`; a new kind of output a test can read is an entry in `_READS`). Design: `docs/engineering/MODEL_TESTING.md`.

## Recipes and the runner

A recipe (`schema/recipes.py`; `data/recipes/<name>.yaml`) wires steps, plain Python functions under
`data/steps/`, into a graph; `operations/recipes.py` checks one and runs it. A function's ordinary
parameters are data inputs and its keyword-only ones settings. `check` reads a step's signature from its
file's text (`ast`) and never imports it, so it has a route; `run` imports and runs project code, so it
has `route=None` (`tests/test_operation_parity.py::NO_ROUTE`), as do `data step try` and `data step keep`
(`operations/recipe_drafts.py`): don't give them, or anything else that executes a step, a route of the server's own. The one way
a server runs a recipe is a runner its host supplies (`server/recipe_runner.register_runner`, called by a
server plugin; `operations/recipe_runner.py`): only then do the routes to run a recipe and to try a draft and keep it exist
(keeping runs nothing; its route is there because only such a server has a draft to keep). The try's body may carry the step's code as text:
it is read in place of the project's file wherever a step's code is read as text (`operations/pending_code.py`: `holding`, and its `is_file`,
`read_bytes` and `read_text`, which any new reader of a step file's text uses), kept with the draft (`DraftStep.code`) and written to the
project only by `keep_step`. The routes that run or try hand the run over as a self-contained `RunRequest` (`schema/hosted_runs.py`) and never call the
in-process runner, and nothing the runner returns is stored before `accept` has checked it: every record is
held to being the one `recipes._run_step` would have written for the request, and every output asked for to
having come back. So a change to what `_run_step` records (a new field, a new way to fail) changes `accept`
with it, and a new thing a runner may return gets its check there (an output's own check is its kind's:
`Kind.objects`, `own`, `describes`, `accept`, put together by `data_kinds.described`; a new field of a record
that describes an output goes in its kind's `own`). A draft
step's run goes through the runner with `_Running.record` off, so it is appended nowhere; drafts live in
`.graph-tooling/drafts/` (a folder that ignores itself) and are discarded when their `basis` changes. `data step
propose` (`operations/step_proposals.py`, the read-only `ProposeStep` prompt) has the AI write a draft that has
no run (`DraftStep.run` is None): it parses the model's code with `ast`, never imports it, so it has a route;
`keep_step` refuses a draft nobody has tried. `operations/step_combine.py` (`data step combine`) tries one step in place of consecutive steps as a draft that carries a `Combination` (the steps it replaces and the last one's output fingerprint); `keep_step` keeps it only when the fingerprints are identical, removing those steps. A server whose host supplies a runner combines through it (`recipe_runner.start_combine`, `POST /api/data/recipes/{recipe}/steps/combine`): two whole requests, the draft's and the recipe's as it stands, noted as one `SubmittedRun` of kind `combine` (`compared` is the second run), each held to `accept`'s checks and stored only when both hold (`_settle_combine`); the step to try and the `Combination` recorded are `step_combine.combined` and `combination`, which the command uses too, so change what a combine is there and both follow. **The runner never tests for a kind of data** (a table, a grid, shapes): each kind has one place, a `Kind` in
`operations/data_kinds.py`, which says how an input of that kind is opened, handed over and fingerprinted, which files
a step may read because of it, which stored objects it needs here first (fetched from the remote when they aren't) and
which it still reads from while the run lasts (never removed to make room), and how an output is recognised, fingerprinted, stored, described in its record, held to
checks and verified before reuse. A new kind is one `Kind` registered there plus its name in `schema/` (`DatasetKind`,
`DataType`); anything new the runner needs to know of a kind (sending it to a host's runner) is a method on
`Kind`, never a branch in `recipes.py` (`tests/operations/test_data_kinds.py`). The same goes for words: a
sentence that names a kind asks it (`Kind.said`, or `schema/datasets.py::KIND_SAID` where only the schema is
in reach), a view that is asked for a step of another kind refuses with that kind's command
(`step_view.shown_elsewhere`, from `Kind.view`), and a line that says what a dataset or a run holds is the
kind's (`Kind.registered`, `Kind.recorded`). The run's state (`Running`, which
`recipes._Running` names) and the table's Parquet helpers live there too. A data input annotated as a pyarrow dataset is handed lazily,
as a scan over its one object in the store (`recipes._asked` reads the annotation, `TableKind` acts on it; `recipes._asks` tells the run which sources a step asks for lazily before its inputs are fingerprinted or fetched, `Running.lazily`); a dataset's object to scan is the Parquet copy of its table made when it was registered (`operations/_table_copy.py`; `Dataset.table_stored_as`, `table_fingerprint`), and its fingerprint is then the registration's, so no table is read; the record is the same either way, so
never record or fingerprint anything by how an input was handed. Each step's output is stored as its kind stores it (a table as
Parquet, a grid as Zarr unless it was left uncomputed, shapes as GeoParquet; DATA.md → "A kind of data") and a `StepRun` is appended to `data/runs.jsonl` (never edited). A step lists `checks` (`StepCheck`): a
built-in one is a function in `operations/step_checks.py` plus its name in `schema/recipes.py::BUILT_IN_CHECKS`
and its settings in `_SETTINGS`; a failed check makes the run's record `succeeded: false` and stops the
run. `operations/_observe.py` is the one place that listens to Python's audit events: Python can't
remove a hook, so it adds one for the process and sets a listener only while a step's function runs (and
while a lazy grid it returned is computed into the store's scratch folder, `listening(writing=…)`);
the hook keeps the events, which the listener reads outside it, and while a step runs it raises
`StepStopped` on one the step may not make (a file opened to read, a connection, a process; DATA.md →
"What a step read: observed, not guaranteed"), deciding with `_Listener.refusal`, which never raises and is tested on its own since
nothing the hook calls is traced. The runner fails the step with the listener's `stopped` reason even when
the step caught the error. The hook is never marked traceable (that deadlocks coverage on Python 3.14). A table's fingerprint is defined once, in
`operations/_table_identity.py`: change it only with its rules' version (`RULES`), since recorded
fingerprints stop matching. A step's own fingerprint (its data, settings, code and environment) is
`operations/step_identity.py`: a run reuses a stored output only when it matches, so anything that would
make the runner produce a different result raises its `RULES`. `operations/step_view.py` is a step's view (`data view`): it reads a run's
record and the stored tables and never loads a step's file, which is why it has a route. Counts,
statistics and the lists of changes are over every row; only `TableSample` is a sample, and anything
added to the view says which it is (`whole_table`, `sampled`). `exporters/step_view.py` draws the same
view as one page and works nothing out. A step template (`step_templates/`) describes its own settings
for a form: `operations/_template_settings.py` reads each one's type from its annotation and its help and
`(required)` from the docstring's `Settings:` list, and keeps no list beside the template; change a
template's text and raise its `VERSION`. `operations/charts.py` is a table's charts (`data chart`): it
boils a table down to exact counts, a thinned line or a fixed sample, says which, and builds a Plotly figure
from those numbers alone, with no colours of its own beyond an input's grey; `chart_table` takes any table. A step's own chart (`Step.chart`, a project function that returns a Plotly figure) is `operations/step_charts.py`: the runner draws it after the step under `_observe`, the figure is an object in the store and each drawing a `ChartRun` appended to `data/charts.jsonl` (never edited; a failed chart never fails the step), with an identity of its own (the step's output and inputs and the chart's code), so a changed chart is drawn again without running the step. A chart is a way of looking at a step: never put it in `step_identity`, in `step_review.definition` or in what a sign-off about a step covers (`maturity._STEP_LOOKS`), and a change of the chart alone clears no check (`recipe_edit.set_step`). Its file is none of the step's code files (`step_charts._apart`, a problem of the recipe check), so an edit of a chart is never an edit of the step. `data chart --own` reads the stored figure into the answer a standard chart has (`Chart.kind` `own`) and runs nothing. Where a host runs the recipe, the request of a run names the steps whose chart it asks for (`RunRequest.charts`; a try and a combine ask for none) and holds each chart's code, `run_request` draws them with the same `Charting`, and the drawings a runner returns (`RunResults.charts`) are held to checks of their own, `recipe_runner._charts_checked`: one that fails is refused alone (`SubmittedRun.charts_refused`) and never refuses a record. So a new field of `ChartRun`, or a change to what `Charting` records, changes those checks with it (`tests/operations/test_recipe_runner_charts.py::HELD`).
Design: `docs/engineering/DATA.md`.

**Grids** (the `grid` extra; DATA.md → "Grids"). A dataset of kind `grid` (a NetCDF file, a Zarr folder) is
read by `operations/_grids.py` alone (`open_grid`: how times, fill values and calendars are read is fixed
there, because the fingerprint is of what a step is handed), described by `describe` (CF; what the file
doesn't say goes in `not_found`, never a guess) and summarised by `summarise` (every cell, a slab at a time;
area weights on a latitude–longitude grid). A grid's fingerprint and the comparison of two grids are defined
once, in `operations/_grid_identity.py`: change either only with its `RULES`, since recorded fingerprints
stop matching. Nothing there or in the runner may load a whole grid: read values through `slabs`. The runner
tells a grid by what a step returned (`GridKind.made`), stores it as Zarr in a tree of the store
(`repo/store.put_tree`, read back through `opened_tree`), and leaves a lazy one uncomputed unless
`_Running.computes(step)` (an output, `keep`, checks, the draft being tried): its record is `lazy`, the next
step is handed the live object (`_Running.live`) and records the fingerprint of the run that made it, and a
reused lazy step is called again only when a step that reads it runs (`calling_again`, which records
nothing). The files a step may read while it runs include those of the grids it was handed, through lazy
steps too (`_own_objects`, `GridKind.output_files`). `operations/grid_view.py` is a grid step's view (`data grid`), apart from the
table's so that `StepView` keeps one shape; it reads records and stored grids and runs nothing, so it has a
route. A fingerprint that names a tree is listed by a function in `data_remote.TREES`, so push and pull carry
the files its manifest lists.

**Shapes** (the `geo` extra; DATA.md → "Shapes"). A dataset of kind `shapes` (a GeoPackage, GeoJSON,
GeoParquet, a zipped shapefile) is read by `operations/_shapes.py` alone (`read`: one layer, as its file gives
it), described by `describe` (what the file doesn't say goes in `not_found`; the extent's handling of the
antimeridian is `_box`) and kept in the store as GeoParquet (`to_store`, read back before the record is
written). Shapes' fingerprint is defined once, in `operations/_shapes_identity.py` (the coordinate system,
each geometry as WKB, the attributes by the table's rules, in feature order): change it only with its `RULES`.
**Nothing reprojects**: not the reader, the runner, the store or the view (a map preview reprojects or
resamples only the copy it draws, `operations/map_preview.py`, and says so); a step does, in its own code, and
a test holds the runner to handing shapes on in the system they came in (`tests/operations/test_shapes.py`).
The runner tells shapes by what a step returned (`ShapesKind.made`: a `GeoDataFrame`), and a run's record
describes them in `StepRun.shapes` (`ShapesSummary`), never in the table's `rows` and `columns`.
`operations/shapes_view.py` is their view (`data shapes`), apart from the table's and the grid's so that each
answer keeps one shape; it reads records and stored shapes and runs nothing, so it has a route. Its counts
and its change are over every feature and worked out from the stored geometries; only the rows shown and the
drawing (simplified, and labelled so) are a sample, and anything added to it says which
(`whole_layer`, `sampled`). Nothing imports the libraries until shapes are read (a project without them
says what to install); `dev` installs them, so the shapes tests run wherever the suite does.

## Datasets and the one loader

A dataset is a registration (`data/datasets.yaml`) of bytes in the store: `operations/datasets.py`
registers one (`add_dataset`: the bytes to the store, the registration committed; a table's Parquet copy and its table's fingerprint with it, made a batch at a time by `operations/_table_copy.py`, or from the whole table where the batches can't be sure of being the table the loader reads, which is only a column holding a whole number past the signed 64-bit range that isn't unsigned throughout (`from_table`; none for a table with no fingerprint, and none without pyarrow, both still registered a batch at a time; registering a CSV or TSV table never needed pyarrow (a Parquet file needs it, and says what to install): every pyarrow import on that path is guarded; the same bytes registered again replace a copy whose fingerprint isn't the table's as read here, which is the way out when a run refuses to give one dataset two fingerprints, `TableKind._one_fingerprint`): the loader settles a column's type from all of its values (`_tables._reading` turns pandas's `low_memory` off, so a file's size never decides a type), and a property test in `tests/operations/test_datasets.py` holds the copy's rules to what the loader reads; change how the loader reads a table (`_tables.read_table`) and that module's rules change with it; changed bytes under the
same name are a new version with the earlier in `history`; a table that is already a Parquet file is kept as it is, with no copy (`operations/_parquet_tables.py`: `describe` reads its columns, rows and table's fingerprint a row group at a time for the registration, whose `table_stored_as` is the file's own object, and `read` is how the loader reads it; both go through `_as_pandas`, so change how one reads and the other changes with it, and it refuses what isn't one table); a NetCDF file or a Zarr folder is a grid, with
`Dataset.grid` saying what it holds, and a GeoPackage, GeoJSON, GeoParquet file or zipped shapefile is shapes,
with `Dataset.shapes`) and never changes the bytes. `Dataset.rows` and `columns` are a table's: a grid and
shapes say everything they hold under their own field (shapes' attribute columns are `Dataset.shapes.columns`),
so what reads a dataset's columns (a binding, an analysis's inputs, suggested factors) reads a table's. Everything that
reads data, an analysis, a test or a view, reads it through `operations/data_access.py` (`load`), which
takes a dataset or a recipe's output (`<recipe>/<output>`) and returns the table and the fingerprint it
read (a grid and shapes are refused there, saying to reduce them to a table in a step); never build a path to a data file. A result records what it read: a payload's `dataset` is
`Loaded.described()`, and `record_result` turns it into the run's `input_fingerprints`, which
`analysis_results.is_stale` compares. Design: `docs/engineering/DATA.md`.

## Public Python API

`src/latris/api.py` (`latris.load`, `latris.Model`) is the only supported
import surface: a model pinned to a version, its contract, and a stateless
`predict`. Everything under `operations/` and `schema/` is internal. Adding to
the public API is a commitment to callers; change it deliberately and say so
in `docs/engineering/PREDICT.md`.

A model type that computes outputs from inputs declares `Formalism.predictor`
(a module in `operations/predictors/`); `predict` and `contract` then work for
it with no other change.

## Entity resolution

`operations/_resolve.py` resolves entities by: exact ID → label
(case-insensitive) → ID prefix (min 4 chars after `_`). Edges
resolve by ID, prefix, or the two labels as `From -> To`.

## What an entry is about

Evidence, assumptions, decisions, questions, challenges and sign-offs
are about a target: the model, a factor, a link, a finding, a mapping,
a milestone, a version, a source, a dataset, a result, a saved scenario, a test, a
decision threshold (`schema/thresholds.py`, stored with the project; `operations/thresholds.py`)
or a step of a recipe (`<recipe>/<step>`; its check is a review of its definition, which
`operations/step_review.py` defines and `operations/maturity.py` reads: a step's code can change
without Latris, so the review records what it covered and holds while that is unchanged)
or a binding of data to a factor (`schema/bindings.py`, `data/bindings.yaml`; `operations/bindings.py`
makes, changes and removes one, and `operations/_bindings.py` reads them, kept apart for the resolver, the ladder
and the analyses to import: a sign-off about one is the acceptance of an output for a factor, and covers
`_bindings.upstream`, the state of every step and dataset the bound column is made from; the analyses and
tests that read data ask `_bindings.bound` for the data they were given and say which bindings they read)
(`schema/targets.py`, the registry; every `IDKind` is placed there). A
new kind of target is a registry entry, a way to find it in
`operations/targets.py` and a way to open it in `operations/maturity.py`;
`tests/operations/test_every_entry_every_target.py` names what is missing. A writer of one passes what it was given
through `operations/targets.py::resolve` and stores the ID; never store
the text a caller typed, and never resolve a target any other way
(`tests/operations/test_targets.py` checks). Design, and what is still
open: `docs/engineering/PROVENANCE.md`.

## What produced a thing

A thing's `source_id` points at the record of what produced it (an AI
call, an analysis run, a session, a person's answer). The kinds are
registered in `schema/origins.py`; `operations/origins.py::resolve_origin_record`
is the one way to find one. Never look a `source_id` up in a log
yourself, and never call a proposal's `.apply()` directly: go through
`ai/interactions.py::apply_proposal`, which stamps what the proposal
writes with its call (`tests/ai/test_applied_provenance.py`,
`tests/operations/test_origins.py`). A producer of your own wraps its
writes in `schema/common.py::produced_by`.

A proposal that writes its items one by one and leaves out what Latris
refuses doesn't raise for it (a `ValueError` from `apply()` rejects the
whole call): it exposes `skipped`, a list of `{statement, why}`, which
`ai/interactions.py::skipped` reads after the apply: `ai apply` answers
with it (`Applied.skipped`), and a call applied at once says it at the end
of `rendered` (`Call` gets no new field: the app builds that type itself,
so a required field there breaks its typecheck until it catches up). `TestsProposal` (the `ProposeTests` prompt,
AI_LAYER.md → "Proposing tests") is the one that does: each of its tests
goes through the `test add` operation, so a proposed test is checked and
recorded exactly as a written one, and its item type subclasses that
operation's input so the two can't drift.

## Bringing a model in

A build spec carries each thing's origin and its check (`checked: {by, at}`), and a build keeps
them: a check that came with a spec is stored as made by that person, on that date, in that model
(`Check.given_in`), never as the builder's. `formalisms.spec_checked(item, verified_by)` is the one
way a model type's spec code says whether an item is checked; pass it as the `checked=` argument
every time, and `formalisms.keep_check` for what stands on the ladder
(`tests/operations/test_import_changes_nothing.py`). An import (`build_from_spec(checks_from=…)`) is
recorded once in `provenance/imports.yaml` (`operations/imports.py`). A file in another tool's format comes
in through `operations/formats.py` (`latris import`): a format's `read` gives a build spec, never project
files, and `build_from_spec(imported_from=…)` builds it as `imported` and records it. A model type's formats
are declared on its `Formalism.formats`; the model map's own in `operations/formats.py`. A new spec item that can be
checked gets `origin` and `checked` fields and its export passes `**spec_checks(thing)`.

## Showing and changing entries

Every kind of entry has the same verbs (`schema/provenance.py::ENTRY_VERBS`):
the operations are generic in `operations/provenance.py` (`add_entry`,
`list_entries`, `get_entry`, `edit_entry`, `close_entry`, `remove_entry`)
and they are declared once as operations, for every kind
(`operations/specs/_entries.py`: each kind's command and route are built from
them; `cli/_entry_verbs.py` registers the commands with how they read). A new
kind's spec module declares its `add` and calls `entry_verbs`; don't write a
per-kind `list` or `close`.
`operations/provenance_view.py` is the one place that words an entry or
a thing's block: the CLI, `GET /api/provenance` and the report all render
its `EntryView` and `Block`, so add a row or change a phrase there, never
in a caller. The shared words are `target`, `attribute`, `rationale` and
`statement`, as options and as API fields; `--reason`, `--why` and the
like fail `tests/cli/test_entry_verbs.py` and
`tests/server/test_one_vocabulary.py`.

## Sessions with people

A workshop, an interview or an elicitation is a session (`schema/sessions.py`,
`provenance/sessions.yaml`): participants, consent, and activities that each
carry their own settings. What is said in one is a `Contribution`, an entry
kind, so `operations/provenance.py` constructs and writes it and the entry
guards hold it; it has `list`, `show` and `close` only. The commands are a
package each way, one module per command: `operations/sessions/` and
`operations/specs/session/` (which imports every module beside it), and
`cli/session_cmd/` registers every operation of the group. A new session
command adds a module to each and edits none. Read the session file through
`operations/session_file.py` (it reads an old-shape file as empty), commit
through `sessions.commit` (the `Session: <id>` trailer is the session's log),
and never show the answers of an activity that `hidden` says isn't revealed:
`provenance.shown` is the filter a screen's reader uses. Design:
`docs/engineering/SESSIONS.md`.

## Numbers worded for a reader

`operations/reader.py` is the one module that words a number for a reader:
rounding to what the spread supports, a probability as a count beside its
percentage, a range and a change in words, and a word beside a probability
from a published scale (`SCALES`; a new scale is one entry, and the methods
registry lists it from there). Don't round for a reader or pick a
probability word anywhere else, and never in a prompt. Where it is shown is
declared, not branched on: a pack's `PackConfig.results_form` (the report's
Results section; `exporters/report/scale.py` defines the project's scale in
the appendix of a report that uses its words) and an interpretation section's
`InterpretSectionSpec.reader_form` (its claims, and its prompt's
`READER_FORM_NOTE`). Such a section's claims from the model itself are worded too: its extractor
takes `for_reader`, and a type's own are `Formalism.reader_claims` (usually `formalisms.live_reader`:
its analysis run live, worded by its result kind's `reader_claims`). Design:
`docs/engineering/REPORT-SURFACE.md` → "The reader's form".

## The report's structure

`exporters/report/structure.py` is the one place that says where a report's sections go: the major sections
in reading order, each section's place under one, its label and what it holds. `render` groups by it for
every pack and for sections a caller chose, a pack (`exporters/packs.py`) says what it holds and never
where, and `latris export sections` gives it to an app. A new section gets its place and its line there
(`tests/exporters/test_report_structure.py` names what is missing); don't order sections anywhere else.
Design: `docs/engineering/REPORT-SURFACE.md` → "One structure".

## Root parameter convention

Operations accept `root: Path | None = None`. CLI passes `None`
(discovers from cwd via `find_project_root()`). Server always
injects an explicit path via `Depends(get_project_root)`.

## Server (FastAPI + WebSocket)

- **App factory** in `server/app.py` — lifespan manages file
  watcher + WebSocket `ConnectionManager`.
- **Dependency injection** via `server/deps.py` — routes take
  `root: Root` (`from latris.server.deps import Root`).
- **Errors** map to statuses in one place (`server/app.py`): `ValueError`
  422, `LookupError` (`operations.errors.NotFoundError`) 404, `GitError`
  500, `LLMCallError` 502. Routes don't catch these themselves.
- **One writer per project**: an app-wide dependency holds
  `operations/write_lock` for every mutating request; the LLM call
  sites release it while waiting on the model.
- **Route pattern** — router with `/api/<domain>` prefix, pydantic
  request body, calls `operations/` directly, returns
  `{"result": ..., "commit_sha": ...}` (`Result[Model]`). Every JSON
  response has a model, so the API description says what it is
  (`tests/server/test_responses_are_typed.py`): a hand-written route's
  model subclasses `routes/_envelope.py::Response` (extra fields
  forbidden), an operation's is its `output`. A model only responses
  use marks its defaulted fields required
  (`json_schema_serialization_defaults_required`; `with_config` on a
  dataclass), since they are always sent.
- **State loader** in `server/state.py` — single dict of all
  project YAML/JSONL, served at `GET /api/state`.
- **File watcher** in `server/watch.py` — `watchfiles.awatch`,
  classifies changed paths into scopes, pushes
  `{"type": "state_changed", "scopes": [...]}` via WebSocket.
  Own-mutation suppression (2s window) prevents redundant pushes
  after server-initiated writes.

## Testing

Hermetic: `tmp_path` for filesystem isolation (a fixture that
builds a project builds it once per worker with `built_once` and gives
each test a copy), `git_identity`
fixture sets `GIT_AUTHOR_*`/`GIT_COMMITTER_*` env vars,
commit signing is off for every test (`tests/conftest.py`),
`LATRIS_AI_MOCK=1` stubs all LLM calls. No network, no
real API keys required. Test directory mirrors package layout.
Coverage reporting via `pytest-cov` (configured in `pyproject.toml`).
Full testing strategy in [`docs/engineering/TESTING.md`](../../docs/engineering/TESTING.md).
