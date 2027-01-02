# Workflow structure: stages, steps, tracks and areas

*Proposed 2026-11-27; built: the registry, the steps on analyses and edit
operations ([#60](https://github.com/Shannon-Bengtson/latris/issues/60)), the
values checkpoint reading them ([#61](https://github.com/Shannon-Bengtson/latris/issues/61)),
reports and model-type help grouped by step
([#62](https://github.com/Shannon-Bengtson/latris/issues/62)), and the places of
every command, route and help topic
([#63](https://github.com/Shannon-Bengtson/latris/issues/63)). The code
(`schema/workflow.py`) is the truth now; the "Why" below describes the state
before it. The Test stage and the Checks track were added on 2026-12-04
([#148](https://github.com/Shannon-Bengtson/latris/issues/148); design in
[MODEL_TESTING.md](MODEL_TESTING.md)). Areas were added on 2026-12-23
([#444](https://github.com/Shannon-Bengtson/latris/issues/444)).*

One structure that every surface reads: the CLI, the server, reports, help,
editors built on the server, and chat tools. Today the modelling stages are
written down separately in several places, and nothing below a stage is
named, so each surface groups things its own way or not at all.

## Why

- latris registers 38 kinds of analysis result and 57 per-model-type edit
  operations. They are named by model type and method (`monte_carlo_sd`,
  `psa_markov`, `set_ft_uncertainty`), so the same step appears under many
  names.
- Surfaces that need to group them guess from names. The values checkpoint
  matches the word "sensitivity" and misses 7 of 9 sensitivity analyses
  (#61).
- Reports and generated analysis forms list results in registration order.
  Help topics use four different headings for the same kind of analysis.
- The stages themselves are defined in four places: the checkpoints
  (`operations/checkpoints.py`), the readiness transitions
  (`operations/readiness.py`), the help topics' categories, and each
  editor's own list.

## The structure

Three kinds of thing, each a fixed list:

- A **stage** is a phase of modelling, in order.
- A **step** is a part of one stage.
- A **track** runs alongside every stage. It holds what can happen at any
  point: citing a source, challenging a link, saving a version.

Everything a person or an agent can do sits at exactly one place: a track, a
step, or a stage as a whole (when it serves every step of that stage, like
listing a stage's recorded results). Names are technical nouns, the same
everywhere a person reads them. Ids are short.

### Stages and steps

| Stage | Step | Id | What it covers |
|---|---|---|---|
| **Frame** | Question and scope | `frame.question` | The question, the decision it informs, the boundary |
| | Audience | `frame.audience` | Who reads the result and what they will push on |
| | Model type selection | `frame.model_type` | Which model types, and why |
| **Build** | Structure | `build.structure` | Factors, links, polarity, descriptions, which elements each model type includes |
| **Formalise** | Definitions | `formalise.definitions` | Which elements a model type has, what kind each is, model-wide settings |
| | Values | `formalise.values` | Quantities on elements: probabilities, tables, equations, payoffs, weights, ratings |
| | Ranges | `formalise.ranges` | How uncertain each value is, and correlations between them |
| | Scenarios | `formalise.scenarios` | Named sets of alternative values |
| **Analyse** | Structural analysis | `analyse.structural` | What the model's shape implies, with no values: loops, paths, identification |
| | Base-case analysis | `analyse.base_case` | The model's result from the values as set |
| | Option comparison | `analyse.options` | Which of the options a person could choose is better |
| | Uncertainty analysis | `analyse.uncertainty` | How uncertain the result is |
| | Sensitivity analysis | `analyse.sensitivity` | Which inputs drive the result |
| | Estimation from data | `analyse.estimation` | What a dataset says about an effect |
| **Test** | Verification | `test.verification` | The model against its own specification: units, numerical settings, conservation |
| | Behaviour tests | `test.behaviour` | The model against what a person says it must do, with no data |
| | Tests against data | `test.data` | The model against observations it was not fitted to |
| | Comparison tests | `test.comparison` | The model against a result from somewhere else: a publication, another model, another version |
| | Tests against outcomes | `test.outcomes` | The model against an outcome that has not happened yet |
| **Interpret** | Findings | `interpret.findings` | Claims the results support |
| | Interpretation | `interpret.interpretation` | The written sections: answer, confidence, limits, open questions |
| **Communicate** | Report | `communicate.report` | The report and its exports |
| | Diagram | `communicate.diagram` | The model's picture |
| | Sharing | `communicate.sharing` | Links to a model and copies of it, including the model as a file |
| **Use** | Contract | `use.contract` | The model's inputs and outputs, pinned to a version |
| | Prediction | `use.prediction` | Outputs for given inputs, from code or a pipeline |

A surface built on latris may register steps of its own under a stage (an
editor's presentation formats under Communicate, for example). It may not
add stages or tracks.

### Tracks

| Track | Id | What it acts on |
|---|---|---|
| AI assistance | `ai` | AI proposals and chains, and checkpoints |
| References | `references` | Sources, citations, source checks, extracts, provenance records |
| Data | `data` | Datasets themselves: upload, cleaning, versions |
| Review and challenge | `review` | A person's judgment of the work: challenges, maturity, review packs, sign-offs |
| Checks | `checks` | Whether the model is well-formed and ready to run |
| Versions and history | `versions` | Milestones, alternatives, undo, comparing versions |
| Project | `project` | Everything that is not modelling: creating and opening projects, access and sync, display and layout, reference and help |

The Checks track was called "Verification and validation" (`validation`)
until the Test stage existed. It never held validation: it holds what is
needed while building, at every stage (the structure check, coherence,
integrity, the gates). Holding the model against a criterion and recording
whether it held is the Test stage. Place ids are declared in code and not
stored in projects, so the rename needs no migration; an app reading an
older latris treats `validation` as `checks`.

### Areas

An **area** is a named grouping of stages, or of one track, in order: the
parts of a project a person comes to it for (its data, its sources, the
model, what is made from the model for readers, the model called from code,
its versions). A surface that leads with those parts reads them from here
(`WorkflowStructure.areas`, served by `GET /api/workflow` and `latris
capabilities`) instead of inventing its own grouping and names.

| Area | Id | Holds |
|---|---|---|
| Data | `data` | track `data` |
| References | `references` | track `references` |
| Model | `model` | stages `frame`, `build`, `formalise`, `analyse`, `test`, `interpret` |
| Communicate | `communicate` | stage `communicate` |
| Use | `use` | stage `use` |
| Versions and history | `versions` | track `versions` |

- An area holds stages, or one track, never both. Every stage is in exactly
  one area, and an area keeps the stages' own order.
- An area that holds one stage or one track takes that stage's or track's
  name and description, read from it and not written twice.
- The tracks that run across everything (`ai`, `review`, `checks`,
  `project`) are in no area.
- Areas change nothing about places: a command or route still sits at a
  step, a stage, a track or composite, and its area follows from that
  (`area_of(place)`: the area of a step, stage or track; none for a track in
  no area and for composite).
- Areas are registry only, never stored in a project. A surface may add
  steps under a stage, but may not add an area or move a stage between
  areas.

A **checkpoint** is where an AI building a model stops and asks the person
(`latris checkpoint show | record | skip | pace`), one per stage boundary.
Checkpoints exist only when an AI is building, so they are in the AI
assistance track, each tied to the stage it closes.

## Rules: how anything is placed

The lists are mutually exclusive and exhaustive because placement is a fixed
sequence of tests, not a judgment. Take the tests in order; the first that
holds decides, and the last in each sequence catches everything left. The
tests look at what an action acts on, writes and varies, never at its name
or its model type.

**Composite first.** An action that carries out several placed actions in
one call (building from a spec file, importing a model from another tool, a
chat tool that applies a batch of changes) has no place of its own. It
declares itself a composite, and each action inside it is placed by the
rules below.

**Track or stage**, by what the action acts on:

1. An AI proposal, chain or checkpoint → AI assistance.
2. A source, citation, source check or provenance record → References.
3. A dataset itself (not an analysis that reads one) → Data.
4. A person's judgment of the work → Review and challenge.
5. A check that the model is well-formed or ready to run → Checks.
6. A version, or the history → Versions and history.
7. Nothing in the model's content (the project, access, sync, display,
   reference) → Project.
8. Otherwise it is in a stage.

**Which stage**, by what the action writes or produces. Reading something
is placed with the thing read.

1. It serves the model to code (inputs in, outputs out) → Use.
2. It renders the model for a reader, or hands it over → Communicate.
3. It writes claims or text about results → Interpret.
4. It holds the model against a criterion and records whether the criterion
   held → Test.
5. It computes a result from the model, changing nothing in it (whether the
   result is recorded or not) → Analyse.
6. It writes a model type's own content → Formalise.
7. It writes the shared map → Build.
8. Otherwise: the project's question, scope, audience or choice of model
   types → Frame.

Test 5 is why fitting values from data (learning a Bayesian network's
tables, calibrating a simulation) is Formalise, not Analyse: it writes
values. An analysis that reads a dataset and records an estimate is
Analyse.

**Which Test step**, first that holds:

1. The criterion is an outcome not yet observed → Tests against outcomes.
2. It reads a dataset → Tests against data.
3. The criterion is a result from another source or model → Comparison
   tests.
4. The criterion is a person's stated expectation → Behaviour tests.
5. Otherwise (the criterion follows from the model's own specification) →
   Verification.

A command that works on tests of every kind (`latris test list`, `run`,
`confirm`) sits at the stage as a whole; a test's own step is its kind's
(`operations/test_kinds`).

**Which Analyse step:**

1. It reads a dataset → Estimation from data.
2. It reads no values (only structure, definitions and evidence) →
   Structural analysis.
3. It compares alternatives a person could choose between (options,
   strategies, scenarios) → Option comparison.
4. It varies inputs one by one, or attributes the result's variation to each
   input → Sensitivity analysis.
5. It samples the uncertain inputs together and reports the spread of the
   result → Uncertainty analysis.
6. Otherwise: one result from the values as set → Base-case analysis.

**Which Formalise step:**

1. It stores a named alternative to values already set → Scenarios.
2. It says how uncertain a value is: a distribution, bounds, a correlation →
   Ranges.
3. It sets a quantity on one element of the model (a number, equation,
   table, rating or assessment on a factor, link, node, state or option) →
   Values.
4. Otherwise: which elements exist, what kind each is, and model-wide
   settings → Definitions.

An action with secondary outputs or mixed fields (a decision tree's
rollback also reports thresholds; an MCDA criterion has a direction and a
weight) is placed by the first test it meets, once.

A causal type's link value is placed the same way, on `Formalism.link_attribute_step`: a CLD
link's polarity is part of the structure (Build), an FCM link's weight a quantity on it
(Formalise › Values). The surface manifest carries it with the type (`link_attribute`), and the
weight has its own route (`POST /api/fcm/weight`) so the route and `latris fcm set-weight` agree.

## Where the terms come from

- **Uncertainty analysis and sensitivity analysis** follow Saltelli's
  definitions: uncertainty analysis characterises how uncertain the output
  is; sensitivity analysis apportions that uncertainty to the inputs. Health
  economics calls sampling the inputs "probabilistic sensitivity analysis";
  by these definitions it is uncertainty analysis, and reports and help say
  "also known as probabilistic sensitivity analysis".
- **Base-case analysis** is the health-economics and decision-analysis term
  for the result from the values as set. "Evaluation" is avoided: in
  modelling practice "model evaluation" means testing whether a model is fit
  for purpose.
- **Test** and its steps follow the kinds of test the good-practice
  frameworks separate (ISPOR-SMDM: verification, external, cross and
  predictive validity; TRACE: implementation verification, model output
  verification, model output corroboration; Forrester and Senge's tests for
  system dynamics). Latris says "tested", never "valid" or "validated": no
  set of tests establishes that ([MODEL_TESTING.md](MODEL_TESTING.md)).
- **The stages** follow the sequence those frameworks share: problem
  formulation (Frame), conceptual model (Build), parameterisation
  (Formalise), model analysis (Analyse), model evaluation (Test), and
  application (Use).
- **Values and Ranges** follow the ISPOR-SMDM modelling guidance, which
  treats point values and parameter uncertainty as one process and keeps
  structural uncertainty separate (here, alternatives in the Versions
  track).

Sources to cite when this is built: Saltelli et al. (2008, 2019) on
sensitivity analysis; Grimm et al. (2014) on TRACE; Briggs et al. (2012),
ISPOR-SMDM Task Force report 6.

## Classification

Each placement follows from the rules.

### Analyses (49 result kinds, plus three that record nothing)

| Step | Result kinds |
|---|---|
| Structural analysis | `toc-pathways`, `<type>-influence` (influence and dependence) and `<type>-network` (network measures), for each type that is the whole map; and, recording no result, find loops, trace effects, causal identification |
| Base-case analysis | `sd-simulation`, `sd-loops`, `bn-query`, `bn-explanation`, `toc-process-trace`, `ft-analysis`, `bt-analysis`, `et-analysis`, `ach-analysis`, `argument-analysis`, `eq-evaluation`, `fcm-inference`, `fcm-indices` |
| Option comparison | `mcda-analysis`, `dt-analysis`, `markov-analysis`, `sd-options`, `bn-options` |
| Uncertainty analysis | `sd-monte-carlo`, `bn-monte-carlo`, `ft-monte-carlo`, `bt-monte-carlo`, `et-monte-carlo`, `eq-monte-carlo`, `dt-psa`, `markov-psa` |
| Sensitivity analysis | `sd-sensitivity`, `bn-sensitivity`, `eq-sweep`, `sd-gsa`, `bn-gsa`, `ft-gsa`, `bt-gsa`, `et-gsa`, `dt-gsa`, `markov-gsa`, `eq-gsa`, `ft-tornado`, `bt-tornado`, `et-tornado`, `dt-tornado`, `markov-tornado`, `eq-tornado` |
| Estimation from data | `dag-estimate`, `dag-external-estimate`, `toc-impact`, `sd-calibration`, `markov-survival` |

1 + 13 + 5 + 8 + 17 + 5 = 49.

- MCDA, decision trees and Markov cost-effectiveness compare strategies, so
  they are option comparison. Competing hypotheses are not choices, so that
  analysis is base-case.
- Loop dominance and process tracing compute from values, so they are
  base-case, not structural.
- The argument-map analysis reads each claim's assessment, a value, so it is
  base-case.

### Formalise operations (59)

| Model type | Definitions | Values | Ranges | Scenarios |
|---|---|---|---|---|
| System dynamics | settings, role | initial value, constant, equation, table | uncertainty | scenario |
| Bayesian network | states | probability table, noisy-or, tables learned from data | table uncertainty | scenario |
| Theory of change | level | prior, test | | |
| Fault tree | event, gate | probability | uncertainty | |
| Bow-tie | element, barrier | frequency | uncertainty | |
| Event tree | element, order, sequence | probability, frequency | uncertainty | |
| MCDA | element | criterion, score | | |
| Competing hypotheses | element, item | rating | | |
| Decision tree | settings, element, uncertainty (which chance nodes share one) | branch, payoff | correlation, range | |
| Markov | settings, element | transition, hazard, reward, start | correlation, range | |
| Argument map | element, link | claim | | |
| Equation model | | value, formula | uncertainty | scenario |

### Command groups

| Place | CLI commands today |
|---|---|
| Composite | `build` (from a spec) |
| AI assistance | `ai`, `checkpoint`, `completeness` |
| References | `evidence`, `ref`, `provenance`, and the provenance records: `assumption`, `decision`, `question`, `exclusion`, `session` |
| Data | `data` |
| Review and challenge | `challenge`, `mature`, `signoff` |
| Checks | `check` |
| Versions and history | `version`, `status`, `log`, `diff` |
| Project | `init`, `doctor`, `sync`, `docs`, `capabilities`, `foundations`, `replicate` |
| Frame | `project` (the foundation: question, scope, audience) |
| Build | `node`, `edge`, `attr`, `mapping`, `view` |
| Formalise, Analyse | each model type's group (`bn`, `sd`, `ft`…), by subcommand; `scenario` (Scenarios) |
| Analyse | `analyse` (structural, and estimation), `results` (the stage as a whole) |
| Test | `test` (the stage as a whole), `prediction` (tests against outcomes) |
| Interpret | `finding`, `interpret` |
| Communicate | `export`, `link` |
| Use | `contract`, `predict` |

`session` (a session with people: a workshop, an interview, an expert
elicitation) needs no place of its own: its record of who said what is
References, as `contribution` is.

## Does planned work fit?

Checked 2026-11-27 against every open issue and the roadmap. Nothing needs a
new stage, step or track.

| Planned | Place |
|---|---|
| New model types: influence diagrams (#42), structural equation models (#47), scenarios (#48), actor models (#49), realist CMO (#50) | Their operations and analyses fall into the existing Formalise and Analyse steps |
| BN ranked nodes (#44), continuous nodes (#53); SD arrays (#52), time-series forcing (#40); utility functions (#37); GSN vocabulary (#46) | Formalise: definitions or values |
| Correlated uncertainty (#36) | Formalise: ranges |
| Fitting a path model (#47) | Formalise: values (it writes values from data); its fit statistics are Test: tests against data |
| Expected value of information (#43) | Sensitivity analysis when per input, uncertainty analysis when overall |
| MDP value iteration (#54) | Option comparison |
| Refutation tests (#54) | Test: tests against data |
| Loop dominance for large models (#45) | Base-case analysis (unchanged) |
| Uncertainty bands on a prediction (#41) | Use: prediction |
| Import XMILE / Vensim (#39) | Composite |
| Share-link fidelity (#55) | Communicate: sharing |
| Elicitation in reports (#56) | Communicate: report |
| AI boundary prompts (#57), prompt caching (#58) | AI assistance |
| Per-cell history (#59) | Versions and history |

## How it is enforced

Everything a person or an agent can invoke declares its place, and a test
fails for anything that doesn't, or that uses an id not in the registry.

1. **The registry.** One module in `schema/` holds the stages, steps and
   tracks: id, name, order, one-line description. Nothing else spells them.
2. **Analyses.** `ResultKind` gains a required `step`.
3. **Edit operations.** `ChatOp` gains a required `step`.
4. **CLI commands and server routes.** Each module declares `PLACE`: one
   place, or a place per function with a module default
   (`operations/places.py`). A route built from an operation's spec, or by a
   shared factory, carries its own (`x-latris-place`): `<type> analyse`
   (`operations/specs/_formalism.analyse_op`) takes the step of the type's
   main analysis, so `POST /api/mcda/analyse` is option comparison and
   `POST /api/ft/analyse` base-case. The server writes every route's
   place into its OpenAPI entry; `latris capabilities` lists every command
   with its place; the CLI reference opens with a generated index by place.
   A composite also declares what it can carry out (`CARRIES`).
5. **Help topics.** The header names a place (`place:`), by the topic's
   subject. Model-type topics are at model type selection, where people read
   what each type is for. The older free-text `category` stays until the app
   groups by place.
6. **Checkpoints and gates.** Both read stages from the registry. The
   values checkpoint finds sensitivity analyses by step (fixes #61).
7. **Capabilities.** `latris capabilities` and `GET /api/analyses` serve the
   place with each entry, and the registry itself, so a surface generating
   from them groups the same way with no list of its own.

What does not change: CLI command names, routes, result-kind ids, the
package layout (one module per model type), and the method named in a
report's Methods section. A place is a label, not a rename.

One older label stays as it is, because it is stored in people's projects:

- **`AnalysisRun.purpose`** is recorded on every run in people's projects,
  with values from before this structure (Monte Carlo and MCDA runs are
  recorded as `sensitivity-analysis`). It is a stored format and isn't
  changed. A run's step comes from its result kind.

Readiness transitions name stages by registry id, from `frame → build` (they
started at `home`, the app's project landing, until the app showed Frame as a
stage; an app reading an older latris treats `home` as `frame`).

## What each surface does with it

- **Report.** Results grouped by step in the order above, step name as the
  heading, method in each result's own heading. A step with no results is
  left out. The analysis catalog lists analyses in the same order.
- **Help.** Every model-type topic heads its analyses with the step names,
  in order, with the method in parentheses ("Uncertainty analysis
  (probabilistic sensitivity analysis)"); a test keeps them aligned.
  Building a model stays under each topic's own headings. The workflow
  overview describes the eight stages and the tracks.
- **Editors.** Stage navigation, analysis forms and result lists come from
  the registry.
- **Chat tools.** Generated per step, not per model type and method, so the
  tool list is short and stops changing when a model type is added.
- **Usage data.** Events can be counted by place.

## Order of work

1. Registry, `step` on analyses and operations, tests, the checkpoint fix,
   capabilities (#60, #61).
2. CLI commands, routes and help topics declare theirs (#63).
3. Report grouping and help headings (#62).
4. Surfaces built on latris switch to reading it.
