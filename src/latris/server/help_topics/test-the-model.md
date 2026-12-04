---
title: Testing a Model
category: workflow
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

Behaviour tests and tests against outcomes are available now. The report lists the steps with no test, so a reader can see what was not done.

## Behaviour tests

A behaviour test changes inputs, reads one output, and holds it to what you expect. It works for every model type that computes outputs from inputs: equation models, system dynamics, Bayesian networks, fuzzy cognitive maps, fault trees, bow-ties, event trees, decision trees, Markov models and MCDA. `latris test kinds` lists the kinds and says when a model type can't have one.

- **Direction:** changing an input moves an output up, down, or not at all.
  `latris test add direction --change "Contact rate=+20%" --observe Infected --metric peak --expect increases --rationale "More contacts spread it faster."`
- **Magnitude:** an output lies within bounds you state.
  `latris test add magnitude --observe "Annual incidence" --min 1 --max 50 --rationale "The surveillance range for this region."`

Name inputs and outputs by their factor labels. `--change` moves an input by an amount (`+20%`, `-5`), `--set` sets it to a value or observes a state (`"Air quality=poor"`), and `--do` makes a state so (an intervention). For a time series, `--metric` says which number to read (`final`, `peak`, `mean`, `at:10`); for a probability, `--state` says which state. Every test needs a `--rationale`: why the model must behave this way.

## Running tests

`latris test run` runs every test and records what happened; `latris test list` shows where each stands.

- **Passed:** the criterion held.
- **Failed:** it didn't.
- **Inconclusive:** the test could not decide, for example because the model could not be run.
- **Not run:** never run, or not since the model or the test changed. `latris test run --stale` runs just these.

A run records the model it ran on, so changing the model afterwards doesn't leave an old pass standing.

## When a test fails

A failure stays on the record. Either change the model and run the test again, or accept the failure with a reason: `latris test waive <id> --rationale "..."`. Accepting a failure is a person's call. It is recorded as a decision about the test, and the report shows it beside the failure, with who accepted it and why. If the model changes and the test fails again, the acceptance no longer covers it.

A failed or inconclusive test opens a question about it, which appears with the other open questions. Latris answers it when the test passes or the failure is accepted.

Nothing is blocked by a failing test. You can go on to interpret and share the model; the report says what failed.

## Tests an AI writes

An AI can propose tests and run them. A test it proposes is marked AI-proposed until a person confirms it (`latris test confirm <id>`), and the report says whether that happened before the test first ran, after, or never. An AI can't confirm a test or accept a failure, unless you looked yourself and asked it to record that.

## A test has provenance too

A test is a part of the model like any other. It records where it came from and whether a person has checked it, and you can attach evidence (where the bounds come from), an assumption, a challenge ("this threshold is too lax") or a sign-off to it, naming the test by its ID. `latris test show <id>` shows the test, every run, and everything recorded about it.

## Retiring a test

A test that no longer applies is retired with a reason (`latris test retire`). It leaves the active list and stays on the record with its runs. A test that has never run can be removed.

## Tests against outcomes

A claim about the world, written before the outcome is known: `latris prediction add "..." --horizon "by 2027"`. This is different from `latris predict`, which runs the model on inputs you give.

## What the report shows

Every report has a **Model testing** section: the summary line, each test with its criterion, who set it, the outcome and what was found, each failure with what was done about it, and the steps with no test. A model with no tests says "No tests recorded."
