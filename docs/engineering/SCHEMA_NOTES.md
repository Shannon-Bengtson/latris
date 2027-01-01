# Schema notes

How design commitments become pydantic models and YAML files.

## Core principle

> File layout is the schema. One concern per file for diffs.

Every YAML file has exactly one pydantic root model. Models are pydantic v2,
`model_config = ConfigDict(extra="forbid")` by default so stray keys fail loud.

## Layer ownership: git vs. schema

The schema and git form a deliberate division of labour. **The schema
records what only the schema can know**; everything else is read from
git or from the entity's ULID. Honouring this rubric keeps the schema
small and the git history load-bearing.

| Concern | Owner | How to read |
|---|---|---|
| When a record was first written | **ULID** (intrinsic to the ID) | `id_timestamp(model.id)` |
| When a commit was made | **Git** | `commit_timestamp(sha, root)` in `repo/git.py` |
| Who committed a row | **Git** | `git log --format=%an,%ae` |
| Branch / version parentage | **Git** (commit graph + refs) | `repo/lineage_index.py` |
| Where a thing stands on the ladder (`Maturity`) | **Computed** from its `checked` and the sign-offs about it | `operations/maturity.py::Ladder` |
| Evidence audit axes (`source_access`, `support_verdict`, `quote`) | **Schema** | `Evidence` fields |
| Semantic attribution diverging from commit author (`author`) | **Schema** | dedicated fields — survive rebases/squashes/amends that would corrupt git author |
| Event timestamps semantically distinct from creation (`held_at`, `signed_at`, `at`, `updated_at`) | **Schema** | dedicated fields |

### What the schema deliberately does NOT carry

- `created_at` on records that have a ULID `id` — the ULID encodes the
  timestamp at millisecond precision; storing it twice is redundancy
  that can drift if writers populate the field after generating the
  ID. Use `id_timestamp(model.id)` at read time.
- `parent_id` / `parent_branch` on `LineageNode` — git already knows
  branch parentage. The lineage tree is materialised by walking refs
  and `git merge-base`, then enriched with the workflow-only fields
  (`name`, `checked`, `relationship`, `notes`).
- Top-level `ProjectFoundation.created_at` / `updated_at` — the
  project IS the git repo; first commit is its creation, last commit
  is its update.

### What the schema deliberately DOES carry (despite a git equivalent)

