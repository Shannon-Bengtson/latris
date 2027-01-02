# Architecture

## Three-layer architecture

The architecture is a **three-layer model** with a separate mapping
registry, not a single universal graph. The earlier framing — "every model
type shares the same structural skeleton" — is partly right and partly an
elegant lie. Many formalisms share a graph-shaped substrate and a common
reasoning/evidence workflow, but CLDs, BNs, causal DAGs, system dynamics,
bow ties, and fault trees have **different formal semantics that matter
early**.

### Layer 1 — Universal substrate

Meta-information *about* modelling, not *of* the model. This layer is
universal because evidence that "community trust" affects "compliance" is a
claim supported by citations and review, regardless of whether it appears as
a CLD edge, a BN arc, or a bow-tie threat pathway.

Contents: project foundation, entity identity, citations/evidence, relational
provenance (origin, check, rationale), challenge logs, contested/minority views,
assumptions, decisions, sign-offs, sessions, questions, exclusions,
predictions register, who checked what and when, version history
(Git-backed), AI interaction history, generated pack content.


### Layer 2 — Typed conceptual layer (the lingua franca)

People and the AI see this layer as the **model map**: the factors and links every model type is
drawn from. Use that name in anything a person or a prompt reads (help topics, CLI help, reports,
prompts). In code it is `Substrate` (`schema/substrate.py`, stored under `substrate/conceptual.yaml`
— a frozen on-disk name); "substrate" in these engineering docs means this layer unless it says
"Layer 1".

**No model type is the base layer.** The model map is not a causal loop diagram with other types on
top: a project with no type selected is read as none, its links are general (`relation`), and nothing
falls back to CLD. The causal types (CLD, DAG, FCM) are *whole-map* types — once selected, they read
every factor and mechanism link on the map — which is a property of those views, not of the map.
Never write `selected_model_types or ["cld"]`; see SCHEMA_NOTES.md → "The model map is formalism-free".

A **structured pre-formal model**: general enough to sit upstream of any
specific formalism, but disciplined enough that downstream formalisation is
not a fantasy. It is not a CLD. It is not a free-form concept map. It is a
controlled, typed conceptual graph with node types, relation types,
directionality status, formalisability flags, and definitions.

Three design principles: (1) evolvable ontology (file format supports
migration), (2) typed, not loose (not a free-form whiteboard), (3)
pre-formal, not informal (where *structured reasoning* preceding a model
lives).

### Layer 3 — Formal model views (projections, not conversions)

Each formalism is a **projection** of the conceptual layer — a disciplined
derivation that enforces the formalism's own rules. "Projection" is
deliberately different from "conversion": projections drop, specialise,
split, and merge nodes as needed.

Layer-3 membership is governed by the **inspectability test** (Latris
principle 5 — a formal view belongs only if every step of its reasoning
can be inspected, evidenced, challenged, and defended): This admits both *structural* views
(the graph is the model) and *parameterized-but-legible* views (structure
plus fitted/elicited numbers, where each coefficient is itself a
defensible claim — e.g. regression). It excludes black-box predictors
(random forests, gradient boosting, neural nets) by design — they are
runnable but not inspectable. Monte Carlo / PSA / EVPI is a cross-cutting
*analysis layer* over any parameterized view, not a view in this table.

| Formal view | What the projection enforces / adds | Status |
|---|---|---|
| Concept map | Raw conceptual layer rendered directly | v1 qualitative |
| CLD | Polarity (+/-); cycles allowed; loop detection + classification, polarity propagation, centrality | v1 qualitative |
| DAG (incl. BN structure, causal-DAG structure) | Acyclicity; directionality mandatory; d-separation, Markov blanket, path enumeration, adjustment sets | v1 qualitative |
| BN quantitative | State spaces, CPTs, inference | stable (built) |
| SD quantitative | Stocks, flows, auxiliaries, constants (view roles); unit-checked equations (pint); table functions; deterministic ODE simulation (scipy) | stable (built) |
| Causal DAG with identification | Observed/unobserved, adjustment sets | merging into DAG |
| Regression (linear/logistic/GLM) | DAG with fitted/elicited edge coefficients; quantifies DAG edges | not currently planned |
| Markov Cohort Model | States and strategies (roles); per-strategy transition probabilities on links, per-state costs and utilities, any of them for a range of cycles, by time since the start or in the state (tunnel states); probabilities from survival distributions (Weibull, Gompertz, exponential); cohort trace, discounting, half-cycle correction or counting at each cycle's start or end, incremental cost-effectiveness (ICERs, dominance, NMB) | stable (built) |
| Influence Diagram | Decision + chance + utility nodes, informational arcs | on the roadmap |
| Decision Tree | Decision, chance and terminal nodes (roles); branches as links with labels, probabilities and values; rollback to the optimal strategy, EVPI per uncertainty, probability thresholds | stable (built) |
| Event Tree | Initiating event → ordered yes/no headings → end states (roles; tree stored as data and checked complete); conditional branch probabilities, sequence and end-state frequencies | stable (built) |
| Fishbone / Ishikawa | Categorised cause branches converging on effect | not currently planned |
| Theory of Change | Input → activity → output → short/long-term outcome → impact levels (view roles); acyclic, forward-only results chain; pathway enumeration with per-link evidence status and assumptions | stable (built) |
| Argument Map | Conclusion, claims and question (roles); links carry relation, reason, warrant and qualifier; grounded labelling: stands / defeated / undecided, linchpins, unanswered objections | stable (built) |
| Equation Model | Inputs, parameters, computed quantities and outputs (roles); values with units and a valid range, formulas checked dimensionally (pint, the SD evaluator without the clock); scenarios, input sweeps, Monte Carlo, and the shared tornado and global sensitivity on its ranges ([design](EQUATION_MODEL.md)) | stable (built) |
| Fuzzy Cognitive Map | CLD with edge weights in [−1, +1]; steady-state inference | v1 semi-quantitative |
| Flowchart | Activity-decision-outcome process flow | not currently planned |
| State Machine | States and guarded transitions | not currently planned |
| Bow-Tie | Threat → prevention barriers → top event → mitigation barriers → consequence, escalation factors and their controls (view roles); barrier type/status/owner/PFD; line flags and LOPA frequencies | stable (built) |
| Fault Tree | Top event → gates (AND / OR / k-of-n vote, stored on the event) → basic events (view roles); minimal cut sets, exact top-event probability (BDD), Birnbaum / Fussell–Vesely / RAW importance with provenance | stable (built) |
| Petri Net | Bipartite places + transitions, token semantics | not currently planned |
| MCDA | Options × criteria (roles); swing weights, directions and scales; additive value ranking, dominance, weight rank-reversal thresholds | stable (built) |
| ACH | Hypotheses × evidence items (roles); CC–II ratings, credibility and relevance; weighted inconsistency, diagnosticity, linchpins with source checks | stable (built) |

### Mapping registry

Cross-formalism coherence is maintained by an explicit **mapping registry**
— a first-class data-model object, not implicit identity. Expected
cardinalities: one-to-many, many-to-one, and one-to-none are normal.
AI proposes mappings; human approves/edits.

