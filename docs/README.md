# Docs — Latris

Engineering reference for Latris — an evidence-native modelling
workbench. This repository holds the open-source core (the `latris`
Python package: CLI + API server). The Latris app (React, in the browser
at app.latris.app) is built on this package from a separate private
repository. Start at the repo-root [README](../README.md).

## What Latris is (and isn't)

**Is:**
- A Python CLI (`latris`) + FastAPI server backend that scaffolds a
  modelling project, lets you author a structured, inspectable model
  (fifteen model types: causal and systems models, evaluation, risk,
  decisions, arguments, equations), attaches evidence and provenance,
  commits every change to Git automatically, talks to an LLM through a
  vendor-agnostic adapter under human approval, and produces defensible
  review/report artefacts.
- All the canonical AI prompts (`latris ai prompts list`) wired end-to-end across 10 categories
  (authoring, scrutiny, scope, evidence, output, references, provenance
  assist, compose, interpret, configure).
- Data wrangling (39 pandas operations with versioning and audit trail),
  references management (BibTeX import + DOI import + OpenAlex
  search), table view for systematic review, lineage/versioning, model
  type registry with readiness gating, graph analysis (CLD loop
  detection + polarity propagation; DAG d-separation, Markov blanket,
  path enumeration, adjustment sets) and, with a dataset, effect
  estimates by backdoor-adjusted regression (`latris analyse estimate`), or
  a brief for estimating them elsewhere and the result recorded back
  (`latris analyse brief`, `record-estimate`).
- A discrete Bayesian Network engine: state spaces, CPTs with per-cell
  provenance, exact inference (pgmpy), Noisy-OR canonical models,
  parameter learning from data, provenance-aware sensitivity analysis —
  via CLI `bn` + `/api/bn/*`.
- Theories of change: logic-model levels from activity to impact, with
  every pathway laid out link by link against its evidence (checked,
  cited, untested, contested) and stated assumptions, and Bayesian
  process tracing (hoop / smoking-gun tests, posterior per link, pathway
  confidence), and impact estimates from data (interrupted time series,
  difference-in-differences, with validity checks) — via CLI `toc` +
  `/api/toc/*`.
- Fault trees: AND / OR / k-out-of-n gates, minimal cut sets and single
  points of failure, the exact top-event probability (binary decision
  diagram) and Birnbaum / Fussell–Vesely / RAW importance, with each
  probability's provenance — via CLI `ft` + `/api/ft/*`.
- Bow-ties: threats, prevention and mitigation barriers, consequences and
  escalation factors around one top event; flags for thin, shared or
  uncontrolled protection and barriers with no owner; layer-of-protection
  frequencies with each value's provenance — via CLI `bowtie` +
  `/api/bowtie/*`.
- Event trees: one initiating event through ordered yes/no headings to end
  states, checked to be a complete tree; conditional branch probabilities,
  sequence and end-state frequencies, the dominant sequences — via CLI `et`
  + `/api/et/*`.
- Uncertainty in all three risk types: ranges on probabilities, PFDs and
  frequencies (lognormal median and error factor, or any distribution) and
  Monte Carlo through each model's own calculation — percentiles, mean
  against the point estimate, what drives the spread — via `range set` and
  `analyse uncertainty`.
- Multi-criteria decision analysis: options scored against swing-weighted
  criteria, the ranking with each criterion's contribution, dominated
  options, and how far each weight would have to move to change the
  choice — via CLI `mcda` + `/api/mcda/*`.
- Analysis of competing hypotheses: every evidence item rated against every
  hypothesis, the hypothesis the evidence fails to rule out, items that
  don't discriminate, and the linchpins the conclusion turns on with
  whether their sources were checked — via CLI `ach` + `/api/ach/*`.
- Decision trees: the best strategy by expected value, the expected value of
  perfect information for each uncertainty, and the probabilities at which
  the best choice changes — via CLI `dt` + `/api/dt/*`.
- Markov cohort models: per-strategy transitions, costs and utilities;
  discounted costs and outcomes with half-cycle correction, values that
  change by cycle, Weibull and other hazards, tunnel states; incremental
  cost-effectiveness (ICERs, dominance, extended dominance, net benefit) —
  via CLI `markov` + `/api/markov/*`.
- Probabilistic sensitivity analysis for decision trees and Markov models:
  ranges on payoffs, probabilities, costs and utilities (beta and gamma by
  mean and sd, Dirichlet sets of probabilities) sampled through the model —
  how often each choice is best, acceptability curves, the expected value
  of perfect information (in total and per input), correlated ranges and
  what drives the decision — via `dt|markov
  range` and `psa`.
