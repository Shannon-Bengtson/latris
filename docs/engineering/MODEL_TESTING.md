# Model testing: the Test stage

*Proposed 2026-12-03, agreed 2026-12-04. Step 1
([#148](https://github.com/Shannon-Bengtson/latris/issues/148)) and the
behaviour tests and three verification checks of step 2
([#149](https://github.com/Shannon-Bengtson/latris/issues/149)) are built: see
[Built so far](#built-so-far), which also says where the build differs from
the text below. The rest is not built; the order and the issues are under
"Order of work".*

A model in Latris can be shown to be well-formed, and its result can be shown
with its uncertainty. Neither says whether the model has been held against
anything outside itself: what a person expected it to do, data it was not
fitted to, a result someone else got, or what later happened. This proposal
adds that as a stage of its own, **Test**, between Analyse and Interpret.

## Why

What exists today, and where it stops:

- **The "Verification and validation" track only verifies.** Its commands
  are `check structure` (each model type's structure; it replaced the per-type `check`s), `check
  coherence | integrity`, the stage gates (`gate`), `contract check` and `completeness`.
  Each asks whether the model is well-formed and ready to run. The track's
  description also names "fit to data" and "refutation", and nothing in the
  track does either.
- **Fit to data is reported on the data fitted to.** `sd calibrate` reports
  RMSE and R² per series, `analyse estimate` and `toc impact` an R²,
  `markov fit-survival` AIC and BIC. All are computed on the rows the values
  came from. No command holds rows back, and no measure of discrimination or
  calibration (AUROC, Brier score, a reliability diagram) exists.
- **Expectations are not recorded as something the model must meet.** A
  person can run a scenario and look at it. Nothing records "if the contact
  rate doubles, the peak comes earlier, and is less than twice as high" and
  holds every later version of the model to it.
- **The prediction register is never scored.** `prediction add` records a
  statement and a horizon, later marked confirmed or refuted by hand. It is
  not tied to a model output.
- **Refutation tests are planned and unplaced**
  ([#54](https://github.com/Shannon-Bengtson/latris/issues/54)).

A track is the wrong home for this. A track holds what can happen at any
point; testing a model against the world is a phase with a before and an
after, and a reader of the report asks about it as one question: *how was
this model tested, and what happened?* Today the report has no place to
answer, so it cannot even say "it wasn't".

## Decisions taken

Settled with the founder while planning (2026-12-03):

| Question | Decision |
|---|---|
| Name and position | **Test**, after Analyse and before Interpret |
| What moves | Readiness and well-formedness stay a track, renamed **Checks**. Tests against expectations, data, other results and later outcomes are the stage. Sensitivity and uncertainty analysis stay in Analyse; tests read their results |
| Gating | The stage never blocks. The report always shows it, including "No tests recorded" |
| AI | An AI may propose and run tests. A person confirms them, and is asked what they expect before results are shown |
| Held-out data | Enforced: fitting never sees held-out rows, and every evaluation of them is counted |
| Thresholds | The person's. Latris ships none; a data test with no threshold defaults to "beats the naive baseline" and says so |
| The prediction register | Moves into the stage and gains optional scoring, under a name that isn't "prediction" (see [Tests against outcomes](#5-tests-against-outcomes)) |
| First build | Behaviour tests for every model type with a forward calculation |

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
person's judgment of the work. It is already the Review and challenge track
(challenges, review, sign-offs) and stays there; the report's testing
section points to it.

## A test

A **test** is a recorded expectation about the model, with a criterion that
either holds or doesn't, and the record of each time it was run.

```yaml
# tests/tests.yaml (path owned by repo/layout.py)
tests:
- id: test_01J…
  model_type: sd                  # a test between two types names both
  kind: direction                 # one of the kinds below
  statement: Raising the contact rate raises peak infections
  setup:                          # what to do to the model
    changes:
    - {target_id: node_…contact_rate, by: "+20%"}   # or `to:` a value or a state
    scenario: null                # or the ID of a saved scenario to start from
  observe: {target_id: node_…infected, metric: peak}
  criterion: {expect: increases}
  rationale: More contacts per day means faster spread.
  origin: human-direct            # the provenance fields everything authored carries
  source_id: null                 #   (PROVENANCE.md): origin, source_id, checked, rationale
  checked: null                   # who checked it and when; empty while it is only proposed
  author: {kind: human, name: …}
  retired: null                   # when retired: rationale, author, at
```

Sources, assumptions, open questions, decisions and challenges are not
fields of the test. They are provenance entries about it: see
[Provenance on a test](#provenance-on-a-test).

Each run of a test is recorded the way an analysis result is
(`operations/analysis_results.py`): the fingerprint of what it read, the
measured value, and the outcome. A test run is one of:

| Outcome | Meaning |
|---|---|
| **passed** | The criterion held |
| **failed** | It didn't |
| **inconclusive** | The test could not decide: the measure can't be computed (no events among the held-out rows, say), the rows are fewer than the minimum the person set, or the model failed to run |
| **not run** | Never run, or not since something it reads changed (stale, by fingerprint, as results are) |

Rules that make the record defensible:

- **A failure is never deleted.** A failing test is fixed (the model
  changes and the test passes), or **waived**: a person records why the
  failure is accepted, and the report shows the waiver beside the failure.
  A waiver is a decision in the decision log, targeting the test. An AI
  cannot waive.
- **A test with runs is retired, not removed.** It leaves the active list
  and stays in the record.
- **Changing a criterion is recorded as a change.** The report states, for
  each test, facts read from the history, not claims:
  - whether the criterion was committed before the test's first run;
  - whether any result for the output it observes had been recorded in the
    project before the criterion was committed;
  - whether the criterion was edited after a run, and the run before the
    edit.

  Latris cannot know what a person had seen. It can show the order things
  were written down, and it does.
- **Who set it, and who built the model.** Each test carries its author;
  the report says when the person who set a test also authored the values
  it tests.

Tests can be **written at any stage**: an expectation is best written
before the result exists. They are **run** in Test. The same holds for
scenarios, written in Formalise and run in Analyse.

### Provenance on a test

A test's criterion is a claim, as a link's reasoning is: someone asserts
that the model must behave a certain way, or that a threshold is good
enough. It gets the provenance everything else gets, by the one rule in
[PROVENANCE.md](PROVENANCE.md): a test is a target, so any of the seven
kinds of provenance entry can be about it.

| Entry | What it says about a test | Example |
|---|---|---|
| **Evidence** | Where the expectation or the bounds come from | The 1–50 per 100,000 range is from the national surveillance report; a person has checked the source supports it |
| **Assumption** | What the test takes for granted; where its verdict stops applying | The held-out sites are like the sites the model will be used for. Observation error is small beside the threshold |
| **Open question** | What the test left unsettled | Why does the model over-predict in winter? |
| **Decision** | An unforced choice in setting or reading the test | Split by site, not at random, because rows within a site are not independent. **A waiver is a decision** |
| **Exclusion** | A test deliberately not done, and why | No test against data: no observations exist for this catchment |
| **Challenge** | A reviewer disputes the test itself | This threshold is too lax to mean anything |
| **Sign-off** | A reviewer accepts the testing as a whole | By someone who did not build the model |

What this means for the design here:

- **No new kinds of entry.** A waiver is a decision about the test.
  Confirming an AI's test is checking it, the second rung of the one
  ladder (proposed, checked, signed off), as for anything else. `latris
  test waive` and `latris test confirm` are shorthands that write those.
- **Failures raise their own question.** A failed or inconclusive test
  opens a question about it, as a link whose sign changed under a written
  reason does today. Latris closes it when the test passes or is waived.
  So a failure reaches the interpretation's open questions by the path
  every other open question takes.
- **A test deliberately not done is on the record.** The report's list of
  what was not tested names an exclusion where there is one, with its
  reason.

Every method also has assumptions nobody chose. A holdout assumes the
held-out rows resemble future ones; AUROC says nothing about calibration.
Those belong to the test kind, in its foundations entry (as `sd calibrate`
states its own today), and the report prints them with the test. An
assumption entry holds what is particular to this model.

A test also **reads through** to what it touches: the report shows, beside
a test, the open questions and unchecked values on the factors it changes
and observes. A test that passes on an input nobody has checked has not
tested much. Nothing is copied.

Nothing here is required beyond the test's own `rationale`, and Latris never
asks for an entry that isn't there.

## The stage and its steps

| Stage | Step | Id | The model is held against |
|---|---|---|---|
| **Test** | Verification | `test.verification` | Its own specification: units, numerical settings, conservation |
| | Behaviour tests | `test.behaviour` | What a person says it must do, with no data |
| | Tests against data | `test.data` | Observations it was not fitted to |
| | Comparison tests | `test.comparison` | A result from somewhere else: a publication, another model, another version |
| | Tests against outcomes | `test.outcomes` | An outcome that has not happened yet |

### 1. Verification

Does the model compute what was specified? These need no criterion from a
person, so every model that can have them has them without being asked.

| Kind | What it checks | Model types |
|---|---|---|
| `units` | Every equation is dimensionally consistent | System dynamics, equation model |
| `step-size` | Halving the time step leaves the result within a tolerance | System dynamics |
| `convergence` | A sampled result is stable across seeds and at twice the sample size | Every Monte Carlo and probabilistic analysis |
| `conservation` | Quantities that must be conserved are: cohort proportions sum to one, a stock declared non-negative stays so, a probability table's rows sum to one, an event tree's sequences sum to one | Markov, system dynamics, Bayesian network, event tree |
| `reproduces` | Re-running a recorded result from the recorded inputs gives the recorded numbers | Every type with recorded results |

Dimensional consistency is computed today inside `check structure --type sd` and `check structure --type equation_model`,
where a mismatch stops the model running. That stays: it is one
computation with two readers. The check refuses the run; the stage reports
"units: consistent across 14 equations" as a test the model passed.

### 2. Behaviour tests

The first build. A behaviour test changes inputs and holds an output to a
stated expectation. For every model type with a forward calculation this is
one mechanism, built on the predictor each already has
(`operations/predictors/`, [PREDICT.md](PREDICT.md)): set inputs, read
outputs, compare. Ten types have one today: equation model, system
dynamics, Bayesian network, fault tree, bow-tie, event tree, decision tree,
Markov, MCDA and fuzzy cognitive map.

| Kind | Criterion | Example |
|---|---|---|
| `direction` | Changing an input moves an output up, down, or not at all | Raising the discount rate lowers lifetime cost |
| `monotonic` | Across a stated range of an input, the output only rises (or only falls) | Flood depth rises with flow across 10–500 m³/s |
| `magnitude` | The output lies within stated bounds, with where the bounds come from | Annual incidence is between 1 and 50 per 100,000 |
| `response-size` | The output changes by no more (or no less) than a stated factor when an input changes by a stated amount | Doubling demand less than doubles waiting time |
| `extreme-condition` | With inputs at a limit, the output takes a known value | No susceptible people, no new infections |
| `limiting-case` | Under stated conditions the model reduces to a known result | With no competition term, growth is exponential at rate *r* |
| `ordering` | One output, option or scenario ranks above another | The do-nothing option never has the lowest cost |
| `choice` | The option the model chooses is the one named | The appraisal still prefers the northern site |

What each kind means for types whose output is not one number:

- **Bayesian network.** The change is evidence or an intervention on a
  node; the observed measure is a state's posterior probability.
- **Decision tree, Markov, MCDA.** `ordering` is the natural test: which
  option is preferred, and whether a change in an input may or may not
  reverse it.
- **Fault tree, bow-tie, event tree.** A coherent tree is monotone by
  construction, so `direction` says little. `magnitude` (is the top-event
  frequency within the range operating experience gives?) and
  `extreme-condition` (a perfect barrier) are the useful ones.
- **Types with no forward calculation** (causal loop diagram, causal DAG,
  theory of change, competing hypotheses, argument map). A causal loop
  diagram gets `direction` from the sign that `analyse propagate` already
  computes. The others have no behaviour to test. Their stage shows the
  comparison tests and tests against outcomes they do have and says plainly that the
  type has no behaviour tests.

A `monotonic` test and a one-at-a-time sweep (`analyse sensitivity`: an
equation model's sweep, SD's tornado) are the same computation. The sweep reports the curve; the
test holds it to an expectation and records whether it held.

### 3. Tests against data

A data test compares the model's outputs with observations and reports a
measure. Three parts: the split, the measure, the criterion.

**The split** says which rows the model may learn from.

| Design | Rows held out | Use |
|---|---|---|
| `holdout` | A fraction (20% by default), sampled with a recorded seed, stratified on request | The default with enough rows |
| `k-fold` | Each of *k* parts in turn | Fewer rows |
| `leave-one-out` | Each row in turn (jackknife) | Very few rows; also shows which single observation moves the fit most |
| `temporal` | Everything after a stated time | Time series: fit on the past, test on the future |
| `grouped` | Whole groups (sites, patients) | Rows that are not independent within a group |
| `none` | Nothing: the model's values did not come from this dataset | An elicited model checked against data it never saw |

**Held-out rows are enforced, not trusted**:

- A test owns its split: the dataset version (content hash, already
  recorded by `data`), the seed and a hash of the held-out rows.
- Fitting for the test (`sd calibrate`, `bn learn`, `markov fit-survival`,
  the estimators) runs inside it and receives the training rows only.
- Fitting *outside* the test that reads the same dataset version, and
  writes values the test's output depends on, marks the test
  **contaminated**. The report says so; the outcome stands but is no longer
  reported as out-of-sample.
- Every evaluation of the held-out rows is counted. The report shows the
  count and whether any value changed between evaluations. One evaluation
  is a test; twenty with tuning in between is a fit.

**The measure** depends on what the output is.

| Output | Measures |
|---|---|
| A quantity | RMSE, mean absolute error, bias (mean error), out-of-sample R². For a time series also Theil's inequality statistics, which split the error into bias, unequal variation and unequal covariation (Sterman 1984): a model can miss by a constant offset or by getting the dynamics wrong, and one number hides which |
| A probability of an event | Discrimination: AUROC. Overall accuracy: Brier score, log loss. Calibration: the reliability diagram (predicted against observed frequency, by bin), with calibration slope and intercept. At a stated decision threshold: sensitivity, specificity and the confusion matrix |
| A probability over several states | Log loss, multi-class Brier score, per-state reliability |
| Time to an event | Concordance (C-index), Brier score over time, observed against predicted survival at stated times |
| An interval or distribution | **Coverage**: the share of held-out observations inside the model's 50% and 90% intervals. Also the probability integral transform histogram and CRPS (Gneiting & Raftery 2007) |

Coverage is where this stage meets uncertainty analysis. Monte Carlo says
how wide the result's interval is. Coverage tests whether that interval is
right: if a 90% interval contains 60% of what was later observed, the
ranges are too narrow, whatever the point estimate does.

Every measure is reported with:

- **the same measure for a naive baseline**: the training mean for a
  quantity, the last value for a time series, the observed frequency for an
  event, the Kaplan-Meier curve for survival. An RMSE of 12 means nothing
  alone; "12, against 31 for predicting the mean" does;
- **how sure the measure is**: the spread across folds, or a bootstrap
  interval;
- **how many rows and events** it rests on, always. Latris sets no minimum:
  how few is too few depends on the field and the decision, so, like a
  threshold, it is the person's to set. A criterion may state one ("at
  least 30 events"), and below it the outcome is `inconclusive`, not a
  pass. With none stated, the measure is reported with its counts and its
  interval, and a measure that can't be computed at all is `inconclusive`.

**The criterion** is the person's: a threshold on a measure, with a
rationale ("RMSE under 5 mg/L: the regulator's reporting precision").
Latris ships no thresholds; conventional cut-offs differ by field and
Latris would be endorsing them. A data test recorded with no threshold
takes the default criterion, *better than the naive baseline*, and the
report states that the default was used.

Two families of data test belong to causal DAGs and need no split:

- **Implied independences.** A DAG implies that some pairs of variables are
  independent given others (`analyse d-sep` already derives them). Each can
  be tested against a dataset, as DAGitty does (Textor et al. 2016). A
  clear violation says the structure is wrong, before any effect is
  estimated.
- **Refutations**
  ([#54](https://github.com/Shannon-Bengtson/latris/issues/54)): a placebo
  treatment, a random common cause, a subset of the data, a negative
  control outcome. Each has a built-in expectation (the estimate vanishes,
  or does not move).

### 4. Comparison tests

The model's result against a result from somewhere else, within a stated
tolerance:

- **A published value**, with its citation: the model reproduces the
  outbreak size the source reports.
- **Another model of the same thing**: a version, an alternative
  (`version compare` already computes the difference), or another tool's
  output brought in as a dataset.
- **Another model type in the same project.** Every type in a project is
  drawn from one model map, so two of them can be held to agree: the
  Bayesian network and the system dynamics model both say that more
  staffing lowers waiting time; the decision tree and the Markov model
  prefer the same option. The test names both types, the output of each,
  and what must agree (direction, ranking, or a value within a tolerance).
  A disagreement fails the test and points at a difference in structure or
  values worth finding. This is a test of structural uncertainty that a
  single model type cannot give.
- **A library model's own checks.** A project started with `init --from`
  comes with the results the original must reproduce
  ([REPLICATIONS.md](REPLICATIONS.md)). Those become its first comparison
  tests, so the project keeps reproducing its source as it is changed, or
  shows where it stopped.

### 5. Tests against outcomes

A claim about the world, written down before the outcome is known, and
checked when it arrives. This is the register behind `prediction add`,
moved from the Evidence track.

"Prediction" means three things in Latris today, and after this change it
means one:

| Today | What it is | After |
|---|---|---|
| `latris predict` (Use › Prediction) | The model computing outputs for given inputs | Unchanged. The only thing called prediction |
| `project set predictions` (Frame) | Free text: what the person expects the answer to be | Unchanged; the framing checkpoint offers to turn it into a behaviour test |
| `prediction add` (Evidence track) | A claim about the world to check later | **Test › Tests against outcomes** |

The model *making* a prediction is Use. A claim being *checked against what
happened* is Test.

The entry keeps its statement, horizon and hand-marked resolution, and
gains optional fields: the model output it is about, the value, interval or
probability claimed, the date it is due, and the observed value. With
those, a resolved entry is scored (inside the interval or not; a Brier
score across resolved probability claims) and the report lists entries past
their due date with no outcome recorded. `prediction add` stays as an
alias; `provenance/predictions.yaml` keeps its name and shape, so existing
projects need no migration.

The step name avoids "forecast", which has a specific meaning in some
fields, and reads like its neighbour, Tests against data: the difference is
only that the outcome has not arrived yet.

## What moves

| Today | After | Why |
|---|---|---|
| Track "Verification and validation" (`validation`) | Track **Checks** (`checks`): "Whether the model is well-formed and ready to run" | It never held validation. Place ids are declared in code, not stored in projects; an app reading an older latris treats `validation` as `checks` |
| `check structure`, `check coherence`, `check integrity`, the gates (`gate`), `contract check`, `completeness`, `finding check-stale` | Stay in Checks | Needed at every stage, while building |
| Dimensional consistency inside `check structure --type sd`, `check structure --type equation_model` | Still refuses a run there; also reported as a Verification test | One computation, two readers |
| In-sample fit statistics (`sd-calibration` RMSE and R², `dag-estimate` and `toc-impact` R², `markov-survival` AIC and BIC) | Stay on their results; also listed in the report's testing section under "Fit to the data used for fitting", never counted as a test passed | They are true and useful, and they are not tests |
| `prediction add` (Evidence track) | Test › Tests against outcomes | A test whose data has not arrived |
| Refutation tests (#54), a path model's fit statistics ([#47](https://github.com/Shannon-Bengtson/latris/issues/47)) | Test › Tests against data | Were assigned to the track |
| Sensitivity and uncertainty analysis | Stay in Analyse | They describe the result. Tests read them (`monotonic`, coverage) |
| `toc test` (process tracing) | Stays in Formalise › Values | It records a test of a *hypothesis* against evidence, which is the content of that model type, not a test of the model. Help says so, since the word is shared |
| `replicate check` | Stays in Project | It tests Latris, not a person's model |

### Placement rules

The rules in WORKFLOW_STRUCTURE.md change in three places.

*Track or stage*, test 5 becomes: "A check that the model is well-formed or
ready to run → Checks."

*Which stage* gains a test before "computes a result from the model → Analyse":

> It holds the model against a criterion and records whether the criterion
> held → Test.

*Which Test step*, first that holds:

1. The criterion is an outcome not yet observed → Tests against outcomes.
2. It reads a dataset → Tests against data.
3. The criterion is a result from another source or model → Comparison
   tests.
4. The criterion is a person's stated expectation → Behaviour tests.
5. Otherwise (the criterion follows from the model's own specification) →
   Verification.

## What every surface shows

Nothing is refused for want of a test, and nothing is quiet about it.

- **Report.** A **Model testing** section, always present, after the
  results and before the interpretation:
  1. the summary line (counts by outcome; "No tests recorded" when so);
  2. one table per step: test, criterion, who set it and when relative to
     the result, outcome, measured value against baseline, the model
     version it ran at;
  3. failures and waivers in full, with the waiver's author and reason;
  4. **what was not tested**: outputs named in the question, the outcome or
     the contract with no test; steps with no test, and whether the model
     type could have had one; held-out data that was contaminated or
     evaluated repeatedly;
  5. the **tested range**: for each input, the range over which behaviour
     and data tests exercised it;
  6. fit to the data used for fitting, labelled as that;
  7. a pointer to the review record (challenges, sign-offs).
- **Findings and interpretation.** A claim drawn from a result whose output
  has a failed, unwaived test carries that fact, and it reaches the
  interpretation's limits and open questions the way an unreviewed
  influential value does today (`operations/result_claims.py`).
- **Use.** `predict` output gains a `testing` block: the counts, any failed
  test on a requested output, and a warning when an input is outside the
  tested range. It already warns outside the valid range; this is the same
  idea with evidence behind it. The contract records the test state at the
  version it pins.
- **Sign-off.** A sign-off is not blocked. It records the test state it
  was given under, so "signed off with one failing test, waived by …" is
  on the record.
- **Share links.** A link carries the tests. Behaviour, verification and
  comparison tests re-run where it opens. Data tests travel as the
  sender's, with the dataset's name and hash, as data-dependent results do
  ([SHARE_LINK.md](SHARE_LINK.md)).
- **Build spec.** `tests` is a block of the spec, so a model built by
  `latris build` or a chat tool arrives with its tests.

## AI and tests

An expectation written after seeing the result proves little, and an agent
building a model sees everything. So:

- An AI may **propose** tests; they are recorded as AI-proposed and
  unconfirmed (origin `ai-proposed`, not checked). It may **run** any test. It may not waive a failure, and
  editing the criterion of a confirmed test returns it to unconfirmed.
- A person **confirms** a proposed test (`latris test confirm`). The report
  keeps three groups apart: set or confirmed by a person before the first
  run; confirmed after; never confirmed.
- **Checkpoints** (`operations/checkpoints.py`) ask at the right moment:
  - `framing` already asks what the person expects the answer to be. It
    offers to record the reply as a `magnitude` or `direction` test.
  - `values`, which closes Formalise, gains expectation questions built
    from the model ("if *staffing* falls by a fifth, should *waiting time*
    rise by more or less than a fifth?"), asked before any result is shown.
    Each answer becomes a test set by a person.
  - A new checkpoint, `testing`, closes Test: it shows what failed and asks
    whether to fix or waive, and asks the person to confirm or reject the
    tests the AI proposed.
  - `surprise` stays where it is, closing Analyse.

## For a scientist, and for an auditor

A scientist asks whether the model is right enough for the question. An
auditor asks whether the testing can be shown to have been done properly.
The second is where Latris has something most tools lack, because every
change is a commit by a named person.

| An auditor asks | The record shows |
|---|---|
| Was the test plan set before the results? | For each test, the order in which criterion, results and runs were committed |
| Were thresholds moved after the fact? | Every criterion edit, and the run before it |
| Was the test data really unseen? | The split's seed and row hash, what was fitted on which rows, contamination, the evaluation count |
| Which model and data was this run on? | The model fingerprint and dataset content hash on every run |
| Can it be repeated? | Seeds and inputs are recorded; `reproduces` re-runs them |
| What failed, and who accepted it? | Failures are kept; a waiver names a person and a reason |
| Who tested, and were they independent of the builder? | The author of each test and of the values it tests |
| What was not tested, and over what range does the testing hold? | The report's untested outputs and tested range |
| Is it still true? | Staleness by fingerprint; tests against outcomes past due; tests re-run on change |

This lines up with the three parts of model validation in model-risk
guidance such as SR 11-7 (conceptual soundness, outcomes analysis, ongoing
monitoring): review and behaviour tests, tests against data, and
tests against outcomes with re-runs.

## Commands

A sketch; names follow the existing groups.

```bash
latris test add direction --change "contact rate" +20% --observe "infected:peak" --expect increases --rationale "..."
latris test add data --dataset cases --observe infected --split holdout:0.2 --fit "contact rate" --measure rmse [--threshold 50 --rationale "..."]
latris test list | show <id>
latris test run [<id> ...] [--all] [--stale]
latris test confirm <id>                      # a person confirms an AI-proposed test
latris test waive <id> --rationale "..."            # a person accepts a failure
latris test retire <id> --rationale "..."
latris test outcome <id> --observed 41.2      # the outcome of a test against outcomes arrives (alias: prediction resolve)
```

Routes mirror them under `/api/tests`: each command and its route are built
from one operation spec (`operations/specs/test.py`), so a route takes the
command's options as its fields (`observe`, `change`, `set_to`, `dataset`,
`with_type` …) and answers the same JSON as `--json`. Chat tools get one tool
for the stage, as each other stage has.

## What changes in the code

- **Registry** (`schema/workflow.py`): the `test` stage with five steps
  between `analyse` and `interpret`; the track renamed. Every surface that
  reads the registry (capabilities, `/api/workflow`, report grouping, help
  places, the CLI index) follows without its own change.
- **Schema**: `ModelTest`, its criterion and split models, and a test run
  recorded through the existing result machinery (a `ResultKind` per test
  kind with a `test.*` step, so fingerprints, staleness, payloads and
  report hooks are reused). `Prediction` gains its optional fields.
- **Targets**: a test is registered as a target kind (PROVENANCE.md), so
  the resolver, the removal rule, the semantic diff, the share link and
  the build spec carry entries about a test with no code of their own.
- **Operations**: `operations/model_tests.py` for the register and its
  rules; test kinds as plugins beside the formalisms, each declaring which
  model types it applies to through fields on `Formalism`, never by
  branching on a type's name.
- **Guards**: `test_workflow_declarations.py` pins the new places; the
  places guard and the worked example cover the new commands.
- **Readiness and checkpoints**: both read stages from the registry; the
  transitions gain `analyse → test → interpret`, and `CLOSES` gains
  `testing`.
- **Foundations**: each measure and test family is a registry entry with
  its citation and stated limits, so it appears in the report's Methods
  section.
- **Help**: a topic for the stage, the workflow overview's eight stages,
  each model type's topic listing the tests it has.
- **Existing projects** need no migration: no tests file means no tests,
  and the report says so.

## Order of work

After PROVENANCE.md's step 2 (one block and one ladder), since a test
carries both.

1. **The stage and the register** ([#148](https://github.com/Shannon-Bengtson/latris/issues/148); built).
   The registry change, the `ModelTest` schema and register, the report
   section (which starts by saying "No tests recorded" for every existing
   model), and the track rename. Two behaviour kinds came with it.
2. **Behaviour and verification tests** ([#149](https://github.com/Shannon-Bengtson/latris/issues/149); behaviour and
   three verification checks built).
   The remaining behaviour kinds, editing a test, the build-spec block, and
   the checkpoint questions; then verification tests: units
   surfaced, step size, convergence, conservation, reproduces.
3. **The rest** ([#150](https://github.com/Shannon-Bengtson/latris/issues/150),
   split when it is next up). Comparison tests: against a published
   value, between two model types of one project, and a library model's
   checks carried into its project. Tests against data: splits with
   enforcement, the measures for quantities and time series (system
   dynamics calibration first), then probabilities (Bayesian networks),
   then survival. Coverage of intervals, tying Monte Carlo ranges to
   held-out data. Tests against outcomes: the register moved and scored.
   A DAG's implied independences, and refutations (#54).

## Built so far

**Step 1, the stage and the register** (#148; on its branch until merged):

- The registry has the `test` stage and its five steps, and the track is
  `checks`. `prediction add` and its route sit at `test.outcomes`. The
  readiness transitions are `analyse → test` and `test → interpret`; the
  second never blocks, and is yellow with no tests, with an unaccepted
  failure, or with tests not run on the model as it is.
- `ModelTest`, its `Setup`, `Observation`, `Criterion` and `Retirement`,
  and `ModelTestRun` (`schema/model_tests.py`). The register is
  `tests/tests.yaml`; runs are appended to `tests/runs.jsonl`.
- `operations/model_tests.py` keeps the register and its rules;
  `operations/test_kinds/` holds the kinds as plugins. Two behaviour kinds
  are built, because a register with nothing to run can't be tried:
  `direction` and `magnitude`, on the predictors, for the ten model types
  that have one. They need no contract: a test names the model's own inputs
  and outputs.
- `latris test kinds | implied | add | add-implied | list | show | run | confirm |
  waive | retire | remove`, and `/api/tests` mirroring them.
- A test is a target (`schema/targets.py`), with the attributes
  `statement`, `criterion` and `failure`: every kind of entry goes on one,
  its block shows them, and the report puts the block beside the tests.
- A failed or inconclusive run opens a `computed` question about the test
  (`concerns: test_outcome`), answered by Latris when the test passes or
  the failure is waived. A waiver is a decision about the test's `failure`.
- The report's **Model testing** section, in every pack that has results:
  the summary line, a table per step, failures and what was done about
  them, the steps with no test, retired tests (audit packs), and the
  pointer to the review record. The prediction register follows it as
  "Tests against outcomes".

Where the build differs from the design above, and why:

- **A run is its own record, not an analysis result.** The design said a
  test run would be recorded through the result machinery, as a
  `ResultKind` per test kind. A result kind is bound to Analyse: it needs a
  build-spec analysis, a chat tool and a place in the report's Results, and
  a test has none of these. A run reuses what mattered: the model
  fingerprint (`analysis_results.fingerprint`), so a run is out of date by
  the same rule a result is. It also records a hash of what the test asked,
  so a run made before a criterion changed doesn't count for the test as it
  is now.
- **A waiver covers the failure it was made about.** It holds while the
  test and the model are as they were when the failure was accepted. If the
  model changes and the test fails again, that is a new failure and nobody
  has accepted it.
- **Commands.** `--change "factor=+20%"`, `--set "factor=value"` and `--do
  "factor=state"` in place of `--change "factor" +20%`; `--observe factor
  --metric peak` in place of `--observe "factor:peak"` (a label can contain
  a colon). `test remove` exists for a test that has never run.
- **Confirming and waiving by an agent** follow the rule everything else
  follows: refused, unless the person looked themselves and asked the agent
  to record it (`--confirmed-by-person`).

**Step 2, behaviour tests** (#149; on its branch until merged):

- The other five behaviour kinds: `monotonic` (`setup.sweep`: one input
  across a range, read at 11 points by default), `response-size`
  (`criterion.min`/`max` bound the factor the output changes by),
  `extreme-condition` and `limiting-case` (`criterion.equals`, with
  `tolerance` as an amount or a share), and `ordering` (`criterion.rank`
  and `than`: another output, in the same units).
- `latris test edit` and `PATCH /api/tests/{test}`: the statement, the
  rationale, the criterion. A changed criterion is a different test: its
  earlier runs stop counting, the record and the report say it was edited
  after a run, a person's confirmation lapses, and a change made by an AI
  agent makes the test AI-proposed. What a test changes and reads is not
  edited.
- A build spec's `tests` block, written by `export spec` and a share link,
  with each test's origin and check. A build records the tests and runs
  them on the model it built; runs are never carried. A test the copy
  can't hold is noted and the rest is built.
- Checkpoints: a sixth, `testing`, closes the stage (each failure nobody
  has accepted, and the tests an AI wrote that nobody has confirmed; it
  opens again for one the person hasn't seen). `values` asks what the
  model must do if it is right, while the model has no test. `framing`
  tells the agent that what the person expects can be a test once the
  model runs.

Where step 2 differs from the design above:

- `extreme-condition` and `limiting-case` run the same way (inputs set, an
  output held to a value). They differ in what the person is claiming, and
  the report keeps the kind.
- `ordering` ranks two numeric outputs. "The preferred option is X" (a
  decision tree's or an MCDA's choice) is not a test yet.
- The `values` question is built from the model's outcome, not from a
  chosen input and output: picking the pair means loading and running the
  model at every checkpoint read.
- An entry about a test is not carried in a build spec (entries about
  anything but a factor or a link aren't yet).

**Step 2, verification** (#149; on its branch until merged):

- Three kinds, each a check Latris makes itself: `units` (system
  dynamics, equation model), `conservation` (a Bayesian network's table
  rows and a Markov model's starting cohort and transition probabilities
  sum to one; a system dynamics stock declared non-negative stays so) and
  `step-size` (system dynamics: halving the time step moves no stock's
  final value by more than 1% of its largest value).
- A model type declares its checks (`Formalism.verification`): either the
  gap types of its own structure check that the test reads (one
  computation, two readers), or a function that runs the model.
- Nobody writes one. `latris test run` (with no test named) adds the ones
  this model can have, recorded as `computed` and shown as set by Latris;
  one that was retired is not added again. A check that would hold
  nothing in this model is not added (no stock declared non-negative; the
  adaptive method, which chooses its own step).
- A check that finds nothing wrong in a model its own structure check
  calls incomplete is inconclusive, not passed: what is missing has not
  been checked.
- A copy built from a spec runs these with the tests the spec brought.

**Step 3, comparison against a published value** (#150; on its branch
until merged):

- `published-value` (`test_kinds/comparison.py`, step `test.comparison`):
  an output is within a stated tolerance of a value a source reports. It
  takes `equals` and `tolerance`, both required, and changes are optional
  (the base case is the usual reading). The run says both numbers whether
  it held or not.
- The source is a reference in the project's library, named when the test
  is added (`add_test(source=…)`, `--source`, the route's and the spec's
  `source`). It is recorded as evidence on the test's `criterion` in the
  commit that adds the test, so the citation is shown, checked against the
  source and carried by the one rule for provenance; the test stores no
  citation of its own. A kind that `cites` needs one; any kind may have
  one.
- A build spec carries the source by its key, and the copy cites it again.

**Step 3, agreement between two model types** (#150; on its branch until
merged):

- `agreement` (`test_kinds/comparison.py`): the test has a second side,
  `ModelTest.other` (`Counterpart`: the other model type, its own changes
  and the output read there). Two model types rarely share inputs (a
  simulation's rate, a network's state), so each side states its changes
  in its own terms.
- With a change on each side and no tolerance, the two outputs must move
  the same way. With a tolerance they must take the same value, which
  needs the same units (a probability and a dimensionless quantity
  compare); a tolerance given as a share is of the larger of the two.
- The run records the fingerprint of both model types, so a change to
  either makes the test read as not run.
- Where this differs from the design: agreement on a ranking (two types
  preferring the same option) is not built; and a test of two types is
  not carried in a build spec, which holds one model type.

**Step 3, a library model's checks** (#150; on its branch until merged):

- `library-check` (`test_kinds/library.py`, step `test.comparison`): a
  project started from a library model (`init --from`, `/api/library`)
  gets each of the model's checks as a test, added and run when the model
  is loaded (`library._keep_checks`, `model_tests.add_library_checks`).
  Nobody writes one (`Kind.comes_with`); they are recorded as `imported`
  and the report says the library set them.
- The test's `library` (`LibraryCheck`) names the model, the check, and
  the analysis whose recorded result the check reads
  (`analysis_results.analysis_identity`), or none when the check reads
  the model's structure. The expected value and tolerance stay in the
  library and are read from it at each run.
- A test never runs an analysis. The run reads the latest recorded result
  of that analysis; when the model has changed since it was recorded, the
  run is inconclusive and says which result to bring up to date.
- Its criterion can't be edited; a project that departs from its source
  on purpose retires the test with its reason.

Where it differs from the design: a project loaded before this has no such
tests, and nothing adds them afterwards. If a later Latris corrects a
check's expected value, the test holds the project to the corrected value
with no record of the change on the test (`replicate changed` reports what
the library says differently). The citation is the check's own words (the
page or table) as the test's rationale, not evidence on its criterion. It
is not carried in a build spec.

**Step 3, tests against outcomes scored** (#150; on its branch until
merged):

- A `Prediction` keeps its statement, horizon and resolution, and gains
  optional fields: `observe` (the model output it concerns, as on a test),
  `value`, `low` and `high` with `units`, `probability`, `due`,
  and once resolved `observed`, `resolved_at`, `resolved_by`. The file and
  its shape for existing entries are unchanged.
- `operations/outcomes.py` records an outcome and scores the register.
  Against a claimed interval the observed value decides the resolution; a
  claimed value alone reports how far off it was and is resolved by hand,
  because Latris sets no tolerance; a probability claim is confirmed when
  the statement came true, and the resolved ones give a Brier score. A
  superseded claim needs its reason and is not scored.
- `latris prediction add` (the new options), `list` and `resolve`;
  `GET /api/provenance/predictions` and
  `POST /api/provenance/predictions/{prediction}/resolve` (built from
  the operations' specs, `operations/specs/prediction.py`, with the
  command's fields: `observe`, `cell`, `metric` and `state` flat, and
  `confirmed`, `refuted` or `superseded`).
- The report's "Tests against outcomes" has the register in a line with
  the Brier score, each claim with what it says and what happened, and
  marks a claim past its due date with no outcome recorded.

Where this differs from the design: an AI agent may write a claim down and
record an outcome (an outcome is a fact reported, not a judgement like a
waiver), and each is named as the agent's; a recorded outcome can be
replaced only by saying so (`--again`), and the history keeps the earlier
one. A claim about an output stores the output, not the model's value for
it at the time: comparing the claim with what the model said then is not
built.

**Step 3, tests against data: the first kind** (#150; on its branch until
merged):

- `held-out-fit` (`test_kinds/data.py`, step `test.data`): one output
  against one column of a dataset over time. A model type can have it by
  declaring `Formalism.data_tester`, a module with `observations`, `check`
  and `evaluate`; system dynamics is the first
  (`operations/sd_data_test.py`).
- The test's `data` (`DataSetup`) is its split: the dataset's ID and
  content hash, the time and value columns, the design (`none` or
  `temporal`), what is fitted on the training rows, and a hash of the
  held-out rows. A run on rows that no longer hash the same is
  inconclusive.
- Fitting happens inside the test: `sd_calibration.calibrate(until=…)`
  sees the rows up to the split and writes nothing.
- Measures: RMSE, mean absolute error, bias, R² (out of sample, counted
  from the training mean, when there is a split), and Theil's split of the
  squared error. Each run reports the chosen measure beside the same
  measure for the naive forecast (the last training value; the observed
  mean with no split), with the number of rows.
- The criterion is a threshold the person sets (`max`, or `min` for R²).
  With none, the default is "better than the naive forecast", and the
  outcome says the default was used.
- Values the model holds that were fitted to the same dataset outside the
  test, and are not refitted inside it, are named in the outcome as not
  out of sample. Each run after the first says how many times the rows
  have been evaluated.

Where it differs from the design, and what of the section is not built:
a kind's assumptions in its foundations entry, and whether a value changed
between evaluations (the count is shown, the comparison is not).
Contamination is read from what the model holds now (values recorded as
data-derived that a recorded analysis of this dataset fitted), not from a
watch on later fitting. A test against data is not carried in a build
spec.

**Step 3, the rest of tests against data** (#150; on its branch until
merged):

- **Splits.** `--split holdout` (a share of rows, 20% unless
  `--fraction` says, sampled with `--seed`), `k-fold` (`--folds`, 5),
  `leave-one-out` and `grouped` (`--group-by <column>`: each group in
  turn). The seed is recorded on the test (1 when not given), so the rows
  are the same every run. A split that holds rows out in turn fits once
  per turn on the other rows and takes the measure over every held-out row
  together; leave-one-out also names the row the model misses by most.
  The naive forecast is the mean of the training rows (the last training
  value for a split by time).
- **An interval on the measure**: 95%, from the held-out rows resampled
  1,000 times with the split's seed, when there are at least five. It is
  reported and does not decide the test.
- **A minimum number of rows**: `--min-rows` is part of the criterion;
  with fewer held-out rows the run is inconclusive.
- **Contamination** is recorded on the run (`contaminated`), beside the
  outcome, which stands. The report lists contaminated tests under what
  was not tested.
- **Probabilities** (`operations/bn_data_test.py`): a Bayesian network is
  tested against a dataset of cases, a column per factor. For each
  held-out row the network is given every other factor's value and asked
  for the factor under test; the measures are log loss (the default), the
  Brier score over every state, and accuracy. The naive forecast is how
  often each state was seen in the training rows. `--fit <factor>` learns
  that factor's table on the training rows (as `bn learn` does by
  default). Rows are cases, so a split by time is refused. AUROC, the
  reliability diagram and calibration slope are not built.
- **Coverage** (`--measure coverage --min <share>`): for system dynamics,
  the share of held-out observations inside the model's 90% interval, with
  the 50% interval's share beside it. The intervals come from the model's
  uncertain values sampled 200 times. It needs a threshold: there is no
  naive forecast to beat. PIT histograms and CRPS are not built.
- **Time to an event** (`operations/markov_data_test.py`): a Markov
  strategy's share still in a state is held to the Kaplan–Meier curve of a
  dataset's rows (`--time`, `--column` the event column, `--where
  arm=drug` for one arm), by the gap between the curves at each event time
  the run reaches. The model is tested as it stands: fitting a survival
  curve inside the test is not built, so a split is refused. Concordance
  and the Brier score over time are not built (the model has one curve per
  strategy, not one per person).
- **A measure of dependence that isn't linear**: `implied-independence`
  takes `--dependence rank` (Spearman's partial correlation). It sees a
  dependence that only rises or only falls and can miss one that rises and
  then falls.
- **Every implied independence at once**: `latris test add-implied
  --dataset D --max X` (`POST /api/tests/implied`) writes a test for each
  implied independence that has none, in one commit, and lists the ones
  the dataset has no column for.
- **Refutations** (#54; `operations/test_kinds/refutation.py`): the
  `refutation` kind estimates an effect again under a placebo treatment
  (the treatment column shuffled), a negative-control outcome, a random
  common cause or a subset of rows (80% unless `--share` says), seeded.
  The first two must make the estimate vanish (`--max` on its size), the
  last two must not move it (`--tolerance`). With no threshold the
  original estimate's 95% interval decides, and the outcome says so. It
  uses the estimator the DAG already has; no new dependency.

**What test results feed** (#149, #150; `operations/test_state.py`; on
its branch until merged):

- **The report**: "What was not tested" names the outcome and the
  contract's outputs that no test reads, tests whose held-out rows were
  contaminated or evaluated more than once; a "Tested range" table gives,
  for each input a test changed, the range tests of the current model
  exercised (changes, sweep ends, scenario starts); "Fit to the data used
  for fitting" lists recorded fits with their statistic, labelled as that.
- **`predict`** returns a `testing` block: the summary line, counts by
  state, failed tests nobody has accepted on a returned output, and a
  warning for a given input outside the tested range. An input no test
  changed gets no warning. The contract's description carries the summary
  and counts; the stored contract file does not record the test state.
- **A sign-off** records how the tests stood when it was given
  (`Signoff.tests`), shown with it and carried in a build spec. It is
  never blocked.
- **A finding** about the output of a failed, unwaived test says so
  (report, `finding show`, `failed_tests` on the routes), and the failure
  reaches the interpretation's limits and open questions per model type,
  not per claim line.
- **A claim about an output** keeps what the model said for that output
  when the claim was written (`Prediction.model_said`; none when the
  model can't be read), shown beside the claim.

**Step 3, a causal DAG's implied independences** (#150; on its branch
until merged):

- `implied-independence` (`test_kinds/independence.py`, step `test.data`):
  two factors the structure implies are independent given others, held
  against a dataset. A model type can have it by declaring
  `Formalism.implies_independences`; the causal DAG does.
- The test's `independence` (`Independence`) is the claim: the dataset's
  ID and content hash, the other factor, the factors held fixed, and the
  column that holds each. The kind is `structural`: it reads the model's
  structure, so its test names factors, not an output of a run.
- A test is refused unless the structure implies the independence
  (d-separation, as `analyse d-sep` computes it). If the structure later
  stops implying it, or the dataset changes, the run is inconclusive.
- The measure is the partial correlation of the two columns given the
  others (each column's straight-line dependence on them taken out),
  reported with a 95% interval (Fisher's z) and the number of rows; rows
  with a missing value are left out and counted. A two-valued column is
  read as 0 and 1.
- The criterion is the person's: how large a partial correlation still
  counts as none (`max`, between 0 and 1). There is no default; a test
  with no threshold is refused.

Where it differs from the design, and what is not built: the design names
no measure; the default is linear, so it can miss a dependence that is not
a straight line (the outcome says so; `--dependence rank` sees any that
only rises or falls); a column with more than two
categories is refused. The outcome is decided by the point estimate
against the threshold; the interval is reported beside it and does not
decide. `latris test implied` (`GET /api/tests/implied`) lists the
independences a DAG implies (the local Markov property: each factor against
every earlier one that isn't a direct cause, given its direct causes) and
which have a test. It is not carried in a build spec.

**Step 2, what was left** (#149; on its branch until merged):

- **`reproduces`** (`test_kinds/verification.py`): each current result of
  the model type that was computed in this project is run again from its
  recorded definition and compared with what was recorded, numbers to nine
  significant figures; how long a run took is left out. Nothing is
  recorded by it: `analysis_results.computing()` has an analysis hand its
  result back at the point it would be written
  (`analysis_replay.compute`). Every model type with result kinds has the
  check, so it is declared once in the kind's module and not by each
  type. A model with no current result has no such test. A result
  recorded after the test ran makes the run out of date
  (`Kind.also_reads`). A result that can't be run again here (a missing
  optional dependency) leaves the test inconclusive.
- **An event tree's `conservation`**: the sequences are every way the tree
  can go, so their probabilities sum to one. Inconclusive while the tree
  has gaps or a probability is missing.
- **A causal loop diagram's `direction`**: the type computes no outputs,
  so the test moves one factor up (`+`) or down (`-`) and reads the sign
  its links carry to another, as `analyse propagate` computes it
  (`Formalism.signs_propagate`). Every route agreeing decides it; no route
  means it does not move; routes of both signs leave it inconclusive, and
  the outcome gives the count each way and the sign of the shortest
  route. No other behaviour kind applies to the type.
- **Starting from a saved scenario** (`Setup.scenario`, the scenario's
  ID; `latris test add --from-scenario`): its values, with those of the
  scenarios it extends, are in place before the test's changes, a change
  `by` an amount moves the scenario's value, and the reading a change is
  compared with is the scenario's. Each scenario store says what its
  scenario sets as a run's inputs (`inputs` in `sd_scenarios`,
  `equation_model_scenarios`, `bn_scenarios`). A Bayesian network scenario
  that gives uncertain evidence or changes a probability table is refused:
  a run's inputs can't carry either. The scenario is part of what the run
  was of: changing it makes the run out of date, renaming it doesn't, and
  removing it leaves the test inconclusive. A spec carries it by name.
- **`choice`**: the option the model chooses (an MCDA's top option, a
  decision tree's best option, a Markov model's best strategy) is the one
  named, by its label (`Criterion.choice`, `--chooses`). Naming the factor
  that makes the choice, or `model`, is enough; the cell is filled in.
- **`convergence`**: each current result that drew samples from a seed is
  run again with another seed, and with twice the samples (half, where it
  already draws as many as the analysis allows), recording nothing. Every
  mean and interval end the result reports must stay within 5% of that
  interval's width (`verification.STABLE`). What a result reports is read
  from the result itself: a mean beside both ends of an interval (5th to
  95th, or 2.5th to 97.5th percentile); an input's sampled range has ends
  and no mean and is not compared. A Sobol index is a share of the
  variance and is compared on its own scale, 0 to 1. A sampled result that
  reports neither (a Morris screening) is named as not compared. Like
  `reproduces`, every type with result kinds has it and a later result
  makes the run out of date.
- **What is said about a test, a finding or a scenario travels in a
  spec**: an assumption, a challenge or a decision names a test or a
  finding the spec carries by its place (`target: tests[2]`,
  `findings[1]`) and a saved scenario by its name (`scenario: Flood`), and
  the build points the entry at what it records there. Tests and findings
  are built before the other records for this.
- **Words**: where a factor holds several parameters, a test names the one
  it means as the model type does (`Cost (weight)`), not by the cell's ID.

Where it differs from the design: the design lists `ordering` for "which
option is preferred"; that ranks two numbers, so the choice itself is its
own kind. The design's `convergence` says "stable" and gives no number;
5% of the interval's width is the rule here, and with it a few hundred
random draws will often fail on an interval's ends, which is the point. A
waiver is a decision about one failed run, and runs are not
carried, so in a spec it arrives as an ordinary decision about the test.

Not built yet, and where each goes:

- Entries in a spec about a dataset or a result: a spec doesn't carry
  either as a thing an entry can name.

## Left for later

- **Contamination across versions.** The first build detects held-out rows
  being fitted on within one line of history, and the report says that is
  what was checked. Fitting on all the data in one alternative version and
  testing on a holdout in another is visible in the history but not
  detected automatically; that comes later.

## Sources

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

These were written from memory and need checking against the originals
before any becomes a foundations entry.