Membership default: every factor and link is in every chosen model type
(`views.auto_project` maps what isn't mapped yet when a type is opened)
unless a person leaves it out. Leaving out is recorded in the registry
(`MappingRegistry.left_out`, with an optional reason) so auto-projection
never undoes it; mapping the element again clears it. A view holds a link
only with both its ends.

**What is left out of a type is out of it for every reader**
(`operations/membership.py`, the one rule for what a model type is made
of). `membership.members` and `membership.check_scope` never include a
factor or link left out of the type, nor a link with an end left out,
whether or not anything is mapped to the type yet and whether or not it
shares its map with another: a type that would read the whole map reads the
whole map without them, and a Bayesian network or simulation doesn't count a
factor left out of it however many states, roles or tables the factor holds
there. So the structure check, result staleness, the interpretation's
claims, the report's diagrams and the engines read the same set, and a
cycle is cleared for a type that can't hold one by leaving a link out of
that type alone. Leaving out removes nothing: the factor's states, tables,
role and values are kept, and mapping it again restores the type as it was
(putting an element back into a type that still reads the whole map maps the
rest of the map with it, as opening the type does, so the type isn't reduced
to that one element).

**Nothing is computed quietly from what no longer fits.** A probability
table conditioned on a factor left out of the network, or along a link left
out of it, is not rewritten: the check reports it (`cpt_parent_left_out`,
naming the factor) and every computation on the network is refused
(`bn.network`) until the table is redone or the factor is put back. A system
dynamics equation that names a factor left out of the simulation is reported
the same way (`reference_left_out`) and the model doesn't compile, and a
Markov transition from a state still in the model along a link left out,
or to a state left out, is reported (`mk_transition_left_out`) and nothing
is computed until it is removed or put back, since its share of the cohort
would otherwise stay where it was. An equation model's formula that names
a quantity left out of it, or reads one along a link left out, is reported
(`eq_reference_left_out`) and nothing is computed until the formula is
changed or the quantity or link is put back; a quantity no formula needs is
simply not computed. A fault-tree gate with an input event,
or the link from one, left out is reported (`ft_input_left_out`) and the
tree isn't computed until it is put back: the gate was set over the inputs
it had, and what it should compute without one is not settled. The types
that keep their own elements
(a decision tree's nodes, a Markov model's states, an MCDA's options and
criteria, an ACH matrix, a fault tree's events, an event tree's, a
bow-tie's, a theory of change's levels, an argument map's claims) read
those elements without what was left out, and what is left is checked as
it stands: a chance node whose remaining branches don't sum to one, or a
sequence that ends in an end state left out, is reported like any other
gap (`tests/operations/test_left_out_own_elements.py`). An
analysis that reads the whole map on one type's behalf reads it without what
was left out of that type (`membership.without_left_out`): a fuzzy cognitive
map's run and indices, the effect a DAG identifies (`analyse estimate`
and its brief), and a whole-map type's network measures and influence
classes (`analyse network`, `analyse influence`:
`tests/operations/test_left_out_analyses.py`). The independences a DAG
implies, which its tests against data hold it to, are read as the graph
analyses read it (`membership.as_read`).

**A graph analysis is never independent of the model type.** The seven graph
analyses (`formalisms.GRAPH_ANALYSES`: `analyse loops`, `propagate`,
`drivers`, `paths`, `d-sep`, `blanket`, `adjustment-sets`) live in shared
code, but none of them reads the map as such. Each formalism names the ones
it accepts (`Formalism.graph_analyses`), and that declaration is the one
place the commands, their routes and their help read
(`formalisms.accepting`). An analysis runs inside one accepting type
(`analysis.reading_type`: the one named with `--type`, else the project's
only one; never a guess, and with no accepting type it doesn't run), on the
map as that type reads it (`membership.as_read`, which is
`membership.members`): without what was left out of it, and for a type whose
factors join it by holding its values (a Bayesian network's states) only
those factors and the links among them. Which of its links propagate,
drivers and paths walk is the type's too (`Formalism.analysis_links`): a
simulation's stocks and flows read as its loops read them, a theory of
change's causal links as its check reads them; a type that declares none
gives them its mechanism links (every link, for drivers). Every answer states the type read. The callers inside
Latris name theirs: a direction test and an implied-independence test their
test's type, a replication's graph measures the replication's.
`analyse loops` also says which types each loop lies in: not one a link of
the loop was left out of.

### Continuity, not portability

The right frame is **continuity**, not portability. What carries forward:
conceptual identity, evidence, provenance, challenge logs, assumptions,
version history. What requires human judgement on projection: directionality,
node role, semantic commitments. What doesn't carry forward: quantitative
parameters, formalism-specific constraints.

> **Many modelling workflows share an upstream conceptual structuring phase,
> and almost no tools preserve that phase — along with its evidence,
> reasoning, and review history — in a continuous, auditable way across
> downstream formal models. This tool does.**

### What git owns vs. what the schema owns

Because the substrate is git-backed, the schema deliberately delegates
to git anything git already carries: write timestamps (via ULIDs),
commit authors, branch parentage, and version history. The schema
records what only the schema can know: who checked a thing and when,
evidence audit axes, the responsible person (`author`), and event
timestamps semantically distinct from creation. The full rubric lives
in [`SCHEMA_NOTES.md`](./SCHEMA_NOTES.md) → "Layer ownership: git vs.
schema".

---

## Repository layout (modelling project)

The top level of a project; every file in it, with its schema model, is in
[`SCHEMA_NOTES.md`](SCHEMA_NOTES.md) → "Entity → file map", which a guard holds
to `repo/layout.py`.

```
project-name/
├── project.yaml        # problem statement, schema version, config
├── research-base/      # references and research notes
├── substrate/          # Layer 2: factors and links, their attributes, the mapping registry
├── views/              # Layer 3: one file per model type, its roles, parameters and contract
├── data/               # datasets, their versions and audit logs
├── analysis/           # recorded runs and results, findings, interpretation
├── tests/              # the tests of the model and their runs
├── provenance/         # the entries (evidence, assumptions, decisions, ...) and the other logs
├── ai/                 # the AI interaction log and project context
├── layout/             # canvas positions, excluded from semantic diffs
├── communicate/        # report, story and explorer configuration
├── reports/            # draft and (git-ignored) exports
└── .graph-tooling/     # schema version, lineage, milestones, local telemetry
```

Layout is a separate top-level folder, so moving a node on the canvas never
touches the model's meaning. Attributes are split per type for targeted diffs. The AI interaction
log is append-only JSONL for clean Git appends. Reports are tracked; exports
are disposable.

---

## The CLI ↔ GUI boundary contract

The Latris app (developed in the private app repo) reuses this core
through the Python API server. To keep that possible, the CLI remains
deliberately thin:

> A CLI command is one parse + one call into `operations/` + one print.
> No business logic in `cli/`.

Most commands are now built from an operation's declaration, so the parse
and the call are generated (see "Operations, described once").

The GUI's Python API server imports `operations/` directly. Same invariants,
same tests, same schema. See "GUI architecture" below for how the app
talks to the server.

## Module layout

```
src/latris/
├── schema/            # pydantic v2 models — the data contracts
│   ├── project.py     # project.yaml (foundation: research_question | decision)
│   ├── substrate.py   # conceptual.yaml (entities + edges), mappings.yaml
│   ├── attributes.py  # descriptions / confidence / polarity
│   ├── views.py       # one View shape for every kind (kind checked against the registry)
│   ├── provenance.py  # the seven kinds of entry (Entry, ENTRY_KINDS) and the other logs
│   ├── ai.py          # interactions.jsonl record
│   ├── references.py  # extended BibTeX entries
│   ├── datasets.py    # Dataset (a registration of bytes in the store), DatasetBytes, ColumnSpec, DatasetLibrary
│   ├── lineage.py     # LineageNode, Milestone, MilestoneLog
│   ├── model_types.py # ModelTypeSpec registry (15 stable: CLD, DAG, FCM, BN, SD, ToC, FT, BT, ET, MCDA, ACH, DT, Markov, argument map, equation model; 8 planned)
│   ├── roles.py       # RoleSet — formalism-specific entity classifications
│   ├── settings.py    # Per-model-type settings (SDSettings, FCMSettings, MarkovSettings)
│   ├── common.py      # HumanActor, AIActor, ExpertActor, provenance axes
│   ├── ids.py         # ULID-based stable IDs
│   ├── interpretation.py # InterpretSection, section types, audience targeting
│   ├── review.py      # ReviewManifest, ReviewFeedbackItem, ReviewSession
│   ├── findings.py    # Finding, FindingCategory, FindingStatus
│   ├── analysis.py    # AnalysisRun (schema only)
│   └── elicitation.py # ElicitationSession, ElicitationProtocol
├── repo/              # on-disk project handling
│   ├── layout.py      # canonical directory shape — single source of truth
│   ├── project.py     # Project.load/save/validate
│   ├── yaml_io.py     # the ONLY place that reads/writes YAML
│   └── git.py         # the ONLY place that shells out to git
├── operations/        # pure business logic — CLI and GUI both call here
│   ├── init.py, nodes.py, edges.py, attributes.py
│   ├── evidence.py, challenges.py, provenance.py, views.py
│   ├── mappings.py, lineage.py, elicitation.py
│   ├── datasets.py    # register a dataset (its bytes to the store), column metadata, preview, stats
│   ├── data_access.py # the one loader: a dataset or a recipe's output, as a table and the fingerprint read
│   ├── references.py  # CRUD, BibTeX import, DOI import, OpenAlex search
│   ├── checks/        # facts, no stage: structure.py (each type's problems + score), integrity.py, coherence.py
│   ├── gates/         # stage gates: what moving on to each stage asks (stages.py), the handover list (communicate.py)
│   ├── graph_analysis.py # pure CLD loop / DAG structural analysis algorithms
│   ├── formalisms/    # one plugin module per model type (every stable type) — see "Adding a formalism"
│   ├── test_kinds/    # one plugin per kind of test (Test stage); model_tests.py keeps the register
│   ├── view_roles.py  # formalism-specific entity role operations
│   ├── _tables.py     # read a dataset's bytes into a table; column types, statistics, correlations, a page
│   ├── recipes.py     # recipes of steps (plain Python in data/steps/), the runner and its record; data_kinds.py: each kind of data a step is handed or returns (a table, a grid, shapes), in one place; _table_identity.py: a table's fingerprint; step_checks.py: the checks a step lists by name; _observe.py: what the runner saw a step read, and the rule that stops a step reading what it was not handed
│   ├── recipe_runner.py # a recipe run handed to a runner the host supplies: the self-contained request, the check of what comes back, and carrying a request out in an empty folder (DATA.md → "Where it runs")
│   ├── step_view.py   # what a step did, from its run's record and stored tables: its output, and what it changed
│   ├── _shapes.py     # shapes (a GeoPackage, GeoJSON, GeoParquet, a zipped shapefile): the one reader, what a layer holds, GeoParquet in the store; _shapes_identity.py: their fingerprint; shapes_view.py: what a step that made shapes did (DATA.md → "Shapes")
│   ├── _resolve.py, batch.py
│   ├── commit.py      # the ONLY place that creates commits
│   ├── compose.py     # Gather→Build bridge: node/edge suggestions from data, refs, AI
│   ├── configure.py   # batch view-attribute configuration (Analyse phase)
│   ├── interpret.py   # interpretation section CRUD (Interpret phase)
│   ├── interpret_registry.py # per-model-type section specs
│   ├── findings.py    # findings lifecycle (JSONL append-only)
│   ├── fcm_inference.py # FCM steady-state computation (pure functions)
│   ├── view_attributes.py # model-type-scoped attribute queries/mutations
│   ├── project.py     # project-level operations
│   ├── _attribute_helpers.py # shared attribute upsert logic
│   └── _graph_checks.py # graph validation helpers
├── diff/              # model-aware diff
│   └── semantic.py
├── exporters/
│   ├── dot.py         # Graphviz DOT
│   ├── markdown.py    # the Markdown report's entry point: render, write
│   ├── report/        # how the report is put together: context.py (what every section reads, loaded once),
│   │                  # assemble.py (the sections a pack or a caller names), structure.py (the major sections and each
│   │                  # section's place under one: the only place that orders a report), sections/ (grouped by what
│   │                  # they are about), diagrams.py, interpretation.py
│   ├── mermaid.py     # Mermaid sketch embedded in the markdown report
│   ├── narrative.py   # AI-assisted prose narrative
│   └── packs.py       # pack configuration and assembly
├── ai/                # the canonical prompts, all wired
│   ├── prompts/       # PromptSpec library (`latris ai prompts list`)
│   ├── call.py        # end-to-end orchestrator
│   ├── context/, proposals/, interactions.py
│   ├── credentials.py, config.py
│   └── adapters/      # ChatAdapter protocol + mock + litellm
├── server/            # FastAPI + WebSocket backend for the GUI
│   ├── app.py, deps.py, state.py, watch.py, help.py
│   ├── recipe_runner.py # register_runner (for a server plugin) and the routes that exist only when a runner is registered
│   ├── help_topics/   # the help topics' text: one Markdown file each, read by help.py
│   └── routes/        # one route module per domain
├── testing/           # example projects per model type (in the wheel) for apps' contract tests
├── replications/      # textbook models (spec.json + replication.yaml each) and their known results;
│                      #   run by operations/replications.py, `latris replicate`
│                      #   operations/library.py offers them as starting points: `latris init --from`,
│                      #   /api/library
├── api.py             # the public Python API: latris.load, latris.Model (see PREDICT.md)
└── cli/               # Typer app — thin
    ├── app.py         # root + --version + doctor
    └── *_cmd.py       # one module per command group
```

## Adding a formalism

Every model type (the causal types, SD, BN, Theory of Change, fault tree, bow-tie, event tree, MCDA, ACH,
decision tree, Markov, argument map, equation model) plugs in through **one module** in `src/latris/operations/formalisms/`. It
declares a `Formalism` with the hooks the shared code calls:

| Hook | Used by |
|---|---|
| `structure_problems`, `validators` (name → problem kinds), `advisories`, `whole_label` | the structure check (`checks/structure.py`: `STRUCTURAL_VALIDATORS`, which adds the two shared graph checks, `acyclicity` and `loops_present`; advisories never block) |
| `sign_conflicts` | the coherence check (`analysis.run_coherence_check`): the links whose polarity what the type computes contradicts (SD: the sign of the target's equation with respect to the source at the baseline, and a flow's direction into its stock; `operations/sd_polarity.py`) |
| `outcome_role`, `outcome_refusal`, `outcome_ids`, `set_outcome` | `view_roles.set_role`, interpretation, `build --spec` `outcome:` |
| `claims(paths, section)`, `reader_claims` (the same, worded for a reader: `live_reader`), `centrality`, `own_implications`, `sensitivity_fallback` | interpretation claims |
| `results` (`ResultKind`: kind, title, `render`, analysis, `run`, `definition`), `fingerprint_files` | `analysis_results` (report order, staleness; an estimate that writes its values into the model records them as `fitted`, and its fingerprint leaves them out), the report's Results section, `analysis_replay` (build-spec analyses and share links) |
| `ResultKind.step`, `ChatOp.step` (required) | its place in the workflow (`schema/workflow.py`): an Analyse step for a result kind, a Formalise step for an operation, by the placement rules in [`WORKFLOW_STRUCTURE.md`](WORKFLOW_STRUCTURE.md). Construction fails without a valid one. Read by the values checkpoint, the analysis catalog and the surface manifest |
| `ResultKind.tool` (`ChatTool`: name, description) | the chat tool latris-app generates for the analysis (options: its `SpecAnalysis` model, documented in `ANALYSIS_OPTIONS`) |
| `ResultKind.charts` + `chart_kinds` (every kind it may emit), `needs_dataset` | the report's `latris-chart` markers; the surface manifest (`latris capabilities --surface`) that apps built on latris read |
| `spec_field`, `spec_check`, `spec_apply`, `spec_export` | `build --spec` and share links |
| `formats` (`operations/formats.ModelFormat`: id, title, extension, `read`, `write`) | interchange formats: a file another tool reads or writes that carries this type's model. `read(text, name)` gives a `BuildSpec` and what the file holds that Latris doesn't take; `write(spec)` gives the file's text and what the model holds that the format can't carry. A format never touches project files: `latris import` builds the spec with `build_from_spec` (the structure check, one commit, the import recorded, everything stamped `imported`) and `latris export model` writes from `export_spec`. One command and route for every type (`operations/specs/import.py`, `export.py`); shared code finds a format by its id. A format that carries no type (the link list, the adjacency matrix, GraphML) is the model map's, declared in `operations/formats.py`. The surface manifest lists both |
| `spec_info` | what applying the values tells the author (`build`'s `info`, e.g. which factors an SD equation reads), shown in chat after the operation |
| `mermaid` (full diagram) or `mermaid_groups` (columns) | the report's diagram |
| `cli` (module, command), `routes` (module) | `cli/app.py`, `server/app.py` |
| `whole_map`, `parameterised_nodes`, `connected_structure`, `empty_scope_gap` | `membership` (the whole map, or the factors a quantified type computes on), the gate into Formalise (connectivity), the structure check; a `whole_map` type also gets the influence-and-dependence result (`operations/influence.py`) and the network measures (`operations/network_measures.py`) |
| `held_values` (paths, factor ID → which of the type's `values` the factor holds now) | `membership.held_values`: `data bind --attribute` refuses a value the factor doesn't hold (an SD stock holds `sd:initial_value`, not `sd:constant`; a fault tree's basic event its `probability`, not a `gate`; a Markov state its costs, utilities and start, while transitions are a link's; [#479](https://github.com/Shannon-Bengtson/latris/issues/479), [#514](https://github.com/Shannon-Bengtson/latris/issues/514)). A type that doesn't declare it is taken to hold any of its values for a factor it holds |
| `graph_analyses` (names from `formalisms.GRAPH_ANALYSES`) | the graph analyses the type accepts: `latris analyse loops`, `d-sep` and the rest run only inside a type that names them (`analysis.reading_type`), and their `--type` help lists those types (`formalisms.accepting`) |
| `analysis_links`, `propagate_note` | which links propagate, drivers and paths walk inside the type, and the signs they carry (`analysis._links`; None: the mechanism links, every link for drivers); what propagate's answer says about reading its effects there |
| `source_label`, `scope_noun`, `loop_claims`, `acyclicity_claims`, `feedback_via_stocks`, `findings_priority` | interpretation wording and claims |
| `link_attribute` (the value its links carry: CLD polarity, FCM weight) and `link_attribute_step` (where setting it sits: polarity `build.structure`, weight `formalise.values`) | the AI context; the surface manifest's `link_attribute`; `formalisms.attribute_home("polarity")` tells exporters where polarity is stored |
| `link_store` (`LinkStore`: the attribute set's model, how a value given as text is read, how an entry is made; required with `link_attribute`) | `view set`, `configure`, the structure check's missing-value problems and elicitation read how the value is kept from here (`formalisms.link_store("polarity")`); there is no other register of attribute handlers |
| `diagram_direction`, `polarity_labels` | the generic Mermaid and DOT sketches |
| `scenario_store` | result staleness when a run used saved scenarios |
| `predictor` (module with `build(paths) -> Predictor`, in `operations/predictors/`) | contract and predict: what the type offers as inputs and outputs and a pure run on a caller's values ([PREDICT.md](PREDICT.md)); a type with no forward calculation leaves it unset |
| `verification` (test kind → `Verification`) | the checks Latris makes of every model of the type and reports as verification tests ([MODEL_TESTING.md](MODEL_TESTING.md)): the gap types of its own structure check that a test reads, or a function that runs the model; a predictor also gives the type behaviour tests, and `signs_propagate` gives a type with none a `direction` test read from its links' signs |
| `implies_independences` | its links read as a causal DAG, so two factors d-separated by others can be held independent in a dataset (the `implied-independence` test) |
| `data_tester` (module with `MEASURES`, `observations`, `check` and `evaluate`) | tests against data: the type's outputs at a dataset's held-out rows, fitted on the training rows inside the test where the split says so ([MODEL_TESTING.md](MODEL_TESTING.md)) |
| `links_from_values` | the Build → Formalise gate: a type whose formulas add its links (the equation model) needn't be connected in Build |
| `problem` (`operations/uncertainty_problem.ProblemSource`) | uncertainty: the values that can carry a range and a function from them to the type's outputs; global sensitivity (Sobol, Morris) is for every type that declares one, and reads nothing else of it. Its `short` and `noun` name what those analyses are recorded as and called (`short="ft"` gives `ft-gsa`, `ft_gsa`, `ft-tornado`; `noun` the heading), so no shared module keeps a table of them; the risk types declare a `risk_uncertainty.RiskSource`, which adds the model and target their shared Monte Carlo runs on (`ft-monte-carlo`), each written in the type's own plugin module. Monte Carlo is one loop on a problem (`operations/monte_carlo.py`: `draw`, honouring the problem's `correlations` and drawing its sets of probabilities, `evaluate`, and `run`, which summarises; `driver_row` and `driver_table` are the one row and the one report table of what drives a result, for `run` and the PSA alike): the risk types' and the equation model's call `run`, adding only their own columns; the decision tree's and Markov model's PSA draw and evaluate there and add the decision's own results (EVPI, EVPPI, the CEAC), and a Bayesian network's (its problem is `bn_montecarlo.table_problem`, under a scenario's evidence, fixed rows and set factors; the options comparison asks every option on the same draws). System dynamics' outputs are series (`sd_montecarlo.series_problem`): its bands, its options comparison and its tests against data draw and evaluate there too. A problem keeps the random stream its sets were always drawn from (`set_stream`, `point_parts`), so recorded results re-run the same. `tests/operations/test_monte_carlo.py` holds each to the payloads its own loop gave The one-at-a-time tornado (`operations/tornado.py`) runs on it too: a type with a `problem` and no result at the `analyse.sensitivity` step that offers the method `tornado` gets one (the equation model's sweep there doesn't stand in for it), its result kind named from its global sensitivity's (`ft-gsa` → `ft-tornado`, `formalisms/tornado.py`), and the foundations entries for both analyses derive their `applies_to` from the formalisms |
| `ResultKind.methods` | the methods an `analyse.sensitivity` kind offers (`sobol`, `morris`, `tornado`, `sweep`): `latris analyse uncertainty` and `latris analyse sensitivity --method M` (`/api/analysis/uncertainty|sensitivity`, `operations/analyse_step.py`) find a type's kind at the step by it, check the options given against its build-spec analysis, and run it through its own `run`. No two kinds of a type share a method (`tests/operations/test_analyse_step.py`). Where a type has several kinds at the step, the method has to be named, unless one of them declares `without_method`: the one that runs when none is (the equation model's sweep, which was its only sensitivity analysis before it declared a `problem`) |
| `range_slot`, `range_options` | ranges (`operations/ranges.py`): how a person's target names one of its values that can carry a distribution (an `InputSlot`: where it is stored, its current point, its truncation), and which of `quantity`, `given`, `strategy`, `row`, `from_cycle`, `to_cycle`, `clock` it reads; setting, clearing, listing and correlating a range is then the same call for every type, behind one command and route (`latris range set|clear|list|correlate`, `/api/ranges`); there is no per-type setter, and code reads a type's ranges with `ranges.entries`, `by_key` or `by_target`. A clear of a slot with `clears_parts` takes its parts' ranges too (a Bayesian network's table and its rows). Correlations are for the types whose problem sets `ProblemSource.correlated` (their Monte Carlo samples them together). Every type with a `problem` has one (`tests/operations/test_ranges.py`) |
| `parameter_sources` | evidence coverage for a type whose claims are its own values and formulas, each naming its source (the equation model), not its links |
| `ResultKind.superseded_by_wider` | which runs reports show (a newer run over a wider scope replaces an older one) |
| `ResultKind.in_words` | a result only a modeller reads (network measures): the sentence a report for a reader outside the work shows in its place, with the result itself in the report's appendix (`PackConfig.modeller_detail_last` in `exporters/packs.py`, set by the `client` pack) |

Shared code never tests a model type's id. Two guards fail on a branch such as `model_type == "sd"`
outside the type's own modules — add a field here instead: `tests/test_no_type_branches.py` scans the
whole package apart from each type's own code (its operations, CLI, routes, schema), and
`tests/operations/test_no_type_branches.py` scans the shared layers (`operations/`, `exporters/`,
`server/`, `ai/`, `diff/`) with a wider pattern (`mt`, `in (...)` lists). Both read the type ids from the
registry, so a new type is covered when it is registered. A third, `tests/test_no_type_tables.py`,
catches a type named without a branch: nothing may default to a type, and type ids written as literals
in shared code (a dict keyed by type, an `applies_to` tuple) only go down, from the per-module counts in
`tests/type_literals.txt` (latris#153). A type's CLI and route modules count as its own only when its
formalism declares them (`cli`, `routes`).

`tests/test_new_formalism.py` holds the claim as a whole: it adds a small type to a copy of the package
through one plugin module and the central entries below, and nothing else, then uses it through the
commands every type shares (capabilities, selection, roles, the structure check, a range, the global
sensitivity and tornado it gets for declaring a `problem`, the report) and runs the wiring guards on the
copy. A per-type table added to shared code fails it. The few type ids left in shared code are in
`tests/type_literals.txt`, each with what it is: a feature of one or two types that lives in a shared module.

A value a type's links carry (a polarity, a weight) is filed under the type that declares it
(`Formalism.link_attribute`, `link_store`). Shared code reads it with `formalisms.link_values(paths,
attribute)` and names its type with `formalisms.link_owner(attribute)`, never by the type's path.

An analysis two types share keeps its shared part type-free and reads each type's part from what the
type declares. Probabilistic sensitivity analysis is the pattern: `operations/psa.py` holds the sampling
checks, EVPPI and the recording; `operations/decision_tree_psa.py` and `operations/markov_psa.py` hold
what each type samples and reports; and each plugin declares its own through `PsaSource` (its `problem`)
and `formalisms/_psa.py`'s `result_kind`.

Five things stay central on purpose, because each is a single registry or a
static schema:

1. the `ModelTypeSpec` in `schema/model_types.py` (availability, roles,
   validator names, and `values`: the values its factors and links hold,
   which an entry names as `<type>:<value>`;
   `tests/schema/test_declared_values.py` names one that is missing);
2. its build-spec block — a pydantic field on `BuildSpec`
   (`schema/build_spec.py`), and a model per analysis kind (only its own options), added to the
   `SpecAnalysis` union;
3. its entry in the foundations registry (`operations/foundations.py`);
4. its help topic (a file in `server/help_topics/`, listed in `_order.txt` and in the overview topic's
   list), and its keys in `latris build --help`;
5. its module's name in `operations/formalisms/_order.py`, the import list that fixes the order types
   register in (the order commands, routes and report sections appear in).

A type with a `problem` also adds its `<short>_gsa` and `<short>_tornado` analysis kinds to the two
shared sensitivity models in `schema/build_spec.py` (part of entry 2: a static schema), and a type that is
the `whole_map` its `<type>_influence` and `<type>_network` kinds to `InfluenceAnalysis` and
`NetworkAnalysis` there.

The steps for a new type: schema for its parameters (with round-trip tests)
→ its operations module (setters, structure check, analysis, `record`; storage through
`operations/_view_store.ViewStore` — load, `replace_entry`, `save` + commit, roles,
`resolve_factor` — and `EntryBase.is_weak` for unverified or contested numbers) →
CLI and routes modules → the plugin module → the five central entries → tests and the
worked example → an example project in `latris/testing/examples/` that
records every new result kind. `tests/operations/test_formalisms.py` and
`tests/testing/test_examples.py` fail, naming what is missing, if a stable
type is half-wired — including a chart kind emitted but not declared, or a
result kind no example records.

**Surfaces built on latris.** Apps (the hosted report, share links, chat
connectors) don't keep their own lists of model types: they read the
surface manifest (`latris capabilities --surface`,
`operations/capabilities.build_surface_manifest`) — per stable type, its
build-spec block and JSON schema, its result kinds, chart kinds and which
results need a dataset — and test against `latris.testing`, whose
`example_payloads()` builds the example projects and returns every recorded
payload. A new type then reaches them, or fails their tests, when they pin
the release that has it.

Every stable type is registered: the causal types (CLD, DAG, FCM) from
`formalisms/causal.py`. They are made of the substrate itself, so they have no
build-spec block of their own; CLD and DAG have no command group either, while
FCM's (`latris fcm`, its weights) and its routes are declared on its plugin.

**Declared, not branched.** Shared code never tests a type's name. What sets a
type apart is a field on its `Formalism`, read by the shared code: `scope_noun`,
`loop_claims`, `acyclicity_claims`, `findings_priority`, `feedback_via_stocks`,
`parameterised_nodes`, `scenario_store`, `diagram_direction`,
`polarity_labels`, plus the hooks above. `tests/operations/test_no_type_branches.py`
fails on a comparison against a model-type id in the shared layers
outside a type's own modules.

**The chat surface is declared too.** Each `ResultKind` declares its `tool`
(`ChatTool`: the chat tool that runs it) and each formalism its `chat_ops`
(`ChatOp`: one write operation per part of its build-spec block). latris-app
generates its chat connector's analysis tools and `apply_changes` operations
from the surface manifest, so a new type reaches chat with no app code.

## The chokepoint files

Tight single-source-of-truth helps correctness stay tractable:

| File | Monopoly on |
|---|---|
| `repo/layout.py` | Every known path inside a modelling project |
| `repo/yaml_io.py` | All YAML reads and writes |
| `repo/git.py` | All `subprocess` calls to `git`, and what the git commands are: callers ask for what they want (`resolve_commit`, `ref_exists`, `revert_staged`), not `run_git` with arguments |
| `operations/commit.py` | All commit creation + identity enforcement |
| `schema/ids.py` | All ID generation |
| `operations/provenance.py` | Every provenance entry: constructing one and writing its file (`tests/operations/test_one_writer.py`), and the verbs every kind shares |
| `repo/store.py` | The data store's folder, `.graph-tooling/store/`: every read and write of its objects ([DATA.md](DATA.md) → "No data in git"; `tests/repo/test_store.py` holds it). A remote's place is read and written by `repo/store_remote.py`, which comes to `store.py` for the local side (`chunks` out, `receive` in, checked on arrival). `store.trim` removes objects to fit a size, the least recently used first, and only those its caller answers for; `operations/data_remote.py` is that caller (what the remote holds, read and hashed there) |

If you're touching one of these, pause and think — changes ripple.

### The layers, as enforced

`cli/` and `server/` are on top and neither imports the other; below them `operations/`, with `ai/`,
`diff/` and `exporters/` beside it (these import each other); then `repo/`; then `schema/`. Nothing
imports upward. The contracts are in `pyproject.toml` (`[tool.importlinter]`) and
`tests/test_layering.py` runs them; an import inside a function counts. The same test holds two more
rules, no module imports another package's private name (with a per-file list of exceptions that only
shrinks, `tests/layering_exceptions.txt`), and nothing outside `repo/` calls `run_git`. It also
keeps the `.graph-tooling` path in `repo/layout.py` alone.

`step_templates/` sits outside the layers: each file is a starter step copied into people's projects
(DATA.md → "Templates"), so it imports nothing of Latris, which
`tests/step_templates/test_convention.py` checks. `operations/recipe_edit.py` reads it: a template's file
is copied into a project when a step uses it, and `operations/_template_settings.py` reads each setting's
description from the file.

Inside `operations/`, the modules and subpackages import each other without cycles: a third contract
(`acyclic_siblings`) holds it, with the imports that cut today's cycles as its exceptions. That list only
shrinks (its length is in `tests/layering_exceptions.txt`); an entry that no longer matches an import
fails the contract, so the change that removes a cycle removes its entry. When two modules need each
other, move what they share into a module both can import, rather than adding an exception.

**Imports inside a function.** One is for an optional or heavy third-party dependency (`scipy`,
`pgmpy`, `pandas`) or for the CLI's start-up time, with a comment saying which. It doesn't break a
cycle between latris modules: import-linter sees it, so a cycle inside `operations/` hidden that way is
still one of the contract's exceptions. The weekly health report counts them (`PLC0415`) and lists each contract's
exceptions, so the trend shows.

## Operations, described once

Each user-facing operation is declared once, in `operations/specs/<group>.py` (or, for a group
too large for one module, a package `operations/specs/<group>/`: the `data` commands are declared
in `operations/specs/data/`, one module per group of them, and a new group of data commands is a
new module there, imported by the package's `__init__`; the bindings and the trace, `data bind`,
`data binding …` and `data trace`, are the exception, declared beside it in
`operations/specs/_data_bindings.py` and `_data_trace.py`, which the package imports), with
`@operation` (`operations/spec.py`): its inputs (a pydantic model, the one definition of its
options, defaults, validation and help), its output shape, whether it changes the project, its
place in the workflow, and examples. Two adapters build the surfaces from that declaration:
`cli/_spec.py` makes the command (a group's CLI module keeps only how the result reads to a
person) and `server/routes/_spec.py` the route. A change answers `{"result", "commit_sha"}` on
both; a read answers its result (the CLI's `--json` wraps it as `{"result"}`). Who is acting
(a person, or an AI agent driving the CLI, and whether it says the person confirmed) reaches the
operation through `OpContext`, so identity rules hold on every surface.

`tests/test_operation_parity.py` runs every example through the CLI and the route and compares
the JSON. An operation may have a command and no route (`route=None`): it is listed there in
`NO_ROUTE` with why (`data run` runs a project's own step code, which no route of Latris's own does;
a host that supplies a runner gets routes that hand the run to it: [DATA.md](DATA.md) → "Where it runs"). The few commands that aren't operations are listed there with why: they read this
machine (`init`, `doctor`, `data add`), hold a key (`ai key`), talk to the shared copy with
credentials (`sync push`, `version publish`, ...), or write a document rather than a result
(`export md`, `export dot`).

## Data flow for a typical mutation

```
user types:           latris edge add A B --kind causal
                              │
cli/edge_cmd.py        parses args, calls...
                              │
operations/edges.py    Project.load() → mutate substrate → Project.save()
                              │
operations/commit.py   identity guard → stage → commit with semantic message
                              │
repo/git.py            subprocess.run(["git", ...])
```

Every mutation follows this shape. The CLI layer never calls `yaml_io`,
`git.py`, or `commit.py` directly — only through `operations/`.

## Why `src/` layout

Prevents accidental imports from a partially-installed working copy and
matches modern Python packaging conventions. `hatchling` picks it up via
`[tool.hatch.build.targets.wheel] packages = ["src/latris"]`.

## Open enums by design — `EntityKind`, `EdgeKind`, view kinds

`schema/substrate.py` defines `EntityKind` (7 values: concept,
variable, event, actor, state, decision, hazard) and `EdgeKind`
as `Literal[...]` enums; `schema/views.py` keeps view kinds
open: one `View` class whose `kind` is checked against the registry. **Formalism-specific entity
classifications** (stock, chance, goal, gate, barrier, etc.) live in a
separate **view role layer** (`schema/roles.py` +
`operations/view_roles.py`) — not in the substrate. This keeps the
substrate vocabulary universal while letting each formalism assign its
own semantic roles to substrate entities. 8 planned model types are
registered in the `ModelTypeSpec` registry alongside the 15 stable ones
(CLD, DAG, FCM, BN, SD, Theory of Change, Fault Tree, Bow-Tie, Event Tree, MCDA, ACH, Decision Tree, Markov,
Argument Map, Equation Model); the
Layer-3
table above gives
each one's
roadmap status. Each formalism lands as an **additive** extension — no
schema migration. See `SCHEMA_NOTES.md` → "Extensibility hypothesis"
for per-formalism fit notes and the open design question
(assumption-as-node vs assumption-as-log) that GSN would force.

## Checks and gates

Three answers to "is this model OK?", each with one module and one surface:

1. **Checks** (`operations/checks/`): is the model well-formed? Facts about its files and structure, with no
   stage and no judgement. `structure.py` runs each model type's formalism hooks (`Formalism.validators`
   over `structure_problems`, plus `acyclicity` and `loops_present` where a type names them), the link
   values it requires, and its `advisories`; every problem is one `checks/problem.Problem` (target, kind,
   message, severity, label, fix), and the 0–100 score is derived from them. `integrity.py` (references
   between files resolve) and `coherence.py` (stores that contradict each other: a link's description or, through `Formalism.sign_conflicts`, a simulation's equation against its polarity) sit beside it.
   `latris check structure|integrity|coherence`, `/api/checks*`.
2. **Gates** (`operations/gates/`): can the model move from one stage to the next, and what is left? One
   function per gate, keyed by the stage it leads into (`stages.py`), composing the checks with what the stage
   before should leave: a question, a connected map, link values, recorded results, tests, the completeness
   check's open variables, an interpretation. The gate into Communicate is the handover list
   (`communicate.py`). Each item says what to do; an item that blocks turns the gate red, and a red gate holds
   the rest red. `gates.enforce` is how a stage refuses: prose generation calls it, so the CLI and the server
   refuse alike. `latris gate [<stage>]`, `/api/gates*`.
3. **The ladder** (`operations/maturity.py`): has a person checked or signed off this thing?

Dependencies run one way: gates read checks and the interpretation; checks read the formalisms; nothing but
surfaces and checkpoints reads gates. Checkpoints (what to ask the person) stay separate, and read gates.

## Built and future modules beyond the original M0–M10 plan

Several modules that were originally planned as future namespaces have
been built:

| Module | Status | Notes |
|--------|--------|-------|
| `operations/datasets.py` + `data_access.py` | **built** | Dataset registration (the bytes in the store, outside git), the one loader every analysis reads data through |
| `operations/references.py` | **built** | CRUD, BibTeX import, DOI import, OpenAlex search |
| `operations/lineage.py` | **built** | Milestones, alternatives, version tree |
| `operations/elicitation.py` | **built** | Session lifecycle, basic Q&A protocol |
| `operations/checks/` | **built** | Checks: each model type's structure (its formalism's validators, the link values it requires, a score), integrity, coherence |
| `operations/gates/` | **built** | Stage gates composed from the checks; the gate into Communicate is the handover list |
| `operations/graph_analysis.py` | **built** | CLD loop analysis + DAG structural analysis (pure algorithms) |
| `operations/formalisms/` | **built** | Formalism plugins: everything a newer model type adds (structure check, outcome, claims, results, build spec, share link, diagram, CLI and routes) in one module each |
| `operations/view_roles.py` + `schema/roles.py` | **built** | Formalism-specific entity role assignments |
| `schema/settings.py` | **built** | Per-model-type settings schemas (SD, FCM, Markov) |
| `operations/compose.py` | **built** | Gather→Build bridge: node/edge suggestions from data, refs, AI |
| `operations/interpret.py` + `interpret_registry.py` | **built** | Interpretation section CRUD, per-model-type section specs |
| `operations/findings.py` + `schema/findings.py` | **built** | Findings lifecycle: JSONL append-only, 6 categories |
| `schema/review.py` | **built** | Review pack data format (manifest, sessions). Export/import of the HTML pack is part of the Latris app |
| `operations/configure.py` | **built** | Batch view-attribute configuration for Analyse phase |
| `operations/fcm_inference.py` | **built** | FCM matrix-based steady-state, pure functions |
| `operations/view_attributes.py` | **built** | Model-type-scoped attribute queries and mutations |
| `schema/interpretation.py` | **built** | InterpretSection, audience targeting, staleness tracking |
| `exporters/narrative.py`, `packs.py`, `mermaid.py` | **built** | Report pipeline (prose, pack assembly, Mermaid sketch). Word, review-pack and story HTML exports moved to the Latris app (0.5.0), which adds them to the server through the `latris.server_plugins` hook |
| `operations/analysis_runs.py` + `analysis_results.py` | **built** | AnalysisRun log (`analysis/runs.jsonl`) and recorded results the report reads |

Still planned (not yet built):

```
src/latris/
├── compile/            # Validate parameter completeness; produce CompiledView
└── (existing modules unchanged)
```

When it lands, the chokepoints list extends:

| File | Monopoly on |
|---|---|
| `compile/validator.py` | All parameter-completeness checks against views |
| `compile/materialize.py` | Translation from on-disk parameter files to runtime backend objects |

`operations/analysis_runs.py` already holds the AnalysisRun monopoly: it is
the only place that writes `analysis/runs.jsonl` (results go through
`operations/analysis_results.py`).

## GUI architecture (React app + Python backend)

*Status: **built and shipping** as the Latris app, a React app in the
browser at `app.latris.app`, which lives in a separate private
repository. This repo is the backend it runs on: the same `latris`
package, same invariants, same schema. (Deployment details live with the
app repo.)*

The GUI is a **React frontend** talking to the **Python API server**
(FastAPI, `src/latris/server/`) that wraps `operations/` over HTTP and
WebSocket.

### Bridge layer

The server imports `operations/` directly: same invariants, same commit
model, same schema, same tests. The React frontend is purely rendering +
interaction. **No business logic leaves Python.**

```
React (browser)
     │ HTTP/WebSocket
     ▼
Python API server (FastAPI)
     │ direct import
     ▼
latris.operations
     │
     ▼
repo/ (yaml_io, git, layout)
```

### State model

Canonical state lives **on disk** (YAML files under the project tree).
React holds a **projected read cache** of the current model state. Every
mutation follows this flow:

1. User action in React (add node, drag edge, approve AI proposal)
2. API call to Python backend
3. `operations/` mutates on-disk files + auto-commits to git
4. Response returns updated state to React
5. React store updates its read cache

The Python backend is always the source of truth. The React state is
disposable — on reconnect, the frontend reloads from backend.

### Communication

- **HTTP** for request-response operations (add node, set attribute,
  resolve challenge, etc.)
- **WebSocket** for real-time push (file-change notifications,
  operation progress, AI streaming responses)

### Trust boundary

The server has no user accounts. It is safe to run where only its owner
can reach it, and must be gated anywhere else (the hosted app runs one
server per user session, in containers that share a host):

- **`LATRIS_SERVER_TOKEN`** — when set, every HTTP and WebSocket request
  except `/api/health` and CORS preflights must send
  `X-Latris-Token: <token>` (or `Authorization: Bearer <token>`); see
  `server/access.py`. The server warns at startup if it binds beyond
  loopback without one.
- **Who a request is from.** The server checks nobody's identity: a
  proxy in front that signs people in is trusted to say who each request
  is from, exactly as the access token already trusts it. A request
  that passed the token check may carry `X-Latris-Person-Name` and
  `X-Latris-Person-Email` (the person), `X-Latris-Agent` and
  `X-Latris-Role`. `server/access.py` reads them once, into the request's
  caller (`latris/caller.py`, a context variable that follows the request
  into its worker thread), for HTTP and WebSocket alike. With a person in
  it, the commits the request makes have that person as author and
  committer (`repo/git.py` hands git the identity for each process it
  starts; nothing is written to the server's environment or the project's
  git configuration, so overlapping requests never share one), the stored
  records that name who wrote them name that person
  (`operations/_actor.author`), and `GET /api/identity` answers with
  them. The identity guard holds the carried person to what it asks of a
  configured one; a request that sends only half a person is refused a
  commit, never completed from the configured identity. The agent and
  the role are carried and not yet acted on. Three rules make this safe:
  - **Believed only behind the token.** A server with no access token
    never reads the headers (anyone who can reach it could set them), and
    a request with a missing or wrong token is refused before they are
    read. With no headers, a request is the configured identity's, as on
    a desktop.
  - **The proxy replaces them.** It must remove all four headers from the
    request it received from outside and set its own from the session it
    signed in. A header that arrives twice is refused (400, `bad_caller`):
    it means the outside request's copy was passed on beside the proxy's.
  - **UTF-8, strictly.** The proxy sends each value's UTF-8 bytes as
    they are (a name such as Zoë travels as `Zo\xc3\xab`, not
    percent-encoded), and the server reads them as UTF-8. A value that
    isn't valid UTF-8 is refused the same way (400, `bad_caller`), never
    guessed at, since a garbled name would be recorded for good
    (latris#595).
- **CORS** allows the localhost dev origins only — never `"null"`, which
  any web page can send from a sandboxed iframe.
- **Errors** return a message and an `error_id`; tracebacks go to the
  server log only.
- **User input never reaches code or arbitrary paths.** Dataset
  derived-column expressions are evaluated by a whitelisting AST walker
  (`operations/_safe_expr.py`), never `DataFrame.eval`. Dataset names,
  bibkeys and stored dataset locations are contained to their directories
  (`repo/layout.py`: `safe_filename_stem`, `contained_path`).
- **Outbound fetches of user/AI-supplied URLs** go through `_net_guard.py`:
  http(s) only, public addresses only (checked on every redirect hop),
  size-capped. `LATRIS_ALLOW_PRIVATE_FETCH=1` lifts the address check for
  a local install that needs an intranet source.

### File watching and CLI+GUI coexistence

Both the CLI and GUI operate on the same project files. The Python
backend watches project files for external changes (CLI use, manual
edits, git operations from another tool). Changes push to React via
WebSocket.

The CLI must work while the GUI is open — no file locking. Power users
will use CLI for scripted/batch operations and GUI for visual editing
in the same session.

### Undo / redo

Every `operations/` mutation auto-commits to git. Undo and redo step through
a person's actions (`operations/history.py`), and history only grows: an undo
is a new commit that reverts the last action, a redo a new commit that reverts
that undo. Nothing is reset or rewritten.

Where the steps are is read from the log, so it needs no state of its own:

- an undo commit carries `Undo-Of: <sha>`, a redo commit `Redo-Of: <undo sha>`;
- a **bookkeeping** commit (`Bookkeeping: derived` — a view re-projected, the
  model mapped into a model type as it opens; `commit.bookkeeping()`) is never
  a step by itself: it belongs to the action before it and is undone with it;
- any other commit is an action, and a new action leaves nothing to redo;
- a merge, the commit that created an alternative, and the first commit are
  floors undo doesn't pass.

The server exposes `GET /api/history` (what undo and redo would do next),
`POST /api/history/undo` and `POST /api/history/redo`; Ctrl+Z / Ctrl+Shift+Z
in the app call them and re-read the state.

**Compound operations:** A GUI user dragging a node and connecting an
edge expects one undo step, not two. `operations/batch.py::batch()` is a
context manager that groups multiple mutations into a single git commit
(nested batches defer to the outer one). This is an architectural
concern, not just a UI concern — the library and CLI use it as well.

### Layout file persistence

Layout files under `layout/*.layout.yaml` remain **gitignored** for
semantic diff and merge sanity (see [`GIT_INTEGRATION.md`](GIT_INTEGRATION.md)).
The GUI persists node positions and sizes through `GET/PUT /api/layout`,
currently stored as `layout/canvas.layout.yaml`. Manual adjustment sticks
across sessions on the same project checkout, but layout is not part of the
auditable model state by default.

### What the GUI adds to the architecture

The CLI era contract ("GUI imports `operations/` directly") holds — the
FastAPI server does the importing. The React frontend adds a network
hop, but the invariants are identical. The server is a
thin adapter that translates HTTP/WebSocket calls into `operations/`
function calls. In practice, the server also owns:

- **State projection** (`server/state.py`) — loads all YAML/JSONL into
  a single dict, served at `GET /api/state`.
- **File watching** (`server/watch.py`) — detects CLI or external edits
  and pushes `state_changed` via WebSocket.
- **Layout persistence** — `GET/PUT /api/layout` stores canvas positions
  (separate from the git-tracked model data).
- **Checks and gates** — `GET /api/checks*` and `GET /api/gates*` compute them from current state.

---

## CLI / library / GUI layering

There is no separate library layer: the `latris` package is the library
(see the library design spec, held in the design docs):

- The CLI is a thin shell over `latris.operations`.
- The GUI's Python API server imports the same
  `latris.operations` — same invariants, same tests.
- External pipelines and notebooks `import latris`: `latris.load(path, version=..., milestone=...)` returns a model
  pinned to a version, with its contract and a stateless `predict` (`src/latris/api.py`, the only
  public Python surface so far; design in [PREDICT.md](PREDICT.md)).

All three layers share one core. The CLI is one consumer; it isn't
the API.