- `author` on entries, versions, milestones, datasets and runs — semantic attribution can legitimately diverge
  from the commit author (e.g. Alice's notes are committed by Bob).
  Rebases, squashes, and amends would corrupt these if they were
  derived from `git log`.
- `Signoff.signed_at` — the timestamp IS the attestation event, which
  may be back-dated to match a workshop or review date.
- `Session.held_at` — workshop date, possibly past-dated relative to
  the record's creation.
- `InterpretSection.updated_at` — staleness signal; the moment prose
  was last regenerated, distinct from the section's first creation.

## Stable IDs

- **Scheme:** ULID (via `python-ulid`). Sortable, opaque, collision-safe.
- **Scope:** every Entity, Edge, Challenge, Assumption, Decision, Signoff,
  Session, Question, Exclusion, Prediction, AIInteraction gets a ULID.
- **Invariant:** IDs survive renames, retypes, and formalism changes.
  User-visible labels are display-only.
- **Format:** 26-char Crockford base32. Prefixed by kind in YAML for
  readability (`node_01H...`, `edge_01H...`) but the prefix is cosmetic and
  not part of the ID proper.
- **Kinds are registered.** `schema/ids.py::IDKind` lists every kind;
  `new_id` refuses one that isn't there. Each kind is also placed in
  `schema/targets.py` (next section).

## What an entry can be about (targets)

Evidence, an assumption, a decision, a question, a challenge and a
sign-off are each about a part of the model, addressed by `target_id` and
optionally an attribute. `schema/targets.py` is the registry of what can
be addressed:

| Kind | `target_id` | Attributes an entry may name |
|---|---|---|
| the model | none (`null`) | `framing`, the project's own text (`statement`, `background`, `boundary`, `exclusions`, `predictions`, `coverage_dimensions`, `granularity_level`, `audience`), and once for each model type its choice and its settings: `model_type:<id>`, `settings:<id>` |
| a factor | `node_…` | `description`, `existence`, and a value it holds |
| a link | `edge_…` | `description`, `existence`, `confidence`, and a value it holds |
| a finding | `finding_…` | `statement` |
| a mapping | its ID in the view | none |
| a version, a milestone | `version_…`, `milestone_…` | none |
| a source | `reference_…` | none |
| a dataset | `dataset_…` | `description` |
| a result | `analysis-run_…` | none |
| a scenario | `scenario_…` | `description`, `values` |
| a test | `test_…` | `statement`, `criterion`, `failure` (what a waiver is a decision about) |
| a decision threshold | `threshold_…` | `description`, `value` |
| a step of a recipe | `step_…` | `definition` (what it does: its code, settings, docstring, checks and key) |
| a binding of data to a factor | `binding_…` | `column`, `units` |

A value a factor or link holds is named by its model type's own attribute
(`polarity`, `weight`) or written with the model type (`sd:constant`,
`bn:cpt`), as ranges already write them. A model type declares the values
it holds in `ModelTypeSpec.values`; `<type>:<name>` is refused when the
type doesn't declare the name, and the refusal lists what it does. More
may follow the name to narrow it (`event_tree:probability:pump=fails`).

A recipe's output is not a kind of target and has no address of its own
([#463](https://github.com/Shannon-Bengtson/latris/issues/463)): no `output` attribute on a step, no `output` kind. A decision, an
assumption, a question or a challenge about an output is recorded about
the step that makes it (`--target <recipe>/<step>`). Accepting an output is
a sign-off about its binding to a factor ("Bindings", below),
which lapses when the binding, the step or anything upstream of the step
changes ([DATA.md](DATA.md) → "Trust"); an output bound to no factor has
nothing to accept, since nothing in the model reads it.

Every other ID kind is placed too, with the reason: entries, the records a
`source_id` points at, and plumbing never are targets (`NOT_TARGETS`). A new
`IDKind` that isn't placed fails `tests/schema/test_targets.py`.

`operations/targets.py` is the one resolver. Every writer of an entry
passes what it was given through `resolve` and stores the ID it returns:
nothing (the model), a factor's label, a link as `From -> To`, a source's
citation key, a dataset's or a scenario's name, an ID or an unambiguous
start of one (a test and a decision threshold are named by their IDs). Where a name is two things (a factor and a dataset called
the same) it says so and asks for the kind, written before the name:
`dataset:Survey`, `scenario:Programme`.
What names nothing, or an attribute the thing can't have, is refused and
nothing is written. `name_of` gives the name a reader sees: a source by
its authors and year, a dataset by its name, a result by its analysis and
the day it was run.

A source (`Reference`), a dataset (`Dataset`) and a result (`AnalysisRun`)
carry the provenance fields like a factor does, and stand on the same
ladder. A source or a dataset is stamped with its origin when it is added,
and a change to it clears its check (a corrected detail, a snapshot, a
data operation). A dataset's sign-off covers its file as well as its
description. A result is `computed`, or `imported` when it was computed
elsewhere and recorded here (an external estimate, whose review is the
run's `checked`); a run that replaces an older one starts unchecked.

A test (`ModelTest`, `schema/model_tests.py`) says what to do to the model
(`setup.changes`, or `setup.sweep` for one input across a range), what to
read (`observe`) and what must be true of it (`criterion`: `expect`, `min`
and `max`, `equals` with a `tolerance`, or `rank` against another output;
its kind says which it uses); its `rationale` is why the model must behave so. Where
an agreement test holds two model types to the same answer, `other` is the second
type's side (its own changes and output). A test against data has `data`: the dataset
and its content hash, the columns, the split (`none`, or `temporal` with what is fitted
on the rows before) and a hash of the held-out rows. An implied-independence test has `independence`: the dataset
and its content hash, the other factor, the factors held fixed and the column that holds each. A test that came with a library model has `library`:
the model, which of its checks it is, and the analysis whose recorded result the check reads. Where the criterion comes from a source, the source is evidence on the test's
`criterion`, not a field of the test. Its state
(passed, failed, waived, inconclusive, not run) is never stored: it is
worked out from its latest run, and a run counts only while the test asks
what it asked then (`definition`, a hash) and the model is what it was
(`model_fingerprint`, the fingerprint results use). A run is never edited
or removed. A failure a person accepts is a decision about the test's
`failure`; it covers that failure and no later one. Design and what is
built: [MODEL_TESTING.md](MODEL_TESTING.md).

### Decision thresholds

A decision threshold (`DecisionThreshold`, `schema/thresholds.py`) is the
number a decision turns on: the factor it is about (`factor_id`), which
side of the value is meant (`direction`: `above` or `below`), the `value`
with its `units` (as the person wrote them; empty for the factor's own or a
pure number), optionally a `time` on the model's clock, and a
`description` in the person's words. They are stored with the project, in
`project.yaml` (`ProjectFoundation.decision_thresholds`), in the order they
were added. A threshold is on a factor and nothing else.

It carries the provenance fields like a factor's value does (its `origin`,
its `checked`, the `author` and the `agent` that wrote it) and stands on
the same ladder. It has **no reason field of its own**: where the number
comes from is evidence about it (on its `value` or its `description`), what
it takes for granted is an assumption about it, and who set it and why is a
decision about it, added with the ordinary commands. One with none of those
standing is accepted and reported as it is: an item of the gate into
Interpret (`operations/completeness.unsupported_thresholds`, never
blocking), and one line in the report.

`latris threshold add` refuses a factor the model doesn't have, and units
that convert to the factor's own in none of the model types that give it
units (`operations/thresholds.factor_units` asks every type with a
predictor). A threshold is about the factor, not about one model type's
reading of it: where two types hold the factor in units that don't convert
to each other, units that convert to either are accepted. A factor no type
gives units takes the threshold's as written.
Removing a threshold follows the rule for every target: its evidence goes
with it and what was argued about it stays. Removing the *factor* keeps the
threshold (it is what the person said the decision turns on), and `check
integrity` lists it (`threshold_factor_removed`, a warning).

**Results read against them** (`operations/threshold_results.py`; the part
that runs the model is `operations/threshold_base.py`). A
model type's base-case result (its first result kind in the base-case step,
or in the options step for a type with none: a simulation, a fault tree's
analysis, a decision tree's) records, beside its numbers, the value the model
gives each threshold's factor, read through the type's predictor with every
input at its own value (at the threshold's time, or the end of the run), and
whether that meets the threshold, by how much: `decision_thresholds` in the
result, a row per threshold it answered, each with the threshold as it was.
Its summary
and its interpretation claims say so. A Monte Carlo or PSA given no
`--threshold` asks every recorded threshold whose factor is one of its
outputs; each row it answers carries the threshold as it was (`recorded`)
and says it is the recorded one. A threshold on a factor the model gives as
a distribution (a Bayesian network's states) or as no single value is left
out. A "below" or "above" is strict: a value on the line doesn't meet it.
Every statement keeps the threshold it was made against: when the
threshold changes, or one is recorded that a current base-case result's
model answers, the claims and the client report say the statement is out of date
and to run the analysis again, never restate it. The client report follows
its answer with one sentence per threshold: the share of the sampled runs
that meet it, else the base case's side, in the reader's form. A project
with no threshold records, claims and reports exactly what it did before.

A build spec carries them both ways (`thresholds`: the factor by its label,
the sources cited for the number, the origin and the check); an entry about
one names it by its place, `thresholds[1]`. A threshold whose factor is gone
stays out of a spec.

The field is an addition to `project.yaml`, and the schema version is
unchanged: a project saved before it existed reads as having none, and the
key is written only while the project has a threshold
(`ProjectFoundation.OMIT_WHEN_EMPTY`, applied by `repo/yaml_io.dump_model`),
so a project that records none is written exactly as before and an earlier
Latris still opens it. A project that does record one is not read by an
earlier Latris, which refuses the key it doesn't know; that is expected
(see "Schema version": a new optional field doesn't raise the version,
[#418](https://github.com/Shannon-Bengtson/latris/issues/418)).

### Bindings

A binding (`Binding`, `schema/bindings.py`) says which data measures a
factor: the factor (`factor_id`; and `attribute`, one of the values the
factor holds, named as an entry names it, where the column measures that
and not the factor itself), what it reads (`dataset_id`: a dataset's ID, or
`<recipe ID>/<step ID>` for a recipe's output, the reference a record
stores, so a rename changes nothing), the `column`, and the column's
`units` (as the person wrote them; empty when they gave none). Bindings
are stored in `data/bindings.yaml` (`BindingRegister`), in the order they
were made. A factor has one binding (one for each `attribute`): `latris
data bind` on a bound factor changes that binding in place
([#474](https://github.com/Shannon-Bengtson/latris/issues/474)). It keeps its `id`
and its place in the file, so every entry about it is still about it; its
`dataset_id`, `column` and `units` are the new ones; its `checked` is
cleared; and its `author`, `origin` and `agent` are those of whoever bound
it now. A sign-off about it no longer stands, since its fingerprint has
changed. A binding changed in its file by hand is read as changed too.

It carries the provenance fields (its `origin`, its `checked`, the `author`
and the `agent` that wrote it), is a target, and stands on the ladder.
**Accepting** an output for a factor is a sign-off about the binding. What
that sign-off covers is more than the binding's own fields
(`operations/_bindings.upstream`): for a recipe's output, the step that
makes it and every step upstream of it, each by its definition (what a
review of it covers) and by what it reads, each dataset they start from by
the fingerprint of its bytes, and whether the step is still an output; for
a dataset, the fingerprint of its bytes. So the sign-off lapses when the
binding, the step, or anything upstream of the step changes, however it
was changed, and stands through a renamed step, a new rationale or another
environment.

`latris data bind` refuses a factor the model doesn't have, data that
isn't there, an output with no successful run (its columns aren't known), a
column the data doesn't have, and units that convert to the factor's own in
none of the model types that give it units (the rule a decision threshold's
units follow; a binding of one value, named with its model type as
`sd:constant` is, is held to that model type's units alone). Units that convert but differ (a column in t, a factor in
kt) are accepted and **nothing is converted**: an analysis reads the column
as it is and says so (decided in [#473](https://github.com/Shannon-Bengtson/latris/issues/473),
2026-12-24: not for now; rescale in a step of the recipe).

**Who reads one** (`operations/_bindings.bound`): effect estimation, SD
calibration, BN learning and the tests against data, for the data they are
given. A factor bound to a column of *that* data is read from the column
when no column is named for it; a column named explicitly wins, and a
binding to other data says nothing. Each says which bindings it read: an
analysis in its answer and its recorded payload (`bindings`: the binding,
the factor, the column, the units) and in the run's `hyperparameters`; a
test against data in its setup (`DataSetup.binding_id`), an
implied-independence test in `Independence.bindings` (factor ID → binding
ID). A test keeps the column it was written with, as it keeps its
dataset's version. An analysis whose bound column the data no longer has
stops and says so; it never falls back to a column's name.

Removing a binding follows the rule for every target. Removing its factor
or its data keeps the binding, and `check integrity` lists it
(`binding_factor_removed`, `binding_data_removed`, warnings); a binding to
a column the data no longer has is an error there (`binding_column_missing`).

### The scale of probability words

`ProjectFoundation.probability_scale` names the published scale of
probability words the project's readers are given (`operations/reader.SCALES`
by its id: `latris foundations` lists them as `probability-words-<id>`), one
per project and never mixed. It is `icd203` when nothing was chosen
(`schema.project.DEFAULT_PROBABILITY_SCALE`). The schema holds it as text;
the operations that set it (`project set probability_scale`, `project update
--probability-scale`, a build spec's `context.probability_scale`) refuse an
id the registry doesn't hold. A result is worded for a reader when it is
read, so changing it changes the words and not the numbers, and nothing is
run again. The one word that is stored is a process trace's `verdict`, kept
in its recorded payload with the scale in force when it was run; the report
and the interpretation's claims word that trace's posterior again on the
project's scale when they read it (REPORT-SURFACE.md → "The reader's form").

It is an addition to `project.yaml`, and the schema version is unchanged
(see "Schema version",
[#418](https://github.com/Shannon-Bengtson/latris/issues/418)): the key is
written only while it holds something other than its default
(`ProjectFoundation.OMIT_WHEN_DEFAULT`, applied by
`repo/yaml_io.dump_model`), so a project that chose no scale is written
exactly as before and an earlier Latris still opens it; one that chose
another is not read by an earlier Latris, which refuses the key.

A saved scenario (`SDScenario`, `BNScenario`, `EquationScenario`) has an
`id`. Saving a scenario again under its name keeps the ID; `latris
scenario rename` changes the name and nothing else, and the scenarios
that extend it follow. A result records the ID of each saved scenario it
ran (`fingerprint_inputs.scenario_ids`): it is judged out of date by what
the scenario changes, found by that ID, not by what the scenario is
called or whether it has been checked, and a run made after a rename is
a run of the same analysis (`analysis_results.analysis_identity`).
`operations/scenarios.py` holds what is the same for every model type's
scenarios.

Why a model type was chosen is a decision about the model, on
`model_type:<id>`: `project choose <type> --rationale` writes it (or gives
the standing one a new reason, clearing its check), and retiring the type
closes it as `reversed`, so it stays on record. A type chosen with no
reason has no decision. The report's Modelling Approach section and the
handover check read the standing decisions
(`operations/project.current_model_choices`). There is no separate log.

An entry about a result names the run it was written about. Shown with
the newest run of the same analysis (`operations/provenance_view.py`), it
says it is about an earlier run, and whether the numbers have changed
since.

`tests/operations/test_every_entry_every_target.py` is the guard that a
kind of target is whole: every kind of entry goes on it by name, shows in
its block, beside it in the report and in the diff, and is kept or removed
with it. The ladder (`operations/maturity.py`) and the element-scoped AI
context find their target the same way. Design and what comes next:
[`PROVENANCE.md`](PROVENANCE.md).

### A source's type

A source (`Reference`) may say what kind of publication it is: `type`, one
of the item types of CSL 1.0.2 (the Citation Style Language), spelt as CSL
spells them (`article-journal`, `article-newspaper`, `report`, `book`,
`chapter`, `thesis`, `paper-conference`, `webpage`, `dataset`, …; the list
is `schema/references.CSL_TYPES`). CSL's words are the ones Zotero, Mendeley
and EndNote share and that map to BibTeX's entry types and back, so a later
connection to a reference manager needs no table of Latris's own. A source
with none is untyped; nothing is guessed for an existing project.

It is set three ways: `latris ref add --type` (a word outside CSL's list is
refused, naming the closest); `ref import` maps each BibTeX or BibLaTeX
entry type (`@article` → `article-journal`, `@techreport`/`@report` →
`report`, `@inproceedings` → `paper-conference`, a BibLaTeX `@article`
with `entrysubtype = newspaper` → `article-newspaper`; `@misc` and a type
not known stay untyped: `operations/references.BIBTEX_TO_CSL`); and
`ref import-doi` takes what the DOI service (OpenAlex) says: its Crossref
type when it gives one, otherwise its own type, with an article, a review
or a letter typed by where it appeared (a journal or a conference), and
left untyped where the service doesn't say plainly
(`operations/references.csl_type_of_work`).

`type` is written to `references.yaml` only while it is set (`Reference.OMIT_WHEN_EMPTY`,
which `repo/yaml_io.dump_model` applies to a model anywhere in a file), so a
library with no typed source is written exactly as before. It doesn't raise
the schema version: a new optional field doesn't
([#418](https://github.com/Shannon-Bengtson/latris/issues/418)).

## Schema version

Lives at `.graph-tooling/version` in every project. Single integer. Bumped
when a breaking schema change lands. A project saved in another version is
refused at the one door every operation and route goes through
(`repo/project.py::check_schema_version`), with the reason and what to do:
an earlier one is carried over with `latris export spec` there and `latris
build --spec` here; a newer one needs a newer Latris.

A new optional field is not a breaking change and doesn't raise the version:
a project saved before the field existed reads as not having it, so this
Latris opens every project of its version. The other direction isn't kept:
an earlier Latris isn't expected to open a project a newer one wrote, and
one that holds a field it doesn't know is refused there with an error about
that field rather than "upgrade Latris"
([#418](https://github.com/Shannon-Bengtson/latris/issues/418)).

**Current: v9** (was v8). v9 moves datasets into the data store
([#363](https://github.com/Shannon-Bengtson/latris/issues/363); [`DATA.md`](DATA.md) → "What this
replaced"), a hard break like the two before it: a `Dataset` is a registration of bytes in the store
(`fingerprint`, `size`, `retrieved_at`, `location` as given, `reference_id`, `kind`, `format`, and the
earlier bytes it has had in `history`), and its `storage_policy` is gone; `data/files/`, the action logs
(`data/actions/`, `DataAction`, `DataActionLog`), the dataset versions (`data/versions.yaml`,
`DatasetVersion`) and the ID kinds `data-action` and `data-version` are gone; an `AnalysisRun` records
`input_fingerprints` (each input's reference → the fingerprint it read); and a test against data records
the fingerprint it was written for (`dataset_fingerprint`, was `dataset_sha256`). A v8 project is refused
at the door, with what to do; its data files are not carried over, so register them again in the new
project (`latris data add`).

v8 (was v7) is a hard break with nothing added
([#154](https://github.com/Shannon-Bengtson/latris/issues/154)): the readers kept for older records are
gone, and the fields left optional only because older records lacked them are required. Since a project
from an earlier schema is refused at the door, the schema reads one shape:
a single report config at the project root, untyped build-spec analyses, `reason`/`argument` in a spec,
`library-origin.yaml`, `Evidence.verified_by` and an estimate's own `checked`/`reviewed_by` are no longer
read; `Contract.latris_version`, `Milestone.latris_version`, a noisy-OR entry's `active` and an AI
interaction's `at` are required; help topics have no `category`; and `GRAPH_TOOLING_AI_MOCK` is gone
(`LATRIS_AI_MOCK` only). `tests/schema/test_no_shims.py` fails if a comment in `schema/` says a field is
there for older records. What is kept, and why: the activity log reads history written before version and
dataset names were recorded (git history can't be rewritten), and a result's key keeps its format so
recorded results stay findable.

v7 (was v6) is the one rule for provenance
([`PROVENANCE.md`](PROVENANCE.md), [#144](https://github.com/Shannon-Bengtson/latris/issues/144)), and it
lands in steps. So far: `verification` (`unverified` / `ai-verified` / `human-verified`) is gone from
everything that carried it, replaced by `checked` (who checked it and when, or nothing; see "Origin and
the check" below); and the stored `maturity` is gone from factors, links, findings, mappings, versions
and milestones, with the rung worked out instead (see "The ladder" below). A finding's `reviewed_at` /
`reviewed_by` went with it (its `checked` says both), and a `Signoff` gained `fingerprint` and
`withdrawn`; and the seven kinds of entry share one base with
one name each for who, what and why, and live in `provenance/`, one file each, written by one module
(evidence moved there from `substrate/attributes/evidence-links.yaml`, challenges from `ai/challenges.yaml`;
see "Provenance entries" below); every other record's who is `author`
and every value's why is `rationale`; `informants` is gone; and a model type's settings, scenarios, mappings,
versions and milestones carry the whole provenance block. The v6 → v7 transition is a **hard break** like the one before it: there are no
aliases and no migration, a file that still says `verification:` or `maturity:` is refused on load, and the library's
models are rebuilt from their build specs.

v6 dropped redundant write-time timestamps
(``created_at``/``opened_at``/``raised_at``/``registered_at``/``run_at``/
``performed_at``/``timestamp``) from every model whose ``id`` is a ULID
— the ULID encodes the timestamp at millisecond precision, so the
field was duplicative. v6 also dropped ``LineageNode.parent_id`` /
``parent_branch`` (parentage now derived from git via
``repo/lineage_index.py``) and ``Dataset.content_hash`` (unused).
``ProjectFoundation.created_at`` / ``updated_at`` are likewise gone
— first-commit and HEAD-commit timestamps from git serve that role.
The v5 → v6 transition is a **hard break**: v5 projects don't load
into v6 tools. Demo projects in this repo were rewritten alongside
the schema change.

## Invariants (enforced by `latris check integrity`)

Each file's shape is checked by its pydantic model on load. The
relationships *between* files are checked by
`operations/checks/integrity.py::check_integrity` — read-only, run by
`latris check integrity` and as one item of `latris gate communicate`.

Errors (block handover):

- Every node and link ID is `<kind>_<ULID>` of the right kind
  (`node_…`, `edge_…`) and is used once.
- No two nodes share a label (compared case- and space-insensitively):
  labels address nodes in the CLI, build specs and AI applies.
  `node add` / `node rename` refuse a taken label.
- Every link joins two nodes that exist; no two links of the same kind
  join the same ordered pair. `edge add` refuses a duplicate.
- Every row in `substrate/attributes/`, `views/parameters/`,
  `views/roles/`, `substrate/mappings.yaml` and `views/*.yaml` points at
  a node or link that exists. `node remove` / `edge remove` delete those
  rows in the same commit; `latris check fix` removes rows
  left by older removals or hand edits.
- Every citation's `bibkey` is in the reference library; evidence from
  a dataset names a registered one (`dataset_id`).
- Every challenge, question, sign-off, assumption and decision is about
  the model or about something with an ID (`unknown_target`). Text kept
  where an ID belongs (a label, a typo) is an error: older versions stored
  what `decision add --target` and `question add --target` were given.
  `latris check fix` points those that name a factor or link
  at it.

Warnings: a `source_id` that doesn't match its origin (table above) or
doesn't resolve; a finding that supersedes an unrecorded finding; a
stored source extract over 2000 characters (`SNAPSHOT_EXTRACT_MAX`,
enforced when an extract is written).

Info: challenges, questions, signoffs, assumptions, decisions and
findings about something since removed (a node, a link, a finding, a
milestone). These are history and are kept.

## Entity → file map

Every file a project can hold. The paths come from `repo/layout.py` (`ProjectPaths`), the one place
that names them; `tests/test_docs_guard.py` fails if this table names a path `ProjectPaths` can't make,
or leaves out one it can.

| Design term | Pydantic model | On-disk file |
|---|---|---|
| Project foundation | `ProjectFoundation` | `project.yaml` |
| Imports | `ImportLog` | `provenance/imports.yaml` (only in a project a model was brought into: a library model, a share link, a spec from another project, another tool's file; see "The record of an import"). It is the only record of which library model a project began from |
| Research base refs | `ReferenceLibrary` | `research-base/references.yaml` (structured store; `research-base/references.bib` is created empty and reserved for BibTeX import/export) |
| Research notes | *(Markdown, free-form)* | `research-base/notes.md` |
| Substrate (L2) | `Substrate` | `substrate/conceptual.yaml` |
| Attribute: description | `DescriptionSet` | `substrate/attributes/descriptions.yaml` |
| Attribute: confidence | `ConfidenceSet` | `substrate/attributes/confidence.yaml` |
| Attribute: polarity | `PolaritySet` | `substrate/attributes/polarity.yaml` (an older project's: nothing writes it now. A link's polarity and its rationale are set per model type, `view set <type> <link> polarity`, in that type's polarity file among its parameters; the older file is still read) |
| Layer 2 ↔ 3 mapping (and what's left out of a type) | `MappingRegistry` (`entries`, `left_out`) | `substrate/mappings.yaml` |
| Any formal view (CLD, DAG, FCM, …) | `View` (single class; `kind` validated against `MODEL_TYPE_REGISTRY`) | `views/{kind}.yaml` |
| Evidence (citations) | `EvidenceLog` | `provenance/evidence.yaml` |
| Assumptions | `AssumptionLog` | `provenance/assumptions.yaml` |
| Decisions | `DecisionLog` | `provenance/decisions.yaml` |
| Signoffs | `SignoffLog` | `provenance/signoffs.yaml` |
| Sessions | `SessionLog` | `provenance/sessions.yaml` |
| Questions | `QuestionLog` | `provenance/questions.yaml` |
| Exclusions | `ExclusionLog` | `provenance/exclusions.yaml` |
| Tests against outcomes (claims, and what happened) | `PredictionLog` | `provenance/predictions.yaml` |
| Tests of the model | `ModelTestRegister` | `tests/tests.yaml` |
| Test runs | `ModelTestRun` (one per line, append-only; with the `RunSeries` its number was read from when the output runs over time: MODEL_TESTING.md → "What a run keeps of a time series") | `tests/runs.jsonl` |
| Person input at checkpoints (and the pace) | `PersonInputLog` | `provenance/person-input.yaml` |
| Challenges | `ChallengeLog` | `provenance/challenges.yaml` |
| AI interactions | `AIInteraction` (one per line) | `ai/interactions.jsonl` |
| AI project context | *(Markdown, free-form)* | `ai/project-context.md` |
| Layout (excluded from semantic diff) | `CanvasLayout` | `layout/canvas.layout.yaml` |
| Elicitation index | `ElicitationLog` | `provenance/elicitations.yaml` |
| Per-session elicitation | `ElicitationSession` | `provenance/elicitations/<YYYY-MM-DD>-<slug>.yaml` |
| View roles | `RoleSet` | `views/roles/{view_kind}-roles.yaml` |
| Model settings | `SDSettings` / `BNSettings` (a run's), `SDStoredSettings` (SD's stored clock, under the run's CLI options), `FCMSettings` (stored; a run's options over them) | `views/parameters/sd-settings.yaml`, `views/parameters/fcm-settings.yaml`; BN per run only (Markov's: below) |
| Parameter uncertainty | `ParameterUncertaintySet` (`parameter_cell_id` `sd:constant` / `sd:initial_value`) | `substrate/attributes/parameter-uncertainty.yaml` |
| Datasets | `DatasetLibrary` | `data/datasets.yaml` |
| The data store's remote (a place, never a credential; see DATA.md → "No data in git") | `DataRemote` | `data/remote.yaml` |
| Bindings of data to factors | `BindingRegister` (its `Binding`s inside) | `data/bindings.yaml` |
| A dataset's bytes, a step's output | *(content-addressed objects, outside git)* | `.graph-tooling/store/objects/<2 hex>/<62 hex>` |
| Recipes | `Recipe` (its `Step`s inside, each with its `StepCheck`s, its own `chart` where it names one (the key is left out otherwise; no part of what a review or a sign-off covers) and, once a person has reviewed it, its `Review` under `checked`: `author`, `at`, `how` (`code` or `behaviour`), `definition` (the fingerprint of what was reviewed) and `run_id` (the run it was made with); one file per recipe) | `data/recipes/<name>.yaml` |
| Step code | *(plain Python, the project's own)* | `data/steps/<file>.py` |
| Step runs | `StepRun` (one per line; appended, never edited; each check's `CheckResult`, and the `Observation` of what the runner saw the step read; what the step made is described by its kind's own fields: a table's `rows` and `columns`, a grid's `grid`, shapes' `shapes`) | `data/runs.jsonl` |
| Drawings of a step's own chart | `ChartRun` (one per line; appended, never edited; it names the step, the step's run it drew (`run_id`), the chart function and its `code`, and the `figure` (an object in the data store) with its `size`, or the `error`; and says who drew it, where and when as a `StepRun` does) | `data/charts.jsonl` |
| Analysis runs | `AnalysisRun` (one per line; `result_kind`, `analysis_key`, `model_fingerprint`, `input_fingerprints`) | `analysis/runs.jsonl` |
| Analysis outputs | `{"kind", "result"}` JSON per recorded result | `analysis/outputs/<run_id>.json` |
| Results hidden from reports | `ReportSelection` | `analysis/report.yaml` |
| SD scenarios | `SDScenarioSet` | `views/parameters/sd-scenarios.yaml` |
| BN CPTs | `CPTSet` | `views/parameters/bn-cpt.yaml` |
| SD equations (flows + auxiliaries) | `SDEquationSet` | `views/parameters/sd-equations.yaml` |
| SD stock initial values | `SDStockSet` | `views/parameters/sd-initial_value.yaml` |
| SD constants | `SDConstantSet` | `views/parameters/sd-constant.yaml` |
| SD table functions | `SDTableSet` | `views/parameters/sd-table.yaml` |
| SD classification (stock/flow/auxiliary/constant/source_sink) | `RoleSet` | `views/roles/sd-roles.yaml` |
| Fault-tree gates (and/or/vote k) | `FTGateSet` | `views/parameters/fault_tree-gate.yaml` |
| Fault-tree basic-event probabilities | `FTProbabilitySet` | `views/parameters/fault_tree-probability.yaml` |
| Fault-tree event types (top/intermediate/basic/undeveloped) | `RoleSet` | `views/roles/fault_tree-roles.yaml` |
| Bow-tie barriers (type, status, owner, PFD) | `BTBarrierSet` | `views/parameters/bow_tie-barrier.yaml` |
| Bow-tie threat frequencies | `BTFrequencySet` | `views/parameters/bow_tie-frequency.yaml` |
| Bow-tie consequence targets | `BTTargetSet` | `views/parameters/bow_tie-target.yaml` |
| Bow-tie elements (hazard/top event/threat/consequence/barrier/escalation factor) | `RoleSet` | `views/roles/bow_tie-roles.yaml` |
| Event-tree heading order and sequences | `ETStructure` | `views/parameters/event_tree-structure.yaml` |
| Event-tree branch probabilities (P(yes), optionally conditional) | `ETProbabilitySet` | `views/parameters/event_tree-probability.yaml` |
| Event-tree initiating frequency | `ETFrequencySet` | `views/parameters/event_tree-frequency.yaml` |
| Event-tree elements (initiating event/heading/end state) | `RoleSet` | `views/roles/event_tree-roles.yaml` |
| Process-tracing priors on ToC links | `PTPriorSet` | `views/parameters/theory_of_change-pt_prior.yaml` |
| Process-tracing tests (P(E\ | H), P(E\ | ¬H), found) | `PTTestSet` | `views/parameters/theory_of_change-pt_test.yaml` | **built** |
| MCDA criteria (swing weight, direction, scale) | `MCDACriterionSet` | `views/parameters/mcda-criterion.yaml` |
| MCDA scores (option × criterion) | `MCDAScoreSet` | `views/parameters/mcda-score.yaml` |
| MCDA elements (option/criterion) | `RoleSet` | `views/roles/mcda-roles.yaml` |
| ACH ratings (evidence item × hypothesis) | `ACHRatingSet` | `views/parameters/ach-rating.yaml` |
| ACH evidence-item credibility and relevance | `ACHItemSet` | `views/parameters/ach-item.yaml` |
| ACH elements (hypothesis/evidence_item) | `RoleSet` | `views/roles/ach-roles.yaml` |
| Decision-tree branches (label, probability, value) | `DTBranchSet` | `views/parameters/decision_tree-branch.yaml` |
| Decision-tree payoffs | `DTPayoffSet` | `views/parameters/decision_tree-payoff.yaml` |
| Decision-tree chance-node uncertainty names | `DTChanceSet` | `views/parameters/decision_tree-chance.yaml` |
| Decision-tree objective and units | `DTSettings` | `views/parameters/decision_tree-settings.yaml` |
| Markov transitions (per strategy) | `MarkovTransitionSet` | `views/parameters/markov-transition.yaml` |
| Markov costs and utilities (per state, per strategy) | `MarkovRewardSet` | `views/parameters/markov-reward.yaml` |
| Markov starting cohort | `MarkovStartSet` | `views/parameters/markov-start.yaml` |
| Markov settings | `MarkovSettings` | `views/parameters/markov-settings.yaml` |
| BN state spaces | `StateSpaceSet` | `views/parameters/bn-state_space.yaml` |
| BN scenarios | `BNScenarioSet` | `views/parameters/bn-scenarios.yaml` |
| FCM link weights | view attribute `weight` | `views/parameters/fcm-weight.yaml` |
| Equation-model values, formulas and scenarios | see [`EQUATION_MODEL.md`](EQUATION_MODEL.md) | `views/parameters/equation_model-{value,formula,scenarios}.yaml` |
| Argument-map links and claims | see [`ARGUMENT_MAP.md`](ARGUMENT_MAP.md) | `views/parameters/argument_map-{link,claim}.yaml` |
| Model contracts (inputs and outputs) | see [`PREDICT.md`](PREDICT.md) | `views/contracts/<model_type>.yaml` |
| Model-type choices and their reasons | `Decision` about the project, attribute `model_type:<id>` | `provenance/decisions.yaml` |
| Findings | `Finding` (one per line) | `analysis/findings.jsonl` |
| Interpretation sections | `InterpretationStore` | `analysis/interpretation.yaml` |
| Report presets | `ReportConfigStore` | `communicate/report_config.yaml` |
| Review sessions (review packs sent and returned) | `ReviewSessionLog` | `provenance/review-sessions.yaml` |
| Members of a shared project | `MembersFile` | `provenance/members.yaml` |
| Saved reference passages | *(text, one file per reference)* | `ai/reference-extracts/` |
| Report draft | *(Markdown, created empty by `init`)* | `reports/draft.md` |
| Story, explorers and their assets | *(written by the app's presentation plugin; latris only reserves the paths)* | `communicate/story.yaml`, `communicate/explorers.yaml`, `communicate/assets/`, `reports/exports/` |
| Schema version | *(a single integer; see "Schema version")* | `.graph-tooling/version` |
| This version's place in the lineage | `LineageNode` | `.graph-tooling/lineage-node.yaml` |
| Milestones | `MilestoneLog` | `.graph-tooling/milestones.yaml` |
| The version a shared project opens on | *(an ID, one line)* | `.graph-tooling/preferred-version` |
| Telemetry mirror (gitignored, never shared) | *(one event per line; see TELEMETRY.md)* | `.graph-tooling/telemetry.jsonl` |
| Draft steps (never committed: the folder ignores itself; on the machine that tried them) | `DraftStep` (one file per draft: the step as tried, its run, what it was tried against, and the step's code when it was sent with the try; `operations/recipe_drafts.py`) | `.graph-tooling/drafts/<draft id>.yaml` |
| A server's notes of the runs it handed to its host's runner (never committed: the folder ignores itself; on that machine, until a day after each run ends; no command or report reads them) | `SubmittedRun` (one file per run: the request handed over, the run's state, and what was stored of it, with the drawings of steps' own charts it refused, `RefusedChart`; a combine's one file also holds the run its draft is compared with, `ComparedRun`; `operations/recipe_runner.py`) | `.graph-tooling/runs/<run id>.yaml` |
| The data store (gitignored; read and written by `repo/store.py` alone) | *(content-addressed objects, each named by its fingerprint; see DATA.md → "No data in git")* | `.graph-tooling/store/objects/<2 hex>/<62 hex>` |
| What git leaves out (written by `init`; see GIT_INTEGRATION.md) | *(text)* | `.gitignore` |

**Parameterized views and the analysis layer.** The `views/parameters/*`
files hold the quantification of a structure the modeller already drew.
Each parameter cell is provenance-bearing and challengeable,
which is what keeps these models inside the inspectability test (see
[`ARCHITECTURE.md`](ARCHITECTURE.md) → Layer 3). `ParameterUncertaintySet`
annotates any such cell with a distribution; **Monte Carlo / PSA / EVPI**
is a cross-cutting *analysis layer* that propagates those uncertainties
over any parameterized model (BN, regression, SD, …) — it is not itself a
model type or a parameter file. Ranges are set the same way for every type
(`latris range set`, `operations/ranges.py`) and analysed with `latris analyse
uncertainty|sensitivity` (`operations/analyse_step.py`). Built for SD (cells
`sd:constant`, `sd:initial_value`), BN tables (`bn:cpt[:<row>]`) and the risk types (cells `fault_tree:probability`, `bow_tie:pfd`, `bow_tie:frequency`,
`event_tree:probability[:<heading>=<answer>,…]`, `event_tree:frequency`), and decision trees
and Markov models (their PSA, cells `decision_tree:payoff|value|probability|probabilities`,
`markov:transition|cost|utility|leaving[:<strategy id>]`). See the PARAMETERS design spec (held in the private design docs).

## The ladder

One ladder, three rungs: `Maturity = Literal["proposed", "checked",
"signed-off"]` (`schema/maturity.py`; `RUNG_WORDS` has the words a person
reads). It applies to `Entity`, `Edge`, `Finding`, `Mapping`,
`LineageNode` and `Milestone`, and **no file stores it**. The rung is
worked out from two things that are stored:

- the thing's `checked` (`Check | None`: a person and a time; see "Origin
  and the check" below);
- the sign-offs about it (`provenance/signoffs.yaml`, `Signoff.target_id`;
  a sign-off with no target is about the model, which is what a version's
  sign-off is).

A thing with a standing sign-off is **signed off**; otherwise one with a
check is **checked**; otherwise it is **proposed**.

**A sign-off covers a state.** `Signoff.fingerprint` is a hash of what was
signed, taken when it was given: the thing without its provenance fields
(origin, source, check), or for the model as a whole, `conceptual.yaml`
and every file under `views/` with those fields stripped, and each binding
with what its column is made from. What each kind of thing's fingerprint
takes in is PROVENANCE.md → "What a sign-off covers": a made thing is
covered as it is, a computed one with what it was computed from. A sign-off
*stands* while it isn't withdrawn and the thing's fingerprint still equals
it. So editing a signed-off finding, renaming a signed-off factor, or
changing the model under a signed-off version drops the rung without
anyone doing anything, and the record stays: the report prints it as
"given for an earlier state". Put the thing back exactly and it stands
again. Checking a thing doesn't change its fingerprint. A sign-off with no
fingerprint never stands, and a result that is out of date has none: no
sign-off about it stands until it is up to date again.

`Signoff.withdrawn` (`Check | None`) is who took a sign-off back and when;
the row is kept.

The single chokepoint is `operations/maturity.py`:

- `Ladder(paths, ref=None)` reads the sign-offs once and answers
  `rung(thing)`, `accepted(thing)` (above proposed), `standing(thing)`
  and `project_rung()`. With `ref`, it reads the model and the sign-offs
  as they were at that commit, without checking anything out (how
  `predict` reports a pinned version's review state, and how the lineage
  tree reads another branch).
- `describe(thing)` / `described(things)` are a thing's `model_dump` plus
  the computed `"maturity"`: what the API returns for findings, versions
  and milestones. `/api/state` carries a `maturity` map by ID for
  factors, links, findings, milestones and the current version.
- The three moves: `propose()` clears the check and withdraws a standing
  sign-off; `mark_checked()` records the check (a person only);
  `approve()` writes the sign-off with its fingerprint. `set_rung()`
  picks between them.
- `compute_badges()` (derived badges for has-evidence / has-challenges /
  has-formalism / has-quantification / has-confirmed-prediction).

Changing a thing clears its check: editing a finding, renaming or
retyping a factor or a link. A mapping a person makes is checked by them;
one the AI proposes is not until `mapping approve`. A version's own check
doesn't lapse when the model under it changes (only its sign-off does):
it says a person looked at the version, not at each later edit.

Attribute values aren't on the ladder (they carry `checked` alone); the
factor or link owns the rung. Per-cell uncertainty lives in `Confidence`
and the `Evidence` audit axes. Design: [`PROVENANCE.md`](PROVENANCE.md)
→ "One ladder".

## Provenance entries

An entry is a note about a target: evidence, an assumption, a decision, an
exclusion, a question, a challenge or a sign-off
([`PROVENANCE.md`](PROVENANCE.md) → "Entries"). They share one base,
`schema/provenance.py::Entry`, on top of the provenance fields
(`schema/common.py::Provenanced`: `origin`, `source_id`, `checked`,
`rationale`):

```
id          the kind is in the id
target_id   what it is about (see "What an entry can be about"), or none for the model
attribute   one claim about that thing, when it is narrower than the thing
statement   the assumption, the decision, the question, the argument, what a sign-off accepts
author      the responsible person, always a HumanActor
agent       the AI agent that wrote it, when one did
closed      {outcome, rationale, author, at}, or none while the entry stands
```

| Kind | Adds | Closed as |
|---|---|---|
| `Evidence` (always names an `attribute`) | one of `bibkey` (a source) or `dataset_id` (a dataset, with `column_names`, `statistic`, `value`), and its audit axes: `source_access`, `support_verdict`, `stance`, `quote`, `quote_location`, `quote_verified` | never: a wrong citation is removed |
| `Assumption` | | `withdrawn` |
| `Decision` (needs a `rationale`) | | `reversed` |
| `Exclusion` (needs a `rationale`) | | `lifted` |
| `Question` | `concerns`: what raised it, when Latris did | `answered`, `abandoned` |
| `Challenge` | `conversation` | `retained-unchanged`, `retained-with-caveat`, `modified`, `split`, `removed`, `unresolved` |
| `Signoff` | `role`, `signed_at`, `fingerprint` | `withdrawn` |

- **One name each.** Who is `author`, what it says is `statement`, why is
  `rationale`. A question's text, a challenge's argument and a sign-off's
  scope are all `statement`; a sign-off's notes are its `rationale`.
- **An entry stands until it is closed.** `closed` keeps the outcome and
  the reason and the entry stays in its file. Nothing stores "open": a
  question is open while `closed` is empty, a challenge's `state` is read
  from `closed.outcome` (a property, not a field), and a sign-off taken
  back is closed as `withdrawn`. An outcome the kind doesn't have is
  refused.
- **An AI's entry says so.** The person is always the `author`. When an AI
  agent drives the session, the entry is `origin: ai-proposed` and `agent`
  names it; the report reads "proposed by *agent*, for *person*". A
  question Latris raises itself (a link's sign changed under its written
  reason) is `origin: computed`.
- **Payloads are the stored shape.** The API and `--json` return an entry
  as it is stored; a reader tells open from closed by `closed`.
- **Evidence.** A citation's `statement` is the citer's note on it (it may
  be empty). Each check of it (`evidence check`, an AI's interrogation)
  sets the `support_verdict` and adds a line to its `rationale`: the old
  verdict, the new one, who checked, and why. A person's check is the
  check on the ladder and writes `checked`; anything else that changes the
  verdict clears it (an AI confirming a person's verdict leaves it). Readers that show one note beside a citation read
  `Evidence.notes`, a property: the statement, then the rationale.
- **One file per kind, in `provenance/`.** `schema/provenance.py::ENTRY_KINDS`
  is the registry: each kind's name (also the kind of its IDs), its model,
  its log and the `ProjectPaths` property of its file.
- **One writer.** `operations/provenance.py` is the only module that
  constructs an entry (`new_entry`: the ID, the responsible person, the
  origin, the agent) or writes an entry file (`append`, `save_entries`).
  The operations that add behaviour to a kind (`operations/evidence.py`,
  `operations/challenges.py`, the sign-offs in `operations/maturity.py`)
  call it. `tests/operations/test_one_writer.py` fails when anything else
  does either, and its list of exceptions is empty.
- **Removal.** Evidence describes its target and goes with it; the other
  six are what was argued about it and stay (`operations/_cascade.py`;
  `check integrity` lists them as about something since removed).
- **The same verbs.** `schema/provenance.py::ENTRY_VERBS` names them:
  `add`, `list`, `show`, `edit`, `close`, `remove`. `operations/provenance.py`
  has one function for each that takes the kind (`add_entry`,
  `list_entries`, `get_entry`, `edit_entry`, `close_entry`, `remove_entry`);
  evidence and sign-offs keep their own `add`, since a citation names a
  source and a sign-off stores a fingerprint. `VERBS_NOT_FOR` lists the two
  a kind doesn't have, with the reason: a citation is never closed, a
  sign-off never edited. An entry is named by its ID or enough of its
  start to name one (four characters or more).
  - `edit` changes only what it is given, re-validates the entry, and
    clears its `checked`. A closed entry is not edited. Of a citation,
    only the note (`statement`) is editable: its claim and source are
    what it is.
  - `close` needs an outcome where the kind has more than one, and a
    rationale. It is a person's call (`operations/_actor.py::require_person`).
  - `remove` takes the entry out of its file, for a mistake. An agent may
    remove an `ai-proposed` entry that stands and that nobody has
    checked; anything else is a person's call.
- **One view, one wording.** `operations/provenance_view.py` is the only
  place that says what an entry or a thing's block reads as. It is
  read-only and returns two shapes: `EntryView` (an entry with what it is
  about named, its byline, whether it stands) and `Block` (one thing:
  its origin in words, its check, its rung, its rationale, the record of
  what produced it, and its entries by kind, in `ENTRY_KINDS` order). The
  CLI (`latris provenance`, every `list` and `show`), the API
  (`GET /api/provenance`) and the report (`exporters/report/`, beside
  each factor and link) render those, so they can't disagree. A reader
  pack leaves out closed entries, the record of what produced the thing
  and who-did-what notes. A source is named by its authors and year,
  never its key.
- **One vocabulary.** What an entry is about is `target`, the claim about
  it `attribute`, the reason `rationale`, the text `statement`: as CLI
  options (`tests/cli/test_entry_verbs.py`) and as API fields
  (`tests/server/test_one_vocabulary.py`, whose list of older request
  models only shrinks).

`tests/operations/test_entries.py` pins the base, what each kind adds and
how each closes; `tests/operations/test_one_ladder.py` pins that a person's
citation check is the check.

## Evidence attaches to attributes, not entities

This is a load-bearing concept-doc commitment. `Evidence` keys by
`(target_id, attribute_name) → list[Citation]`, not by `target_id` alone.

## Expert as actor

`ExpertActor` is a sibling of `HumanActor` and `AIActor`, distinguished
by `kind="expert"`, carrying `name`, `email`, `credentials`,
`affiliation`, and an optional `calibration_score` populated by
protocols that calibrate (e.g. Cooke's classical method). It is the
right type when someone participates not as the modeller but as a
domain authority being elicited from. Full design in the ELICITATION
design spec (held in the private design docs).

## Origin and the check

Every thing with provenance carries the same four fields, declared once
(`schema/common.py::Provenanced`): factors, links, every attribute value
and range, scenarios, table rows, a model type's settings, mappings, data
links, findings, versions, milestones and every entry.

```
origin:    ProvenanceOrigin = human-direct | human-elicited | ai-proposed
                            | data-derived | imported | mixed | computed
source_id: str | None       = the record of what produced it
checked:   Check | None     = {author: HumanActor, at: datetime}
rationale: str              = why it is this and not something else ("" when none was given)
```

`tests/schema/test_one_block.py` is the guard: a stored model that
declares any of the four without inheriting `Provenanced` fails it, unless
it is on the short list of things that aren't a thing with provenance (the
reason an entry was closed, say), and that list only shrinks. The same
test keeps the names the block replaced from coming back: one name for who
(`author`, not `authored_by`, `raised_by`, `opened_by`, `created_by`,
`set_by`, `registered_by` or `run_by`), one for why (`rationale`, not
`reason`), and no `informants` (four lists of actors on every value that
no operation ever wrote).

Evidence carries the block like every other entry, beside its own audit
axes (`source_access`, `support_verdict`, quote), which say
what was read and what was found. Who attached it is its `origin`. Its `checked` is written by a person's
citation check and by nothing else: there is no second step.

`origin` says where a thing came from and never changes when someone
looks at it. `checked` says a person has confirmed it is right as
recorded: who, and when. The two are separate because the same value
can be data-derived and checked, or AI-proposed and checked, and
folding them together loses that. Three rules, each with a test
(`tests/operations/test_checked.py`, `tests/schema/test_provenance_axes.py`):

- **Only a person checks.** `Check.author` is a `HumanActor`; a session
  an AI agent drives (`LATRIS_DEFAULT_ORIGIN` set) is refused a check,
  unless it is recording what the person told it (`--confirmed-by-person`)
  (`operations/_actor.py::check`, the one place a check is made).
- **Changing a thing clears its check.** Setting a value again, or
  editing one field of it, leaves it unchecked unless the same call
  says a person has checked it (`operations/_actor.py::with_check`).
- **Unchecked or contested is weak.** `EntryBase.is_weak` is what the
  sensitivity and importance results flag.

Operations and routes take `checked: bool` (the CLI's `--checked`, a
build spec's `verified:`) and store the `Check`; result payloads carry
`"checked": true | false`. `checked` is the second rung of the one
ladder (proposed, checked, signed off); see "The ladder" above.

What is stored uses the one name, and so does what a person or an agent
types: the CLI's `--rationale`, a build spec's `rationale:` and
`statement:`, the request bodies of the routes and the operations'
`rationale` argument (`tests/server/test_one_vocabulary.py`,
`tests/cli/test_entry_verbs.py`). Two things keep the word `reason`: an
argument map's link, where it names the reason premises share, and the
`reason` key in result payloads the report words.

### A check that came from another model

`Check.given_in` names the model a check was made in when it arrived with
an import: "Asia (library)", or the name of the project a spec was
exported from. It is None for a check made here. The build spec carries a
check as `checked: {by, at, given_in}` and a build stores it as it was
made, never as the builder's (PROVENANCE.md → "Taken from somewhere
else"; `tests/operations/test_import_changes_nothing.py`).

### The record of an import

`provenance/imports.yaml` (`ImportLog` of `ImportRecord`, IDs `import_…`)
holds one record per model brought in: `kind` (`library`, `share-link`,
`spec`, or `file` for another tool's format, named in `format`), `name`,
`library_id`, `latris_version`, `author`, `at`, `things`
(the IDs that came with it) and `items` (a fingerprint of each thing as
the source stated it, by a readable name: `factor: Smoking`,
`sd.constants: Contact rate`).

## Source-id reference pattern

A thing's `origin` says how it came to be; its `source_id` points at the
record of what produced it. The kinds of record are registered once
(`schema/origins.py::ORIGIN_KINDS`), each with the origins that may point
at it:

| Record | Kind of ID | Stored in | A thing's origin |
|---|---|---|---|
| An AI call (`AIInteraction`) | `interaction` | `ai/interactions.jsonl` | `ai-proposed` |
| An analysis run (`AnalysisRun`) | `analysis-run` | `analysis/runs.jsonl` | `data-derived` (a fitted value), `computed` (a result) |
| An elicitation session (`ElicitationSession`) | `elicitation` | `provenance/elicitations/...` | `human-elicited` |
| A working session (`Session`) | `session` | `provenance/sessions.yaml` | `human-elicited` |
| A person's answer at a checkpoint (`PersonInput`) | `person-input` | `provenance/person-input.yaml` | `human-direct` |
| A review session (`ReviewSession`) | `review-session` | `provenance/review-sessions.yaml` | `human-direct` |

`mixed` may point at any of them. `imported` carries the source project's
pointer, which needn't resolve here. `source_id` is optional everywhere:
a person's own work usually has none.

Each kind keeps its own file and fields (a call its prompt and cost, a run
its seed and settings, a session its attendees). One function finds any of
them, `operations/origins.py::resolve_origin_record(source_id)`, and
returns it in one shape, `schema/origins.py::OriginRecord`: `id`, `kind`,
`words` ("an AI call"), `author`, `agent`, `at`, `read` (the datasets or
parts of the model it read) and `summary`. `OriginRecord` is how a record
is read, never how one is stored. A new kind of record is one entry in the
registry and one reader beside the resolver;
`tests/operations/test_origins.py` fails when either is missing, and when
an ID kind placed as an origin in `schema/targets.py` isn't registered.

`latris check integrity` reads its rule from the registry: a `source_id`
that names a kind of record its origin can't point at is a
`source_mismatch`, and one of the right kind that isn't recorded here is a
`dangling_source`. Both are warnings.

**What writes one.** Applying an AI proposal: every apply goes through
`ai/interactions.py::apply_proposal`, which allots the call's ID first
and writes under `schema/common.py::produced_by(call_id, agent=model)`.
Every factor, link, value and entry the proposal adds then carries
`origin: ai-proposed`, `source_id: <the call>` and, on an entry, the model
as `agent` (`tests/ai/test_applied_provenance.py`; nothing else calls a
proposal's `apply`). The same context is there for any other producer.
Outside it, what a command writes takes its origin from who ran it: a
person's is `human-direct`, an AI agent's on the command line is
`ai-proposed` with the agent named and no `source_id`, because an agent
driving the CLI leaves no recorded call to point at.

## First-class data and analysis objects

Two top-level concerns have their own files. **Both are built.**

- **`Dataset`** (in `data/datasets.yaml`) — **built.** The data a
  project starts from: a registration (`DatasetLibrary`; `ColumnSpec`
  metadata: name, dtype, role, description) of bytes kept in the data
  store, outside git (`repo/store.py`). It names them by `fingerprint`
  and keeps the earlier ones in `history`; registering changed bytes
  under the same name is a new version, and clears a person's check.
  A table can also name a Parquet copy of its table in the store
  (`table_stored_as`) and the table's fingerprint (`table_fingerprint`),
  both written when it is registered and left out of the file while
  unset, so a registration without them reads and is written as before, and
  says what it said before: a sign-off about it stands until they are
  set (DATA.md → "Datasets"). A table registered from a Parquet file
  (`format` `parquet`) has no copy: its `table_stored_as` is its own
  `fingerprint`, the file it was registered with.
  Its `kind` is `table` (a CSV, TSV or Parquet file), `grid` (a NetCDF file or
  a Zarr folder) or `shapes` (a GeoPackage, GeoJSON, GeoParquet or a
  zipped shapefile): a grid has no rows or columns, and `grid`
  (`schema/grids.py::GridInfo`) says what its file holds and what it
  doesn't say; a folder's `fingerprint` names its tree in the store and
  `files` counts its files. Shapes have no rows or columns either:
  `shapes` (`schema/shapes.py::ShapesInfo`) says what their file holds:
  features, geometry types, coordinate system, extent, each attribute
  column's name and type (`ShapesColumn`), the shapes' own fingerprint,
  and what the file doesn't say. `rows`, `columns` and `schema_info` are
  a table's alone. These are optional
  additions, so the schema version is unchanged (see "Schema version").
  Nothing changes a dataset in place: data is prepared by a recipe's
  steps (`schema/recipes.py`). Every reader, an analysis or a test, goes
  through one loader (`operations/data_access.py`), which also reads a
  recipe's output (`<recipe>/<output>`); missing bytes stop it with the
  dataset, its fingerprint and where it came from, and bytes that don't
  match their fingerprint are refused.
- **`AnalysisRun`** (append-only in `analysis/runs.jsonl`) — **built.**
  Written by BN learning, queries and sensitivity, and every SD
  simulation, Monte Carlo, sensitivity and loop analysis; reports read the
  latest run of each `analysis_key` (`operations/analysis_results.py`). An algorithm execution recording purpose, algorithm, library
  version, hyperparameters, seed, input dataset(s) and the fingerprint of
  each as it was read (the result is out of date once one differs), input
  substrate commit, outputs, metrics, and what was changed. Distinct from
  `AIInteraction`, which is an LLM call.

Full design in the DATA_AND_ANALYSIS design spec (held in the private design docs).
The data design (datasets in a store outside git, recipes of steps, bindings to factors) is
[`DATA.md`](DATA.md).

## Quantitative parameters per view

Per-formalism parameter files live under `views/parameters/`:
`bn-cpt.yaml`, `bn-state_space.yaml`, `sd-equations.yaml`,
`markov-transition.yaml`, `fault_tree-probability.yaml`. Each parameter cell is keyed
`(target_id, parameter_name, ...)` and carries the same `origin /
checked / source_id / rationale` block as attributes —
so a CPT row produced by SHELF elicitation, fitted from data, or
typed in by hand all coexist with full per-row audit. Validation
(does every required cell exist? does it conform to the view's
constraints?) is each type's readiness check today (`operations/readiness.py`,
e.g. `latris check structure --type bn`); a `compile <view>` command is planned. Full design in the
PARAMETERS design spec (held in the private design docs).

## On-disk format is ours, by design

The substrate, attribute, parameter, elicitation, dataset, and
analysis-run schemas are all designed for the future `latris`
Python library to read efficiently — not for pgmpy-pickle
compatibility, NetworkX JSON interchange, or XMILE round-trip. Users
who need an external format get one-way `latris export
<format>` escape hatches, clearly labelled as dumps. This is a
deliberate decision.

## PDF storage policy

PDFs do not version well in Git. V1 ships a **references-only** policy:
reference entries (`research-base/references.yaml`) link to PDFs the user already has (typically in
Zotero or a local cache). The repository does not commit PDF files. This
keeps repos small and diffs clean. Git LFS and hybrid policies remain
options for later versions.

## Contested / minority views

First-class. A `contested: bool` flag + a sibling `contested_views: list[...]`
on attributes. Never silently overwritten; resolution requires going through
`operations/challenges`.

## Known schema backlog

The "data-driven backlog" entries have progressed:
- **Provenance-axis split** — **done** (M11). `ProvenanceOrigin` (6
  values) on everything; the second axis, once `ProvenanceVerification`, is
  now `checked` (see "Origin and the check"); evidence links use their own
  audit axes.
- **`Dataset`** — **done.** Full data wrangling system (schema, 39 ops,
  versioning, audit trail).
- **`AnalysisRun`** — **done.** `operations/analysis_runs.py` writes
  `analysis/runs.jsonl`; `operations/analysis_results.py` keeps results.

Open backlog items:

- **Per-cell history retrieval API** ([#59](https://github.com/Shannon-Bengtson/latris/issues/59)). On-disk schema records only
  the *current* origin/source for each cell. The future
  `latris` library exposes `attribute.history()` /
  `cell.history()` reconstructed from git. Library-side; no schema
  change.
- **Model type registry evolution.** The `ModelTypeSpec` registry
  (built) defines 15 stable (CLD, DAG, FCM, BN, SD, Theory of Change, Fault Tree, Bow-Tie, Event Tree, MCDA, ACH,
  Decision Tree, Markov, Argument Map, Equation Model) + 8 planned
  model types. Each stable type's behaviour is its formalism plugin
  (`operations/formalisms/`, ARCHITECTURE.md → "Adding a formalism"):
  its validators, and for a type whose links carry a value (polarity,
  weight) how that value is stored and read (`Formalism.link_store`).
  A planned type that becomes stable adds its plugin module there.
  View role layer (`schema/roles.py`) assigns formalism-specific
  entity classifications without touching the substrate `EntityKind`.
  Model settings schemas (`schema/settings.py`) define per-formalism
  simulation parameters (SD, FCM, Markov built; others as needed).

## Extensibility hypothesis — other formalisms in the same lingua franca

**Premise.** The substrate (Layer 2) is a typed graph with stable IDs,
attributes, evidence per attribute, provenance logs, and challenge
workflows. Several model classes outside the v1 roadmap (CLD / DAG / BN
structure / fault trees / bow ties) plausibly fit the same architecture
with **additive** changes only — no schema migration. We've designed for
that explicitly: `EntityKind` (7 substrate values: concept, variable,
event, actor, state, decision, hazard) and `EdgeKind` (14 values) are
`Literal[...]` enums and a new view kind is a registry entry (one `View` class, its `kind` checked against
`MODEL_TYPE_REGISTRY`).
**Formalism-specific entity classifications** (stock, chance, goal, gate,
barrier, place, transition, etc.) live in a separate **view role layer**
(`schema/roles.py` + `operations/view_roles.py`), not in the substrate
`EntityKind`. This keeps the substrate vocabulary universal while letting
each formalism assign its own semantic roles. Each future formalism adds
a role mapping and (if needed) structural validators on its `ModelTypeSpec`.

**The model map is formalism-free; no model type is its default.** A project with no model type
selected is a model map and nothing more. It is never read as a causal loop diagram (or any type) by
default:

- `init` writes no model type's files; a type's view, roles and parameters are written when first used,
  and every reader treats a missing one as empty.
- A new link is a **general link** (`kind: relation`): it says one factor bears on another and claims
  nothing about how. An unrecognised kind coerces to it too, never to `causal`.
- Per-type operations (a finding, the completeness gate, a share link, a spec's outcome, findings and
  interpretation) take the type named, else the project's first selected type
  (`operations/project.active_model_type`), and otherwise refuse, saying how to choose one. The handover
  check reports `no_model_type` instead of checking some type.
- `latris build` with a spec that names its `model_type`, on a project with none, selects that type.
- A per-type AI prompt called without a `model_type` gets the project's first selected type
  (`ai/context._with_active_model_type`).

**What a link means, per model type.** A link's `kind` says what it claims, and that differs by
model type: a cause in a causal map, a formula reading a quantity in an equation model (`dependency`),
a gate input in a fault tree (`logical`), a reason in an argument map (`support`). Each
`ModelTypeSpec` names its `default_edge_kind`: once a type is selected, a link created without a kind
(CLI, server, build spec) takes the first selected type's. Types that read a link by the roles at its
ends (decision tree, Markov, event tree) leave it general. Every type reads a general link as its own,
so a map drawn before a type is chosen needs no retyping: loop, centrality and acyclicity analysis
follow the mechanism kinds, `relation`, `causal` and `dependency` (`schema.substrate.MECHANISM_EDGE_KINDS`,
`graph_analysis.causal_edges`), and the Bayesian network, simulation, equation model, fault tree and
bow-tie accept it alongside their own.

**Contracts.** A model type that can be run on a caller's values may carry a contract,
`views/contracts/<model_type>.yaml` (`schema/contract.py`): named inputs (a value with units, or a
factor's state; optional default, valid range, required) and named outputs (value, series,
distribution). It is kept out of `views/parameters/` so that editing it doesn't age recorded results,
and it is not trimmed when a factor is deleted: `contract check` reports the dangling entry. A contract
records the latris that last wrote it and a `Milestone` the latris it was marked with (`latris_version`,
required on both), so a pipeline pinned to a version knows which latris to install. Design in [PREDICT.md](PREDICT.md).

**Registered formalisms** — 15 stable types (CLD, DAG, FCM, BN, SD, Theory
of Change, Fault Tree, Bow-Tie, Event Tree, MCDA, ACH, Decision Tree, Markov, Argument Map, Equation Model) and 8 planned types are declared in the `ModelTypeSpec` registry with their
structural validators and required entity/edge kinds. Planned types are
visible for readiness guidance but are not switchable until promoted.
Being registered is not the same as being on the roadmap: of the planned
types, influence diagram and GSN are on it
(order in [ROADMAP.md](ROADMAP.md)); causal DAG is being folded into DAG; the rest are not currently
planned (their fit notes are kept below for reference).

| Class | Registry status | Notes on fit |
|---|---|---|
| **BN** | Stable | Discrete Bayesian Network engine built: state spaces + CPTs with per-cell provenance, exact inference (pgmpy), Noisy-OR, parameter learning, sensitivity analysis. |
| **SD** | Stable | Stock-and-flow engine built: stock/flow/auxiliary/constant/source_sink as view roles (no EntityKind change); `flow` edges carry material, `causal` edges are information links; per-parameter provenance; equations evaluated on pint quantities so dimensional consistency is enforced by arithmetic; table functions; deterministic simulation via scipy `solve_ivp` (hand-rolled Euler). |
| **Causal DAG** | Registered — merging into DAG | Quantitative extension of DAG; parameter schemas designed. |
| **GSN / safety cases** | Registered — on the roadmap | Strong fit. Adds `goal`/`strategy`/`solution`/`context`/`justification` as view roles; `solved_by`/`in_context_of` to EdgeKind. Provenance layer lands as core, not nice-to-have. Surfaces the assumption-as-node design question (see below). Largest commercial upside. |
| **Fault Tree** | Stable | Event types (top_event, intermediate_event, basic_event, undeveloped_event) as view roles; inputs are `causal` or `logical` edges from input to output event. The gate (and / or / vote k) is stored on its event (`fault_tree-gate.yaml`), not drawn as a node, so the shared substrate keeps only real events. Basic-event probabilities carry per-value provenance. Only entities with an FT type are in the tree; other inputs are listed and left out. Acyclicity is checked within the tree, not over the whole substrate. Analysis: MOCUS cut sets, exact top-event probability by BDD, Birnbaum / Fussell–Vesely / RAW importance. |
| **Bow-Tie** | Stable | Elements (hazard, top_event, threat, consequence, barrier, escalation_factor) as view roles; lines are `causal`/`logical` edges (threat → barriers → top event → barriers → consequence; escalation factor → controls → barrier). Barrier type (CCPS), status, owner and PFD per barrier, and threat frequencies, each with provenance. Only entities with a bow-tie role are in it. Analysis: lines and effective barrier counts, flags (unprotected, single barrier, shared, uncontrolled escalation, no owner), LOPA frequencies with each threat's routes combined exactly by the fault-tree BDD. |
| **Petri nets** | Registered — not currently planned | Adds `place`/`transition` as view roles, plus a bipartite view-level constraint. Tokens / firing semantics are runtime, not structural. |
| **Markov cohort model** | Stable | States and strategies as view roles; a transition is an ordinary edge between two states, with a per-cycle probability for every strategy or one (the rest stays). Per state a cost per cycle and a utility per year, for every strategy or one; any of these for a range of cycles only (`from_cycle`, `to_cycle`), counted since the start or in the state (`clock`); a transition's probability from a survival distribution (`MarkovHazardSet`, `views/parameters/markov-hazard.yaml`); the starting cohort; `MarkovSettings` (horizon, discounting, half-cycle correction or counting at each cycle's start or end, WTP, units). Cohort trace and incremental cost-effectiveness. MDPs (optimal policies) are not built. |
| **Influence Diagram** | Registered — on the roadmap | Extends BN with `decision`, `chance`, `utility` view roles and `informational` edges. Standard decision-analysis formalism. |
| **Decision Tree** | Stable | Decision, chance and terminal nodes as view roles; branches are ordinary edges (one parent per node). Per branch a label, probability (chance) and value along it; per terminal a payoff; chance nodes named by the uncertainty they resolve, so EVPI can price the same uncertainty under different choices; objective and units as settings. |
| **Event Tree** | Stable | Initiating event, headings (functional events) and end states as view roles. The tree is *not* substrate edges — one heading is asked on many branches — so heading order and sequences (yes/no answers → end state) are stored as data (`event_tree-structure.yaml`) and checked to form a complete tree. P(yes) per heading, optionally conditional on earlier answers (most specific match wins), and the initiating frequency carry provenance. |
| **Fishbone / Ishikawa** | Registered — not currently planned | Root cause analysis with categorised cause branches. Acyclic tree. |
| **Theory of Change** | Stable | Logic-model levels (input, activity, output, short_term_outcome, long_term_outcome, impact) as view roles — no EntityKind change; links stay `causal` edges. The impact is the outcome of interest, so ToC has no separate `outcome` role. Readiness: every factor levelled, no backward links, every impact reached from an activity, no dead ends. `toc analyse` records a `toc-pathways` result whose fingerprint also covers evidence, assumptions and confidence. Process tracing (`toc prior`/`test`/`trace`) adds priors and tests per link as parameter files and records `toc-process-trace`; `toc impact` records `toc-impact` (ITS or DiD from a dataset; its fingerprint covers the data files). |
| **Argument Map** | Stable | Conclusion, claims and question as view roles; a link from premise to claim stores its relation (supports / attacks), reason group, warrant and qualifier, and a claim a person's assessment, each with provenance (`argument_map-link.yaml`, `argument_map-claim.yaml`). Grounds are ordinary citations; an open challenge on a link is an undercutter. GSN is planned as a vocabulary over it ([ARGUMENT_MAP.md](ARGUMENT_MAP.md)). |
| **Equation Model** | Stable | Inputs, parameters, computed quantities and outputs as view roles; a formula's references are `dependency` links (a calculation, not a claimed cause), added when the formula is set; `causal` links between its quantities count too, so projects from before the kind existed still compute. Per input or parameter a value, units and an optional valid range (`equation_model-value.yaml`); per computed quantity a formula and its units (`equation_model-formula.yaml`); named scenarios (`equation_model-scenarios.yaml`); each with provenance. Formulas run in the SD sandbox without the clock; ranges live in `parameter-uncertainty.yaml` (cell `equation_model:value`) ([EQUATION_MODEL.md](EQUATION_MODEL.md)). |
| **Fuzzy Cognitive Map** | Stable | CLD with continuous edge weights in [−1, +1]. Cycles allowed; weight storage and steady-state inference are built. |
| **Flowchart** | Registered — not currently planned | Activity-decision-outcome process flow. Universal visual modelling tool. |
| **MCDA** | Stable | Options and criteria as view roles; no edges. Per criterion a swing weight, a direction and an optional worst/best scale (else the options' range, flagged), which `extend` carries past its ends when they are reference levels; per option × criterion a score; each value with provenance. Additive linear value model, dominance, one-way weight rank-reversal thresholds. |
| **ACH** | Stable | Hypotheses and evidence items as view roles; no edges. One CC–II rating per (item, hypothesis) with reasoning, and an item's credibility and relevance, each with provenance; an item's own sources are ordinary citations on it. Partly overlaps the argument map (claims vs evidence), a separate type. |
| **State Machine** | Registered — not currently planned | States and guarded transitions. Qualitative sibling of Markov. |

**Open question if we ever wire GSN.** GSN treats Assumptions and
Justifications as **substrate nodes** (connectable by edges to Goals).
We currently treat them as **provenance log entries** (separate files,
not connectable by edges). For CLD / BN / SD work the log model is
correct ("we're treating this rate as constant" is narration about the
model, not part of it). For GSN it isn't. The two can coexist —
assumption-as-node lives in substrate, assumption-as-log captures
rationale and where it stands on the ladder — but resolving how they relate is best done
*after* a worked GSN example exists. Don't pre-decide.

**Why these are registered but not built.** Registration as `planned`
declares intent and plants the EntityKind/EdgeKind vocabulary early,
but none are switchable until their constraint validators and
model-specific attributes are wired into the readiness engine. The risk
of building wrong without a real user in front of us is much higher
than the cost of refactoring later — and the refactor is bounded
because the relevant fields are deliberately Literal-typed for additive
extension. Concrete next move before building any of the safety
formalisms (GSN): have a 30-minute conversation with a safety engineer
(rail / aerospace / medtech in AU/NZ). The fault tree, bow-tie and event
tree were built from their textbook formalisms (NRC *Fault Tree Handbook*,
IEC 61025; the CCPS/EI bow-tie concept book and CCPS LOPA; IEC 62502 and
NUREG/CR-2300) without that conversation, so show them to one before
leaning on them in a safety case.

## Schema readiness for future capabilities

Most future capabilities in the product roadmap backlog
(assertions, staleness, structural influence, refactoring ops, branch
comparison) are queries or operations over the existing schema — no
schema changes needed. Two concerns worth noting for future
implementers:

**Cross-project import concern for `source_id`.** When the `source_id`
pattern lands (M11), it points to provenance records
(`ElicitationSession`, `AnalysisRun`, `AIInteraction`) within the same
project. Future composable sub-model import would bring elements from
another project whose `source_id` pointers won't resolve locally.
Simplest design: import copies the referenced provenance records
alongside the imported elements, keeping `source_id` a project-local
pointer. Alternative: extend to `(project_uri, source_id)`. Either
works; the "copy alongside" approach is lower-complexity. Don't
pre-build; just note here so M11 doesn't close the door.

**Branch comparison uses same IDs.** Within-project branch comparison
(the primary model-differencing use case) does NOT need semantic
matching — the same ULIDs exist across branches because they share
history. The existing `diff/semantic.py` engine already compares
commits structurally. Ghost-overlay of connections from other branches
is a UI concern, not a schema concern.

## Deterministic serialisation

`repo/yaml_io.py` sorts mappings by **insertion order of the pydantic model**
(not alphabetical) so re-saving a file never reorders. Lists of entities are
sorted by ULID ascending on save — ULIDs are time-sortable, so this preserves
authoring order while giving us a canonical form for diffs.
