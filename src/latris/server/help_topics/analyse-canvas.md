---
title: Analyse Canvas
summary: View formal model analysis overlays without changing the Build canvas.
place: analyse.structural
---

## What the Analyse canvas is for

The Analyse canvas mirrors model structure but adds analysis overlays and formal-view context. It keeps analytic reading separate from direct model authoring.

## Supported stable views

- **CLD:** feedback loop detection, loop polarity, and polarity propagation.
- **DAG:** acyclicity checks, paths, d-separation, Markov blankets, and adjustment-set support.
- **FCM:** weighted influence structure and simulation-oriented attributes.
- **BN:** observe evidence on nodes and read posterior beliefs, shown as bars inside each node (see the Bayesian Networks topic).
- **SD:** run the simulation (with saved scenarios to compare), Monte Carlo, sensitivity and loop dominance from the analysis pane; each factor shows its end-of-run value on the canvas (see the System Dynamics topic).
- **BN, beyond evidence:** *set* a factor (a policy, not an observation), apply a saved scenario, record the query, find the most likely explanation, run sensitivity, Monte Carlo over the tables (after saying how well each table is known) and compare scenarios.
- **Decision tree, Markov, theory of change:** roll back the tree, run the cohort, or check the theory and run process tracing from the analysis pane; for decision trees and Markov models, a probabilistic sensitivity analysis over the ranges you set.
- **Equation model:** evaluate the formulas (with saved scenarios), sweep an input, and run Monte Carlo over the ranges you set, from the analysis pane; the tornado and global sensitivity below rank its inputs.
- **MCDA, ACH:** run the analysis from the matrix page; its charts, tables and the report's figure show there.
- **Fault tree, bow-tie, event tree:** analyse (cut sets and importance; consequence frequencies through the barriers; end-state frequencies), then Monte Carlo over the ranges you set.
- **Ranges (fault trees, bow-ties, event trees, decision trees, Markov, SD, Bayesian-network and equation models):** say how uncertain a value is with `latris range set <value> <distribution>` (`latris range list` lists them, `latris range clear` holds a value fixed again). The value is what the type calls it: a fault tree's event, a decision tree's payoff or branch, a Markov transition or a state's cost, an SD constant, a Bayesian network's table, an equation model's input. `--median --error-factor` gives a lognormal the way risk assessments state one; `--mean --sd` gives a beta or gamma from a study's mean and standard error; a set of probabilities that must sum to 1 takes `--n`, a Dirichlet worth n observations. For decision trees and Markov models, `latris range correlate A B 0.6` samples two values together.
- **Uncertainty: how sure is the result?** `latris analyse uncertainty` samples every value with a range together and reruns the model each time (a Monte Carlo; for a decision tree or Markov model, a probabilistic sensitivity analysis with the chance each option is best and the value of perfect information). `--type` names the model type (default: the project's first); `--runs`, `--seed`, and the type's own options (`--target`, `--evidence`, `--scenario`, …). `--threshold "Output < value"` asks the chance directly: the share of the runs that meet it (system dynamics, equation models, the risk models, a decision tree's options or a Markov model's strategies, and a Bayesian network's target state's probability). With no `--threshold`, each decision threshold you recorded (`latris threshold add`) on one of the outputs is asked for you, and the result says it used the recorded one. Recorded with a chart.
- **Tornado (`latris analyse sensitivity --method tornado`):** which single uncertain input moves the result most. Each input with a range goes from its 5th to its 95th percentile while the others stay at their point values; the inputs are ranked by how far the result moves, and a range nobody has checked is flagged. Two runs per input, and the plainest to read; it doesn't see what inputs do together, which global sensitivity (below) does. A set of probabilities (a chance node's branches) is held. System dynamics takes `--variable` and `--metric`, a Bayesian network `--target`, `--state` and `--evidence`. An equation model also has a sweep (`--method sweep --input Depth`, and what runs when it is given no `--method`): one input across a range, the rest held. Recorded with a chart.
- **Global sensitivity (fault trees, bow-ties, event trees, decision trees, Markov, SD, Bayesian-network and equation models):** once two or more inputs have a range, see which the result's uncertainty comes from — `latris analyse sensitivity --method sobol`. **Sobol indices** (the default) give each input's share of the result's variance on its own (S1) and with its interactions (ST), with 95% intervals; an input with ST near 0 could be fixed anywhere in its range without changing the spread, so narrowing its range buys nothing. **Morris screening** (`--method morris`) ranks the inputs in far fewer runs: μ* for influence, σ near or above μ* for interaction or a non-linear effect. The headline result is the model's main one — the top event, the best option's advantage over the runner-up, the net benefit at the willingness to pay — or `--output`; SD takes `--variable` and `--metric`; a Bayesian network takes `--variable`, `--state` and `--evidence`, and treats each probability table you've said how well is known as one input (as it does a chance node's branches or a state's transitions out). Recorded with a chart.

