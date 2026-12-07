# Roadmap — model types and analysis layers

*The capability manifest (`latris
capabilities`, from `schema/model_types.py`) stays the machine-readable
truth for registered types; this page is the reasoning and the order of
work, including types that aren't registered yet. **Open work is tracked as
GitHub issues**, linked from each item below; this page doesn't keep its own
status or to-do lists.*

## The shape of it

Model types sit on a **ladder** within each method family — qualitative →
semi-quantitative → quantitative, all on one shared substrate — so a model
climbs a rung without being redrawn. (These families are ladders of method.
They are not the three groups a model picker shows — `MODEL_FAMILIES` in
`schema/model_types.py`: Systems, Causes & Equations, Risk & Safety, Decisions &
Evidence — which sort the same types more coarsely for someone choosing one; a
Bayesian network, for instance, sits on the causal-inference ladder here and
under Risk & Safety in the picker.) What's registered today is `latris
capabilities`; what's planned is the open issues linked below.

The risk and safety track is active. Fault trees, bow-ties (with LOPA) and
event trees are stable, and each is checked against published worked examples:
the safety replications in [REPLICATIONS.md](REPLICATIONS.md) → "The risk and
safety replications". The work now is deepening those three types with what the
replications showed is missing (the safety follow-ups under "Order of work").
GSN ([#46](https://github.com/Shannon-Bengtson/latris/issues/46)) isn't placed
in the order of work yet.

## Principles for choosing

- **Fill missing rungs before adding families.** A rung reuses the family's
  substrate, evidence and reports; a new family starts cold. The risk and
  safety work follows this: it deepens the three risk types already built
  rather than adding new ones.
- **Serve people who defend a model** — to a board, a client or a
  reviewer.
- **Inspectable only.** Every number a person can source, check and
  challenge. Black-box ML, structure learning and agent-based models stay
  out (agent-based models: runnable, not inspectable — an explicit
  exclusion, not an omission).
- **Prefer pure Python or what's already installed.** The `quant` extra
  already brings `statsmodels`, `networkx`, `scipy` and `scikit-learn`; the
  Monte Carlo sampler and uncertainty schema exist; `MarkovSettings`
  (discounting, half-cycle correction) is already written. New dependencies
  must be compatible with Apache-2.0: `statsmodels`/`networkx` (BSD),
  `SALib`/`DoWhy`/`lifelines`/`PySD` (MIT) are fine; check `semopy`,
  `pyAgrum` and any MCDA package before adding; avoid `pm4py` (AGPL).
- **Ask what people actually bring.** Usage of app.latris.app and the
  connector outranks this list; revisit the order when we have it.

## Next — about a week each: a free library, or real design work

| Model / layer | How | Note |
|---|---|---|
| **Influence diagram** ([#42](https://github.com/Shannon-Bengtson/latris/issues/42)) | Policy enumeration over a `pgmpy` BN for small models; or `pyAgrum` (check licence) | Builds on the decision tree |
| **Structural equation / path models** ([#47](https://github.com/Shannon-Bengtson/latris/issues/47)) | `semopy` (check licence) | Extends DAG effect estimation to latent variables |
| **Scenarios**: cross-impact balance + morphological box ([#48](https://github.com/Shannon-Bengtson/latris/issues/48)) | numpy | Foresight audience |
| **Actor models**: power–interest grid + network analysis ([#49](https://github.com/Shannon-Bengtson/latris/issues/49)) | `networkx` | Gives the `actor` kind a use |
| **Realist CMO / outcome mapping** ([#50](https://github.com/Shannon-Bengtson/latris/issues/50)) | Structure | Pairs with process tracing on the theory of change |
| **GSN** as a vocabulary over the argument map ([#46](https://github.com/Shannon-Bengtson/latris/issues/46)) | Reuses the argument map | Not placed in the order of work yet |

## Models that can be called

Predict — an input/output contract and a stateless run for every type with a
forward calculation — is designed in [PREDICT.md](PREDICT.md), and the
equation model in [EQUATION_MODEL.md](EQUATION_MODEL.md). Open work on them:

- **Uncertainty bands on a prediction** ([#41](https://github.com/Shannon-Bengtson/latris/issues/41)): each type's ranges
  are one uncertainty problem (`Formalism.problem`, #151), so bands can be drawn
  from it by the shared Monte Carlo rather than per type.
- **Time-series forcing for SD** ([#40](https://github.com/Shannon-Bengtson/latris/issues/40)): a series
  input declared in the contract and interpolated against `TIME`; waits until
  someone needs it.

Guardrails: out-of-range inputs are reported, not clamped; forward evaluation
only (SD calibration is `latris sd calibrate`, [#35](https://github.com/Shannon-Bengtson/latris/issues/35); data assimilation is separate work);
every formula and parameter stays one a person can source, check and challenge.

## Easy, but needs a decision first ([#54](https://github.com/Shannon-Bengtson/latris/issues/54))

- **`DoWhy` (MIT)** — refutation tests on top of DAG effect estimation; heavy dependency, so
  `statsmodels` first.
- **MDP value iteration** — trivial maths, narrow audience.
- **Fishbone** — better as a CLD template than a type.
- **State machine, flowchart, Petri net, HMM** — weak fit with the causal
  and evidence core.

## Not doing

Agent-based models (`Mesa`), causal discovery / structure learning,
black-box predictors. (Predict runs inspectable models on new inputs; it is not a
black-box predictor.)

## Groundwork, then depth

Deepening the model types (more analyses on each, more ways to give a value, formats to exchange models
in) mostly fits the plugin contract as it is. Some of it meets a seam that doesn't exist yet, and built
without it each type would grow its own answer. So those seams come before the work that needs them
([#203](https://github.com/Shannon-Bengtson/latris/issues/203) maps which work needs which; it is not a gate on
the rest):

- **"A formalism is one module" made true** ([#153](https://github.com/Shannon-Bengtson/latris/issues/153)),
  so new work lands on the plugin and not in per-type tables in shared code.
- **A hook for interchange formats** ([#199](https://github.com/Shannon-Bengtson/latris/issues/199)): a format
  translates to and from the build spec, so every import is checked and recorded like any build. The
  XMILE / Vensim import (item 1 below) is built on it.
- **One shared model for how a probability is given** ([#200](https://github.com/Shannon-Bengtson/latris/issues/200)):
  a rate and a time, repairable, periodically tested; for the fault tree, bow-tie and event tree together.
- **A decision: several models of one type in a project**
  ([#202](https://github.com/Shannon-Bengtson/latris/issues/202)), before anything that sums or chains
  across trees, and before the next item.
- **A value read from another model's result** ([#201](https://github.com/Shannon-Bengtson/latris/issues/201)):
  the one mechanism behind an event-tree heading taken from a fault tree
  ([#142](https://github.com/Shannon-Bengtson/latris/issues/142)) and the links like it.

The extension work is listed by model type in
[#249](https://github.com/Shannon-Bengtson/latris/issues/249); each issue there says which of these it
waits on, if any, and the open defects listed there come before new numerical depth. The order of work
below stands, behind the groundwork its items need.

## Order of work

1. **XMILE / Vensim import** ([#39](https://github.com/Shannon-Bengtson/latris/issues/39)) (decided 2026-11-25 — the "off the roadmap" line in
   FOUNDATIONS.md is reversed): import SD models via `PySD` (MIT), the adoption
   way for SD users to bring existing Stella/Vensim models. Before committing an
   implementation, validate real-world export fidelity (arrays/subscripts, lookup
   tables, units) on genuine Stella and Vensim files — Latris SD is scalar-only
   today, so the first importer defines the honest subset it accepts and refuses
   the rest loudly rather than degrading silently.
2. **SD policy search**: on the calibration machinery (`latris sd calibrate`), a
   payoff to optimise rather than data to match.
3. **Correlated uncertainty, generally** ([#36](https://github.com/Shannon-Bengtson/latris/issues/36)): every type now samples
   through one Monte Carlo (`operations/monte_carlo.draw`, rank-correlated where a
   problem has correlations; #151), and `latris range correlate` is one command,
   so a type takes correlations by setting `ProblemSource.correlated` and carrying
   them in its problem. Open: doing that for the risk types, SD and Bayesian
   networks, and whether a Gaussian copula should replace the Iman–Conover pairing.
4. **Utility functions on decision trees** ([#37](https://github.com/Shannon-Bengtson/latris/issues/37)): a one-attribute utility
   transform on payoffs (exponential, power), stated on the model, so DT and
   Markov evaluations can reflect risk attitude — reported alongside the
   risk-neutral result, never instead of it.
5. **Effect estimation beyond outcome regression** (done): model-based standard errors beside HC3
   ([#103](https://github.com/Shannon-Bengtson/latris/issues/103)), then the hand-off
   ([#104](https://github.com/Shannon-Bengtson/latris/issues/104)): an estimation brief (`latris analyse
   brief`: estimand, adjustment set, what to leave out, model commit) for an external analysis to run, and
   the estimate it returns recorded beside Latris's own (`record-estimate`), unverified until reviewed.
   IP weighting, standardization and g-estimation run outside Latris rather than being built in: they are
   standard methods on a dataset, while the DAG and its adjustment set are what Latris adds. The same
   principle guides the rest of this list: build the numerical analyses that work on a model's own
   structure, and hand off the ones that work only on a dataset.
6. **Risk and safety follow-ups**, alongside the list above: what the safety replications showed the
   risk types lack. A bow-tie's target frequency and the risk reduction still needed
   ([#138](https://github.com/Shannon-Bengtson/latris/issues/138)), each threat's contribution and the
   frequency without the barriers ([#139](https://github.com/Shannon-Bengtson/latris/issues/139)), an event
   tree heading's probability taken from a fault tree
   ([#142](https://github.com/Shannon-Bengtson/latris/issues/142)), and common causes in fault trees and
   bow-ties ([#123](https://github.com/Shannon-Bengtson/latris/issues/123)), in two steps. First, say where
   independence is assumed: when a path has two or more barriers, or a cut set two or more events, the
   result and the report state that they are taken as independent, and the handover check
   (`latris gate communicate`) lists it as something to confirm or record as an assumption. Then a
   common-cause group: a named set of events or barriers with a beta factor (the share of failures that
   take out the whole group), applied in the analysis and in the Monte Carlo. The beta factor is the only
   common-cause model planned. Not ranked among themselves yet.
7. Then the "Next" table above, and predict's follow-ups.

Registry statuses follow this plan: influence diagram and GSN are `roadmap` (GSN as a
vocabulary over the argument map, ARGUMENT_MAP.md → "GSN, later"). Process tracing is an
analysis on the theory of change, not a type of its own, so it isn't registered separately.

## The library: checked models you can reuse

The library's models come with their source and results someone compared with the original. When one
becomes your project, that should travel with it and stay apart from what you have reviewed yourself:

- **Inherited kept apart from reviewed here** ([#114](https://github.com/Shannon-Bengtson/latris/issues/114)):
  each loaded item keeps where it came from; reports count inherited, reviewed-here and added-here
  separately; a project is told when its library model has since been corrected.
- **How well the textbook models' links are sourced** ([#115](https://github.com/Shannon-Bengtson/latris/issues/115)):
  they are checked on results; count the links with a source checked against a quoted passage.

Not placed in the order of work yet.

## Not yet decided

- **Arrays / subscripts for SD** ([#52](https://github.com/Shannon-Bengtson/latris/issues/52)). Latris SD is scalar-only. The XMILE
  fidelity check ([#39](https://github.com/Shannon-Bengtson/latris/issues/39)) comes first: real imported models lean on
  subscripts, and the check sizes how urgent this is.
- **Continuous / hybrid BN nodes** ([#53](https://github.com/Shannon-Bengtson/latris/issues/53)). Watching, not building: discrete nodes and
  Noisy-OR suit elicited, defensible models. The influence diagram ([#42](https://github.com/Shannon-Bengtson/latris/issues/42)) and BN EVPI ([#43](https://github.com/Shannon-Bengtson/latris/issues/43)) come first.

## Out of scope by design

Structure learning (see `latris capabilities`, `excluded_by_design`),
agent-based models, dynamic fault-tree gates, AHP and outranking MCDA
variants, conjoint analysis, and Excel-native modelling (the `latris data`
round-trip plus predict covers that workflow). Common-cause failure was on
this list until [#123](https://github.com/Shannon-Bengtson/latris/issues/123):
a fault tree or bow-tie whose redundant barriers share a cause looks better
protected than it is, so a common-cause group is now in the order of work
(item 6).
