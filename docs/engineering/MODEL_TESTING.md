# Model testing: the Test stage

*Agreed 2026-12-04 and built. The code is the truth for details:
`schema/model_tests.py`, `operations/model_tests.py` (the register and its
rules), `operations/test_kinds/` (one plugin per kind),
`operations/test_state.py` (what results feed), `exporters/testing.py` (the
report section), `operations/step_tests.py` (a test of a step of a recipe).
Open work is under [Open](#open).*

A model in Latris can be shown to be well-formed, and its result can be shown
with its uncertainty. Neither says whether the model has been held against
anything outside itself: what a person expected it to do, data it was not
fitted to, a result someone else got, or what later happened. The **Test**
stage, between Analyse and Interpret, is where that happens.

## Why a stage, not a track

A track holds what can happen at any point. Testing a model against the world
is a phase with a before and an after, and a reader of the report asks about
it as one question: *how was this model tested, and what happened?* The
report needs a place to answer that, including "it wasn't".

Before the stage existed, the "Verification and validation" track only
verified (the per-type `check`s, `check coherence | integrity | handover`,
`contract check`, `completeness`); fit statistics were computed on the rows
fitted to; expectations were never recorded as something the model must
meet; and the prediction register was never scored. Readiness and
well-formedness stay a track, now called **Checks** (WORKFLOW_STRUCTURE.md
has the rename and the placement rules for the stage's steps).

## Decisions

| Question | Decision |
|---|---|
| Name and position | **Test**, after Analyse and before Interpret |
| What is in it | Tests against expectations, data, other results and later outcomes. Well-formedness stays in Checks. Sensitivity and uncertainty analysis stay in Analyse; tests read their results |
| Gating | The stage never blocks. The report always shows it, including "No tests recorded" |
| AI | An AI may propose and run tests. A person confirms them, and is asked what they expect before results are shown. Without an agent, the `ProposeTests` prompt proposes them from the model alone, never its results (AI_LAYER.md → "Proposing tests") |
| Held-out data | Enforced: fitting never sees held-out rows, and every evaluation of them is counted |
| Thresholds | The person's. Latris ships none; a data test with no threshold defaults to "beats the naive baseline" and says so |
| The prediction register | In the stage, as tests against outcomes, with optional scoring |

## What "tested" means, and what it never means

Latris never calls a model valid or validated. No set of tests establishes
that, and the word invites a reader to stop reading. It reports what was
tested, by whom, against what, and what happened:

> 11 tests: 8 passed, 1 failed, 1 waived, 1 not run since the model
> changed. No tests against data. Outputs with no test: *Cost per case*.

The frameworks this follows all separate the same kinds of test, and the
stage's steps are those kinds:

| Latris step | ISPOR-SMDM (Eddy et al. 2012) | TRACE (Grimm et al. 2014) | System dynamics (Forrester & Senge 1980; Sterman 2000) |
|---|---|---|---|
| Verification | Verification (internal validity) | Implementation verification | Dimensional consistency, integration error |
| Behaviour tests | (part of face validity) | Model output verification | Extreme conditions, behaviour anomaly, behaviour sensitivity |
| Tests against data | External validity | Model output corroboration | Behaviour reproduction |
| Comparison tests | Cross validity | | Family member |
| Tests against outcomes | Predictive validity | | Behaviour prediction |
| *(Review and challenge track)* | Face validity | | Structure assessment, boundary adequacy |

Face validity (does it look right to someone who knows the system?) is a
person's judgment of the work. It stays in the Review and challenge track
(challenges, review, sign-offs); the report's testing section points to it.

## A test

A **test** (`ModelTest`) is a recorded expectation about the model, with a
criterion that either holds or doesn't, and the record of each time it was
run. The register is `tests/tests.yaml`; runs are appended to
`tests/runs.jsonl` (`ModelTestRun`, never edited or removed). A test names
the model's own inputs and outputs: it needs no contract.

```yaml
- id: test_01J…
  model_type: sd
  kind: direction                  # `latris test kinds` lists them
  statement: Raising the contact rate raises peak infections
  setup:                           # what to do to the model
    scenario: null                 # or a saved scenario's ID to start from
    changes: [{target_id: node_…, by: "+20%"}]   # or `to:` a value or a state
  observe: {target_id: node_…, metric: peak}
  criterion: {expect: increases}
  origin: human-direct             # the provenance block (PROVENANCE.md)
  rationale: More contacts per day means faster spread.
  author: {kind: human, name: …}
```

A run is **passed**, **failed** or **inconclusive** (the test could not
decide: the measure can't be computed, fewer rows than the person's minimum,
the model failed to run). A test's state adds **waived** and **not run**
(never run, or not since what it reads changed).

### What a run keeps of a time series

A run records the one number it judged (`measured`, and `baseline` for the
same output before the test's changes). When that number was read from an
output that runs over time (a system dynamics variable: its final value, or
the test's `metric`), the run also keeps the series it was read from, so a
figure can draw the run as it was judged, the curve against its band and not
only a point:

- **`series`**: the `times` (on the model's own clock) and `values` (in the
  run's `units`) the measured number was read from.
- **`baseline_series`**: the same for the reading before the test's changes,
  on a test that compares the two.

| | |
|---|---|
| Which kinds | `magnitude`, `direction`, `extreme-condition`, `limiting-case` and `published-value`: the kinds that read one output. `direction` keeps both series; the others keep `series`, of the run with the test's changes made |
| When | Only when the output read is a time series (`predictors.Run.series`: the predictor hands back the series a measure was taken from). An output that is a single value keeps none, and so does a run that could not be made, and one whose series holds a value that isn't a finite number |
| Which kinds don't | `monotonic`, `response-size`, `ordering`, `agreement` and `choice` (more than one reading, or none over time), tests of a step, and tests against data: they record as before |
| How much | At most `schema.model_tests.SERIES_POINTS` points. A longer series is thinned (`test_kinds.thin`): points taken evenly along it, always with the first and the last, the highest and the lowest, and, for a number read `at:T`, the two points T lies between |
| What the kept series gives | The final value, the peak, its time, the minimum and the value at a time are the same read from the kept series as from the whole run. `measured` is always the number judged, read from the whole run; a series no longer than the limit is kept whole |
| `mean` and `total` | A test read with either keeps its series like any other, thinned the same way, as the shape of the run: a mean or a total is of every point of the run, and no 200 of its points give it again. For a run longer than the limit, the mean or total of the kept points is not the number judged (near it for a smooth run, far from it for one that swings faster than the kept points follow); `measured` is, and a figure shows that number beside the curve. Decided on [#564](https://github.com/Shannon-Bengtson/latris/issues/564), over keeping every point for these two metrics, so a run's record stays small. A run made while that was undecided kept none, and has only the number |
| In the file | In `tests/runs.jsonl` the two keys are written only when the run kept a series: a run without one is the line it was before runs kept a series. The API and `--json` give every run both fields, `null` when there is none |
| Older runs | A run recorded before runs kept a series has neither field and reads as it always did. Runs are never rewritten, so it gains one only when the test is run again |

Both fields are optional and nothing requires them: a reader that wants the
curve falls back to the number. Guarded by
`tests/operations/test_test_series.py` and, for the stored shape,
`tests/schema/test_model_tests.py`.

### Rules the record holds to

| Rule | Why | Guarded by (`tests/operations/test_model_tests.py` unless named) |
|---|---|---|
| A run stands while the test and the model are as they were: it records the model's fingerprint (`analysis_results.fingerprint`) and a hash of what the test asked | A run of an earlier model, or of an earlier criterion, says nothing about this one | `test_a_test_reads_as_not_run_once_the_model_changes_and_runs_again`, `test_what_a_test_asks_is_hashed_without_its_unset_fields` |
| A failure is never deleted. It is fixed (the model changes and the test passes) or **waived**: a decision about the test's `failure`, with a reason, shown beside it | Testing that can lose its failures can't be audited | `test_a_person_accepts_a_failure_with_a_reason_and_it_is_a_decision_about_the_test` |
| A waiver covers the failure it was made about: if the model changes and the test fails again, that is a new failure nobody has accepted | A waiver is a judgment about specific numbers | as above |
| A test with runs is retired, not removed (`remove` is for a test that never ran) | It stays in the record | `test_a_test_with_runs_is_retired_not_removed` |
| A changed criterion is a different test: earlier runs stop counting, the report says it was edited after a run, a person's confirmation lapses, and an AI's edit makes it AI-proposed. What a test changes and reads is not edited | Thresholds moved after the fact are the commonest way testing misleads | `test_a_changed_criterion_is_a_different_test`, `test_a_confirmation_lapses_when_the_criterion_changes`, `test_the_report_says_a_test_was_edited_after_it_had_run` |
| A failed or inconclusive run opens a `computed` question about the test (`concerns: test_outcome`), answered by Latris when it passes or is waived | A failure reaches the interpretation's open questions the way every other open question does | `test_a_failure_raises_a_question_that_is_answered_when_the_test_passes` |
| Only a person confirms or waives. An AI agent is refused unless the person looked and asked it to record that (`--confirmed-by-person`) | An expectation written after seeing the result proves little, and an agent sees everything | `test_an_ai_agent_proposes_and_runs_tests_and_cannot_confirm_or_waive` |
| Each kind sits in a step of the Test stage, and says what it needs of a model type through fields on `Formalism`, never by branching on a type's name | Adding a model type adds its tests by declaration | `test_every_kind_sits_in_a_step_of_the_test_stage` |
| Each kind a person writes declares the options of `test add` a test of it takes, required and optional, and those of `test edit` that apply to it (`test_kinds.Options`); `test kinds` gives them as `test_schema` and `edit_schema`, JSON schemas in the shape of an analysis's options (`x-input`), and `test add` refuses any other option, naming it and the kind. A kind nobody writes declares none | A form, a chat tool or a check is generated per kind from one declaration, and an option given to a kind that has no use for it is never silently dropped | `test_every_kind_a_person_writes_declares_its_options_and_one_nobody_writes_none`, `test_a_test_with_only_what_its_schema_requires_is_accepted` |

The report states facts read from the history, not claims: whether the
criterion was committed before the first run, whether it was edited after a
run, and who set the test beside who authored the values it tests. Latris
can't know what a person had seen; it shows the order things were written
down.

Tests can be **written at any stage** (an expectation is best written before
the result exists) and are **run** in Test, as scenarios are written in
Formalise and run in Analyse.

### Provenance on a test

A criterion is a claim, so a test is a target (`schema/targets.py`, with the
attributes `statement`, `criterion` and `failure`) and any of the seven kinds
of provenance entry can be about it (PROVENANCE.md). There are no new kinds of
entry: a waiver is a decision; confirming is checking, the second rung of the
one ladder (`latris test confirm` is the same as `latris mature review`); a
test deliberately not done is an exclusion. A source for a criterion is
evidence on it (`--source`). The report puts each test's block beside it
(`test_entries_go_on_a_test_and_its_block_shows_them`).

Assumptions every use of a method shares (a holdout assumes the held-out rows
resemble future ones) belong to the test kind's foundations entry (#172); an
assumption entry holds what is particular to this model. A test that passes
on an input nobody has checked has not tested much, so the report reads
through: "What the tests rest on" lists, under each test, the open questions
and the values nobody has checked on the factors it changes and observes
(`test_state.rests_on`; read from those factors each time, never copied onto
the test). The report doesn't name an exclusion where a test was deliberately
skipped: that was closed as an idea for now (#175). Nothing beyond the test's `rationale` is required.

## Verification

Does the model compute what was specified? These need no criterion from a
person, so nobody writes one: `latris test run` with no test named adds every
check the model type declares (`Formalism.verification`), recorded as
`computed` and shown as set by Latris. A retired one is not added again; one
that would hold nothing in this model (no stock declared non-negative; an
adaptive solver) is not added.

| Kind | Checks |
|---|---|
| `units` | Every equation is dimensionally consistent |
| `step-size` | Halving the time step moves no stock's final value by more than 1% of its largest value |
| `conservation` | What must sum to one does (a probability table's rows, a cohort's starting shares and transitions, an event tree's sequences); a stock declared non-negative stays so |
| `reproduces` | Each current result computed here, run again from its recorded definition, gives the recorded numbers (to nine significant figures). Recorded nowhere: `analysis_results.computing()` hands the result back where it would be written |
| `convergence` | Each current sampled result, run with another seed and with twice the samples, moves no mean or interval end by more than 5% of that interval's width (`verification.STABLE`). A Sobol index is compared on its own 0–1 scale; a result that reports neither (Morris) is named as not compared |

`reproduces` and `convergence` apply to every type with result kinds, so they
are declared once, not per type; a result recorded after the run makes it out
of date (`Kind.also_reads`). A check a type declares either reads the gap
types of its own structure check (one computation, two readers: `check structure --type sd`
still refuses a run with a units mismatch, and the stage reports the same
computation as a test passed) or runs the model. A check that finds nothing
wrong in a model its structure check calls incomplete is inconclusive, not
passed: what is missing has not been checked.

Guarded by `tests/operations/test_verification_tests.py`.

## Behaviour tests

A behaviour test changes inputs and holds an output to a stated expectation,
through the predictor each type with a forward calculation has
(`Formalism.predictor`, [PREDICT.md](PREDICT.md)).

| Kind | Criterion | Example |
|---|---|---|
| `direction` | Changing an input moves an output up, down, or not at all | Raising the discount rate lowers lifetime cost |
| `monotonic` | Across a range of an input (`--across`, 11 points by default), the output only rises or only falls | Flood depth rises with flow across 10–500 m³/s |
| `magnitude` | The output lies within stated bounds | Annual incidence is between 1 and 50 per 100,000 |
| `response-size` | The output changes by no more (or less) than a stated factor | Doubling demand less than doubles waiting time |
| `extreme-condition` | With inputs at a limit, the output takes a known value | No susceptible people, no new infections |
| `limiting-case` | Under stated conditions the model reduces to a known result | With no competition term, growth is exponential |
| `ordering` | One numeric output ranks above or below another, in the same units | The do-nothing option never has the lowest cost |
| `choice` | The option the model chooses (a `choice` output) is the one named | The appraisal still prefers the northern site |

`extreme-condition` and `limiting-case` run the same way; they differ in what
the person claims, and the report keeps the kind. A `monotonic` test and a
one-at-a-time sweep are one computation: the sweep reports the curve, the test
holds it to an expectation.

- **Starting from a saved scenario** (`--from-scenario`): its values, with
  those of the scenarios it extends, are in place before the test's changes,
  and the reading a change is compared with is the scenario's. Changing the
  scenario makes the run out of date; renaming it doesn't; removing it leaves
  the test inconclusive. A Bayesian network scenario with uncertain evidence
  or a changed table is refused: a run's inputs can't carry either.
- **A factor with several parameters** is named as the model type names it
  (`Cost (weight)`), not by its cell's ID.
- **Bayesian networks**: the change is evidence or an intervention; the
  observed measure is a state's probability.
- **Fault trees, bow-ties, event trees**: a coherent tree is monotone by
  construction, so `magnitude` and `extreme-condition` are the useful kinds.
- **A causal loop diagram** computes no outputs, so `direction` moves one
  factor up or down and reads the sign its links carry to another, as
  `analyse propagate` does inside that model type, without what was left out
  of it (`Formalism.signs_propagate`). Every route agreeing
  decides it; no route means unchanged; routes of both signs leave it
  inconclusive. No other behaviour kind applies.
- **Types with no forward calculation** otherwise have no behaviour tests,
  and the stage says so.

Guarded by `tests/operations/test_model_tests.py` (one test per kind, and
`test_each_kind_refuses_a_criterion_it_cannot_hold`).

## Tests against data

A data test compares the model's outputs with observations it was not fitted
to and reports a measure. A model type has one by declaring
`Formalism.data_tester` (a module with `MEASURES`, `observations`, `check` and
`evaluate`): system dynamics (`operations/sd_data_test.py`), Bayesian networks
(`bn_data_test.py`) and Markov survival (`markov_data_test.py`).

**The split** (`DataSplit`) says which rows the model may learn from: `none`
(the values did not come from this dataset), `temporal` (`--hold-out-after`),
`holdout` (`--fraction`, 0.2 by default), `k-fold` (`--folds`, 5),
`leave-one-out` (also names the row the model misses by most) and `grouped`
(`--group-by`, for rows that aren't independent within a group). The seed is
recorded on the test (1 when not given). A split that holds rows out in turn
fits once per turn and measures over every held-out row together.

**Held-out rows are enforced, not trusted.** These are the rules, guarded by
`tests/operations/test_data_tests.py`:

- The test owns its split: the dataset's content hash, the seed and a hash of
  the held-out rows. A run on rows that no longer hash the same is
  inconclusive.
- Fitting happens inside the test, on the training rows only, and writes
  nothing (`sd_calibration.calibrate(until=…)`, a network's table with
  `--fit`).
- Values the model holds that were fitted to the same dataset outside the
  test mark the run `contaminated`. The outcome stands, but is not reported
  as out of sample, and the report lists it under what was not tested.
- Every evaluation of the held-out rows is counted and shown: one evaluation
  is a test; twenty with tuning in between is a fit.

**The measure** depends on the output: for a quantity, RMSE, mean absolute
error, bias, out-of-sample R² and Theil's split of the squared error (Sterman
1984: a constant offset and wrong dynamics look the same in one number); for
a probability over states, log loss, Brier score and accuracy; for an
interval, **coverage** (`--measure coverage`), the share of held-out
observations inside the model's 90% interval, with the 50% interval's share
beside it, from the uncertain values sampled. Coverage is where the stage
meets uncertainty analysis: Monte Carlo says how wide the interval is,
coverage whether it is right. For time to an event, a Markov strategy's
survival is held to the dataset's Kaplan–Meier curve.

Every measure is reported with the **same measure for a naive baseline** (the
training mean; the last training value for a split by time; observed state
frequencies; there is none for coverage, which therefore needs a threshold),
a **95% bootstrap interval** when there are at least five held-out rows (it
does not decide the test), and **the number of rows**, always.

**The criterion** is the person's (`--max`, or `--min` for R², accuracy and
coverage), with a rationale. Latris ships no thresholds: cut-offs differ by
field, and shipping them would endorse them. With none, the criterion is
*better than the naive baseline*, and the outcome says the default was used.
A minimum number of rows (`--min-rows`) is the person's too; below it the
run is inconclusive.

Two families belong to causal DAGs (`Formalism.implies_independences`) and
need no split:

- **Implied independences** (`implied-independence`): two factors the
  structure implies are independent given others, held against a dataset, as
  DAGitty does (Textor et al. 2016). A test is refused unless the structure
  implies it (d-separation on the test's model type as its check reads it,
  so without what was left out of it, never on the whole map); if it later
  stops doing so, or the dataset
  changes, the run is inconclusive. The measure is the partial correlation
  with a Fisher-z interval; it is linear by default and can miss a dependence
  that isn't a straight line (the outcome says so), while `--dependence rank`
  (Spearman) sees any that only rises or falls. The threshold is required.
  `latris test implied` lists what the DAG implies (the local Markov property)
  and which have a test; `--add` writes a test for each that has none.
- **Refutations** (`refutation`): the effect estimated again under a placebo
  treatment or a negative-control outcome (the estimate must vanish, `--max`)
  or with a random common cause or a subset of rows (it must not move,
  `--tolerance`). With no threshold the original estimate's 95% interval
  decides, and the outcome says so. It uses the estimator the DAG already
  has.

Guarded by `tests/operations/test_independence_tests.py` and
`test_refutation_tests.py`.

## Tests of a step

A step of a recipe turns inputs into outputs, as a model does, so the
behaviour kinds that need only an input and an output apply to it
([DATA.md](DATA.md) → "Checks and tests"). A test with a known answer is what
catches an error of meaning that a view and summary statistics miss (DATA.md →
"A recorded step that was wrong").

A step test is a test like any other: the same register, runs, states and
rules, a target with its own provenance. What differs is its `subject`, in
place of a model type's setup and observation:

```yaml
- id: test_01J…
  model_type: ""                   # a step belongs to no model type
  kind: limiting-case
  statement: A temperature that depends only on the calendar day has no anomaly
  subject:
    recipe_id: recipe_…
    step_id: step_…
    inputs:                        # what each data input of the step is handed
      temperature: {file: tests/fixtures/calendar.csv, dates: [date]}
    column: anomaly                # what is read from the output, as one number
    statistic: max-abs
  observe: {target_id: step_…}
  criterion: {equals: 0.0, tolerance: 1.0e-09}
```

- **What the step is given**, for each of its data inputs: `rows` written in
  the test (a small table, at most 200 rows), a fixture `file` of the project
  (CSV or Parquet, by its path from the project's folder, committed with it),
  or a registered `dataset`. `dates` names the columns of rows or of a CSV
  file to read as dates. A fixture `file` that is NetCDF hands the step a
  grid, read whole and as a run hands one over (DATA.md → "Grids"), so it is
  kept small; one that is GeoJSON or a GeoPackage hands it shapes, read as a
  dataset of shapes is (DATA.md → "Shapes"). Every input the step's function requires must be
  given: the test never reads the recipe's own data.
- **Its settings** are the step's own, as the recipe has them. A test that
  came with a template states its own (`params`), since it holds the
  template's code, however the project uses the step.
- **What is read**: `column` of the output, over the rows whose columns have
  the values `where` gives. With a `statistic` (`min`, `max`, `mean`,
  `median`, `sum`, `std`, `max-abs`, `count`, `missing`, `distinct`), that
  statistic of those rows; with none, the value of the one row they must then
  be (a column's value at a key). When the output is a grid, `column` names
  one of its variables and `where` gives values of its coordinates: the
  statistic is over every cell they keep, and with none they must name one
  cell. A step test reads a table or a grid, never shapes.
- **What is moved**: `changes` set a setting or a column of an input `to` a
  value, or move a number `by` an amount (`+20%`, `-5`); `sweep` takes a
  setting across a range, or multiplies an input column by each factor of
  one.

| Kind | Of a step |
|---|---|
| `direction` | With the changes in place, the reading is higher, lower or the same as without them |
| `monotonic` | Across the range of one setting, or of one input column scaled, the reading only rises or only falls. A setting that is a whole number in the recipe takes whole numbers |
| `magnitude` | The reading lies within the bounds |
| `extreme-condition`, `limiting-case` | The reading takes the known value, within the tolerance. Unlike a model's, it needs no change: what the step is given is the condition |

Any other kind is refused, saying why it can't be of a step and which can
(`step_tests.why_not`).

**A run stands while the step's definition is as it was**: its code (its file
and every project file it imports), its settings, its checks and its key, as
a person's review of a step reads them (`step_review.definition`), together
with the bytes of a fixture file and the version of a dataset the test hands
it. A change to any of them, in Latris or in an editor, makes the test read
as not run since the step changed. A step removed from its recipe leaves its
tests inconclusive.

**Running a step test runs the project's code**, so it happens where a
recipe may run: on the command line ([DATA.md](DATA.md) → "Where it runs").
Over the API, `POST /api/tests/run` refuses a step test that is named and
leaves the step tests as they stand when it runs every test; writing,
listing, confirming and waiving one run nothing and work everywhere. The
step's function runs as the recipe's runner runs it: a step that opens a
file it wasn't handed, connects or starts a process is stopped, and the test
is inconclusive, as it is when the step raises or its output has no such
column.

**A template's tests come with it.** Each template Latris ships has tests
with known answers (`step_templates/_tests.yaml`). Adding a step from a
template, or keeping a draft of one, writes them into the register as tests
of that step, in the same commit, recorded as `imported`; nothing runs until
`latris test run`. A fixture file one of them names (a grid template's small
NetCDF files, and the area-weighted mean's GeoJSON file of regions, `step_templates/_fixtures/`) is copied to the path the test
gives, under `tests/fixtures/`, in that commit too, unless the project
already holds a file there, which is left as it is. They pass on the template as shipped, and one fails when
an edit to the project's copy changes what it holds.

**The report** says how many of the project's steps have tests, and under
"What was not tested" names each recipe output that rests on a step with
none (the output's own step and every step upstream of it). A step test that
fails and that nobody has accepted is listed in the interpretation's limits
of every model type of the project, as a model's own failed test is in its
type's: the data stands under them all (`test_state.limits`).

Guarded by `tests/operations/test_step_tests.py` and
`tests/step_templates/test_shipped_tests.py`.

## Comparison tests

The model's result against a result from somewhere else, within a stated
tolerance. Guarded by `tests/operations/test_comparison_tests.py` and
`test_library_check_tests.py`.

- **`published-value`**: an output is within a tolerance of a value a source
  reports. The source is a reference in the project's library (`--source`,
  required), recorded as evidence on the test's `criterion` in the commit
  that adds the test, so the citation is shown, checked and carried like any
  other; the test stores no citation of its own. Any kind may cite a source;
  a kind that `cites` must.
- **`agreement`**: two model types of one project held to agree
  (`ModelTest.other`). Every type is drawn from one model map, so the network
  and the simulation can both be asked whether more staffing lowers waiting
  time; a disagreement points at a difference worth finding, which is a test
  of structural uncertainty one type can't give. Each side states its changes
  in its own terms. With a change on each side and no tolerance, the outputs
  must move the same way; with a tolerance they must take the same value
  (same units; a share is of the larger). When each side reads a choice (a
  decision tree's best option, a Markov model's best strategy, an MCDA's top
  option), the two must agree on the ranking: choose the same option, matched
  by name (`Criterion.same_choice`, set when the test is written). Two models
  that name no option alike are refused. The run records both fingerprints.
- **`library-check`**: a project started from a library model gets each of
  the model's checks ([REPLICATIONS.md](REPLICATIONS.md)) as a test, recorded
  as `imported` and set by the library, so the project keeps reproducing its
  source or shows where it stopped. The expected value and tolerance are read
  from the library at each run. The test reads the latest recorded result of
  the check's analysis and never runs one: when the model has changed since,
  the run is inconclusive and names the result to bring up to date. Its
  criterion can't be edited; a project that departs from its source on
  purpose retires it with its reason.

## Tests against outcomes

A claim about the world, written down before the outcome is known, and
checked when it arrives: the prediction register (`latris prediction add |
list | resolve`, `provenance/predictions.yaml`, `operations/outcomes.py`).
"Prediction" otherwise means only `latris predict`, the model computing
outputs; the framing's free-text expectation (`project set predictions`) is
offered as a behaviour test.

A claim keeps its statement, horizon and resolution and may add the output it
is about (`observe`), a value or interval (`low`, `high`, `units`), a
probability and a `due` date, and once resolved the `observed` value. Against
an interval the observed value decides; a claimed value alone reports how far
off it was and is resolved by hand, since Latris sets no tolerance; resolved
probability claims give a Brier score. A superseded claim needs its reason
and is not scored. A claim about an output keeps what the model said for it
when written (`Prediction.model_said`). The report lists each claim, what
happened, and those past due with no outcome.

An AI agent may write a claim and record an outcome (a fact reported, not a
judgment like a waiver), and each is named as the agent's. A recorded outcome
is replaced only by saying so (`--again`), and the history keeps the earlier
one. Guarded by `tests/operations/test_outcomes.py`.

## What every surface shows

Nothing is refused for want of a test, and nothing is quiet about it.
`operations/test_state.py` computes what the surfaces below read; guarded by
`tests/operations/test_test_state.py`.

- **Report.** A **Model testing** section, always present in a pack with
  results: the summary line ("No tests recorded" when so); a table per step
  (test, criterion, who set it, outcome, measured value against baseline);
  failures and what was done about them; **what was not tested** (outputs of
  the outcome or the contract no test reads, steps with no test, held-out
  data contaminated or evaluated more than once). A step none of whose kinds
  this model can have (none its types can have, and no check Latris makes
  itself that has anything to hold in it) is not listed as not done: those
  steps are named once, on one line, as not applying to the model; a step of
  Latris's own checks names only the ones this model has. Then the **tested range** for
  each input a test changed; **fit to the data used for fitting**, labelled as
  that and never counted as a test passed; and a pointer to the review record.
- **Findings and interpretation.** A finding about the output of a failed,
  unwaived test says so, and the failure reaches the interpretation's limits
  and open questions.
- **Use.** `predict` returns a `testing` block: the summary, counts by
  state, failed tests nobody has accepted on a returned output, and a warning
  for a given input outside the tested range (none for an input no test
  changed).
- **Sign-off.** Never blocked. It records how the tests stood when given
  (`Signoff.tests`).
- **Readiness.** `analyse → test → interpret`; the second never blocks and is
  yellow with no tests, an unaccepted failure, or tests not run on the model
  as it is.
- **Checkpoints** (`operations/checkpoints.py`). `framing` tells the agent
  that what the person expects can become a test; `values` asks what the
  model must do if it is right while it has no test (built from the model's
  outcome, so no model is run to read a checkpoint); `testing` closes the
  stage with each unaccepted failure and each AI-written test nobody has
  confirmed.
- **Build spec and share links.** A spec's `tests` block carries each test
  with its origin, check, source, scenario and what was said about it; a
  build records them and runs them on the model it built (runs are never
  carried, so a waiver arrives as an ordinary decision). A test the copy
  can't hold is noted and the rest is built.

## For an auditor

Every change is a commit by a named person, so the record answers what a
model-risk review asks (SR 11-7's conceptual soundness, outcomes analysis and
ongoing monitoring):

| An auditor asks | The record shows |
|---|---|
| Was the test plan set before the results? | For each test, the order criterion, results and runs were committed |
| Were thresholds moved after the fact? | Every criterion edit, and the run before it |
| Was the test data unseen? | The split's seed and row hash, what was fitted on which rows, contamination, the evaluation count |
| Which model and data was this run on? | The model fingerprint and dataset content hash on every run |
| Can it be repeated? | Seeds and inputs are recorded; `reproduces` re-runs them |
| What failed, and who accepted it? | Failures are kept; a waiver names a person and a reason |
| Were the testers independent of the builder? | The author of each test and of the values it tests |
| Over what range does the testing hold? | The report's untested outputs and tested range |
| Is it still true? | Staleness by fingerprint; claims past due; tests re-run on change |

## What stays where it is

`toc test` (process tracing) stays in Formalise: it tests a *hypothesis*
against evidence, which is that model type's content, not a test of the
model; its help says so. `replicate check` stays in Project: it tests Latris,
not a person's model.

## Open

- Measures not built yet (AUROC and calibration for probabilities, PIT and
  CRPS, concordance and survival fitted inside the test, multi-category
  columns): [#167](https://github.com/Shannon-Bengtson/latris/issues/167).
- Contamination across versions and by later fitting, and whether a value
  changed between evaluations: [#168](https://github.com/Shannon-Bengtson/latris/issues/168).
- A build spec that carries tests against data, two-type tests, library
  checks and entries about datasets and results: [#170](https://github.com/Shannon-Bengtson/latris/issues/170).
- Library checks in projects loaded earlier, corrected values, and the
  citation as evidence: [#171](https://github.com/Shannon-Bengtson/latris/issues/171).
- Test kinds and measures as foundations entries, and the sources below
  checked against the originals: [#172](https://github.com/Shannon-Bengtson/latris/issues/172).
- A path model's fit statistics as tests against data, once path models
  exist: [#47](https://github.com/Shannon-Bengtson/latris/issues/47).
- Running step tests where Latris is hosted: with a host's runner
  ([#397](https://github.com/Shannon-Bengtson/latris/issues/397)). A step
  test hands a step a grid from a NetCDF fixture file only
  ([#507](https://github.com/Shannon-Bengtson/latris/issues/507)), and shapes
  from a GeoJSON or GeoPackage one only: a registered grid or shapes dataset
  isn't handed to one.

## Sources

Written from memory; to be checked against the originals before any becomes
a foundations entry (#172).

- Eddy, Hollingworth, Caro, Tsevat, McDonald & Wong (2012). Model
  transparency and validation: ISPOR-SMDM Modeling Good Research Practices
  Task Force report 7. *Value in Health* 15(6).
- Grimm et al. (2014). Towards better modelling and decision support:
  documenting model development, testing, and analysis using TRACE.
  *Ecological Modelling* 280.
- Forrester & Senge (1980). Tests for building confidence in system
  dynamics models. *TIMS Studies in the Management Sciences* 14.
- Sterman (1984). Appropriate summary statistics for evaluating the
  historical fit of system dynamics models. *Dynamica* 10(2).
- Sterman (2000). *Business Dynamics*, chapter 21.
- Barlas (1996). Formal aspects of model validity and validation in system
  dynamics. *System Dynamics Review* 12(3).
- Steyerberg et al. (2010). Assessing the performance of prediction
  models: a framework for traditional and novel measures. *Epidemiology*
  21(1).
- Gneiting & Raftery (2007). Strictly proper scoring rules, prediction,
  and estimation. *Journal of the American Statistical Association* 102.
- Textor, van der Zander, Gilthorpe, Liśkiewicz & Ellison (2016). Robust
  causal inference using directed acyclic graphs: the R package 'dagitty'.
  *International Journal of Epidemiology* 45(6).
- Board of Governors of the Federal Reserve System & OCC (2011).
  Supervisory Guidance on Model Risk Management (SR 11-7).