- Argument maps: a conclusion, the reasons for it and the objections to
  them (Toulmin, IBIS), evaluated by grounded labelling — whether the
  conclusion stands, its linchpins, unanswered objections, and which
  premises rest on checked sources — via CLI `argument` + `/api/argument/*`
  ([design](engineering/ARGUMENT_MAP.md)).
- Equation models: quantities joined by sourced formulas with units and no
  clock (a physical law, a published parameterisation). Inputs and
  parameters state the range they are valid over; formulas are checked
  dimensionally; scenarios, input sweeps and Monte Carlo over the ranges —
  via CLI `eq` + `/api/eq/*` ([design](engineering/EQUATION_MODEL.md)).
- Contract and predict: a model declares named inputs and outputs, and can
  then be run on a caller's values without recording anything, on a pinned
  version (a milestone or a commit) if asked; `contract diff` says whether a
  newer version breaks a caller. Every model type that computes outputs
  from inputs — via CLI `contract` and `predict`, `/api/contract*`,
  `/api/predict`, and Python `latris.load()` ([design](engineering/PREDICT.md)).
- One command per step for every type with ranges (latris#151): `range
  set|clear|list|correlate` (`/api/ranges`), `analyse uncertainty` (a Monte
  Carlo, or a decision tree's or Markov model's PSA) and `analyse sensitivity
  --method sobol|morris|tornado|sweep` (`/api/analysis/uncertainty|sensitivity`),
  each running the type's own analysis (`operations/analyse_step.py`).
- Global sensitivity analysis over the same ranges: Sobol indices (each
  input's share of a result's variance, alone and with interactions) or
  Morris screening, for the risk types, decision trees, Markov, SD and
  Bayesian-network models (a table or any set of probabilities is one
  grouped input) — via `analyse sensitivity --method sobol|morris`.
- A tornado over the same ranges (each input swung over its 5th–95th
  percentile alone) for the risk types, decision trees and Markov models
  — via `analyse sensitivity --method tornado` (SD's and BN's own tornado too).
- Replications: seminal models for every kind of analysis rebuilt in
  Latris and checked against their known results ([REPLICATIONS.md](engineering/REPLICATIONS.md))
  — via `latris replicate list|check|build` (`src/latris/replications/`).
- The library: the replications as starting points for a project — via
  `latris init <name> --from <id>` + `/api/library` (`operations/library.py`).

**Isn't yet (deferred — on the architecture's path):**
- A *general* quantitative modelling engine. System dynamics (unit-checked
  simulation, scenarios, Monte Carlo bands, sensitivity, loop dominance,
  calibration to data)
  and the discrete BN engine above (including soft evidence, most likely
  explanations, and Monte Carlo over the tables) are built, as is effect
  estimation on DAGs by backdoor-adjusted regression; BN EVPI is
  deferred.

**Isn't ever (excluded by design — fails the inspectability test):**
- Black-box predictors you can run but can't inspect or defend (random
  forests, gradient boosting, neural nets), and opaque structure
  learning. Latris admits a model type only if its reasoning stays
  inspectable.

## Documentation structure

### Methods and foundations

[`FOUNDATIONS.md`](FOUNDATIONS.md) — the methods Latris implements, the
literature behind each, and their stated limits. Read this before citing
Latris's methods in a report or paper; the report's "Methods and
foundations" section and `latris foundations` are generated from the same
source of truth (`src/latris/operations/foundations.py`).

### Walk-throughs

[`SPATIAL_DATA.md`](SPATIAL_DATA.md) — from daily gridded fields and a set
of regions to a table of regional anomalies and their lags, bound to factors
of a model: the spatial worked example, in words.

### Engineering (`engineering/`)

How it's built. For developers working on the codebase — and for AI
agents: read these before changing code.

1. [`ARCHITECTURE.md`](engineering/ARCHITECTURE.md) — three-layer
   architecture, module layout, repository layout, CLI ↔ GUI boundary,
   the chokepoint files.
2. [`SCHEMA_NOTES.md`](engineering/SCHEMA_NOTES.md) — pydantic models
   to YAML mapping; provenance origin and the check; source-id
   reference pattern.
3. [`GIT_INTEGRATION.md`](engineering/GIT_INTEGRATION.md) — auto-commit,
   identity enforcement, semantic diffs, collaboration model.
4. [`AI_LAYER.md`](engineering/AI_LAYER.md) — LLM wiring (litellm +
   instructor + keyring), credentials, call flow, testing, mock mode.
5. [`TESTING.md`](engineering/TESTING.md) — test strategy, layers,
   hermetic contract, how to add tests.
6. [`CLI_REFERENCE.md`](engineering/CLI_REFERENCE.md) — the `latris`
   command catalogue.
7. [`ROADMAP.md`](engineering/ROADMAP.md) — which model types and
   analysis layers come next, in what order, and why.
8. [`SHARE_LINK.md`](engineering/SHARE_LINK.md) — what a `latris link`
   copy carries: source checks and extracts (re-verified on import, and kept
   as the checks people made in the original), prose
   marked stale where the copy's claims differ, and what is still dropped
   ([#93](https://github.com/Shannon-Bengtson/latris/issues/93)).
9. [`TELEMETRY.md`](engineering/TELEMETRY.md) — what the library records
   about its use, where it goes (a local file unless upload is turned on),
   and how to switch it off.
10. [`WORKFLOW_STRUCTURE.md`](engineering/WORKFLOW_STRUCTURE.md) — the one
    list of stages, steps and tracks, and the areas that group them
    (`schema/workflow.py`), that every
    command, analysis, route and help topic declares, so reports, help and
    chat tools group the same way; and the rules for placing each.
11. [`REPLICATIONS.md`](engineering/REPLICATIONS.md) — the textbook models
    Latris reproduces: how each is built and checked, which source it was
    checked against, the errors found in the sources, and the gaps in Latris
    the replications exposed.
12. [`REPORT-SURFACE.md`](engineering/REPORT-SURFACE.md) — how models reach
    the report: what the library's Markdown report owns, and what apps
    built on it read (result kinds, chart markers, the surface manifest).
13. Design notes for single features: [`PREDICT.md`](engineering/PREDICT.md)
    (contract and predict, the public Python API),
    [`EQUATION_MODEL.md`](engineering/EQUATION_MODEL.md),
    [`ARGUMENT_MAP.md`](engineering/ARGUMENT_MAP.md), and
    [`DATA.md`](engineering/DATA.md) (where data is prepared for a model:
    datasets in a store outside git, recipes of steps that are Python
    functions, the record of each run, a view and tests for every step,
    outputs bound to factors; the direction and its stages).
14. [`MODEL_TESTING.md`](engineering/MODEL_TESTING.md) — the Test stage
    between Analyse and Interpret (verification, behaviour tests, tests
    against data, comparison tests, tests against outcomes): the rules a test
    holds to, the guards on them, and what the report shows when a model has
    no tests.
15. [`PROVENANCE.md`](engineering/PROVENANCE.md) — one rule for provenance.
    Anything that asserts something can be the target of an entry (evidence,
    assumption, decision, exclusion, question, challenge, sign-off, a
    contribution to a session);
    everything authored carries the same four fields; and the guards that
    keep new features to the rule.
16. [`NAMING.md`](engineering/NAMING.md) — how commands, options, routes,
    answers and stored keys are named, and which new names an agent chooses
    and which the founder does.
17. [`SESSIONS.md`](engineering/SESSIONS.md) — sessions with people
    (workshops, interviews, expert elicitation): what a session, an activity
    and a contribution are, the settings and their values, and what git
    holds.

### The worked example (`../worked_example/`)

Living acceptance test: `worked_example.py` exercises every CLI command
end-to-end and generates `worked_example_output.md`, a transcript that
always shows the tool's full current capabilities. Regenerate with
`pytest tests/test_worked_example.py --slow` after changing CLI
behaviour; commit both the script change and the transcript.

## Install (developer)

Prerequisites:
- Python 3.11+ on PATH.
- `git` 2.40+ on PATH, with `user.name` and `user.email` configured globally.

```
python -m venv .venv
# Windows: .venv\Scripts\activate   —   mac/linux: source .venv/bin/activate
pip install -e ".[server,data,dev]"
latris --version
latris doctor
```

Or from PyPI: `pip install "latris[server,data]"`.

## First run

```
latris init demo --question "Does X cause Y in context Z?"
cd demo
latris node add "Price"
latris node add "Demand"
latris edge add <price-id> <demand-id>   # a general link, until you choose a model type
latris status
latris log
```

(Full command catalogue in [`CLI_REFERENCE.md`](engineering/CLI_REFERENCE.md).)