Nodes take the shapes the report figure gives them — stocks as boxes, flows with a valve, sources and sinks as dashed clouds, BN nodes as belief-bar monitors — so the editor and the report read the same.

## Recorded results

Runs that are recorded (simulations, Monte Carlo, sensitivity, loop dominance, recorded BN queries and every other model type's analyses) are listed under **Recorded results** in the pane on the right. Click one to read it at full width over the canvas or table, with the same charts and tables the report shows; **Close** or Escape returns. Each says if the model has changed since it ran ("Out of date"), and **Hide from report** leaves it out of reports (the same as `latris results hide`).

**A result worded for a reader.** `latris results list` names each recorded result; `latris results show <run>` gives it in full, and `latris results show <run> --reader` gives it worded for someone who has to decide something: names in words, never `P(… | …)`; each probability as a count with its percentage and a word from the project's scale ("81 in 100 cases like this (81%, very likely)" on ICD 203's, "(81%, likely)" on the IPCC's, "(81%)" on counts, which has none); a change as how far it moved, with how many times as likely beside it; a comparison that may be misread as a question to ask. Results that aren't probabilities read the same way: a value rounded to what its spread supports, with its units; a range in words ("most likely about 0.98 mol/m^3; 95 in 100 runs fall between 0.90 and 1.1"); what drives a result named in words ("most of the spread comes from the growth rate"), with the statistic left in the technical form; a ranking, an effect estimate or a fitted value with how far it can be trusted; and a map's structure (which factors drive it, which routes most links pass through) by factor name, with no measure named. The shared analyses (tornado, global sensitivity, network measures, influence, survival) have one for every model type that runs them. The technical wording is unchanged. `latris --json results show <run>` (and the app's results route) carries both: `claims`, and `reader_summary` with `reader_claims` beside it. A kind of result that has no reader's form yet gives `reader_summary` as null and `reader_claims` empty, and `--reader` says so.

Under **Analyses** (or **More analyses**), the pane offers every other analysis Latris has for the model type as a form — DAG effect estimates, theory-of-change impact, fuzzy-cognitive-map steady states, Bayesian-network queries with uncertain evidence or interventions, system-dynamics option comparisons under uncertainty, and any added later. Each option is labelled and explained; factors, states, scenarios, datasets and columns are picked from the model. **Run** records the result and opens it.

MCDA, analysis of competing hypotheses and event trees are edited as grids in the centre; their readiness, **Run the analysis** and recorded results are in the pane on the right, as for every other model type. Click a factor's name in a grid to show its details there.

## Workflow

1. Select a model type.
2. Review readiness for that view.
3. Run or inspect available analyses.
4. Record your reading in **Observations** (see below).
5. Use findings as inputs for Interpret.

## Observations

The analysis pane carries an **Observations** section on every formalism — when nothing is selected (a project-level reading) and when a node or edge is selected (a reading of that element). Record what you see in the analysis here: each observation is saved as a finding, committed with provenance, and flows into the matching Interpret section's claims. Element-anchored observations are flagged if the element they reference later changes. Pick a category (structure, sensitivity, inference, etc.) so the observation lands in the right report subsection.

## Editing

Use Build for core graph edits. Use Configure for model-specific attributes such as CLD polarity or FCM weights.
