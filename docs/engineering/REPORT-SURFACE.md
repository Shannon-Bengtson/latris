# Report surface: how models reach the report

Status: implemented. Agreed 2026-11-17; the charts hook (latris#5), the
aggregate diagrams (latris#4) and the legacy migration (latris#3) are done.

## The split

Reports have two surfaces, and the boundary between them is deliberate:

- **The library (this repo) owns the contract.** The Markdown report
  (`exporters/markdown.py`, assembled in `exporters/report/`), the Mermaid sketch (`exporters/mermaid.py`),
  recorded results (`exporters/results.py`), interpretation claims, the
  methods registry (`operations/foundations.py`), and the `latris-chart`
  markers that name a run and a chart kind. Everything here is plain text
  and renders anywhere.
- **The app (`latris-app`, `latris_present`) owns the glossy surface.** The
  typeset SVG figure (`figure/`), the SVG chart renderers (`charts/`), both
  dispatched per model type through `presenters/` (one module per type),
  the hosted report page and the Word export. Anything that isn't Markdown
  or Mermaid happens there, reached through the share link — the link is
  the hook that brings the reader into the app.

The rule this doc enforces: **the approach CLD has always had — backend
contract, app-side picture — applies to every formalism**, and every
formalism, old or new, declares its report surface through the plugin
registry (`operations/formalisms/`), not through branches in shared code.

## One structure

A report has one structure, kept in one place, `exporters/report/structure.py`: the major sections in
reading order (the untitled title and context, then Summary, The model, What the analysis shows, How
confident we are, Technical appendix) and, under each, its sections. Every section has exactly one place,
the interpretation's sections included, each where it is written (the answer in the Summary, the confidence
assessment under How confident we are). `tests/exporters/test_report_structure.py` fails when a section is
added without one.

Everything that lays a report out reads it, so nothing keeps a second list:

- **`render`** groups what the sections wrote under the major sections, for a pack, for sections a caller
  chose, or for both. A major section with nothing in it gets no heading, and the order a caller names
  sections in changes nothing. A pack says how the report is written (for whom: the wording, the IDs, what
  opens it) and, alone, what it holds; `sections` says what it holds. So `pack="client"` with one section left
  out keeps the opening, the reader's wording and the appendix, and a pack with every one of its sections
  named is the pack. Sections with no pack are written in the technical form. With neither, `render` writes
  every section in turn with no major sections, as it always has.
- **A pack** (`exporters/packs.py`) names the sections it holds and never where they go. It may write the
  chunks of one major section in its own order (`PackConfig.order`: the publication pack's appendix starts
  with the approach and the methods) and may open its Summary with some of the interpretation's sections
  under its own headings (`PackConfig.opening`: the client pack).
- **`latris export sections`** and `GET /api/export/sections` give the structure as JSON
  (`structure.listing`): each major section with its sections, each section's id, label, description and the
  packs that hold it, and the packs. With a pack it is laid out as that pack's report is; with a model type,
  a section that report can't have is marked. An app that lets a person choose sections lists them from
  this, and sends the ids back as `sections` on `GET /api/export/markdown`, with the pack.
- **`GET /api/export/markdown` makes no AI call** (`ai=False`): the structure and history text is the
  plain wording worked out from the model, as the hosted page and the chat connector give it, so a report
  reads the same from every surface and on every download. Interpretation a person kept is read as saved.
  `latris export md` keeps its `--no-ai` option.
- **A name that is no section is refused**, naming it and the ones there are (`structure.resolve`).
  `interpretation` still means all of the interpretation's sections, and the keys an app's report view saved
  in `communicate/report_config.yaml` before it read the structure (`interp_answer` and the like;
  `structure.FORMER_NAMES`) are read as the sections they mean. The stored file is not rewritten.

## What a formalism declares for the report

| Hook | Where it lands |
|---|---|
| `ResultKind.render` | Results section tables (Markdown) |
| `ResultKind.charts` | `latris-chart` markers → app SVG charts |
| `ResultKind.claims` | Interpretation sections from recorded runs |
| `Formalism.claims` | Interpretation sections from the live model |
| `Formalism.mermaid` / `mermaid_groups` | The diagram in the Markdown report |
| foundations registry entry | Methods and foundations section |
| `operations/reader.py` (shared, not per formalism) | How a number reads to a reader: "The reader's form", below |
| `Formalism.spec_export` | What travels inside the share link |

Chart kinds are namespaced per formalism (`mcda-swing`, not generic
`tornado`) so each app-side renderer owns its contract. Unknown kinds
degrade to the table — backend and app can ship in either order.

## Charts

`ResultKind.charts(payload) -> list[(chart_kind, extra)]` replaces the
hardcoded `_charts` switch in `exporters/results.py`. The legacy sd/bn
mapping stays in `_charts` until those types migrate (see below), then
moves into their plugins.

Markers per result kind:

| Result kind | Charts |
|---|---|
| `mcda-analysis` | `mcda-contributions` (stacked bars), `mcda-swing` (weight-reversal tornado) |
| `ach-analysis` | `ach-matrix` (hypothesis × evidence grid) |
| `dt-analysis` | `dt-ev` (expected-value bars) |
| `markov-analysis` | `markov-trace` (state occupancy per cycle), `markov-ce` (cost-effectiveness plane) |
| `toc-impact` | `impact-its` (observed / fitted / counterfactual) or `impact-did` (before/after slopes) |
| `dag-estimate` | `estimate-forest` (adjusted vs unadjusted CI) |
| `toc-process-trace` | `trace-dumbbell` (prior → posterior per link) |
| `ft-analysis` | `ft-importance` |
| `et-analysis` | `et-endstates` |
| `ft/bt/et-monte-carlo` | `mc-strip` (percentile strips) |
| `<type>-influence` | `influence-plane` (each factor at its dependence and influence, the mean lines splitting the four classes) |

Markov and ITS payloads already record the series these charts need; no
payload changes for them.

Each `ResultKind` with a `charts` hook also **declares** `chart_kinds` —
every kind the hook may emit — and `needs_dataset` when the run reads a
dataset. Registration refuses a `charts` hook without `chart_kinds`, and
`tests/testing/test_examples.py` checks the declaration against what the
`latris.testing` example projects actually emit, both ways. `analysis_results.result_surfaces()` lists every kind, all from the registry
(SD's included, since it became a plugin).

## The contract apps test against

The app doesn't copy lists or payloads from here:

- **`latris capabilities --surface`** (`build_surface_manifest()`): per
  stable model type, whether it's a plugin, its outcome role, its
  build-spec block and that block's JSON schema, its CLI group, and its
  result kinds with their analysis, chart kinds and `needs_dataset`.
  `manifest_version` changes only when a key is removed or changes meaning.
- **`latris.testing`**: one example project per model type, shipped in the
  wheel (`examples/*.json` build specs plus small CSVs).
  `build_example(name, root)` builds one; `example_payloads(workdir)`
  builds all and returns every recorded payload by result kind. Together
  they record every result kind (tested), so the app can render each one
  against the pinned release instead of copies that drift.
  `build_full_report(root)` builds the `system` example with something in
  every section of a report (`FULL_REPORT_FINDINGS`: the findings it
  records, one on each rung), for a test that a format of the report
  shows every section a pack declares
  (`tests/exporters/test_pack_coverage.py`).
- **`exporters.markdown.diagram_sections(paths, model_type=None)`**: what
  each diagram in the report's Diagram section draws (model type, or
  `WHOLE_MODEL`, and its `###` heading), in order. `render` composes the
  section from the same function, so a surface that draws its own figure
  per diagram (hosted page, Word, review pack) shows exactly the report's
  diagrams.
- **`operations.data_trace.traces(paths)`**: the report's trace from each
  factor back to its data (its datasets section, "From each factor to its
  data"), as `FactorTrace` models, one per factor of the model map in the
  model's order, and an empty list when nothing is bound. Each says whether
  the factor rests on data or on judgement alone, and for each binding: its
  acceptance and who gave it, the steps from the output upward (summary, code
  origin, who wrote it, review, checks, tests, latest run and how it was
  recorded) and the datasets at the top (where from, fingerprint, lineage
  claimed), with `concerns` in words. `latris data trace <factor>` and
  `GET /api/data/trace/{factor}` answer the same model for one factor, so a
  surface that draws the trace its own way (a diagram, a page of the hosted
  report) draws what the report says, and adds nothing of its own to it.
- **`operations.elicitation.load_sessions(paths)`**: the recorded
  elicitation sessions a report lists. An index entry's `file_path` is
  relative to the project root, not the elicitations folder; `session_file`
  is the one place that resolves it, and `latris elicit` goes through it
  too. A surface that joins the path itself finds no sessions and says
  "None" without an error
  (`tests/operations/test_elicitation.py::test_a_report_lists_the_recorded_sessions`).

## The reader's form

A result's summary and claims are written once, for someone checking the
analysis: exact figures, the model's own notation. A reader who has to decide
something needs the same numbers said differently, and prose written from
claims may only repeat the numbers they give. So the wording is deterministic
code in one module, `operations/reader.py`, and never a prompt's job. It is
pure (no project, no model type, no AI) and holds to one rule: **what a reader
is shown never contradicts the exact number** (`tests/operations/test_reader.py`
holds each form to it with property tests).

| Form | Function | Reads as |
|---|---|---|
| A number at the precision its spread supports | `rounded` | "41 kt" |
| A probability as a count, the group named, beside the percentage | `count` | "about 84 in 100 patients with both signs (84%)" |
| A range in words | `spread` | "most likely about 41 kt; 95 in 100 runs fall between 28 and 55" |
| A range alone, for a central value outside it (the mean of a skewed run) | `between` | "90 in 100 runs fall between 0 and 50" |
| A count of things (runs, cycles), in full | `whole` | "2,000" |
| A change as an absolute, the relative figure only beside it | `change` | "from 2 in 100 to 4 in 100 (twice as likely)" |
| A word beside a probability, always with the number | `worded` (`word` for the word alone) | "likely (80%)" |
| A probability as a count, its percentage and the word together | `chance` | "about 27 in 100 cases (27%, unlikely)" |
| A difference between probabilities in percentage points | `points` | "8.2 percentage points" |
| How often something happens, as a count over a round number of years | `frequency` | "about 5 times in 100 years"; "2.5 times a year" |
| The round number a probability is counted out of | `out_of` | 10,000 for 0.0012 |
| A number someone set (a threshold, a cycle's length), as written: never rounded, thousands separated, never an exponent | `given` | "0.0025"; "1,250 USD" |

The rules, each a constant or a few lines in the module:

- **Rounding** is to two significant figures, or as many as it takes to tell
  an interval's ends apart, never more than six; half to even, on the number
  as written. Rounding never changes which side of another number a value is
  on, so a value inside its interval stays inside once all three are rounded.
- **A count** is out of 100 where that is within 5% of the probability or of
  its complement, whichever is smaller; otherwise out of 1,000, and so on to a
  million (1.2% is "12 in 1,000", never "1 in 100"). "about" marks a count
  that was rounded. The percentage printed is the count's own. Past one in a
  million it is a bound ("fewer than 1 in 1,000,000").
- **A change** puts both counts over the same number, the smallest at which
  the counts stand in the ratio the relative figure states. No relative
  figure when either probability is 0, or when even counts out of a million
  don't bear it out (two probabilities of a few in a million); a bound past a
  thousand times.
- **A word** comes from a scale in the module's registry (`SCALES`): its
  bands in whole percent, its definition, its reference, which band a number
  in two bands takes, and what happens outside every band. The band is looked
  up for the whole percentage shown (`f"{p:.0%}"`), so the word and the number
  beside it agree. Three scales: `icd203` (the default; a shared edge takes
  the word nearer an even chance, and the outermost word is kept below 1% and
  above 99%), `ipcc` (overlapping bands; the narrowest a number falls in) and
  `counts` (no word: the count and the percentage). **Adding a scale is one
  entry there**, and one more line when it brings words no other scale
  uses: the trace API's list of the words a `verdict` can be (`Verdict` in
  `operations/specs/toc.py`), which a test holds to the registry's words
  (`test_the_api_names_exactly_the_scales_words`). The methods registry lists each scale from it
  (`probability-words-<id>` in `latris foundations`), and a report's Methods
  section cites the project's scale when it shows a result worded with it
  (a process trace), and no scale when the project's has no words. The band
  edges are tested against the published tables, written out in the test
  and read against the primary documents (ICD 203 and the IPCC's guidance
  note) on 2026-12-20.

**One scale per project.** A project words every probability on one scale,
never mixed: `ProjectFoundation.probability_scale`, `icd203` when nothing was
chosen, set with `latris project set probability_scale <id>` or `project
update --probability-scale <id>` (each refuses an id the registry doesn't
hold, listing those it does). The module's functions take the scale in
force when none is named (`reader.using`, `reader.for_project`), and the
places that word a project's results for a reader put the project's in force
around their work: `results show` (the reader's form), the report's Results
section, the interpretation's claims (`result_claims.claims_by_section`) and
process tracing. A result is worded when it is read, never when it was run,
so changing the scale changes the words and not the numbers, and nothing is
run again. A recorded process trace keeps the word it was recorded with in its
payload, but the report and the claims word its posterior again on the
project's scale. An interpretation written before the scale changed is out
of date wherever its claims carried a word, as it is whenever its claims
change. A build spec carries the choice (`context.probability_scale`,
written only when it isn't the default). One scale per report, per model
type or per result isn't offered.

**What uses it.** Process tracing's `verdict` (the word beside a link's
posterior) takes the project's scale's word, and none on `counts`; the API
lists every scale's words as the values the field can hold, and null.

**A result's reader's form.** Beside its technical summary and claims, a
result kind can give the same result worded for a reader:
`ResultKind.reader_summary` (payload → a sentence) and
`ResultKind.reader_claims` (payload → claims by interpretation section, as
`claims` gives them). Factor and state names are in words, never
`P(… | …)`; a probability is a count with its group, its percentage and the
scale's word; a change is an absolute with the relative figure beside it;
a warning that a comparison may be misread becomes an open question.
Every number goes through this module. `result_claims.reader_for` gives both;
`latris results show --reader` prints them, and `results show --json` and
`GET /api/results/{run_id}` carry `reader_summary` and `reader_claims` beside
`claims`. The technical form is unchanged. `tests/operations/test_reader_claims.py`
holds each reader's claim to three rules: no notation, no more digits than
the module gives, and every number derivable from the payload. It also keeps
the list of kinds that have no reader's form yet, which only shrinks. The
Bayesian network's kinds have one ([#407](https://github.com/Shannon-Bengtson/latris/issues/407)
carries the other probability model types), and so do the fault tree's, the event tree's and the
bow-tie's own kinds and their Monte Carlo ([#435](https://github.com/Shannon-Bengtson/latris/issues/435)),
the decision tree's and the Markov model's analyses and probabilistic sensitivity analyses, analysis of
competing hypotheses and process tracing ([#436](https://github.com/Shannon-Bengtson/latris/issues/436)),
and every other model type's kinds and the shared analyses (tornado, global sensitivity, network
measures, influence, survival) ([#408](https://github.com/Shannon-Bengtson/latris/issues/408)). An
input's notation is put in words there too ("the chance that Demand is High", "the chance of going from
Healthy to Sick each cycle"), and a list too long for a sentence ends "and others" rather than with a
count the result doesn't hold. Results
that aren't probabilities follow the same rules: a value is `rounded` to what its spread supports, with
its units (at most three figures, enough to tell a decision's options apart where they can be); a range is a `spread` in words; what drives a result (a tornado's widest bar, a global
sensitivity's largest share, a Monte Carlo's strongest driver) is named in words, its statistic left in
the technical form; a network measure or an influence class is said by factor name, the measure unnamed.
Their tests (`tests/operations/test_reader_claims_*.py`) hold each claim, on a library model where one
records or can run the kind, to the checks in `tests/operations/reader_form_checks.py`: the three rules,
and no statistics term a reader isn't expected to know (rank correlation, Sobol, betweenness,
percentile, elasticity and the like).
A frequency is a count over a round number of years, with no percentage and no word from a scale: a
frequency isn't a probability, and turning it into one takes an assumption the analysis didn't make
(decided in [#453](https://github.com/Shannon-Bengtson/latris/issues/453), 2026-12-22: not for now). A
Monte Carlo's range is its 5th to 95th percentile, said as "90 in 100 runs". FOUNDATIONS.md → "Numbers
worded for a reader" has the sources.

**Where the reader's form is shown**
([#409](https://github.com/Shannon-Bengtson/latris/issues/409)). A report pack says how its Results
section words results (`PackConfig.results_form`): `client` and `publication` show each result's
reader's form (its heading, its charts and `reader_summary`) where the results are and its technical form
(tables, run date, notes) in the Technical appendix, under "Results for the modeller" (the
`results_detail` chunk); `workshop` shows the reader's form alone, where the results are;
`audit` and `review` keep the technical form. A kind with no reader's form yet is shown in its technical
form where it is, in every pack. Each chart is drawn once, beside the reader's form. The interpretation
sections someone deciding reads (`InterpretSectionSpec.reader_form`: the answer, the confidence
assessment, sensitivity, implications and key findings) take each result's `reader_claims` in place of
its claims (`result_claims.claims_by_section(..., for_reader=True)`), so prose written against the
technical claims shows as out of date like any whose claims changed; the other sections keep the
technical claims. The claims those sections work out from the model itself are worded the same way
(`interpret.extract_claims` calls their extractors with `for_reader`): the graph measures name no measure
and give no score (the factors the most chains of cause and effect run through, the factor with the most
links, or each of those tied for it), evidence coverage is counted ("5 of the 12 links have a source"), and a type that declares
`Formalism.reader_claims` gives its own measures in a reader's words, most of them as the reader's form of
its analysis run live (`formalisms.live_reader`). Where that is the very sentence a recorded result's reader's
claims make, the section says it once; so does a sentence two results make alike. Their prompt is told to write from the claims as worded (AI_LAYER.md → "Interpret
prompts"). Where the technical form words a probability (a process trace's posterior), the word is on
the project's scale too ("One scale per project", above).

**The scale, defined in the report.** A report that words results for a reader and whose text outside
its appendix uses one of the project's scale's words, matched as whole words in any case, defines the
scale in a section of its own, "Probability words" (`exporters/report/scale.py`; the `probability_scale`
chunk): each band's word and range in whole percent, the scale's rule at its edges (`Scale.edges`) and
its reference, all read from `operations/reader.py`'s registry. It sits in the Technical appendix, where the
structure places it, in every pack that words results for a reader. A report without any of the words, or
of a project on `counts`, has none. The Methods section still cites the scale where a shown result is
worded with it (above).

## The aggregate report

`latris export md` with no `--model-type` renders the whole project. Its
diagram section composes **one subsection per used formalism** (selected in
`project.yaml` or with mapped view members), each drawn by that formalism's
Mermaid hook, in model-type-registry order, with per-type loop legends
where they apply. The whole-substrate sketch is kept only when edges exist
outside every used view (an unmapped node alone draws as an unconnected
box, which tells the reader nothing). The share link under the diagram
stays project-wide.

## Migrating the legacy five

CLD, DAG, FCM, BN and SD predate the registry; their report surface is
special-cased (`interpret.py` branches, `_TITLES`, `_charts`,
`result_claims.py` dispatch, the generic Mermaid sketch). One PR per type,
ordered **bn → sd → cld/dag/fcm**, moves each into
`operations/formalisms/`:

- result kinds registered as `ResultKind`s — **kind strings unchanged**, so
  recorded runs, staleness and share links keep working;
- claims moved out of `interpret.py` / `result_claims.py`;
- spec hooks around the existing `SpecBN` / `SpecSD` blocks (FCM gains a
  weights block);
- proper Mermaid hooks: BN shows states, observed evidence and the target
  (numbers stay in Results); SD shows stocks/flows with polarity; CLD keeps
  the polarity sketch, now owned by its plugin.

After each migration the hardcoded lists shrink: `KIND_ORDER` /
`KIND_MODEL_TYPE` derive from the registry alone, and
`tests/operations/test_formalisms.py::LEGACY` empties — the full-wiring
guard then covers every stable type.

Watch points: `build.py` (sd outcome special-case), `handover.py`,
`share_link.py`, `ai/context/`, `view_roles.py`, `REPORT_LIMIT` for
`bn-query`, and `tests/latris_present/test_figure.py` in the app (the
Mermaid/figure loop-numbering agreement).

## Out of scope (for now)

- DOT views beyond `system_map` / `cld` / `dag`.
- Interactive diagram semantics in the gui canvas (unchanged — the figure
  registry reuses its layout data).
