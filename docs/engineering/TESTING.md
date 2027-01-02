# Testing

How latris is tested, what the guards enforce, and what "done" means for a change. Keep this file
current: when you add a guard, change a floor or a layer, update it in the same commit (see
[Keeping this current](#keeping-this-current)).

The Latris app (React, in the browser) is tested in the private app repo; its own guide is
`docs/engineering/TESTING.md` there. The two meet at the API: the app's types are generated from
latris's OpenAPI, so a schema change here shows up there as a type error.

## Layers

| Layer | Tool | What it proves | Where |
|-------|------|----------------|-------|
| **Schema** | pytest | Models round-trip through YAML; validation refuses what it should | `tests/schema/` |
| **Operations** | pytest | Each operation does the thing and commits it | `tests/operations/` |
| **Routes** | FastAPI TestClient | Each route, its request shape and its errors | `tests/server/` |
| **CLI** | typer CliRunner | Parsing, flags, error paths | `tests/cli/` |
| **Acceptance** | the worked example | The whole CLI, end to end, as a person would use it; the spatial worked example, gridded fields and regions to a bound table | `worked_example/`, `tests/test_worked_example.py --slow`, `tests/test_spatial_example.py --slow` |
| **Replications** | pytest + `latris replicate` | The engines reproduce textbook models' known results (published, closed form or exact), each expected value recomputed without Latris; sources and findings in [REPLICATIONS.md](REPLICATIONS.md) | `src/latris/replications/`, `tests/operations/test_replications.py` |
| **Properties** | pytest + Hypothesis | The numeric kernels, the YAML round trip, the order-dependent step templates and the area-weighted mean keep their rules for any input, not only the examples someone thought of (see [Property tests](#property-tests)) | `tests/operations/test_numeric_properties.py`, `tests/schema/test_round_trip_properties.py`, `tests/step_templates/test_order_properties.py`, `tests/step_templates/test_area_mean_properties.py` |
| **Guards** | pytest | The rules below hold across the codebase | named `*guard*`, `test_routes_are_tested.py`, `test_worked_example_coverage.py`, `test_formalisms.py`, `test_no_type_branches.py`, `test_help_covers_model_types.py` |

## Hermetic

Every test runs without a network, real keys or global state (one exception: a replication whose data
can't be shipped, `flexsurv-bc`, fetches them, and its tests skip where they can't be fetched): `git_identity` sets git's identity from
environment variables; commit signing is off for every test whatever the machine's git config says
(`tests/conftest.py` sets it through `GIT_CONFIG_*`, which reaches child processes too — a suite makes
thousands of throwaway commits, and a signing helper can run out of file handles under that load), and
so is git's background housekeeping (`gc.auto`, `maintenance.auto`: a detached `git maintenance` can
still be writing in a repository a test is copying);
`LATRIS_AI_MOCK=1` swaps the LLM for a mock; each test works on its own project in
`tmp_path`; the suite runs in parallel (`pytest-xdist`). The worked example writes its transcript outside
`tmp_path`, so it is `@pytest.mark.slow` and serialised.

The worked example's transcript is reproducible: two runs on one commit write the same bytes, so a
draft's regenerated transcript shows only what its change changed. While it runs, Latris's clock
(`schema.common.now_utc`), its ULIDs (`schema.ids.new_id`), git's commit dates and the stopwatches that
time a run are on a fixed clock (`deterministic` in `worked_example.py`); each section starts its own
stretch of that clock, and the project folder has a fixed name (deleted only when it carries the
example's mark, and never while another run holds it). The commit ids the transcript prints are
stand-ins (`StandIns` in `worked_example.py`): a real id includes the id of the commit before it, so
a command added to a project would change every commit id printed after it there, and two drafts that
each add a command to one project would conflict on them. A stand-in is the hash of the section and the
command that made the commit, as long as the id printed and in the same alphabet, and a later command
that names that commit (a log, a diff) shows the same stand-in; Latris itself still writes and reads
the real ids, and only the written transcript is changed. Two committing commands written the same in
one section, or two sections with the same heading, are told apart by their place (the first, the
second), so inserting an identical command before its twin, or a section with a heading used later,
moves the twin's stand-ins too; any other insertion moves none. `tests/test_worked_example_reproducible.py` checks
that each reader of the clock is on the fixed one, that no other code reads the wall clock, and runs a
short stretch twice, under two hash seeds, comparing the transcripts; it also runs a short project twice,
once with a command that commits added in the middle, and checks that no other line changed. The whole
example is too slow to run twice in the suite. A regeneration that rewrites lines a
change didn't touch means something else reads the wall clock, or writes a set in its own order: fix
that (sort what is written), and don't commit the noise.

## Every machine

A pull request into `main` runs the suite on every machine, as a release and a run started by hand
do (a direct push to `main` runs Linux alone). Until 2026-12-27 a pull request ran Linux alone, and what
only Windows fails was found by the next release. The commonest way a change passed on Linux and failed on Windows was text
read or written with no encoding named: `path.read_text()`, `path.write_text(s)`, `open(path)`, or
`subprocess.run(..., text=True)`. Linux and macOS read and write UTF-8 by default; Windows uses the
machine's code page, and the first arrow or accent fails.

That fault now fails on every machine. CI sets `PYTHONWARNDEFAULTENCODING=1` for every job, which makes
Python warn wherever the default encoding is used, and pytest turns the warning into an error
(`pyproject.toml`, `filterwarnings`): in the suite and in the worked example. The wheel's smoke test
is a script, so CI runs it with `-W error::EncodingWarning`. So in a test, in a script and in the
library: name the encoding, `encoding="utf-8"`, every time.

A local run catches it too, with nothing set. Python reads that switch only as it starts, so a `pytest`
or `python -m pytest` run without it is started again with it (`tests/conftest.py`, `pytest_configure`):
the same command and arguments (a launcher that hides the `pytest` script from the interpreter gets
`python -m pytest` with the same arguments), before any test runs, and its exit code is the run's. A run inside
another program (`pytest.main` from an editor or a script) can't be started again, and stops with a
usage error saying to set `PYTHONWARNDEFAULTENCODING=1`. `tests/test_encoding_flag.py` holds it: a
pytest started with the switch taken out of its environment fails on a `read_text()` with no encoding
named (`tests/encoding_probe.py`, which the suite itself never collects).

A library of someone else's that trips the warning gets one `ignore` line there, with the library named.

**A test removes a store object with `tests.store_objects.remove_object(root, fingerprint)`**, never with
`unlink` or `os.remove`. The store makes every object read-only, and Windows refuses to delete a read-only
file where Linux and macOS allow it, so a test that deleted one by hand to play "the bytes are gone" passed
everywhere but Windows, and three releases stopped on it (#548). The helper removes an object as the store's
own removal does. Every run refuses any other deletion of a file under a store's `objects` folder made from
a test's own code, on every machine (`tests/store_objects.py`, installed by `tests/conftest.py`,
`pytest_configure`): the test fails with a `HandRemovalError` naming the helper, even when it made the file
writable first, or deleted it by its name inside a folder held open (`dir_fd`, read through `/proc` on Linux).
The store removing its own objects (`trim`) and a whole folder's removal (`shutil.rmtree`,
a `TemporaryDirectory` ending, pytest clearing a test's folder) are let through; `tests/test_store_objects.py`
holds both.

Two things this does not catch, both left to the full matrix. A fault only Windows has for another
reason: a file still open when it is deleted, a path's separators, text printed to a console that is
not UTF-8. And a line that runs only in a process a test starts (`python -c`, a script): that process
warns and carries on, because failing there would need other people's libraries excused module by
module, and a new release of one would turn CI red. The library's own code runs in the test process
too (the CLI through its runner, the server through its test client), so little is reached that way
alone. A test that reads what such a process printed names `encoding="utf-8"`: git writes UTF-8, the
`latris` command sets its own output to UTF-8 (`cli/app.py`), and every other Python a test starts is
told to (`tests/conftest.py` sets `PYTHONIOENCODING`).

## Property tests

An example test says "this model gives this number". A property test says what must be true of *any*
model, and Hypothesis generates the models, looking for one that breaks the rule and shrinking it to the
smallest that does. They cover what examples and replications can't reach: the input nobody thought of.

- `tests/operations/test_numeric_properties.py` — the kernels, without a project or git, so hundreds of
  generated models cost what one project fixture does: a fault tree's exact top-event probability agrees
  with enumeration, never falls when an event gets likelier, and sits under its cut-set bounds; MCDA
  values run from 0 to 1 and ignore a criterion's units, and a reported rank reversal is a real tie; a
  decision tree's rollback is optimal and perfect information is never worth less than nothing; a Markov
  matrix's rows are distributions and the cohort is conserved; FCM activations stay in [0, 1]; quantiles
  rise, Latin hypercube fills every stratum, sampling repeats for a seed; Bayesian-network posteriors sum
  to 1 and average back to the prior; options compared on the same draws meet a threshold in the share a
  count gives, and their paired difference is the difference of the shares.
- `tests/step_templates/test_order_properties.py` — the order-dependent step templates give every row
  the same result whatever order the table's rows are in, times written as tenths the result whole
  times give, and two group columns what one column holding the pair gives.
- `tests/operations/test_reader.py` — the reader's form (`operations/reader.py`): what a reader is shown
  never contradicts the exact number. A count and its percentage agree and are the nearest to the
  probability; a word is a band the shown percentage falls in (the narrowest, on the IPCC's scale), and
  ICD 203 words a probability and its complement alike; a rounded value lies within its rounded range; a
  change's two counts and its relative figure agree. The scales' band edges are example tests, written
  out from the published tables and read against the primary documents (the date and pages are in the
  test's comment).
- `tests/schema/test_round_trip_properties.py` — the model map, numbers, probability tables and
  uncertainty specs read back as written, byte for byte, whatever text they hold (`yes`, `null`, `1e3`,
  quotes, line breaks, other scripts) and whatever floats.

Settings are shared (`tests/properties.py`): the same examples on every run (`derandomize`, no example
database), so CI and your machine fail on the same input and a run never fails for an input no other run
saw; no deadline. A new numeric kernel gets its properties here: ask what must hold for every input (a
bound, a sum, a symmetry, agreement with a slower exact method) and write the generator for its inputs.

When a property finds a real bug, don't narrow the generator to hide it. Fix it, or keep the smallest
failing case as its own test marked `xfail(strict=True)` with the reason and open an issue; the strict
mark fails the suite the day the bug is fixed, so the test gets its mark taken off (as
`test_next_line_character_round_trips` did, once a "next line" character stopped reading back as a space).

## Guards

Guards are tests that check a rule across the codebase rather than one behaviour. When one fails it says
what to do.

| Guard | Rule |
|-------|------|
| `tests/server/test_routes_are_tested.py` | Every server route is named by some test. Only latris's own routes count: routes a plugin adds (`latris.server_plugins`) are tested where the plugin lives. The routes latris itself adds when a host supplies a runner for recipes aren't in a server with no plugin, so this guard doesn't see them: the files in `tests/server/` that register `tests/testing/fake_runner.py` through a test plugin test them, each route in the file for what it does (`test_recipe_runner_routes.py` the runs, `test_try_draft_routes.py` a draft tried in place, `test_draft_code_routes.py` keeping one, `test_step_combine_runner_routes.py` a combine). |
| `tests/test_worked_example_coverage.py` | Every CLI command appears in the worked example. |
| `tests/test_ci_constraints.py` | CI installs pinned versions: every install step of `ci.yml` that feeds the tests names `.github/ci-constraints.txt` and gives it to pip's builds (the `build` job, which tries the wheel against the newest versions, doesn't), and the file has one pin, inside `pyproject.toml`'s range, for every package the `server`, `data` and `dev` extras, the core install and the build name, on each system and Python CI runs ("What CI installs"). |
| `tests/test_siblings_workflow.py` | The release's check of the app (`siblings.yml`) installs the app with the app's own constraints file when its checkout has one, gives the file to pip's build of the app, installs an app without the file as before, and never holds this latris's wheel to it. |
| `tests/operations/test_formalisms.py` | Every model type is complete: its plugin, spec field, analyses, foundations entry, help topic. |
| `tests/test_no_type_branches.py`, `tests/operations/test_no_type_branches.py` | Shared code doesn't branch on a model type's name (the first scans the whole package outside each type's own modules; the second the shared layers — operations, exporters, server, ai, diff — with a wider pattern). Both take the type ids from the registry. |
| `tests/test_no_type_tables.py` | Shared code doesn't *name* a model type either: nothing defaults to a type (`or "cld"`, `.get(…, "cld")`, a parameter or field defaulting to one) except the one exception listed with why, and type ids written as literals in shared code — a dict keyed by type, an `applies_to=(…)` tuple, a data path in a module that isn't the type's — only go down (ratchet below). A module belongs to the types whose formalism declares it as `cli`/`routes`, that it registers, whose id or command name its path carries, or that the guard's `OWNED` names with why. |
| `tests/test_new_formalism.py` | A new model type is one plugin module plus the central entries (ARCHITECTURE.md → "Adding a formalism"): it adds a small type to a copy of the package through those places alone, uses it through the commands every type shares in a fresh interpreter, and runs the wiring guards on the copy (`test_formalisms.py`, the help guard and the three no-type guards). A per-type table in shared code fails it; a new central entry is added to its `ENTRIES` and to ARCHITECTURE.md together. |
| `tests/operations/test_methods_register.py` | Every analysis names the method it stands on. |
| `tests/operations/test_workflow_declarations.py` | Every analysis and edit operation declares its step in the workflow structure (`schema/workflow.py`), and the classification is pinned. |
| `tests/test_places.py` | Every CLI command, server route and help topic declares its place in the workflow structure (`PLACE` in its module, `place:` in a topic's header); composites name what they carry out; the CLI reference's "Commands by stage and track" index is current (`python scripts/gen_cli_index.py`). |
| `tests/schema/test_model_types.py` | Model-type text is about the method, never the GUI's status. |
| `tests/schema/test_targets.py` | Every ID kind is placed in `schema/targets.py`: something a provenance entry can be about, something that will be, or something that never is, with the reason. |
| `tests/operations/test_targets.py` | One resolver: a module that writes an entry (an assumption, a decision, a question, a sign-off, a challenge, evidence) finds its target with `operations/targets.py`, and each writer refuses a target that names nothing. A module that writes an entry about an ID it just made is listed there; the list only shrinks. |
| `tests/schema/test_declared_values.py` | Declared values: every typed value name the code uses (`sd:constant`, a value file, a range's cell) is in its model type's `ModelTypeSpec.values`, or listed as not a value with the reason; an entry naming an undeclared one is refused. A model type that gains a value, or code that writes a typed name, without the declaration fails it. |
| `tests/operations/test_scenarios.py` | A scenario has an ID: saving it again keeps it, an entry is about it by name, a rename keeps its entries and its results, a check doesn't age its results, a name two model types share asks for the ID. |
| `tests/operations/test_one_writer.py` | One writer: only `operations/provenance.py` constructs a provenance entry or writes an entry file; every kind has one file in `provenance/`; evidence leaves with its target and the other kinds stay. The list of exceptions is empty. |
| `tests/operations/test_origins.py` | Every `source_id` resolves: each kind of record a `source_id` can point at is registered (`schema/origins.py`) with the origins that may point at it and has a reader; one resolver finds each in one shape; `check integrity` reads its rule from the registry. |
| `tests/ai/test_applied_provenance.py` | What an applied AI proposal writes points at its call (`origin`, `source_id`, `agent`), a person's later addition doesn't, and only `ai/interactions.py::apply_proposal` calls a proposal's `apply`. |
| `tests/cli/test_entry_verbs.py` | The same verbs: every kind of entry has `add`, `list`, `show`, `edit`, `close` and `remove` (less the two in `schema/provenance.py::VERBS_NOT_FOR`) with the shared options, and no command spells a reason, a target or an attribute another way (`--reason`, `--why`, `--target-id`, ...). The one exception, an argument map's linked reason, is listed with why. |
| `tests/server/test_one_vocabulary.py` | One vocabulary in the API: no request model names a reason, a target or an attribute another way, and the shared entry routes take the shared names. The request models that still use an older name are listed; the list only shrinks. |
| `tests/operations/test_import_changes_nothing.py` | An import changes nothing: every example model, built by one person with everything checked, exported as a build spec and opened in an AI agent's session under another name, says the same of each thing as before (origin, who checked it and when, who wrote an entry), and each check says which model it was made in. An agent's own build of the same spec keeps no check. Every `checked=` in a model type's spec code comes from `spec_checked`. |
| `tests/operations/test_imports.py` | The import record: a library load writes one, a plain build writes none; a changed source is found item by item, raises one question each as Latris's own, changes nothing else and is asked about once. |
| `tests/operations/test_signoff_rule.py` | Sign-offs follow one rule (PROVENANCE.md → "What a sign-off covers"): the doc's table names every registered kind of target and says, as `schema/targets.py` does, whether it is made or computed; a made thing's check and sign-off stand when a neighbour of every kind changes around it; a computed thing's sign-off lapses when something it was computed from changes, and a computed kind with no such case fails. |
| `tests/operations/test_every_entry_every_target.py` | Every entry on every target: for each kind of entry and each kind of target, the entry is added by the name a person types, resolves, is in the thing's block and the register, is beside the thing in the report, shows in the diff naming it, and is kept or removed with it. The kinds the report has no place for are listed with why; the list only shrinks. |
| `tests/operations/test_one_ladder.py` | One ladder: no stored model keeps a rung or an approval flag (the exceptions are listed with what they say instead); only a person checks; only `operations/maturity.py` works out a rung; a person's citation check is the check, and any other change of verdict clears it. |
| `tests/schema/test_one_block.py` | One block and one name: a stored schema model that declares `origin`, `source_id`, `checked` or `rationale` inherits `Provenanced` (the exceptions are listed there with their reasons; the list only shrinks), and the names the block replaced (`authored_by`, `reason`, `informants`, `maturity`, …) stay out of the schema. |
| `tests/test_operation_parity.py` | One description per operation (#155): every operation in `operations/specs/` has a command, a route, a place and an example (an operation with a command and no route is in `NO_ROUTE` with why: `data run`, which runs a project's own code, and `data remote set`, `data push` and `data pull`, which make the machine reach a place the caller names; their CLI JSON is still held to their declared `output`), and its CLI `--json` and its route give the same JSON for each example, run on two copies of one fixture project; that JSON, read into the operation's declared `output` (its route's response model) and written back, is unchanged, so the API description says what the route sends. Every CLI command is an operation or is in `NOT_OPERATIONS` with why (it reads this machine, holds a key, or talks to the shared copy with credentials); `cli/` and `server/` import nothing private from `operations/` (`PRIVATE_IMPORTS_LEFT` is empty); no OpenAPI schema keeps a module-path name; and a person's check has one option name, `--checked` (`--unchecked` to clear it): no operation names an option `--verified` or `--unverified` (#445). |
| `tests/schema/test_no_shims.py` | No shims (#154): no comment or docstring in `schema/` says a field or a reader is there for older records ("written before", "legacy", "back-compat", …). Older projects are refused on load, so the schema reads one shape; a deliberate exception is listed with why, and the list is empty. |
| `tests/test_help_covers_model_types.py` | Every stable model type in the registry has a help topic of its own (category `model-types`, the type named in its title) and an entry in the overview topic's list of current types; no topic stands for two types, and the overview lists nothing that isn't one. |
| `tests/test_public_content_check.py` | The public-content scanner (`scripts/check_public_content.py`, run on every pull request by `public-content.yml` against a private list) finds a listed term in added lines, file names and commit messages, and never prints the term. |
| `tests/test_wording_guard.py` | What a person or a prompt reads (help topics; the strings and pydantic descriptions in `ai/prompts/`, `ai/context/`, `ai/proposals/`) says "model map", never "substrate" (code, paths and anything in backticks are left alone); the help topic of a model type whose links aren't causes says "causal" only to name a causal type; nothing describes Latris itself as a causal-modelling tool. |
| `tests/test_docs_guard.py` | The docs say what the code does. In every Markdown doc (README, `docs/`, the help topics, the agent notes, `llms.txt`): relative links and `#anchors` resolve; every `latris ...` command and its `--options` exist (`latris <kind> <verb>` stands for every kind of entry); every command has a line in `CLI_REFERENCE.md`; every `/api/...` path is a route; every `src/latris/...` file, and every name a doc gives as <code>file.py::name</code>, exists; a count of ten or more model types is the registry's; every doc under `docs/` is linked from `docs/README.md`; a help topic's "see *Title*" names a topic. A section cited as `DOC.md → "Heading"` (in a doc or the code) exists; SCHEMA_NOTES' file map names every file `repo/layout.py` makes, and nothing else. What a doc names on purpose that isn't here (the app's routes, the planned `compile/`) is listed in the test with why. |
| `tests/server/test_responses_are_typed.py` | Every route says what its JSON response is (#187): no 2xx JSON response in the OpenAPI document is free-form (a `dict[str, Any]`, or a list of them), since the app's API types are generated from it. A route built from an operation declares its `output`; a hand-written route's model subclasses `routes/_envelope.py::Response`, which forbids extra fields, so a model that misses one fails the route's tests rather than FastAPI dropping the field; a file or text download declares its `response_class`. The `Result` envelope's `commit_sha` is required in every response schema. Inside a typed response it walks every schema the responses reach (#191): a field that is still free-form is listed in `free_form_fields.txt`; and a field with a default on a model only responses use is required (the model sets `json_schema_serialization_defaults_required`, by `model_config` or, on a dataclass, `with_config`), unless the model leaves fields out (`AsGiven`, or a route that sends only the fields it set, listed in `MAY_LEAVE_OUT` with why). A model requests use too keeps one schema (the flag would split it into `-Input` and `-Output`); the test names the shared ones that have a default. |
| `tests/exporters/test_pack_coverage.py` | Every report pack shows the sections it declares and no others: the exporter's sections (`exporters/report/assemble.py::SECTIONS`) are exactly the ones a pack can name (`exporters/packs.py::ALL_SECTIONS`), a pack names only those and moves none out of the major section the report's structure places it under (`exporters/report/structure.py`; `tests/exporters/test_report_structure.py` holds that structure: every section placed exactly once, chosen sections laid out by it, an unknown one refused), and on a project with something in every section (`latris.testing.build_full_report`) each pack's report has each of its sections and none of the rest. What a section shows is written in the test, not read back from the exporter. A pack that names a section nobody writes, or a new section no pack list names, would otherwise render without an error and without the section. |
| `tests/step_templates/test_convention.py` | Every step template follows the convention its package states (`latris/step_templates/__init__.py`), since a template is copied into people's projects and must stand alone: one public function named as its file, `TEMPLATE` and `VERSION`, no import beyond pandas, settings keyword-only, a required setting left out refused with what to give, settings in the library's words (`into` with `overwrite`, `rationale`, `statistic`, `remove_`; never `target`, `reason`, `func` or `drop_`) (that each leaves its input unchanged is checked in its own tests). |
| `tests/test_complexity_guard.py` | No function is more complex than the limit (cyclomatic complexity 30, counted as `radon cc` counts it). |
| `tests/test_store_objects.py` | A test removes a store object through `tests.store_objects.remove_object` alone: any other deletion of one from a test's code fails on every machine, as Windows makes it fail ("Every machine"). |
| `tests/repo/test_store.py::test_the_store_folder_is_touched_by_the_store_alone` | The data store is a chokepoint (ARCHITECTURE.md → "The chokepoint files"): no module but `repo/store.py` (and `repo/layout.py`, which gives the paths) uses the store's paths, by attribute or by import, so every object is written atomically, read-only and checked by its fingerprint. |
| `tests/test_layering.py` | The layers hold: the import contracts in `pyproject.toml` (`[tool.importlinter]`, run with import-linter from the `dev` extra) pass; no module imports another package's private name, beyond the per-file counts in `tests/layering_exceptions.txt`, which only go down; the contract against cycles inside `operations/` ignores no more imports than that file's `acyclic` line, which only goes down too; nothing outside `repo/` calls `run_git`; and `.graph-tooling` is spelled as a path in `repo/layout.py` only. |
| `tests/test_type_check_guard.py` | The type annotations are checked: `mypy` (settings in `pyproject.toml`, version pinned in the `dev` extra) finds no more errors in any file than it had. |

### Ratchets

Some guards started with existing gaps. Rather than fail from day one, each lists today's gaps in a file
that **only shrinks**:

- `tests/server/untested_routes.txt` — routes with no test yet. Empty since 2026-11-28: every route has a
  test, and the guard keeps it that way.
- `tests/server/untyped_responses.txt` — routes whose JSON response has no model yet.
- `tests/server/free_form_fields.txt` — fields inside typed responses that are still free-form (most are by
  nature: an AI proposal, an analysis's `result`).
- `worked_example/not_in_worked_example.txt` — commands not in the worked example yet (some can't be:
  they need real keys or a network). The `sync` commands that talk to the hosted service run there
  against `tests/sync/fake_control_plane.py`, so the worked example needs the repository's `tests/`
  package and pytest.
- `tests/complexity_exceptions.txt` — functions past the complexity limit, each with its score. A listed
  function must not grow; split it into smaller ones and take it off.
- `tests/type_literals.txt` — model-type ids written in shared code, per module (latris#153). Move the
  table onto the type's formalism, or derive it from the registry, and lower the count.
- `tests/type_errors.txt` — type errors per file. A file not listed has none; a listed file must not
  gain any, and when its errors are fixed its count comes down.
- `tests/wording_exceptions.txt` — wording the wording guard would refuse, per rule and file ("substrate"
  where a reader meets it; "causal" in a non-causal type's topic). Counted the same way: reword, then
  lower the count.

A new route, command, over-complex function, type error or wording slip can't join a list: write the test,
add the command to the worked example, split the function, fix the types, or reword. A listed one that is put right (or
removed) must come off — the guard fails until it does, so the list stays true.

The coverage floor works the same way: `fail_under` in `pyproject.toml` sits a point under measured
coverage and only goes up. When coverage rises, raise it.

Coverage is measured on the suite without the worked example, which runs in its own CI job. The CLI's
modules therefore read lower than they are tested: most of their commands run end to end there. A
command's own branches (its flags, its error messages) still want a test under `tests/cli/`.

## Done means

A change to latris is done when:

1. **Schema** changes have a round-trip test; **operations** a test in `tests/operations/`; **routes** a
   test in `tests/server/` (the route guard checks); a **numeric kernel** properties in
   `tests/operations/test_numeric_properties.py`; **CLI commands** a step in the worked example (the
   coverage guard checks), with the transcript regenerated and committed. A new **command, route or help
   topic** declares its place in the workflow (the places guard checks).
2. A user-facing change updates its **help topic** (its file in `src/latris/server/help_topics/`).
3. `python -m ruff check src tests` is clean and the full suite passes (`python -m pytest`).
4. If the API changed, the app's types are regenerated there (`scripts/gen-api-types.sh` in the app repo)
   and the app typechecks.
5. This file and `CLAUDE.md` still describe how things work, and every doc the change makes wrong is
   fixed (the docs guard, `tests/test_docs_guard.py`, catches the mechanical part: commands, options,
   routes, files, links and counts; prose about behaviour is still yours to read).

## Speed

The suite is fast by not doing the same work twice, never by running less. When it slows down, find
where with `python -m pytest --durations=50` (and `--durations-min=0 --durations=0` for every test),
then:

- **A fixture that builds a project** for each test: build it once per worker with `built_once`
  (`tests/conftest.py`). Move the building into a module-level function of a directory, `_build_x(base)`,
  that returns the root (or the root and what it made); the fixture is `built_once(_build_x)`, plus
  `monkeypatch.chdir(root)` if the tests need it. Each test gets its own copy, so tests can change it
  freely. The common shapes (an empty project, two factors, a triangle, the SD bathtub) are
  ready-made: `empty_project_root`, `two_node_project_root` and the rest. What is copied has its git
  objects in one pack (`built_once` repacks what it built): a project with a few dozen commits is
  about a thousand object files, and copying and deleting them for every test was about 6% of a
  run. When the build itself takes seconds, give the file an `xdist_group` too (next), or
  every worker builds it; two files that start from the same project share one build function and one
  group (`tests/exporters/full_report.py`).
- **A module- or session-scoped fixture** runs once on every worker that gets one of the module's
  tests. When it is costly, mark the file `pytestmark = pytest.mark.xdist_group("<name>")`: the suite
  runs with `--dist loadgroup`, so one worker runs the whole file. (xdist 3.8 ignores groups under
  pytest 9; `tests/conftest.py` puts them back, and `tests/testing/test_examples.py` fails if they are
  ignored again.)
- **A test of the machinery** (checking, keeping, refusing) needs the quickest input that exercises it,
  not the biggest: the replication plumbing tests use `kn-earthquake`, and each replication is
  reproduced in full once, by `test_reproduces`.

Two costs sit in the package, so they speed up the CLI and the server too: every change is one commit,
made with two git processes (`auto_commit`: add, then commit, with HEAD's SHA read from the ref file),
and YAML is read with libyaml's C parser (`repo/yaml_io.py`: the same data as the pure-Python parser,
which still writes every file).

Importing the package is paid by every worker as it collects the tests, and by every `latris` a test
starts. A slow import is a slow suite and a slow command: registering each command once walked the whole
call stack with `inspect.stack()`, which made importing the CLI take 3.7 seconds where 1.6 do, and
collecting the tests 13 where 6 do. `python -X importtime -c "import latris.cli.app"` shows where an
import goes, and `python -m cProfile -m pytest --collect-only -q -n0` where collection does.

**The same commit takes very different times in CI, because the machines differ.** The runs of a week
fall into groups: the Linux test step took 9 to 12 minutes on some and 13 to 20 on others, for the same
tests, often on one branch within the hour. The step before it, which only installs the package and runs
no test, splits the same way (46 to 61 seconds against 66 to 85, with no overlap), and so does every
test in the log's `--durations`: the job landed on a slower machine (#533). So before looking for a slow
test, compare the install step of a slow run with a fast one's, and read the line each run's log now
ends with, which names the processor, its CPUs and the workers (`machine: ...`, `tests/machine.py`). The
limit in `tests/suite_minutes.txt` is on the median, so the suite has to fit on the slower machines too.

Coverage costs most under CI's tracer. On Python 3.14 coverage.py measures branches with the
interpreter's own monitoring (`COVERAGE_CORE=sysmon`), which CI's coverage run uses; on older Pythons
coverage falls back to its slower tracer, so measure locally on 3.14 too
(`COVERAGE_CORE=sysmon python -m pytest --cov`). The type-check guard's mypy takes ~35s from cold and
~3s from its cache, `.mypy_cache`, which CI keeps between runs.

On Windows the cost is the disk. The suite writes thousands of small projects under the temporary
folder, and a Windows runner's `C:` checks every file as it is written. CI's test job makes a Dev Drive
(a virtual disk that Windows scans after a write, not during it) and points `TMP` and `TEMP` at it:
the job went from 53 to 57 minutes to 30 to 46 (five jobs measured). The Dev Drive has a fixed size (`ci.yml`), and the suite's
folders, all kept, came to more than that (8.3 GB on Linux on 2026-12-24, when a release stopped on it,
#481): so a passing test's `tmp_path` is removed as the test ends and a failing one's is kept to look at
(`tmp_path_retention_policy = "failed"` in `pyproject.toml`; the same run then peaked at 440 MB). A fixture's folder made with
`tmp_path_factory` (a `built_once` project) stays for the run. pytest removes a passing test's folder with
`shutil.rmtree(..., ignore_errors=True)`, which on Windows leaves every read-only file (a store object, a
git object) without saying so; so on Windows `tests/conftest.py` (`pytest_runtest_teardown`) clears the
read-only flag under the test's `tmp_path` first (`tests/store_objects.py`, `writable_tree`).

Windows is still the slowest machine by far, and it slowed faster than the suite grew: 30 minutes for
6,597 tests on 2026-12-10, 54 for 9,720 on 2026-12-24 (Linux: 8 and 11). So CI runs Windows as three
jobs at once, each a third of the tests: `python -m pytest --part 2/3` keeps the tests whose ID falls in
that part (`tests/quiet_run.py`; every test is in exactly one part, on every machine, and
`tests/test_quiet_run.py` holds that). A part builds its own `built_once` projects, so three parts cost a
little more machine time than one run and finish in well under half the wait. The Linux job that measures
coverage runs as two parts the same way (#540): on GitHub's slower Linux machines the whole suite took 13
to 20 minutes, over the limit below. Each part writes its coverage data and reports nothing (one part runs
only some of the code); the `coverage` job then combines the two, prints the total and the lines no test
runs, and holds the floor. A direct push to `main` runs the whole suite as one job, which holds the floor
itself. Each test job ends its log
with its slowest tests (`--durations=25`, a second and over), which is where to look when a machine slows.

**A run that goes quiet stops itself and says where it was.** On 2026-12-24 a Windows run printed a
result for every test, then nothing for 37 minutes, until the job's 90-minute limit stopped it; its log
could not say where it was stuck. CI now sets `LATRIS_TEST_QUIET_LIMIT` (seconds; `ci.yml` sets ten
minutes): once that long passes with no test reported, pytest writes every thread's stack to the log
(`Timeout (0:10:00)!`, then the stacks) and exits with code 1, and each xdist worker has written its own
stacks a little before, so the log holds the stuck one's (`tests/quiet_run.py`). A run stopped this way
has failed, whatever its tests did: read the stacks, fix what hangs. Without the variable nothing
watches, so a breakpoint in your own run can wait. The 90 minutes remain for what the watch can't see.

## Running

```bash
python -m pytest                                    # everything, in parallel
python -m pytest -n0                                # serial: clean tracebacks, breakpoints
python -m pytest tests/server/test_bn_routes.py     # one file (the inner loop)
python -m pytest --cov --cov-report=term-missing    # with coverage (CI enforces the floor)
python -m pytest tests/test_worked_example.py --slow  # regenerate the worked-example transcript
python -m ruff check src tests                      # lint, as CI does
python -m mypy                                      # type-check (the guard runs it in the suite)
python scripts/mutation_report.py "latris.operations._ft_engine*"  # mutation-test one kernel (needs mutmut)
```

CI (`.github/workflows/ci.yml`) runs lint, the suite with coverage (on Python 3.14, see "Speed"), the
worked example, and the built wheel's smoke test (below). A test that fails with a git
error (`GitError`: git can trip over itself on a busy runner) is run again, up to twice; any other failure
fails the first time, so a flaky test shows up instead of passing on a retry.

## What CI installs

CI installs the exact versions `.github/ci-constraints.txt` pins, not whatever is newest that minute:
every install step of `ci.yml` that feeds the tests says `pip install -c .github/ci-constraints.txt`.
A pull request and the release that follows it (Publish calls the same workflow) are therefore tested
against the same versions, and a run goes red because a change of ours is wrong, not because a
dependency released something in between (#544 was numpy, between a batch's run and the release's).
What people install doesn't change: `pyproject.toml` keeps its ranges and the wheel carries no pins.
The `build` job is left unpinned on purpose, so the wheel still meets the newest versions there
("The built wheel", below).

The file is one resolution for every Python and system CI has: a package whose newest version depends on
the Python, or that one system alone installs, is a line with a marker. It also pins what pip installs
to build things: the project's own build backend (`[build-system] requires`, which the script reads),
and `editables` and `setuptools`, which an editable install and a dependency with no wheel need and no
metadata names (they are in the file's `# also:` line, with `uv`). pip builds in an environment of its
own that `-c` doesn't reach, so the steps that install the project also set `PIP_BUILD_CONSTRAINT` to
the file; a pip older than 25.3 doesn't know the variable and builds with the newest. `scripts/refresh_constraints.py`
writes it, and nobody edits it by hand:

```bash
python scripts/refresh_constraints.py --check   # what a refresh would move; changes nothing
python scripts/refresh_constraints.py           # the newest versions the ranges allow; says what moved
python scripts/refresh_constraints.py --keep    # pin a new dependency or a changed range; move nothing else
```

The script needs `uv` on the machine it runs on (`pip install uv`): uv resolves for every Python and
system at once, where pip resolves only for the one it runs on. Installing from the file is plain pip.
`--check` exits 0 when the file is the newest the ranges allow, 1 when something would move and 2 when
it couldn't tell. `--project` and `--file` point it at another project's `pyproject.toml` and file; the
file's first lines hold the extras it is for, and a tool pinned beside them (`--also`). The app keeps
such a file for its own CI, written by this script, and the check of the app before a release installs
the app with it ("Before a release: the siblings", below). `--without NAME` leaves one package's own
line out of a file while still pinning what that package needs: it is for a project that holds a
package to one exact version itself and follows its releases, as the app does latris, where a line in
the file would refuse the very install that moves the version. The file's `# without:` line keeps the
name.

- **A change that adds a dependency or changes a range** in `pyproject.toml` runs `--keep` and commits
  the file with it. `tests/test_ci_constraints.py` fails until it does, and says so.
- **Newer versions arrive once a week.** The weekly health agent runs the refresh and hands the file
  over in its weekly piece ("Weekly", below), so a new release of a dependency is first met in a pull
  request's CI, on the whole matrix. When the refreshed file fails there, that is a finding to file and
  fix on that pull request; `main` and the release keep the versions that passed.
- The weekly health report still runs the suite against the newest versions where it runs, and says how
  old the file is and what a refresh would move.

`tests/test_ci_constraints.py` holds the workflow to the file (each install for the tests names it and
gives it to pip's builds, the `build` job doesn't, the pip and mypy caches take its hash, and the
`server`, `data` and `dev` extras are installed) and the file to `pyproject.toml` (one pin for every
package those extras, the core install and the build name, inside its range, on each system and Python
of the matrix). `tests/test_refresh_constraints.py` runs the script against a made-up index, with the
real resolver: CI's test job installs `uv` and sets `LATRIS_TEST_NEEDS_UV`, so there those tests can't
be skipped; where the suite runs without `uv` (a machine that hasn't it, another workflow) they are.
`tests/test_siblings_workflow.py` holds the release's check of the app to the app's file (below).

## The built wheel

The suite runs from the source tree, where every file is present whether or not the wheel packs it. A
help topic, a library model or an example project left out of the wheel passes every test and fails
for whoever installs the release. CI's `build` job therefore installs the wheel it has just built into
an empty environment, with the newest versions of its dependencies and not the pinned ones ("What CI
installs", above), and runs `scripts/smoke_wheel.py` from another directory: the console script, the
bundled guide (`latris docs`), a project started from the library with its checks and its report, the
step templates with the tests each ships with (a step added from one brings them, and they pass), an
example project (`latris.testing`), and the server's health, help topics, library and state. The script
refuses to run against the source tree. Locally:

```bash
python -m build --wheel . && python -m venv /tmp/smoke
/tmp/smoke/bin/pip install "$(ls dist/latris-*.whl)[server,data]"
(cd /tmp && /tmp/smoke/bin/python "$OLDPWD/scripts/smoke_wheel.py")
```

When the package gains a kind of file that isn't Python (a new folder of templates, data or docs), add
a step there that reads it.

## Before a release: the siblings

Each sibling repo's CI tests it against the latris it pins, so all four can be green while the next
latris breaks one. `.github/workflows/siblings.yml` builds a commit's wheel and runs against it the
app's Python tests and GUI typecheck (with API types regenerated from that latris) and the examples'
gallery and library build. Publish runs it first and stops if it fails (CLAUDE.md → "The four repos and
a release"). To try a change against the siblings before it merges, run it on the branch:
`gh workflow run siblings.yml --ref <branch>`. It changes nothing in any repo.

The app is installed there with the versions its own CI installs: the app's checkout has a constraints
file of its own (`.github/ci-constraints.txt`, written by `scripts/refresh_constraints.py` here; "What
CI installs", above), and the step that installs the app names it (`pip install -c`, and
`PIP_BUILD_CONSTRAINT` for pip's build of the app) whenever the checkout has one. So the check stops a
release because of this latris, not because a dependency of the app released something since the app's
last green run. That file has no line for latris, and the wheel being tried is then installed over the
app's pin with no constraints, so a dependency this latris newly needs, or needs newer, still comes in.
An app checkout without the file is installed as before, with the newest versions; the run's summary
says which it was. `tests/test_siblings_workflow.py` holds this, on the workflow's text and by running
the step's script with a stand-in for `python`. The examples are installed from their own
`requirements.txt`, as their build installs them.

## When `main` is red

CI failing on `main` is run once more by itself (`ci-alarm.yml`, `scripts/ci_alarm.py`). A second failure
opens the `ci-red` issue, which names the tests and machines and is the first thing to fix; a pass on the
second attempt files each test that failed the first time as `flaky`. A test in a `flaky` issue is fixed
at its cause (what it waits for, what it shares), never with a retry or a longer timeout. CLAUDE.md →
"When `main` is red".

The alarm sees only `main`, where a merged pull request's commit runs nothing, and nearly every failure
happens on a pull request's or a batch's run. So the weekly health report also reads the past week's CI
runs on every branch and lists the tests that look flaky ("Flaky test suspects", under "Weekly"); the
weekly health agent files each new one as a `flaky` issue, opened `proposed`, or comments on the open one.

## Weekly

These runs look at what a push doesn't:

- **Health check** (weekly): a scheduled agent runs `scripts/health_report.py` in its own session, reads
  the report and files issues for what needs doing; a section that failed it runs again alone with
  `--only "<section>"` (repeatable; an unknown name is refused with the list of names) after a retry or a
  fix, without running the rest. `.github/workflows/health.yml` runs the same report when started by hand
  (`gh workflow run health.yml`), as the fallback; it has no schedule. The report
  runs the suite against today's releases of every dependency (with coverage, and the ten least-covered
  files, so the trend shows) and lists its slowest tests, without timing the whole suite: a container's
  time isn't comparable with CI's machine. How long the suite takes is read from CI instead
  (`--ci-suite-time`): the time of the test step (`Run tests with coverage`) in the past seven days'
  pull-request runs of `ci.yml` on `ubuntu-latest` (a batch's pull request among them; forks' are left
  out), the slower of its two parts in each run, which is what a person waits for (since #540; the
  older Pythons' jobs, which run without coverage, aren't counted), read through the API, as the median and the slowest, with the median of the week before. The
  median is held to the limit in `tests/suite_minutes.txt` (minutes, a number that only goes down); when
  the API can't be read or there were no runs, it says so and fails nothing. Its **CI constraints** section says how old `.github/ci-constraints.txt` is and what a refresh would move (`scripts/refresh_constraints.py --check`; "What CI installs"), calling it out when it is more than a week behind; it fails nothing, and says so when it couldn't check (no `uv`, no network). The weekly agent then runs the refresh itself and puts the file in its weekly piece; what the newer versions break in that piece's CI it files. It audits the dependencies for known
  vulnerabilities (pip-audit), and measures risky patterns (bandit), complexity and maintainability
  (radon), size, dead code (vulture, and the functions only the tests name, which vulture can't see; a
  test oracle says "for tests" in its docstring and is left out), duplication (jscpd; the Python measure leaves out `src/latris/step_templates/` and says so: each template is copied into a project and imports nothing of Latris, so it repeats the others on purpose (DATA.md → "Templates"), and counted they would hide real duplication elsewhere), lint beyond the project's rules (its headline counts the imports inside functions), the layering contracts and their listed exceptions, and the length
  of each ratchet list, and lists the docs' status lines ("not built", "proposed", "on its branch") that
  name a closed issue (`--docs`; it needs the network, so it isn't in the suite), and the **flaky test
  suspects** of the past seven days of CI (`--ci-workflow ci.yml`): it reads every branch's runs of
  `ci.yml` and the logs of their failed jobs through the API (with the CI alarm's log reader; nothing is
  run again), and lists a test that failed and passed on the same commit (a run attempted again, or two
  runs of one head), or that failed on two or more branches whose own changes don't touch its file,
  each with the rule it met and its runs, linked. A branch's own changes are what its commit changes from
  the default branch (on the default branch, the commit's own change); a branch the default branch already
  holds can't be told, and counts for neither rule. A failure a later commit on the same branch fixed (the
  branch's next commit to pass changed the test's file) meets neither rule; a later pass that didn't is
  the test passing again. It says "None" when there are none, and that it couldn't read the runs when the
  API refuses; it never fails the run. Which suspects are real is the weekly agent's to judge: it files each
  new one as a `flaky` issue, opened `proposed`, or comments on the open one. Tested with recorded API
  replies in `tests/test_health_report.py`, and so is the suite's time from CI. The report fails (exits 1)
  on a known vulnerability, a failing test, CI's suite over its limit at the median, a suite not finished in
  40 minutes, or a section that crashed. In the workflow the report is the run's summary page, kept as an
  artifact for 90 days; a failed run, or one cancelled for outrunning the job's limit, opens an issue
  labelled `health-check` (or comments on the open one), which closes when a run passes, and each run
  rewrites the one open issue labelled `health-report` with the report's text. Try it locally with
  `python scripts/health_report.py --src src/latris --skip-tests` (the tools are listed in the workflow).

  Its **Library coverage** section (`scripts/library_coverage.py`) measures how much of Latris the library
  of textbook models checks, two ways. The *capability map* takes what each model type can do from the
  registries (every analysis a formalism records, one per method where it offers several, and the measures
  a replication can read from the map itself) and says which library models check each against a published
  result, opening with the gaps as sentences ("never checked"); a model checks an analysis when one of its
  checks whose `basis` is `published` reads a result of that kind (an `exact` or `closed_form` value is
  worked out, not taken from a source, so it credits nothing, and what it reads counts as unread). With
  the projects that run keeps, it then names the analyses that are checked only in part: a library model
  checks them, and their recorded result holds figures (a part with a decimal number in it) that no check
  reads, such as a decision tree's value of information. The
  *library's own coverage* runs `latris replicate check` under coverage and gives the share of statements
  the library alone runs for every module of `operations/formalisms/`, least covered first, and for the
  fifteen least covered of the `operations` modules those import. It ends with who has compared the
  library's expected values with their sources, per model type (`checked`: a person, an AI, nobody). It
  is reported only: no limit and no ratchet. `python scripts/library_coverage.py` runs it alone (`--no-run` for the map without
  building the library), and `--skip-library` leaves it out of the health report.

  Right after the report, the weekly agent opens the week's **spot-check**
  (`python scripts/library_spot_check.py open --repo Shannon-Bengtson/latris`), and the workflow, when
  started, does the same after its report
  ([#442](https://github.com/Shannon-Bengtson/latris/issues/442)): one issue
  labelled `decision` asking a person to compare two of the library's published values with their sources,
  chosen from the model types with the fewest person-checked values and never one an open spot-check
  names. The person answers in a comment; a builder records the answer (REPLICATIONS.md → "Spot-checks by
  a person"). It opens none within six days of the last one however often it is run (six, not seven, so a
  weekly run that starts a little early still opens the week's, and the agent and the workflow both
  running it open one), and in the workflow a failure to open it fails the run. `tests/test_library_spot_check.py` holds the choosing on a made-up library.
- **Branch tidy-up** (`.github/workflows/branches.yml`, started by hand: no schedule): tidies the
  branches of the four repositories (`scripts/tidy_branches.py`, tested in
  `tests/test_tidy_branches.py`), latris with the run's own token and the three others with
  `SIBLING_DISPATCH_TOKEN`. The weekly health agent starts it each week
  (`gh workflow run branches.yml`) and quotes its summary, because a cloud agent session can't delete
  a branch itself; it reads nothing of the health check's. It **deletes** a branch only when its
  work is provably on the default branch or was deliberately closed: it has nothing the default
  branch lacks; or it is a piece's branch (`agent/issue-<n>` and the like) whose issue is closed,
  and the branch is still at exactly the commit the default branch took: the newest commit there
  carrying `Piece-branch: <the branch>` also carries `Piece-head: <sha>`, the head the nightly
  batch squashed, in full, and the branch is at it (any commit added since moves it off, whatever its date;
  a piece that went in without that trailer is kept); or its newest pull request was merged or closed more than a week ago and
  the branch is still at the commit that pull request ended on. Each delete is a git push of the deletion
  with a lease on the commit the run read (`--force-with-lease`), so GitHub refuses it when someone pushed
  to the branch meanwhile, and the branch stays. It **never deletes** the default
  branch, a protected branch, a branch with an open pull request, a piece's branch whose issue is
  open or can't be read, or anything committed to or pushed to in the last fortnight (when it was
  pushed to, created or restored is GitHub's record of the repository's activity, not a commit's date; a
  branch whose record can't be read is kept). It runs the default branch's scripts whichever branch it
  was started on. Whatever no rule covers
  is kept, and **listed** for a person once it is older than thirty days. The run's summary page
  (kept as the `branches-report` artifact for 90 days) says what was deleted, each with the commit
  it was at (`git push origin <sha>:refs/heads/<name>` restores it), and what is listed; a second
  run the same week reads the newest finished run's summary (one that failed part-way too) and repeats
  what it deleted, and the
  summary is written after every delete, so a run that stops part-way has still said what it
  deleted. What a dry run would delete is a table of its own, never read back as deleted. The
  summary is public, so a private repository's branches are written without their commit
  subjects, and by name only when a machine named them (a piece, a batch, a release follow-up).
  To see what it would do, deleting nothing:
  `python scripts/tidy_branches.py --repo Shannon-Bengtson/latris --dry-run`, or the workflow
  with `-f keep_branches=true`.
- **The full matrix**: CI (`ci.yml`) runs Linux on each supported Python (3.11, 3.12, 3.14) and macOS
  and Windows on the newest (Windows as three jobs, a third of the tests each, and the Linux coverage job as two: "Speed"), on every pull request into `main`, when it is started by hand and before every release
  (`publish.yml` calls it on the commit it releases, and publishes nothing unless it passes; a commit
  that failed there isn't run again by the next morning's or evening's release while its
  `release-failed` issue is open: CLAUDE.md → "Versioning", `tests/test_publish_repeat.py`). It isn't
  scheduled. A direct push to `main` runs Linux on 3.14 alone, and
  a merged pull request's commit on `main` runs nothing. To try a fix on one system,
  `gh workflow run ci.yml --ref <branch> -f os=windows` (or `macos`, `ubuntu`). A run started by hand
  or by Publish starts mypy from cold, so its cache can't hide a type error past the next release. It takes about
  half an hour (macOS is now the slowest job) and isn't cancelled by a merge to `main` while it runs (a push
  only replaces the run of an older push to the same branch or pull request). The agents' pieces are
  combined and tested together once a night, by the nightly batch (CLAUDE.md → "The nightly batch"),
  whose one pull request is the run that tests them on GitHub.

- **Mutation report** (`.github/workflows/mutation.yml`, started by hand: no schedule; the weekly health
  agent starts it each week with `gh workflow run mutation.yml` and reads its report before it triages):
  coverage says a line was run, not that anything checked what it computed. `scripts/mutation_report.py` runs
  [mutmut](https://mutmut.readthedocs.io), which changes the numeric kernels one small way at a time (a
  `<` to `<=`, a `+` to `-`, an argument to `None`) and runs the tests that reach each change. A change
  the tests pass with is a *survivor*: behaviour no test holds in place. The report (the run's summary
  page, kept as an artifact for 90 days) gives the share caught per module and each survivor's diff. It
  never fails on a survivor, only if mutmut can't run: when mutmut fails or is stopped by the script's
  `--timeout`, and judged none of the mutants asked for in that run (its first, unchanged run of the
  tests failed, or the time ran out first; what earlier runs judged is still on file, and doesn't count), the script prints mutmut's output and exits 1, so the run is red rather than
  an empty or stale report. The script starts mutmut with
  `PYTHONWARNDEFAULTENCODING=1`, which the suite asks for ("Every machine") and can't add itself to a
  run inside mutmut's process. The modules changed and the tests that judge them
  are in `pyproject.toml` (`[tool.mutmut]`): pure kernels with quick tests, because every mutant runs
  the tests that reach it. To look at another module, add it there with its tests and run the workflow
  by hand (it takes globs on mutant names), or locally: `pip install mutmut==3.10.0`, then
  `python scripts/mutation_report.py "latris.operations._ft_engine*"`. mutmut works in `mutants/` (not
  committed). Read survivors as a list of candidate tests: some are harmless (the change leaves the
  result the same), the rest say which check is missing — often a property.

None of the weekly workflows has a schedule of its own: the weekly health agent runs the health report in
its session and starts the mutation report and the branch tidy-up, and a person starts `health.yml` when
the agent couldn't run.

## Keeping this current

This file is read by every agent that works here (Claude via `CLAUDE.md`, others via `AGENTS.md`). When
you add a guard or a test layer, change a floor, or change what "done" means, update this file in the
same commit. If you find it wrong, fix it — a stale testing guide is worse than none.
