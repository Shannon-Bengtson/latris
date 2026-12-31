---
title: Testing a Model
summary: Record what the model must do, run it, and keep the record of what happened. The report always says what was tested and what was not.
place: test
---

## What a test is

A test is an expectation about the model, written down, with a criterion that either holds or doesn't. Latris keeps the test, who set it, and the outcome of every run.

Latris never calls a model valid or validated. No set of tests shows that. It reports what was tested, by whom, against what, and what happened: "3 tests: 2 passed, 1 failed", or "No tests recorded."

Testing is the stage after Analyse and before Interpret, but a test can be written at any point, and is best written before you have seen the result. An expectation set afterwards proves little, so the report says which came first.

## The five kinds of test

The stage has five steps, one for each thing a model can be held against:

- **Verification:** its own specification (units, numerical settings, conservation).
- **Behaviour tests:** what a person says it must do, with no data.
- **Tests against data:** observations it was not fitted to.
- **Comparison tests:** a result from somewhere else (a publication, another model, another version).
- **Tests against outcomes:** an outcome that has not happened yet.

All five are available now. The report lists the steps with no test, so a reader can see what was not done.

## The Test stage in the app

Pick a model type from **Test** in the Model area's pipeline row. The stage has three parts.

- **The table** lists that model type's tests under the five steps. Every step is shown: one with no test says so, and one the model type can't have says why. The last step, **Tests against outcomes**, lists the project's claims about outcomes that have not happened yet (see "Tests against outcomes" below). Each row gives the test's mark (who or what wrote it, and whether a person has checked it), its statement and kind, the criterion, what the last run measured, and where it stands: Passed, Failed, Failed · waived, Inconclusive or Not run. A row also says when a test was proposed by an AI and not checked, when the model or the test has changed since its last run, and when the criterion was edited after a run.
- **The model** sits beside the table. Select a test and the factors it changes and the ones it observes are marked on it; the bar over the model names them. Select the test again to let go of it.
- **The inspector** shows the selected test: what it starts from, the criterion, what was measured, and Latris's sentence about the last run. Under that it says whether the test was confirmed before its first run or only after, and lists every run. **Run again** runs that test; **Run all**, above the table, runs every active test. **Waive…** is offered while the test stands failed: it asks why the failure is acceptable and records your reason as a decision about the test. The test then reads "Failed · waived", and the decision is listed with what is recorded about it. **Retire…** asks why the test no longer applies and takes it off the list; it stays on the record with its runs. Below is everything recorded about the test (its reason, the question Latris raises when it fails, and **Mark as checked**, which confirms it), and "On what this test reads": the factors it touches that nobody has checked, or that have an open question. A pass on an input nobody has checked has not tested much.

The line above the table counts the tests in each state. It never says a model passed or is valid.

Writing and changing a test are done from the command line for now (the sections below). A test of a recipe's step is listed, and is run from the command line only. A claim about an outcome that has not happened yet is written and resolved in the table's last step (see "Tests against outcomes").

## Verification

Latris makes these checks itself; you don't write them. The first time you run the tests (`latris test run`), it adds the ones your model can have:

- **Units:** every equation is dimensionally consistent (system dynamics, equation models).
- **Conservation:** probabilities sum to one (Bayesian networks, Markov models, an event tree's sequences), and a system dynamics stock you declared non-negative stays so.
- **Step size:** halving a system dynamics model's time step moves no stock's final value by more than 1%.
- **Reproduces:** each result you have recorded comes out the same when run again. Latris re-runs it without recording anything; a result recorded later makes the check out of date until the tests run again.
- **Convergence:** each result that draws samples (a Monte Carlo run, a probabilistic sensitivity analysis, a Sobol analysis) holds when run again with another seed and with twice the samples. Each mean and each end of an interval it reports must stay within 5% of that interval's width. A failure says which number moved furthest; more samples steady it.

They appear in the list as set by Latris. While the model is incomplete a check is inconclusive, since what is missing hasn't been checked.

## Behaviour tests

A behaviour test changes inputs, reads one output, and holds it to what you expect. It works for every model type that computes outputs from inputs: equation models, system dynamics, Bayesian networks, fuzzy cognitive maps, fault trees, bow-ties, event trees, decision trees, Markov models and MCDA. `latris test kinds` lists the kinds, says when a model type can't have one, and gives the options each kind takes (`--json`); an option a kind doesn't take is refused, not ignored.

- **Direction:** changing an input moves an output up, down, or not at all.
  `latris test add direction --change "Contact rate=+20%" --observe Infected --metric peak --expect increases --rationale "More contacts spread it faster."`
- **Monotonic:** across a range of one input, an output only rises (or only falls).
  `latris test add monotonic --across "Flow=10..500" --observe "Flood depth" --expect increases --rationale "More water is never shallower."`
- **Magnitude:** an output lies within bounds you state.
  `latris test add magnitude --observe "Annual incidence" --min 1 --max 50 --rationale "The surveillance range for this region."`
- **Response size:** changing an input changes an output by no more (or no less) than a factor you state.
  `latris test add response-size --change "Demand=+100%" --observe "Waiting time" --max 2 --rationale "Doubling demand should less than double the wait."`
- **Extreme condition:** with an input at a limit, an output takes a known value.
  `latris test add extreme-condition --set "Susceptible=0" --observe "New infections" --equals 0 --rationale "Nobody left to infect."`
- **Limiting case:** under stated conditions, the model gives a result known from elsewhere (`--equals`, with `--tolerance 1%` or an amount).
- **Ordering:** one output ranks above or below another.
  `latris test add ordering --observe "Do nothing" --above "Option B" --rationale "Doing nothing is never the cheapest."`
- **Choice:** the option the model chooses is the one you name (an MCDA's top option, a decision tree's best option, a Markov model's best strategy).
  `latris test add choice --observe model --chooses "North Park" --rationale "The board's preferred site."`

A test can start from a saved scenario (system dynamics, Bayesian networks, equation models): add `--from-scenario "Clean transport"`. The scenario's values are in place before the test's own changes, and a change is measured from them. If the scenario changes, the test reads as not run; if it is removed, the test is inconclusive. A Bayesian network scenario that gives uncertain evidence or changes a probability table can't be started from.

A causal loop diagram computes no outputs, but it has one behaviour test. A direction test moves one factor up or down and reads the sign the links carry to another:

`latris test add direction --observe "Fish stock" --change "Fishing effort=+" --expect decreases --rationale "More boats, fewer fish."`

When every route agrees, that decides it. When routes of both signs reach the factor (usually through a feedback loop), the diagram alone can't say which wins, and the test is inconclusive: it tells you how many routes go each way.

A comparison test holds the model to a result from somewhere else.

- **Published value:** an output is within a tolerance of the value a source reports. Add the source first (`latris ref add`), then name it:
  `latris test add published-value --observe Recovered --equals 796816 --tolerance 0.1% --source kermack1927 --rationale "The paper's final size."`
  The citation is recorded on the test, so the report shows where the number comes from and whether anyone has checked it against the source. `--source` works on any kind of test.
- **A library model's checks:** a project started from the library (`latris init <folder> --from <id>`) comes with the results its source reports as tests, set by the library and already run. Nobody writes these. Change the model and they show where it stopped reproducing its source. If one says the result it reads is out of date, run that analysis again, then `latris test run`. If you depart from the source on purpose, retire the test with your reason (`latris test retire <id> --rationale "..."`).
- **Agreement between model types:** when a project has two model types that compute (a Bayesian network and a system dynamics model, say), hold them to say the same thing. Say what to change and read on each side:
  `latris test add agreement -m sd --observe "Waiting time" --change "Staffing=+20%" --with-type bn --with-observe "Waiting time" --with-state long --with-set "Staffing=high" --rationale "More staff, shorter waits, in both."`
  The two outputs must move the same way; with `--tolerance` they must take the same value. When each side reads a choice (a decision tree's best option, a Markov model's best strategy, an MCDA's top option), the two must choose the same option, so give the options the same names in both: `latris test add agreement -m decision_tree --observe "Which site" --cell decision_tree:best --with-type mcda --with-observe model --rationale "..."`. A disagreement points at a difference in structure or values worth finding.

Name inputs and outputs by their factor labels. `--change` moves an input by an amount (`+20%`, `-5`), `--set` sets it to a value or observes a state (`"Air quality=poor"`), and `--do` makes a state so (an intervention). For a time series, `--metric` says which number to read (`final`, `peak`, `mean`, `at:10`); for a probability, `--state` says which state. Every test needs a `--rationale`: why the model must behave this way.

## Testing a step of a recipe

A step that prepares data turns inputs into outputs, as a model does, so you can hold it to a known answer the same way. This is what catches a step that runs, looks plausible and is wrong: an anomaly step that matches days by day of the year, for instance, is off from March onward in every year, and its average is still zero. Give it a temperature that depends only on the calendar day, where the right answer is zero everywhere, and the test fails.

`latris test add limiting-case --step climate/anomaly --input temperature=tests/fixtures/calendar.csv --dates temperature=date --column anomaly --statistic max-abs --equals 0 --tolerance 1e-9 --rationale "A temperature that depends only on the calendar day has an anomaly of zero."`

- `--step` names the step, as `<recipe>/<step>`.
- `--input` says what each data input of the step is handed. That is a few rows written in the command (`--input 'rain=[{"station": "a", "mm": 2.0}, {"station": "a", "mm": 6.0}]'`), a CSV or Parquet file in the project (keep it small, and commit it with the project), a NetCDF file in the project for a step that takes a grid (`--input field=tests/fixtures/field.nc`), or a registered dataset (`--input rain=dataset:rain`). `--dates temperature=date` reads a column of rows or of a CSV file as dates. The test never reads the recipe's own data, so every input is given.
- `--column` is the column of the step's output to read, and `--where "station=a"` keeps only the rows with that value (repeat it for more columns). With a `--statistic` the test reads that of those rows: `min`, `max`, `mean`, `median`, `sum`, `std`, `max-abs` (the largest size whatever the sign, which is zero only when every value is), `count`, `missing` or `distinct`. With none, `--where` must name one row, and the test reads its value. When the step makes a grid, `--column` is one of its variables and `--where` gives values of its coordinates (`--where "lat=-10" --where "time=2001-03-01"`): the statistic is over every cell they keep, and with none they must name one cell.
- The step runs with the settings it has in the recipe. `--set "scale=2"` gives a setting another value for the test, and `--change "rain.mm=+20%"` moves a column of an input (or a setting that is a number) by an amount.

Five kinds apply to a step, with the criteria they have for a model:

- **Direction:** with a `--set` or `--change` in place, the reading goes up, down, or stays (`--expect`).
- **Monotonic:** across a range, the reading only rises or only falls. `--across "days=1..30"` takes a setting across the range; `--across "rain.mm=0.5..2"` multiplies a column of an input by each factor in it ("more rainfall never lowers the catchment total").
- **Magnitude:** the reading lies within `--min` and `--max` ("a share stays between 0 and 1").
- **Extreme condition** and **limiting case:** the reading takes a known value (`--equals`, with `--tolerance`).

The other kinds are about a model and are refused for a step, with the reason.

A step test is a test like any other: it is listed, run, confirmed, edited, waived and retired with the rest, and it can carry evidence and assumptions. Its run stands while the step is as it was. Change the step's code, a setting, a check or its key, or the fixture file or dataset the test hands it, and the test reads as not run until you run it again.

Running a step test runs the step's code, so it is done on the command line (`latris test run`). In the app, step tests are listed with where they stand, and running the tests leaves them as they are. While its function runs, a step may not open a file it wasn't handed, connect to anything or start a program, as in a recipe's run: a test of a step that does is inconclusive and says what the step did.

**A template's tests come with it.** Each starter step Latris ships has tests with known answers. When you add a step from a template (`latris data step add … --template lag`), they are added as tests of that step, set by the template and not yet run. Run them with `latris test run`: they pass on the template as shipped, and if you edit your copy so that it does something else, the one that no longer holds fails.

The report says how many of the project's steps have tests, and names each recipe output that rests on a step with none.

## Tests against data

A test against data holds the model to observations it was not fitted to. System dynamics models, Bayesian networks and Markov models have `held-out-fit`; causal DAGs have implied independences and refutations (below).

- **Fit on the past, test on the future:** `latris test add held-out-fit --observe "Members" --dataset members --time month --hold-out-after 7 --fit "Referral rate" --rationale "Growth should carry on as it began."` Rows after month 7 are held out. The values named by `--fit` are fitted on the earlier rows inside the test; nothing is written to the model.
- **Test the model as it stands:** leave out `--hold-out-after` when the model's values did not come from this dataset. Every row tests it.

The run reports a measure (RMSE by default; `--measure mae`, `bias` or `r2`) beside the same measure for a naive forecast, because an RMSE of 12 means little alone. It also says where the error lies: a constant offset (bias), the wrong amount of variation, or the wrong timing (Theil's statistics).

The threshold is yours to set, with your reason: `--max 5` (or `--min 0.9` for R²). Latris ships no thresholds. With none, the test asks only that the model beat the naive forecast, and says that this default was used.

Other ways to hold rows out, when time isn't the split: `--split holdout` (a share of rows, sampled with a recorded seed), `--split k-fold` or `leave-one-out` (each part or row held out in turn), and `--split grouped --group-by site` (each site in turn, for rows that aren't independent within a group). With five or more held-out rows the run adds a 95% interval on the measure. `--min-rows 20` says how many held-out rows the test needs before it decides anything.

- **A Bayesian network:** `latris test add held-out-fit --observe "Bronchitis" --dataset cases --split k-fold --fit "Bronchitis" --measure accuracy --min 0.7 --rationale "..."`. The dataset has one column per factor. For each held-out case the network is told every other factor and asked for this one. Measures: `log-loss` (default), `brier`, `accuracy`.
- **Is the uncertainty range honest?** `--measure coverage --min 0.8` (system dynamics) asks how many held-out observations fall inside the model's 90% interval. Far fewer than 90% means the ranges are too narrow.
- **A Markov model's survival:** observe a strategy's "share in" a state with `--time years --column progressed --where "arm=drug"`. The model's curve is held to the Kaplan–Meier curve of those rows.

Held-out rows are enforced. The test records the dataset's version and the rows held out; if they change, the test is inconclusive. If values in the model were fitted to the same dataset outside the test, the outcome says the test is not out of sample and the run is marked contaminated. Each further run says how many times the rows have been evaluated: one evaluation is a test; many, with changes in between, is a fit.

### A causal DAG's implied independences

A causal DAG says more than which factor causes which. Where no open path joins two factors once others are held fixed, the DAG implies they are independent given those. That can be checked in a dataset before you trust any effect read from the DAG: a clear dependence where the DAG implies none says the structure is wrong.

`latris test add implied-independence --observe "Grip strength" --independent-of "Exercise" --given "Age" --dataset survey --max 0.1 --rationale "A partial correlation under 0.1 is too small to change what we adjust for."`

- Columns are matched to factors by name; `--column-for "Exercise=exercise_hours"` gives one that is named differently.
- `latris test implied` lists the independences your DAG implies and which of them have a test. `latris test add-implied --dataset survey --max 0.1 --rationale "..."` writes a test for each one that has none.
- `--dependence rank` uses ranks, so it sees any dependence that only rises or only falls, not just a straight line.
- A test the DAG doesn't imply is refused. `latris analyse d-sep` checks whether two factors are separated. Both read the DAG without what you left out of it.
- The run reports the partial correlation of the two factors given the others, its 95% interval and the number of rows.
- `--max` is how large a partial correlation still counts as none. It is yours to set, with your reason; there is no default.
- The default measure is linear: it can miss a dependence that isn't a straight line. A column needs numbers or exactly two values.
- If the dataset changes, or the DAG stops implying the independence, the test is inconclusive.

### Refuting an estimated effect

Before you rely on an effect estimated from the DAG, try to break it. A refutation estimates the effect again in a setting where you know what should happen:

`latris test add refutation --observe "Grip strength" --treatment "Exercise" --refuter placebo --dataset survey --rationale "A shuffled treatment can have no effect."`

- `placebo` shuffles the treatment column, and `negative-control --control-column <column>` swaps in an outcome the treatment can't affect. The estimate should vanish (`--max` on its size).
- `random-common-cause` adds a random column to what is adjusted for, and `subset` keeps a random share of the rows (`--share`, 80%). The estimate should not move (`--tolerance`).
- With no threshold, the original estimate's 95% interval decides, and the outcome says that default was used. The seed is recorded on the test.

## Changing a test

`latris test edit <id>` changes a test's statement, its rationale or its criterion. A changed criterion makes it a different test: it reads as not run until it runs again, the report says it was edited after a run, and a confirmation of it lapses. To change what a test changes or reads, write another test.

## Running tests

`latris test run` runs every test and records what happened; `latris test list` shows where each stands.

- **Passed:** the criterion held.
- **Failed:** it didn't.
- **Inconclusive:** the test could not decide, for example because the model could not be run.
- **Not run:** never run, or not since the model or the test changed. `latris test run --stale` runs just these.

A run records the model it ran on, so changing the model afterwards doesn't leave an old pass standing.

When the number a test judged was read from a run over time (a system dynamics variable's final value, its peak, or another `--metric`), the run also keeps the series it was read from, so the run can be drawn as a curve against its criterion and not only as a point. `latris --json test show <id>` gives it as `series` on the run (`times` and `values`), with `baseline_series` on a direction test: the same output before the test's changes. Magnitude, direction, extreme-condition, limiting-case and published-value tests keep it. A long series is thinned to at most 200 points, always with its first, last, highest and lowest. The number judged is `measured`, read from the whole run. A test read with `--metric mean` or `total` keeps its curve the same way: for a long run the kept points show its shape, and their own mean or total is not the number judged, which is `measured`. Runs made before Latris kept the series, and runs of an output that is a single value, have only the number.

## When a test fails

A failure stays on the record. Either change the model and run the test again, or accept the failure with a reason: `latris test waive <id> --rationale "..."`. Accepting a failure is a person's call. It is recorded as a decision about the test, and the report shows it beside the failure, with who accepted it and why. If the model changes and the test fails again, the acceptance no longer covers it.

A failed or inconclusive test opens a question about it, which appears with the other open questions. Latris answers it when the test passes or the failure is accepted.

Nothing is blocked by a failing test. You can go on to interpret and share the model; the report says what failed.

## Tests an AI writes

An AI can propose tests and run them. Without an agent, `latris ai call run ProposeTests` asks the configured AI model for tests of a model type from the model alone, never its results, and `latris ai apply <id>` writes the ones you choose (see AI Assistance). A test it proposes is marked AI-proposed until a person confirms it (`latris test confirm <id>`), and the report says whether that happened before the test first ran, after, or never. An AI can't confirm a test or accept a failure, unless you looked yourself and asked it to record that. When an AI builds your model it asks you about its tests before it interprets the results: which failures you accept, and whether the tests it wrote say what the model must do.

## Sharing a model with its tests

A build spec and a share link carry the model's tests (not the retired ones). Whoever opens the copy gets the tests run on the model as built there; a run made elsewhere is never carried over.

## A test has provenance too

A test is a part of the model like any other. It records where it came from and whether a person has checked it, and you can attach evidence (where the bounds come from), an assumption, a challenge ("this threshold is too lax") or a sign-off to it, naming the test by its ID. `latris test show <id>` shows the test, every run, and everything recorded about it.

## Retiring a test

A test that no longer applies is retired with a reason (`latris test retire`). It leaves the active list and stays on the record with its runs. A test that has never run can be removed.

## Tests against outcomes

A claim about the world, written before the outcome is known: `latris prediction add "..." --horizon "by 2027"`. This is different from `latris predict`, which runs the model on inputs you give.

A statement and a horizon are enough. A claim said in numbers can be scored when the outcome arrives:

- **An interval or a value for a quantity:** `latris prediction add "Admissions next winter" --horizon "by March" --observe "Admissions" --low 400 --high 550 --due 2027-03-31`. `--observe` names the model output the claim concerns.
- **A probability that the statement comes true:** `latris prediction add "The ward reopens this year" --horizon "this year" --probability 0.7`.

When the outcome is known, record it: `latris prediction resolve <id> --observed 610`. Against an interval the observed value decides (inside: confirmed; outside: refuted). Other claims are resolved by hand with `--confirmed` or `--refuted`, or `--superseded --notes "..."` when the claim no longer applies. `latris prediction list` shows every claim, what happened, and which are past their due date with no outcome recorded.

Resolved probability claims give a Brier score: 0 is certain and right every time, and 0.25 is what saying 50% every time would score. Latris reports the score and does not say whether it is good enough.

In the app, the claims are the last step of the Test stage's table, **Tests against outcomes**, in every model type's table: they belong to the project. Each row gives the statement, when its outcome is expected, what it claims, what happened, and where it stands: No outcome yet, Confirmed, Refuted or Superseded. A claim past its due date with no outcome says so. The line under the rows is the register in short, with the Brier score once a probability claim is resolved.

- **Add claim…**, beside the step's name, writes one down: what will be true and when the outcome will be known, in words only, as an interval, or as a probability. A claim about a named model output (`--observe`) is written from the command line.
- Select a claim to see it in the inspector. **Record outcome…** asks for what the claim needs: the observed value for an interval, whether it came true for a probability, whether it held for any other. **Record again…** replaces an outcome already recorded; the history keeps the earlier one.
- **Supersede…** asks why the claim no longer applies. A superseded claim stays on the record with the reason and is not scored.

The report's section list counts the same claims under **Tests against outcomes**.

## What the report shows

Every report has a **Model testing** section: the summary line, each test with its criterion, who set it, the outcome and what was found, each failure with what was done about it, what each test rests on (the open questions and the values nobody has checked on the factors it changes and reads: a test that passes on an unchecked input has tested less than it seems), and the steps with no test (a step none of whose tests this model can have, such as the unit and conservation checks for a causal loop diagram, is named once as not applying rather than listed as not done). A model with no tests says "No tests recorded." It also says what was not tested (the outcome or a contract output that no test reads, held-out rows that were contaminated or evaluated more than once), the range of each input the tests exercised, and, labelled separately, the fit to data the model was fitted on.

Test results travel with the model. `latris predict` returns a `testing` block and warns when an input is outside the tested range or a returned output has a failed test nobody has accepted. A sign-off records how the tests stood when it was given. A finding about an output with a failed test says so. A claim about an output keeps what the model said when the claim was written.
