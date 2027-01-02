# CLI reference

Current command catalogue for the `latris` CLI. The GUI is now the
primary product surface, but the CLI remains the scriptable interface over
the same project format and operations layer.

For exact flags, run:

```bash
latris --help
latris <group> --help
```

## Commands by stage and track

Every command's place in the workflow (`schema/workflow.py`; rules in
[`WORKFLOW_STRUCTURE.md`](WORKFLOW_STRUCTURE.md)). The sections after this
one are by command group.

<!-- commands-by-place:start (generated: python scripts/gen_cli_index.py) -->

| Place | Commands |
|---|---|
| **Frame** | `project set`, `project show`, `project update` |
| Frame: Question and scope | `project set-question`, `threshold add`, `threshold list`, `threshold remove`, `threshold show` |
| Frame: Model type selection | `project choose`, `project retire`, `project revise`, `project select-models` |
| Build: Structure | `attr set`, `edge add`, `edge list`, `edge remove`, `edge retype`, `mapping add`, `mapping leave-out`, `mapping list`, `node add`, `node list`, `node remove`, `node remove-many`, `node rename`, `node retype`, `node show`, `view attributes`, `view auto-project`, `view project`, `view set` |
| **Formalise** | `ach show`, `argument show`, `bowtie show`, `dt show`, `eq show`, `et show`, `ft show`, `markov show`, `mcda show` |
| Formalise: Definitions | `ach element`, `ach item`, `argument element`, `argument link`, `bn remove-states`, `bn set-state-space`, `bn state-spaces`, `bowtie barrier`, `bowtie element`, `dt element`, `dt settings`, `dt share-chance`, `eq remove`, `eq role`, `et element`, `et order`, `et remove-sequence`, `et sequence`, `fcm set-settings`, `fcm settings`, `ft event`, `ft gate`, `markov element`, `markov set-settings`, `markov settings`, `mcda element`, `sd roles`, `sd set-role`, `sd set-settings`, `sd settings`, `sd unset-role`, `toc level`, `toc levels`, `view role` |
| Formalise: Values | `ach rate`, `argument claim`, `bn cpts`, `bn learn`, `bn noisy-or`, `bn set-cpt`, `bn set-noisy-or`, `bn set-weighted`, `bowtie frequency`, `bowtie target`, `dt branch`, `dt payoff`, `eq formula`, `eq input`, `eq parameter`, `et frequency`, `et probability`, `fcm set-weight`, `fcm weights`, `ft probability`, `markov hazard`, `markov remove-hazard`, `markov remove-reward`, `markov remove-transition`, `markov reward`, `markov start`, `markov transition`, `mcda criterion`, `mcda score`, `sd constants`, `sd equations`, `sd set-constant`, `sd set-equation`, `sd set-initial-value`, `sd set-table`, `sd stocks`, `sd tables`, `toc prior`, `toc remove-test`, `toc test`, `toc tests` |
| Formalise: Ranges | `range clear`, `range correlate`, `range list`, `range set`, `range uncorrelate` |
| Formalise: Scenarios | `bn remove-scenario`, `bn scenarios`, `bn set-scenario`, `eq remove-scenario`, `eq scenario`, `eq scenarios`, `scenario list`, `scenario rename`, `sd remove-scenario`, `sd scenarios`, `sd set-scenario` |
| **Analyse** | `results list`, `results show` |
| Analyse: Structural analysis | `analyse adjustment-sets`, `analyse blanket`, `analyse d-sep`, `analyse drivers`, `analyse influence`, `analyse loops`, `analyse network`, `analyse paths`, `analyse propagate`, `analyse shortest-path`, `toc analyse` |
| Analyse: Base-case analysis | `ach analyse`, `argument analyse`, `bn explain`, `bn marginals`, `bn query`, `bowtie analyse`, `eq evaluate`, `et analyse`, `fcm indices`, `fcm infer`, `ft analyse`, `sd loops`, `sd simulate`, `toc trace` |
| Analyse: Option comparison | `bn compare`, `dt analyse`, `markov analyse`, `mcda analyse`, `sd compare` |
| Analyse: Uncertainty analysis | `analyse uncertainty` |
| Analyse: Sensitivity analysis | `analyse sensitivity` |
| Analyse: Estimation from data | `analyse brief`, `analyse estimate`, `analyse record-estimate`, `markov fit-survival`, `sd calibrate`, `toc impact` |
| **Test** | `test add`, `test add-implied`, `test confirm`, `test edit`, `test implied`, `test kinds`, `test list`, `test remove`, `test retire`, `test run`, `test show`, `test waive` |
| Test: Tests against outcomes | `prediction add`, `prediction list`, `prediction resolve` |
| Interpret: Findings | `finding add`, `finding edit`, `finding list`, `finding remove`, `finding show` |
| Interpret: Interpretation | `interpret initialise`, `interpret list`, `interpret refresh-claims`, `interpret restore-prose`, `interpret sections`, `interpret set-prose`, `interpret show` |
| Communicate: Report | `export md`, `export sections`, `results hide`, `results unhide` |
| Communicate: Diagram | `export dot` |
| Communicate: Sharing | `export formats`, `export model`, `export spec`, `link`, `sync link`, `sync report-link` |
| Use: Contract | `contract available`, `contract init`, `contract input`, `contract output`, `contract remove`, `contract show`, `contract types` |
| Use: Prediction | `predict` |
| *AI assistance* (track) | `ai apply`, `ai call attack`, `ai call challenge`, `ai call draft`, `ai call explain`, `ai call find-connections`, `ai call find-counter-pathway`, `ai call peer-review`, `ai call project-view`, `ai call research-gaps`, `ai call run`, `ai call scope-check`, `ai call steelman`, `ai call suggest-citations`, `ai chain abort`, `ai chain advance`, `ai chain reject-step`, `ai chain show`, `ai chain start`, `ai chains list`, `ai config set`, `ai config show`, `ai interactions list`, `ai interactions show`, `ai key list`, `ai key set`, `ai key unset`, `ai prompts list`, `ai prompts show`, `ai reject`, `ai task apply`, `ai task emit`, `checkpoint pace`, `checkpoint record`, `checkpoint show`, `checkpoint skip`, `completeness check`, `completeness dismiss`, `completeness list`, `completeness mark-added`, `completeness override`, `interpret generate-all`, `interpret generate-prose`, `mapping approve` |
| *References* (track) | `assumption add`, `assumption close`, `assumption edit`, `assumption list`, `assumption remove`, `assumption show`, `contribution close`, `contribution list`, `contribution show`, `decision add`, `decision close`, `decision edit`, `decision list`, `decision remove`, `decision show`, `evidence add`, `evidence check`, `evidence edit`, `evidence list`, `evidence remove`, `evidence show`, `exclusion add`, `exclusion close`, `exclusion edit`, `exclusion list`, `exclusion remove`, `exclusion show`, `provenance`, `question add`, `question close`, `question edit`, `question list`, `question remove`, `question show`, `ref add`, `ref edit`, `ref fetch`, `ref import`, `ref import-doi`, `ref list`, `ref remove`, `ref search`, `ref show`, `ref snapshot`, `session activity`, `session answer`, `session close`, `session list`, `session reveal`, `session show`, `session start` |
| *Data* (track) | `data add`, `data bind`, `data binding list`, `data binding remove`, `data chart`, `data grid`, `data list`, `data map`, `data map-dataset`, `data map-dataset-series`, `data map-series`, `data pull`, `data push`, `data recipe add-dataset`, `data recipe check`, `data recipe list`, `data recipe new`, `data recipe output`, `data recipe show`, `data remote set`, `data remote show`, `data remove`, `data run`, `data shapes`, `data show`, `data step add`, `data step combine`, `data step discard`, `data step drafts`, `data step keep`, `data step propose`, `data step remove`, `data step rename`, `data step set`, `data step show`, `data step try`, `data store status`, `data store verify`, `data template list`, `data template show`, `data trace`, `data view` |
| *Review and challenge* (track) | `challenge add`, `challenge close`, `challenge edit`, `challenge list`, `challenge remove`, `challenge show`, `challenge turn`, `mature approve`, `mature propose`, `mature review`, `signoff add`, `signoff close`, `signoff list`, `signoff remove`, `signoff show` |
| *Checks* (track) | `check coherence`, `check fix`, `check integrity`, `check structure`, `check summary`, `contract check`, `finding check-stale`, `gate` |
| *Versions and history* (track) | `contract diff`, `diff`, `log`, `status`, `version add`, `version alternative`, `version compare`, `version current`, `version get-latest`, `version milestone`, `version preferred`, `version publish`, `version reconcile`, `version reconcile-preview`, `version restore`, `version switch`, `version sync-status`, `version tree`, `version update` |
| *Project* (track) | `capabilities`, `docs`, `doctor`, `foundations`, `init`, `replicate build`, `replicate changed`, `replicate check`, `replicate list`, `sync clone`, `sync fetch`, `sync login`, `sync members`, `sync projects`, `sync pull`, `sync push`, `sync remote`, `sync share`, `sync status` |
| Composite | `build`, `import` |

<!-- commands-by-place:end -->

## Global

```bash
latris --version
latris --help
latris doctor
latris capabilities [--json]
latris capabilities --surface [-m TYPE]           # surface manifest for apps: spec blocks, result and chart kinds per type
latris foundations [--json]                      # the methods registry behind the report's Methods and foundations section
latris docs [agents|readme|llms|foundations]     # the guide, from the installed package
latris replicate list                            # textbook models rebuilt in Latris (works outside a project)
latris replicate check [ID ...] [--keep DIR]     # build each, run its analyses, compare with the known results
                                                 # (one that fetches its data is skipped offline)
latris replicate build ID DIR                    # one as a project of your own, analyses run
latris replicate changed [--ask]                 # in a project started from the library: what the model says differently now
                                                 # (`list` and `changed` are operations: GET /api/replicate, POST /api/replicate/changed)
latris --json <group> <command> ...
```

These, `init` and `ai key` are commands only, with no operation spec or route: `doctor` checks this
machine's git; `capabilities`, `foundations` and `docs` read the installed package's registries outside any
project, and their `--json` is the manifest itself (the app reads model types from `/api/model-types` and
help from `/api/help/topics`); `init` makes a folder on this machine; and an API key must never travel
through a route. A command built from an operation (`operations/spec.py`) gives the same JSON as its route;
the `ai call <prompt>` shortcuts are `ai call run <Prompt>` under a short name.

`--checked`, on the commands that set a value, records that you have
checked it: the value is stored with `checked` (your name and the time).
Setting or editing the value again without `--checked` clears that, and a
session an AI agent drives is refused the flag: only a person checks (a
build with `--verified-by human --confirmed-by-person` is how an agent
records what a person checked and told it).

`--json` (before the command group) makes supported commands print one
JSON object instead of rich text: `{"result": ..., "commit_sha": ...}` for
mutations (the server routes' shape) and `{"result": [...]}` for listings.
Errors print `{"error": ..., "type": ...}` with the usual exit codes (1 for
not-found / git / sync errors, 2 for invalid input). Supported today:
`node add|list|show|rename|remove`, `edge add|list|remove`, `attr set`,
`view set|role`, `ref add|list`, `evidence add|check`, `check coherence|integrity|structure`, `gate`, `build`, `init`, `docs`,
`analyse loops|propagate|drivers|paths|shortest-path|network|influence|d-sep|blanket|adjustment-sets`, `interpret initialise|list|show|set-prose|restore-prose`,
`bn` (setters, `state-spaces`, `cpts`, `marginals`, `query`, `sensitivity`), `sd` (every command; it prints
what its route answers, e.g. `sd simulate`'s `{success, baseline, comparison, run_id}`, thinned with
`--max-points N`) and `fcm`
(`set-weight`, `weights`, `infer`). `check structure` and `gate` keep their exit codes in JSON mode (1 while something is left).

`latris foundations` prints the methods-and-foundations registry — the same
registry that generates the report's Methods and foundations section and the
capability manifest's `foundations` block, so the three cannot drift apart.
Each entry names the method, its citation, what Latris uses it for, and its
stated limits; `--json` emits the raw list. `latris docs foundations` prints
the prose companion (docs/FOUNDATIONS.md, bundled in the wheel).

`latris replicate` runs the replications that ship in the wheel
(`src/latris/replications/`): textbook models (the Asia network, Bass
diffusion, the SIR epidemic, Lotka-Volterra, Pearl's, Korb & Nicholson's and
Kosko's examples, DAGitty's example DAGs, Senge's archetypes, and a seminal
example for each of Markov, decision tree, argument map, fault tree, event
tree, bow-tie, MCDA, ACH, equation model, process tracing and global
sensitivity)
rebuilt from a build spec, with the results each must reproduce. `check`
builds each into a temporary project, runs its analyses and prints expected
against computed values, with where each expected value comes from
(`published`, `closed_form` or `exact`) and who has compared it with the original
(nobody, an AI or a person); it exits 1 if any differs. `--keep`
keeps the projects; `build` makes one to inspect. `--json` works for all three.
A kept or built project records the citations as attached by an AI and the
values as unverified: nobody has read the sources or checked the values for it.

The replications are also the **library**: starting points for a project of
your own. `latris init <name> --from <id>` creates the project, builds the
model, runs its analyses and prints how many of its results reproduce the
original; the project's question is the model's, and
`provenance/imports.yaml` records which model it started from, who loaded
it and what came with it. The results the original must reproduce become
the project's first comparison tests (`latris test list`; kind
`library-check`, set by the library and already run), so the project keeps
being held to its source as it is changed. One reads as inconclusive when
the result it reads is out of date: run that analysis again, then `latris
test run`. Its citations are recorded as attached by an AI
(nobody has read the sources for this project), and so is everything else
a model's file doesn't say a person wrote or checked. `latris replicate
changed` says what the library model says differently now than when it was
loaded (`GET /api/library/changes`), and `--ask` raises an open question
about each difference (`POST /api/library/changes/ask`); nothing else is
changed. The server serves the same: `GET /api/library`,
`GET /api/library/{id}` (with its checks), `POST /api/library/{id}/load` (into
the open project, which must have no factors and no uncommitted changes yet) and
`GET /api/library/loaded`. Each catalogue entry lists the optional extras its
analyses need (`requires`: `data`, `quant`) and the datasets it downloads the
first time (`downloads`). A load checks both before writing anything, and if
building still fails it takes back what it wrote (a new project's folder is
removed; a project loaded into goes back to its last commit), so it can be
tried again.

## Project

```bash
latris init <name> --question "..."
latris init <name> --from <library-id>   # start from a library model (`latris replicate list`), analyses run
latris project show
latris project set-question "..."
latris project set <field> "..."   # name | background | boundary | exclusions | predictions | coverage_dimensions | granularity_level | audience | probability_scale
latris project select-models <model-types>   # set the list; a type taken off has its decision closed as reversed
latris project update [--name ...] [--question ...] [--background ...] [--audience ...] [--probability-scale S] [--model-type T ...]  # several fields, one commit
latris project choose <model-type> --rationale "..."   # choose one and record why (the report's Modelling Approach)
latris project revise <model-type> --rationale "..."   # a new reason for a type already chosen
latris project retire <model-type> [--rationale "..."] # stop using it; the decision is closed, kept on record
latris threshold add <factor> above|below <value> [--units U] [--time T] [--description "..."]   # a number the decision turns on
latris threshold list                    # each one, where it stands, and how much is recorded about it
latris threshold show <id>               # one; `latris provenance <id>` lists what is recorded about it
latris threshold remove <id>             # its citations go with it; what was argued about it stays
latris build --spec model.yaml [--verified-by human|ai] [--reuse] [--dry-run]   # '-' reads stdin
latris import links.csv --format links-csv [--name NAME] [--reuse] [--dry-run]   # another tool's file; '-' reads stdin
```

A **decision threshold** is the number the decision turns on: a factor, above or below, a value with
units, optionally a time on the model's clock ("Fish stock above 30 kt at time 10"). `threshold add`
refuses a factor the model doesn't have, and units that convert to the factor's own in none of the model
types that give it units (put `--` before a negative value). It is stored with the project and has the routes
`GET` and `POST /api/thresholds`, and `GET` and `DELETE /api/thresholds/{threshold}`. A threshold has no reason field of its own: it is a target like a
factor's value, so where the number comes from is said with the ordinary commands, naming it by its ID:
`latris evidence add <id> value <key>` (or `description`), `latris assumption add "..." --target <id>`,
`latris decision add "..." --rationale "..." --target <id>`, and likewise a question, a challenge or a
sign-off; `latris mature review <id>` records a person's check. One with no source, assumption or
decision about it is accepted: `latris gate interpret` lists it (`unsourced_thresholds`, never blocking)
and the report says no source or reasoning is recorded for it. The report states each threshold at its
top, under "What the decision turns on". When the factor a threshold is about is removed, the threshold
is kept and `latris check integrity` lists it.

Results are read against the thresholds (SCHEMA_NOTES.md → "Decision thresholds"): a base-case run
(`latris sd simulate`, `latris ft analyse`, …) says, in its summary and its claims, which side of each
threshold the model's value falls and by how much; `latris analyse uncertainty` with no `--threshold` gives
the share of the runs that meet each recorded threshold on one of its outputs, marked as the recorded one;
and the client report follows its answer with one sentence per threshold. A statement made before a
threshold was changed or recorded is said to be out of date, not restated.

**The scale of probability words** a project's reports use is one of its fields: `latris project set
probability_scale <id>` (or `project update --probability-scale <id>`; the routes `PUT /api/project/field` and
`PATCH /api/project`), one of the scales `latris foundations` lists (`probability-words-<id>`), `icd203` when
none is chosen. Each refuses an id that isn't one of them, listing those that are. It is used for every
probability worded for a reader in the project (a result's reader's form, process tracing's word, the
report), never mixed, and it changes the words and not the numbers: nothing is run again, and an
interpretation whose claims carried a word shows as out of date. A build spec carries it as
`context.probability_scale`.

`build` is one operation with a route (`operations/specs/build.py`): `POST /api/build` takes the spec as
data (`spec`) or as written in a file (`text`), with `verified_by`, `reuse` and `dry_run` (what it would add,
reuse and change, or why it can't; nothing changes). Run by an AI agent, its result also carries the open
`checkpoint`.

`import` reads a file in another tool's format (`latris export formats` lists them) into a build spec and
builds it the same way: checked in full first, one commit. What comes in is recorded as `imported`, whoever
runs it, and the import itself once (`provenance/imports.yaml`: the file's name, its format, who, when).
It lists what the file holds that wasn't taken (a column the format doesn't have). `POST /api/import`
takes the file's contents as `text`, with `format`, `name`, `reuse` and `dry_run`.

`build` adds a whole model from one YAML or JSON spec — `factors` (label,
kind, description, sources, contradicts), `links` (from, to, kind, polarity,
rationale, weight, description, confidence, sources, contradicts), `sources` (key, title, authors,
year, container, doi, url, notes), `assumptions` (text, or text + target +
rationale), `questions`, `findings` (statement, category, detail, targets;
recorded as proposed), `challenges` (statement, target), `interpretation`
(section, prose, by), `decisions` (statement, rationale, target), `thresholds`
(factor, direction, value, units, time, description, sources, contradicts: the
decision thresholds; an assumption, a decision or a challenge names one by its
place, `thresholds[1]`), `outcome`
and an optional `model_type` — as **one commit**. Links and citations refer to
factors by label and to sources by key, from the spec or already in the
project. The whole spec is checked first and nothing changes if anything
fails to resolve; a step that can only fail while it is applied (`bn.learn`
from a dataset that doesn't fit the network) rolls the build back, files it
created included. Field names match the hosted MCP server's
`apply_changes` operations. See `src/latris/schema/build_spec.py`. A spec
written before these keys were renamed spelt a link's or a range's `rationale` as `reason` and
a challenge's `statement` as `argument`; those still read.

A spec written by `latris export spec` (and so a share link) also says
where each thing came from and who checked it: `made_in`, `origin` and
`by` at the top, and `origin`, `checked` (`by`, `at`) and `by` on the
items that differ or were checked. Building it keeps them, so a check
reads as made by that person, on that date, in that model. An AI agent's
own `latris build` keeps the origins and drops the people (it says how
many checks it left): only an import or a person's build brings a check
with it.

## Model Map: Nodes And Edges

```bash
latris node add <label> [--kind concept|variable|event|actor|state|decision|hazard]
latris node list
latris node show <id>
latris node rename <id> <new-label>      # labels are unique (case-insensitive)
latris node retype <id> <kind>           # what kind of thing it is
latris node remove <id> [--rationale …]  # also removes its links and every row about them
latris node remove-many --node <id> … --edge <id|'From -> To'> …   # one commit, one undo

latris edge add <from-id> <to-id> [--kind relation|causal|dependency|temporal|decomposition|conditional|informational|flow|support|logical|association]
latris edge list
latris edge retype <id|'From -> To'> <kind>
latris edge remove <id|'From -> To'>
```

Without `--kind`, a link is a general one (`relation`) while the project has no model type: it
says one factor bears on another, and whichever type is chosen later reads it as its own. Once a
type is selected, a new link takes the first selected type's kind
(`ModelTypeSpec.default_edge_kind`): `causal` in the causal types, `dependency` in an equation
model, `logical` in a fault tree, `support` in an argument map. A build spec's link without a
`kind` takes the spec's model type's kind the same way.

A project with no model type is a model map and nothing more. Commands that work on one type
(`finding add`, `completeness`, `link`) use the project's first selected type unless told
otherwise, and say to choose one (`latris project select-models <type>`) when there is none.

`edge add` refuses a second link of the same kind between the same two
nodes. Removal deletes descriptions, confidence, polarity, citations,
parameters, roles and mappings for what was removed, in the same commit;
challenges, findings, signoffs and other history are kept.

## Attributes, References, Evidence

```bash
latris attr set <target-id> <attribute> <value>   # description | confidence
#   confidence: low | medium | high | quantitative-pending | by-definition
#   (by-definition: true by definition or accounting; needs no source and
#   doesn't count against evidence coverage)

latris ref add <bibkey> --title "..." --author "..." --year ... [--doi ...] [--url ...] [--cited-via <key>] [--type <csl type>]
#   --type: what kind of publication, as a CSL item type (article-journal, report, book, chapter, webpage,
#   article-newspaper, thesis, ...); refused outside CSL's list, naming the closest. `ref import` and
#   `ref import-doi` set it from the BibTeX entry type and from what OpenAlex says.
latris ref edit <bibkey> [--title ...] [--author ...] [--year ...] [--doi ...] [--url ...] [--notes ...] [--cited-via <key>]   # "" clears
latris ref remove <bibkey> [--with-citations] [--rationale "..."]
latris ref list
latris ref show <bibkey>                    # its details, and what was read of it
latris ref import <bibfile.bib | "@article{...}">   # BibTeX entries: a file's path or the text; keys already there are left
latris ref search "<words>" [--limit 10]    # OpenAlex; adds nothing
latris ref import-doi <doi>                 # add one by DOI, with OpenAlex's details and abstract
latris ref snapshot <bibkey> --url <url> --extract "..." [--kind abstract|landing_page_text|full_text_excerpt]   # keep a fetched passage against a reference
latris ref fetch <bibkey> [--url <url>]   # fetch a reference's full text (default: its url, or doi.org/<doi>)

latris evidence add <target> <attribute> <bibkey> [--statement "..."] [--contradicts]
latris evidence add <target> <attribute> --dataset <name> [--column <column>]... [--statistic pearson] [--value "r=0.72"] [--statement "..."] [--rationale "..."]   # a dataset as the evidence
latris evidence check <target> <attribute> <bibkey> supports|against|off-topic|too-little|unchecked     --rationale "..." [--quote "..."] [--by human|ai]
    # --quote is looked up in the source's stored text (snapshot, fetched full text, abstract);
    # an AI's quote that isn't found is refused, and an AI's `supports` needs one.
latris evidence remove <target> <attribute> <bibkey> [--rationale "..."]   # or: evidence remove <evidence-id>
latris evidence remove <target> --dataset <name> [--column <column>]...    # data evidence, by dataset and columns
latris evidence list [--target <target>] [--attribute <attribute>]
latris evidence show <evidence-id>
latris evidence edit <evidence-id> --statement "..."    # the note only: the verdict is changed by a new check
# <target>: a factor (label or ID) or a link ("From -> To", or its edge ID)
# <attribute>: description, existence, confidence (links), or a value the target holds:
#   its model type's attribute (polarity, weight) or written with the type (sd:constant); a value the
#   type doesn't hold is refused, with the ones it does.
#   Anything else is refused.
```

A citation is a provenance entry like an assumption or a question
(`provenance/evidence.yaml`): it has an ID, the person responsible, and the
agent that wrote it when one did. `--statement` is what the source is cited for, in your words.
Each `evidence check` sets the verdict and adds a line to its `rationale`
(the old verdict, the new one, who checked, and why). `--by human` is the
check on the ladder: it records who checked and when (`checked`). A check
`--by ai` is not a person's check, and a change of verdict that isn't a
person's check clears an earlier one.

`--contradicts` records a source that argues **against** the claim. It sits
on the same link as the sources for it; reports mark it "against", list
the link under "Contested links" (sources for and against, plus open
challenges), and leave it out of evidence coverage. In a build spec, use
`contradicts: [<bibkey>]` beside `sources:`.

## Maturity

The ladder has three rungs: **proposed → checked → signed off**. It applies
to factors, links, findings, mappings, versions and milestones. No file
stores a rung: it is worked out from the thing's check (a person and a
time) and the sign-offs about it.

```bash
latris mature propose <target-id>    # back to proposed: clears the check, withdraws a standing sign-off
latris mature review <target-id>     # checked: records you and the time on the thing
latris mature review <factor-or-link> --attribute sd:constant   # one value it holds: the value's own check
latris mature propose <factor-or-link> --attribute sd:constant  # clears that value's check and nothing else
latris mature review <recipe>/<step> --how code|behaviour   # a step of a recipe: a review of its definition
latris mature approve <target-id> [--role ...] [--statement ...] [--rationale ...]   # signed off: writes a sign-off
```

A value a factor or a link holds (a constant, a probability table, an assessment of a claim, a
score) carries a check of its own. `--attribute` names it as its model type does (`sd:constant`,
`bn:cpt`, `argument_map:claim`; `polarity` and `weight` need no model type), and `mature review` and
`mature propose` then set and clear that value's check alone: the factor's or link's own check, and
any sign-off about it, stay as they are. A value is proposed or checked; `mature approve` takes no
attribute, since a sign-off is about the factor or link. A probability table is checked on each of
its rows, and counts as checked only while every row is. An attribute the factor can't have is
refused naming the ones it can, and a value it doesn't hold yet is refused naming the ones it does.
`latris provenance <factor> --attribute sd:constant` (and `GET /api/provenance` with `attribute`)
shows the value's own origin, check and rung.

A sign-off covers the thing as it was when given. Change the thing (rename
a factor, edit a finding, change the model under a signed-off version) and
the sign-off no longer stands: the record stays, the rung drops back, and
the report says it was given for an earlier state. Renaming or retyping a
factor or link also clears its check. A change to something else leaves a
sign-off standing, except where the thing signed is computed: a sign-off
about the whole model or a version also lapses when the project's own text
changes (its question, boundary and the rest, the model types chosen, a
decision threshold, the probability-word scale; not its name) or the data a
factor is bound to changes (its binding, a step behind it, a dataset), and one about a
result doesn't stand while the result is out of date. A result that is out
of date can't be signed off: `mature approve` and `signoff add --target`
refuse it and say to run the analysis again and sign off the new result.
The rule and what each kind covers: [PROVENANCE.md](PROVENANCE.md) → "What
a sign-off covers". A withdrawn sign-off stays on record
with who withdrew it and when.

`version milestone --maturity`, `version update --maturity` and `finding
list --maturity` take `proposed`, `checked` or `signed-off`.

**Run by an AI agent** (the shell sets `CLAUDECODE`, `AI_AGENT` or
`LATRIS_AGENT`): new work is recorded `ai-proposed`, `--by` /
`--verified-by` default to `ai`, and commits carry
`Recorded-by-agent: <name>`. `mature review|approve`, `signoff add`,
`mapping approve`, `challenge close` and a check, build or prose
`--by human` then need `--confirmed-by-person`: the person reviewed it and
asked the agent to record it (the commit says so).
`LATRIS_AGENT=none` turns detection off.

## Provenance

```bash
latris provenance <target> [--attribute <attribute>]   # everything recorded about one thing
latris provenance --model                              # ... about the model as a whole
latris provenance [--kind <kind>] [--open]             # the register: every entry, with what each is about
```

A step of a recipe is a target like the others, named `<recipe>/<step>` (`latris provenance weekly/filled`,
`latris decision add "…" --target weekly/filled`). A step's check is a review of its definition: its code (its file, its checks' files
and every project file they import), settings, docstring, checks and key. `--how` records how the review was
made: `code` (the person read it) or `behaviour` (they looked at what a run of it did, so it needs a
successful run of the step as it is defined now); nothing else takes `--how`, and a step isn't reviewed
without it. The review records the fingerprint of the definition and stands while the step still has it, so
a change to any part clears it, an edit to the code's file included, and a sign-off about the step lapses
the same way. A different environment doesn't clear it: when the step's latest run used other versions
than the run it was reviewed with, the block says which.

`latris provenance <target>` prints the thing's block, in one order: how
it came to be and whether a person has checked it, the reason for it, the
record of what produced it, then each kind of entry about it. What is
empty is left out. `--json` gives the same block as data (as
`GET /api/provenance` does).

### Entries

The kinds of entry a person adds, with the same verbs and the same options:

```bash
latris assumption add "..." [--rationale "..."] [--target <target>] [--attribute <attribute>]
latris decision   add "..." --rationale "..."   [--target <target>] [--attribute <attribute>]
latris exclusion  add "..." --rationale "..."   [--target <target>] [--attribute <attribute>]
latris question   add "..." [--rationale "..."] [--target <target>] [--attribute <attribute>]
latris challenge  add "..." [--rationale "..."] [--target <target>] [--attribute <attribute>]
latris signoff    add ["what it covers"] --role "..." [--target <target>] [--rationale "..."]
latris evidence   add <target> <attribute> <bibkey> ...        # a citation names its claim and its source (Evidence, above)

latris <kind> list [--target <target>] [--attribute <attribute>] [--open]
latris <kind> show <id>
latris <kind> edit <id> [--statement "..."] [--rationale "..."] [--target <target>] [--attribute <attribute>]
latris <kind> close <id> [--outcome <outcome>] --rationale "..."
latris <kind> remove <id>
# --target: what the entry is about: a factor (label, ID or prefix), a link ("From -> To", or its edge ID),
#   a source (its citation key), a dataset (its name), or the ID of a result, finding, mapping, milestone
#   or version. Where a name is two things, say which: dataset:Survey. It is stored as the ID; a target
#   that names nothing is refused. Without it, the entry is about the model as a whole.
# --attribute: the one claim about the target it concerns (polarity, description, existence, a value).
# <id>: the entry's ID, or enough of its start to name one entry (as `list` prints it).
```

- **`close`** keeps the entry on record with its outcome, the reason, who
  closed it and when. The outcome is the kind's own: an assumption is
  `withdrawn`, a decision `reversed`, an exclusion `lifted`, a sign-off
  `withdrawn`, a question `answered` or `abandoned`, a challenge
  `retained-unchanged`, `retained-with-caveat`, `modified`, `split`,
  `removed` or `unresolved`. Where there is more than one, say which with
  `--outcome`. Closing is a person's call: an AI agent passes
  `--confirmed-by-person` when the person asked it to.
- **`remove`** takes an entry off the record, for a mistake such as the
  wrong target. An AI agent can remove what an AI proposed and nobody has
  checked; anything else needs `--confirmed-by-person`.
- **`edit`** changes only what you give, and clears the entry's check.
  A closed entry isn't edited.
- Two verbs don't exist, on purpose: a citation is never closed (one that
  is wrong is removed), and a sign-off is never edited (withdraw it and
  sign again).

- A **contribution** is what was said in a session's activity ("Sessions",
  below). It has `list`, `show` and `close` (`--outcome
  withdrawn|excluded|superseded`), and no `add`, `edit` or `remove`: one is
  recorded with `latris session answer` and stays on record.

```bash
latris prediction add "..." --horizon ...   # a test against outcomes: see "Testing the model"
```

Every entry is stored and returned (`--json`) in one
shape: `statement` (the text), `author` (the responsible person), `origin`
(with `agent`, when an AI agent wrote it), `rationale`, `target_id`,
`attribute` and `closed` (what happened to it, why, by whom and when; empty
while it stands). SCHEMA_NOTES.md → "Provenance entries".

## Checkpoints (asking the person)

```bash
latris checkpoint show                     # each checkpoint's state, and the one to ask now (questions built from the model)
latris checkpoint record structure --answers "..."   # the person's words; --question what you asked, --via chat
latris checkpoint skip values --rationale "..."         # carry on without them; the report says so
latris checkpoint pace just-build          # the person said carry on alone: stop asking (`ask` turns it back on)
```

Checkpoints: framing, structure, values, surprise, testing, audience. An agent
driving the CLI also sees the open one after `build` and `gate communicate`.
Framing also asks "Is there a number this decision turns on?" while the project
has no decision threshold; the answer is recorded with `latris threshold add`
once the factor it is about is on the map.

## Challenges

```bash
latris challenge add "argument..." [--target <target>] [--attribute <attribute>]
latris challenge turn <challenge-id> "..."
latris challenge close <challenge-id> --outcome retained-unchanged|retained-with-caveat|modified|split|removed|unresolved --rationale "..."
latris challenge list | show <challenge-id> | edit <challenge-id> ... | remove <challenge-id>   # as for every entry (Provenance, above)
```

## Views, Mappings, Lineage

```bash
latris mapping add <factor-or-link> <model-type>          # put it in (back in, if left out)
latris mapping leave-out <factor-or-link> <model-type> [--rationale "..."]   # and keep it out
latris mapping list [--model-type <model-type>]           # mappings, and what's left out
latris mapping approve <factor-or-link> <model-type>      # an AI-proposed mapping
    # What is left out of a type is out of it for its structure check, its results' staleness, its claims,
    # its diagram and what it computes (ARCHITECTURE.md → "Mapping registry"), and a link goes with either
    # of its ends: leaving a link out of a DAG or a Bayesian network clears the cycle it closed there. The
    # factor keeps its states, tables, role and values, and `mapping add` restores them. A probability table
    # conditioned on a factor left out (`cpt_parent_left_out`), or a system dynamics equation that names one
    # (`reference_left_out`), is reported by `check structure`, and nothing is computed until it is redone or
    # the factor is put back. So is a Markov transition into a state or along a link left out
    # (`mk_transition_left_out`: remove the transition, or put the state or link back) and a fault-tree gate
    # with an input event or its link left out (`ft_input_left_out`: put it back), and an equation model's
    # formula that names a quantity left out of it or reads one along a link left out
    # (`eq_reference_left_out`: change the formula, or put the quantity or link back).

latris view project <model-type>
latris view auto-project <model-type>   # every factor and link not left out
latris view set <model-type> <target> <attribute> <value> [--rationale "..."]
latris view set fcm <edge> weight -- -0.7   # `--` before a negative number
latris view attributes <model-type> <attribute>   # every value it holds, e.g. cld polarity
latris view role <model-type> <node> <role>  # e.g. cld "Volunteer departures" outcome

latris version milestone "..." [--maturity ...] [--notes ...]
latris version alternative "..." [--from <milestone>]
latris version restore <milestone> "..."
latris version switch <version-id>
latris version tree [--include-archived]
latris version current                          # the version you are on, with its rung
latris version compare <from> <to>   # a version or a checkpoint on either side
latris version preferred <version-id>
latris version update [--name ...] [--maturity proposed|checked|signed-off] [--notes ...]   # the current version's metadata

# versions on a shared project (see Sync)
latris version sync-status                      # per-version sync state: published / local / ahead / behind
latris version publish <version>                # publish a version so collaborators can see it
latris version get-latest <version>             # bring a published version up to date with the shared copy
latris version add <branch>                     # add a collaborator's published version to your workspace
latris version reconcile-preview <version>      # what changed on the shared copy of a diverged version
latris version reconcile <version> --keep mine|theirs   # resolve a diverged version: keep one line, archive the other
```

Each command up to `reconcile-preview` is one operation with a route (`operations/specs/version.py`;
`GET /api/lineage/tree`, `/current`, `/compare`, `/sync-status`, `POST /api/lineage/milestone`,
`/alternative`, `/restore`, `/switch`, `/preferred`, `/reconcile/preview`, `PATCH /api/lineage/version`), and
`--json` prints what the route answers: a change as `{"result", "commit_sha"}`. `publish`, `get-latest`,
`add` and `reconcile` stay hand-written: each pushes to or fetches from the remote (the app's routes do it
with the signed-in account's credentials).

## Sessions

A session with people: a workshop, an interview or an expert elicitation.
It records who took part, what was asked and what each person said and why.
Design: [SESSIONS.md](SESSIONS.md).

```bash
latris session start <title> [--people named|labelled] [--participant "..." ...] [--date YYYY-MM-DD ...]
                     [--facilitator NAME] [--report-participants names|labels|hidden]
                     [--report-answers names|labels|unattributed]
                     [--consent "..."] [--consent-named] [--withdraw-until YYYY-MM-DD]
                     [--notes "..." | --notes-file PATH]
latris session activity <session> <title> [--ask "<target> / <attribute>" ...] [--structure] [--question "..." ...]
                     [--entry open|private|private-then-reveal] [--no-attributed] [--round N]
                     [--form text|number|probability|quantiles|interval|rating|choice|signed-link|link-weight]
                     [--scale "low,high"] [--option "..." ...] [--reasons required|optional|group] [--rule none]
latris session answer <session> <activity> <answer> [--participant NAME] [--statement "..."] [--rationale "..."]
                     [--target ... --attribute ... | --structure | --question "..."]
latris session reveal <session> <activity>
latris session close <session>
latris session list
latris session show <session> [--log]

latris contribution list [--target ...] [--attribute ...] [--open]
latris contribution show <id>
latris contribution close <id> --outcome withdrawn|excluded|superseded --rationale "..."
```

- **A session** is named by its ID, the start of it, or its title; **an
  activity** by its ID, its title, or its number in the session (`1` is the
  first); **a participant** by name or label.
- **`--participant`** on `session start` is `'name; affiliation;
  credentials'`, or in a labelled session `'label; role in plain words'`;
  only the first part is needed. With `--people labelled` no name is written
  anywhere in the project's files.
- **A report shows the least unless told**: `--report-participants` defaults
  to `hidden` and `--report-answers` to `unattributed`. A labelled session
  can't choose `names`, nor can one whose consent doesn't say
  `--consent-named`.
- **An activity asks** about an attribute of a thing in the model (`--ask`;
  `'/ <attribute>'` is the model's own), the model's structure
  (`--structure`), or a question in words (`--question`). `--scale` is a
  rating's two ends, with what each means when given:
  `--scale "1=never,5=always"`. `--rule` is how answers combine; only `none`
  exists.
- **An answer** is written in the activity's form: words; `12.5`; a
  probability `0.3`; quantiles `0.05=10,0.5=20,0.95=40`; a point with its
  interval as `low,value,high`; a rating; one of the options; a signed link
  `'Workload -> Burnout +'`; a link weight `'Workload -> Burnout 0.6'`. It is
  refused when it is in another form, about something the activity doesn't
  ask, from someone who isn't a participant, or without the reasons the
  activity requires. `--target`, `--structure` or `--question` says which
  ask it answers, when the activity has more than one.
- **Answering again** supersedes the participant's earlier answer to the
  same ask, which stays on record.
- **`session reveal`** opens a `private-then-reveal` activity's answers.
  Until then `session show`, `contribution list` and `show`, and `latris
  provenance` say at most that answers exist and from how many
  participants.
- **`session show --log`** lists the commits the session's commands made:
  each carries a `Session: <id>` trailer, and the log is the project's
  history filtered to it.
- **An AI agent** records what a person said as relayed (`ai-proposed`,
  with the agent named, unchecked) and is refused as a participant. `session
  reveal`, `session close` and `contribution close` are a person's acts
  (`--confirmed-by-person` for an agent told to).

The routes are under `/api/provenance/sessions`: `GET` lists and `POST`
starts one; `GET /api/provenance/sessions/{session}` shows one (`?log=true`
for its log); `POST …/{session}/activities` adds an activity; `POST
…/{session}/activities/{activity}/answers` records an answer and `POST
…/{session}/activities/{activity}/reveal` reveals them; `POST
…/{session}/close` closes it. Contributions are under
`/api/provenance/contributions`, as every entry kind's are. A route's body
takes the same names as the options; an answer may be sent as the value
itself (`{"form": "probability", "value": 0.3}`).

Combining answers into a result, named methods (Delphi, SHELF, IDEA,
Cooke) and writing a result into the model aren't built: SESSIONS.md →
"Not built" links each one's issue.

## Export

```bash
latris export md [--pack client|audit|review|workshop|publication] [--report-url URL] [--no-ai] [--no-link]
latris export dot --view system_map|cld|dag
latris export spec [-m TYPE]                     # the model as a build spec (what a link carries; build --spec reads it)
latris export model --format F                   # the model in a format another tool reads, on stdout
latris export formats                            # the formats a model can be read from or written in
latris export sections [--pack P] [-m TYPE]      # the report's major sections, and each section's place
latris link [--model-type cld] [--app-url URL]   # a link that opens the model in the Latris app
```

A report made from a pack or from chosen sections is laid out under the same major sections, in the same
order (REPORT-SURFACE.md → "One structure"); `export md` with no `--pack` still prints every section in turn,
with no major sections. `latris export sections` lists them: each major section's `name`, the
`heading` the report prints (none for the title and context that open it) and its `sections`, each with its
`id`, its `label` (the heading it prints), a `description`, the `packs` that hold it, `applies` (false, with
`--model-type`, for a section a report of that model type can't have) and `former_ids` (names it had before,
still read); then the `packs`, each with the sections it holds. `--pack` lays the structure out as that pack's
report is: the client pack's opening in its Summary, under the opening's own headings. `GET
/api/export/markdown` takes `pack`, `sections` (the ids to keep, in any order) or both: the pack says how the
report is written, the sections what it holds, and a name that is no section is refused with the ones there
are.

`latris export model` writes the file to stdout and, on stderr, each thing the model holds that the format
can't carry (`left_out` in the JSON); `latris export spec` carries everything. The formats come from one
registry (`operations/formats.py`): the model map's own, and those a model type declares. The model map's:

- `links-csv`, a link list: `from`, `to`, `polarity`, `weight`, `kind`, `confidence`, `rationale`,
  `description`, and a row with no `to` for a factor with no links.
- `matrix-csv`, an adjacency matrix: factors down the side and along the top, and in the cell of row A,
  column B the link from A to B: `+` or `-` (a causal map's sign), a number from -1 to 1 (a fuzzy
  cognitive map's weight), `x` for a link with neither, nothing or `0` for no link.
- `graphml`: each factor a node (`label`, `kind`, `description`), each link a directed edge with the link
  list's values. A file with a document type declaration is refused.
 `GET /api/export/model` and `GET /api/export/formats` are the same operations.

`latris link` (and `GET /api/link`, built from the same operation, `operations/specs/link.py`) needs no
network: it packs the project (as a `build` spec:
factors, links, evidence for and against, sources, assumptions, open
questions, findings, open challenges, interpretation prose and the outcome
— not the git history) into the fragment of an `app.latris.app/open#…`
URL. Opening it creates a hosted copy with a report link and the full
figure; the person can save it to their account. Everything arriving this
way is recorded as AI-proposed, and findings arrive unapproved.

Source checks (verdict and quote) and source extracts travel too, and are
re-verified on opening: a check whose quote isn't found in the copy's text
goes back to unchecked. A check a person made is kept as theirs, in the
original model, like the check of a factor or a link; changing the verdict in
the copy clears it. Prose about the evidence shows as out of date where
the copy's claims differ from those it was written against. A link too large
for its source texts leaves them out and says so (`left_out` in the JSON).
Closed entries (a resolved challenge, a withdrawn assumption) and sign-offs
travel as they were. A finding a person checked travels with its check: a
person's build of the link keeps it as checked by them, in the original model,
never as checked in the copy; an AI agent's build keeps none, so its findings
arrive proposed. See
[`SHARE_LINK.md`](SHARE_LINK.md).

The library exports Markdown and DOT. Word reports, self-contained
HTML review packs (and importing completed ones) and story HTML are part
of the Latris app (`app.latris.app`) since 0.5.0. The Markdown report includes a
Mermaid sketch of the model (section `diagram`, in every pack) that
renders on GitHub and in most chat UIs, with links coloured by polarity and
the feedback loops listed under it (R1, B1, …; cycles that differ by one
alternative step count as one loop). Sections appear in the pack's own
order: `client` and `publication` are grouped into parts (`##` Summary,
The model, What the analysis shows, How confident we are, Technical
appendix, with each section a `###` beneath), lead with the answer and
leave out the change log (`history`). The `client` report's Summary opens
with four interpretation sections under plain headings, in this order: The
answer (`answer_to_question`), How sure we are (`confidence_assessment`),
What would change it (`sensitivity`) and What to do (`implications`). None
of the four is printed again further down. Once any interpretation section
is written up, one of the four that hasn't been keeps its heading with a
line saying so; while none is, the report has no opening and says once that
the interpretation hasn't been written up. The `client` report also keeps
what only a modeller reads for its Technical appendix: how many routes each
feedback loop takes, the network measures, and what happened at every
checkpoint of an AI-built model. Above the appendix it says a loop also runs
by other routes, names the factors the shortest routes most often pass
through, names the checkpoints the person answered or had skipped and counts
the rest, and counts once, under How sure we are, the links an AI proposed
that no person has reviewed; a link written `From -> To` in a decision or a
result reads "the link from From to To". They show only findings a person has checked or signed off,
interpretation sections only once written up (merged across model types),
and only results computed on the current model, with a line counting the
earlier ones. `client` and `publication` show each result in its reader's
form (its summary worded for someone deciding, as `results show --reader`
gives it) under What the analysis shows, and its tables in the Technical
appendix, under Results for the modeller; `workshop` has a Results section
in the reader's form alone; `audit` and `review` show the tables as they
always have. A kind with no reader's form yet is shown with its tables where
it is. A `client`, `publication` or `workshop` report whose text uses one of
the project's probability words defines that scale (each word with its
range, the rule at the bands' edges, and its source) in a Probability words
section of its appendix, or at the end of a workshop report; a report with
none of the words, or of a project on the `counts` scale, has no such
section. `--report-url` adds a link to the
hosted copy of the report in the footer; it defaults to the link recorded
when the project was shared, if any. `--no-ai` writes the narrative
preamble without attempting an AI call.

## Ranges

How uncertain a value is, for any type that computes a result from values
(fault trees, bow-ties, event trees, decision trees, Markov, SD, Bayesian
networks, equation models): one command for all of them
(`operations/ranges.py`). What a target names is the type's own; `--type`
picks the type (default: the project's first). Ranges feed `analyse
uncertainty` and `analyse sensitivity` (Graph Analysis, below).

```bash
latris range set <target> [<distribution>] [--type T] [--quantity Q] [--given "Heading=yes|no" ...] [--strategy S] [--row "Parent=state,..."]
                 [--from-cycle N] [--to-cycle N] [--clock model|state]
                 [--median M --error-factor EF] [--mean M --sd S] [--min] [--mode] [--max] [--alpha] [--beta]
                 [--shape] [--scale] [--n N] [--rationale] [--source] [--origin] [--checked]
    # lognormal by median and error factor; beta and gamma by mean and sd (method of moments); a set of
    # probabilities (a chance node's branches, a state's transitions out, a BN table) a Dirichlet worth n
    # observations. The distribution may be left out with --n alone or --median/--error-factor. The range
    # must include the current value; probabilities are kept within [0, 1]. Replaces an earlier range.
    # --from-cycle/--to-cycle/--clock: a Markov value that holds for those cycles only, named as it was set.
latris range clear <target> [--type T] [--quantity Q] [--given ...] [--strategy S] [--row ...] [--from-cycle N] [--to-cycle N] [--clock C]
    # the value is held fixed again; its correlations go too (a BN table's rows' ranges too)
latris range list [--type T]                   # the type's ranges and correlations
latris range correlate <target> <other> <rho> [--type T] [--quantity Q] [--other-quantity Q] [--strategy S]
                       [--other-strategy S] [--from-cycle N] [--to-cycle N] [--clock C] [--other-from-cycle N]
                       [--other-to-cycle N] [--other-clock C] [--rationale] [--source] [--origin] [--checked]
    # two ranged values sampled together (rank correlation); decision trees and Markov models
latris range uncorrelate <target> <other> [--type T] [--quantity Q] [--other-quantity Q] [--strategy S]
                         [--other-strategy S] [--from-cycle N] [--to-cycle N] [--clock C] [--other-from-cycle N]
                         [--other-to-cycle N] [--other-clock C]
    # sampled independently again; both keep their ranges
```

The routes take the same fields, flat: `POST /api/ranges` (`target`, `distribution`, `median`, `mean`,
`sd`, … each a field of its own; `given` as `[{"heading", "answer"}]`), `GET /api/ranges?model_type=`,
`POST /api/ranges/clear`, `POST /api/ranges/correlation` and `POST /api/ranges/correlation/remove`
(`target`, `other`, `quantity`, `other_quantity`, `strategy`, `other_strategy`, and the cycles,
`from_cycle`, `to_cycle`, `clock`, with their `other_` forms).

## Graph Analysis

```bash
latris analyse loops [--type T]
latris analyse propagate <variable> [--type T]
latris analyse d-sep <x> <y> [--given <z> ...] [--type T]
latris analyse blanket <variable> [--type T]
latris analyse paths <from-variable> <to-variable> [--type T]
latris analyse adjustment-sets <treatment> <outcome> [--type T]   # every minimal backdoor set, any size; says so if the search stopped at its limit (--json: complete, searched_to)
    # these six and `analyse drivers` (below) never read the map as such: each runs inside a model type
    # that accepts it, and reads that type as its check does, without what was left out of it (`mapping
    # leave-out`). Which types accept which is declared with the model types, and each command's
    # --help names them. With no --type, the project's only model type that accepts the analysis is
    # read; with several, the command refuses and names them; with none (or a --type that doesn't accept
    # it, or isn't the project's), it refuses and says which model types accept it. Every answer says
    # which type it read (--json: model_type). A factor that isn't part of that type can't be asked
    # about. `analyse loops` also says which types each loop lies in, and a loop with a link left out
    # of a type doesn't lie in it. `analyse estimate` reads the DAG without what was left out of it
latris analyse network [--type T] [--no-record]
    # a row per factor: in- and out-degree, weighted degree (where the links carry weights), betweenness,
    # closeness, eigenvector centrality, how many factors and outcomes it reaches, its connected part and
    # its community (greedy modularity). The result states each measure as computed: which follow
    # direction, that a sign is never read, how unconnected parts are treated. For a type that is the
    # whole map (cld, dag, fcm), read without what was left out of that type; recorded as <type>-network
latris analyse drivers <variable> [--steps N] [--type T]   # inside a model type, as the six above; upstream: every factor with a chain of links to it, nearest first, and what each goes through
latris analyse shortest-path <from-variable> <to-variable>   # the shortest chain of directed links, and how many are that short
latris analyse influence [--type T] [--power K] [--no-record]
    # which factors drive the map and which follow (structural analysis by a cross-impact matrix, MICMAC):
    # each factor's influence (what it acts on) and dependence (what acts on it), from its own links and from
    # chains of K links (the map's 0/1 matrix at power K, 50 at most), and its class from the two against the mean:
    # influential, relay, dependent, autonomous. No --power: the power is raised until the ranking is stable
    # (cap 20) and the result says when it never settled; a map without feedback counts every chain, of any
    # length. For a type that is the whole map (cld, dag, fcm), read without what was left out of that
    # type; recorded as <type>-influence
latris analyse uncertainty [--type T] [--runs N] [--seed S] [--sampling lhs|random] [--target R]
    [--state S -e "Factor=state" ... (BN)] [--variable V ... (SD)] [--scenario NAME] [--set "name=value" (SD settings)]
    [--threshold "Output < value [units] [at T (SD)]" ...] [--option "name=value" ...] [--no-record]
    # how sure the result is: every value with a range (`range set`) sampled together, the model rerun each
    # time. The type's own analysis: a Monte Carlo (ft-, bt-, et-, eq-, sd-, bn-monte-carlo) or, for a decision
    # tree or Markov model, a PSA (dt-psa, markov-psa). --option passes any other option of it
    # (`GET /api/analyses` lists them), JSON where it parses. --threshold (<, >, <=, >=; system dynamics, an
    # equation model, a fault tree, bow-tie or event tree, a decision tree's option, a Markov strategy's cost
    # or outcome, or a Bayesian network's target state's probability: "Flood < 0.3") gives the share of the runs in which that output meets it, with its Monte Carlo standard error; with no --threshold, each recorded decision threshold (`threshold add`) on one of the outputs is asked and marked as the recorded one; system dynamics takes a variable, at T or at the end
latris analyse sensitivity [--type T] --method sobol|morris|tornado|sweep [-n N] [--seed S] [--output R]
    [--target R] [--variable V --metric M --pct P (SD)] [--state S -e "Factor=state" ... (BN)]
    [--input I --low X --high X --steps N (equation model sweep)] [--set ...] [--option ...] [--no-record]
    # which inputs the result depends on. sobol: S1/ST with bootstrap 95% (n base samples, a power of two);
    # morris: μ*/σ (n trajectories) — ft-, bt-, et-, dt-, markov-, sd-, bn-, eq-gsa. tornado: each input with a
    # range swung over its 5th–95th percentile, the rest at their points, ranked by how far the result
    # moves, unchecked ranges flagged — ft-, bt-, et-, dt-, markov-, eq-tornado, and SD's and BN's own
    # (sd-sensitivity, bn-sensitivity). sweep: an equation model's one input across a range (eq-sweep).
    # --method may be left out where the type offers one; an equation model with none runs its sweep
latris analyse estimate <treatment> <outcome> --dataset NAME [--adjust F ...] [--no-adjust]
                        [--column "Factor=column" ...] [--model auto|linear|logistic] [--se hc3|model]
                        [--no-record]
latris analyse brief <treatment> <outcome> [--dataset NAME] [--column "Factor=column" ...]
                     [--adjust F ...] [--contrast TEXT]
latris --json analyse brief <treatment> <outcome> ... > brief.json   # the brief for an agent
latris analyse record-estimate <treatment> <outcome> --estimate X --estimator NAME
                     [--ci-low L --ci-high H] [--software S] [--measure M] [--n N] [--data SOURCE]
                     [--adjust F ...] [--brief brief.json] [--code REF] [--note TEXT]
```

Qualitative computation on the existing stable views. `loops` finds all
feedback loops with R/B classification (CLD polarity). `propagate` traces
qualitative effects of a hypothetical increase. `d-sep` tests d-separation
(conditional independence) given a conditioning set. `blanket` computes
the Markov blanket (parents + children + co-parents). `paths` enumerates
all paths between two variables with node classification
(chain/fork/collider). `adjustment-sets` lists every minimal adjustment set
(backdoor criterion), of any size; the search stops at 10 factors or 50,000
checks and says so (`complete` and `searched_to` in the JSON). `estimate` fits the effect from a dataset, adjusting
for the smallest valid backdoor set the data measures (or a given set,
checked), and records it (`dag-estimate`). A linear model's standard errors
are HC3 robust by default; `--se model` gives the classical model-based ones
(a t interval), as most textbooks report, recorded as an analysis of its own
so a report can show both.

Other estimators (IP weighting, the g-formula, g-estimation, doubly robust)
run outside Latris. `brief` writes what they need: the estimand, the
adjustment set the DAG identifies with the backdoor path each member blocks,
the alternatives, what not to adjust for (mediators, other descendants of the
treatment, colliders), the column mapping with `--dataset`, the links with
their sources, and the model's commit and fingerprint; Markdown for a person,
JSON (`latris --json analyse brief`) for an agent. `record-estimate` records the result as made
outside Latris (`dag-external-estimate`, origin `imported`) and not yet checked, beside Latris's own
regression estimate; with `--brief` it goes out of date once the DAG changes. A person who has checked
how it was made checks the result as they check anything: `latris mature review <run-id>`.
Variables resolve by ID, label, or prefix.

Each command is one operation with a route (`operations/specs/analyse.py`), and `--json` prints what the
route answers: `GET /api/analysis/loops`, `GET /api/analysis/propagate/{target}`,
`GET /api/analysis/d-separation?x=…&y=…&given=…`, `GET /api/analysis/blanket/{target}`,
`GET /api/analysis/paths?from_node=…&to_node=…`, `GET /api/analysis/adjustment-sets?treatment=…&outcome=…`
(each answer gives factors by ID and by label), `POST /api/analysis/estimate`, `POST /api/analysis/brief`,
`POST /api/analysis/external-estimates` (a person reviews one with `POST /api/maturity/review`), and
`POST /api/analysis/uncertainty` and `/sensitivity` (the options above as fields; any other of the type's
options in `options`).

## Data

```bash
latris data add <file.csv|.tsv|.parquet|.nc|folder.zarr|.gpkg|.geojson|.geoparquet|shapefile.zip> [--name NAME] [--description TEXT] [--location WHERE] [--reference KEY]
                                         # the bytes to the data store, the registration committed
latris data list                         # name, rows, columns, fingerprint, where from
latris data show <name>                  # columns and types, fingerprint, size, when retrieved, earlier versions
latris data remove <name>                # the registration and the evidence about it; the bytes stay in the store
```

`data add` puts the file's bytes in the data store (outside git) and commits the dataset's registration
(`data/datasets.yaml`): the bytes' `fingerprint`, `size` and `retrieved_at`, where they came from
(`location`: `--location` as given, or else the file's path in the project, or its name when it is outside),
the reference it is cited by (`--reference`, stored as `reference_id`), its `kind` (`table`) and `format`
(`csv`, `tsv` or `parquet`), and its columns. A table that is already a Parquet file is kept as that file,
with the column types it has, and a step asking for it lazily reads it in part directly: no copy is made
(`table_stored_as` is its own `fingerprint`); a nested column, a column type a table's fingerprint doesn't
cover and a folder of Parquet parts are refused, saying why. A CSV or TSV table is also put in the store as a Parquet copy that a step asking
for it lazily reads in part, named on the registration with the table's fingerprint (`table_stored_as`,
`table_fingerprint`; DATA.md → "Datasets" says which tables get one). A name already registered with changed
bytes is a new version: a new fingerprint, the earlier bytes kept in `history`, and a person's check cleared.
The same bytes again change nothing (no commit; `--json` gives `commit_sha: null`), unless the dataset was
registered before copies were made (it then gets its copy), or its copy holds another table than the file
reads as here (made under a pandas that reads the file's types differently; it is replaced): either is a commit
that isn't a new version and clears a person's check of the dataset, since its registration changed. Without pyarrow installed a table is registered with no copy. The app uploads a file instead
(`POST /api/datasets/upload`, which records the uploaded file's name as `location`); a page of rows
(`GET /api/datasets/{dataset}/preview`), a column's statistics (`GET /api/datasets/{dataset}/stats/{column}`)
and a column's role and description (`PATCH /api/datasets/{dataset}/columns/{column}`) are read from the
store. Nothing changes a dataset's bytes: data is prepared by a recipe (below).

A NetCDF file or a Zarr folder is registered as a **grid** (`kind: grid`, `format: netcdf` or `zarr`; it
needs the `grid` extra, `pip install "latris[grid]"`, which brings xarray, zarr, h5netcdf and dask). Its
registration has no rows or columns; `grid` says what the file holds, read where it follows the CF
conventions: `dimensions` with their lengths, `variables` and `coordinates` (each with its `dimensions`,
`type`, `units`, `standard_name` and `long_name`; a coordinate also with its `axis`, one of `time`,
`latitude`, `longitude` and `vertical`, its `calendar`, `minimum` and `maximum`), the `calendar`, the
`coordinate_system` (`latitude_longitude`, or the file's `grid_mapping_name`), the `extent` (west, south,
east, north, for a grid in latitude and longitude), `conventions`, and `not_found`: each thing the file
doesn't say, in words (a variable without units, a dimension without a coordinate, no calendar named), which
`data add` prints. `grid.fingerprint` is the grid's own fingerprint, over its values, dimensions,
coordinates and attributes, the same whatever file holds it ([DATA.md](DATA.md) → "The identity of data").
A file is one object in the store. A folder is stored as a tree: each file an object, and one more, the
manifest, listing each file's path with its fingerprint and size; the dataset's `fingerprint` names the
manifest, `files` counts the files and `size` is their total. A time coordinate in a calendar other than
the standard one (`360_day`, `noleap`) is not decoded: a step is handed its numbers with their `units` and
`calendar`, and `not_found` says so. A grid can't be read where a table is (an analysis, a page of rows): the
command says to turn it into a table in a recipe's step.

A GeoPackage (`.gpkg`), a GeoJSON file (`.geojson`), a GeoParquet file (`.geoparquet`, or a `.parquet` file
that says it holds geometry) or a shapefile with its parts in one `.zip` is registered as **shapes**
(`kind: shapes`, `format: gpkg`, `geojson`, `geoparquet` or `shapefile`; it needs the `geo` extra,
`pip install "latris[geo]"`, which brings geopandas, pyogrio and shapely). Like a grid it has no `rows` or
`columns` (those are a table's, and stay null and empty); `shapes` says what it holds: `features`, `columns`
(each attribute's `name` and `type`, typed as a table's fingerprint types a column; the geometry isn't one),
`geometry_types` (how many of each: `Point`, `Polygon`, `MultiPolygon` and so on), `missing` and `empty`
(features with no geometry, and with an empty one), `geometry_column`, the `coordinate_system` (an
authority's code where it is exactly one, such as `EPSG:4326`, otherwise its definition as WKT; null when
the file names none), `coordinate_system_name`, `geographic` (whether its coordinates are longitude and
latitude), the `extent` (west, south, east, north, in the layer's own coordinates), `crosses_antimeridian`
(the extent is taken across it, its west greater than its east, when the features lie on both sides and fit
within half the globe that way), `layer` (a GeoPackage's layer name) and `not_found`: each thing the file
doesn't say, in words (no coordinate system; a feature more than half the globe wide that isn't cut at the
antimeridian), which `data add` prints. `shapes.fingerprint` is the shapes' own fingerprint: over the
coordinate system, each feature's geometry as WKB and the attributes, in feature order: of what the file
holds, not of its bytes ([DATA.md](DATA.md) → "The identity of data", which also says where two formats
hold the same layer differently). A file holds one layer of shapes; one with
several is refused, naming them, as are one part of a shapefile on its own, a `.zip` with no `.shp` in it
and a Parquet file that isn't GeoParquet. **Nothing is reprojected**: the shapes are stored, handed to a step
and described in the coordinate system the file gives. Shapes can't be read where a table is either: the
command says to turn them into a table in a recipe's step.

Every command and route that reads data (`analyse estimate` and `brief`, `bn learn`, `sd calibrate`,
`markov fit-survival`, `toc impact`, `test add` with `--dataset`, the preview and statistics) reads it through one
loader, and takes a recipe's output wherever it takes a dataset: `<recipe>/<output>`, read from the newest
successful run of that step. A result records the fingerprint of each input it read and reads as out of
date once one differs. Bytes that aren't in the store stop the command, naming the dataset, its
fingerprint and where it came from; bytes that don't match their fingerprint are refused.

```bash
latris data store status    # the data store: how many objects and their size, against this machine's limit if it has one; which objects the commit needs, which are missing here
latris data store verify    # re-hash every object; exits 1 and names each that doesn't match
latris data remote set <url-or-path>   # name the store's remote, in a committed file: a place, never a credential
latris data remote show
latris data push            # copy to the remote every object the current commit refers to that the remote lacks
latris data pull            # copy from the remote every such object that is missing here
```

The data store keeps bytes beside the project and outside git, each object named by its
fingerprint (`sha256:` and the hash of its content), in `.graph-tooling/store/`, which the project's
`.gitignore` leaves out ([DATA.md](DATA.md) → "No data in git"). Each dataset's bytes are there, and
a recipe's run puts each step's output there. `--json` prints what the routes answer: `GET /api/data/store` and
`GET /api/data/store/verify`. `verify` answers as `check integrity` does: `ok` (every object
sound), `checked` (how many) and `problems`, each with its `fingerprint`, a `kind` (`hash_mismatch`, or
`stray_file` for a file whose place isn't a fingerprint, its path standing in) and a `message`.

A project cloned elsewhere has its files and none of its data, so the store has a **remote**. `data
remote set` names it in `data/remote.yaml`, which is committed: a folder (a path, read from the
project's root when relative) or a URL a filesystem library reaches (`s3://bucket/project`). A folder
needs nothing more; a URL needs the `remote` extra (`pip install "latris[remote]"`, which brings
`fsspec`, and the fsspec package for that kind of place), and is refused without it, saying so. The
file holds a place and never a credential: a URL with a user name, a password, a query or a fragment
is refused, and keys come from the environment or the filesystem library's own configuration.

**A shared project's data needs no key.** When a project is shared through the collaboration service
(`latris sync share`, `latris sync clone`) and its remote is the place the service keeps its objects at
(a URL that ends with the project's id), `data push` and `data pull` ask the service for a short-lived
credential as the person signed in with `latris sync login`, use it, and ask again when it is about to
lapse. There is nothing to configure and nothing is written: not to the project, not to disk, not into
the environment. Not signed in, or signed in too long ago, the command fails and says to run `latris
sync login`; signed in as someone who isn't a member of the project, it says to ask the project's
owner. A remote the collaboration service doesn't run (any other folder or URL) keeps using the
environment, signed in or not. The `remote` extra and the fsspec package for the place's kind of
storage are needed as for any URL; a missing one is named in the error.

`data push` and `data pull` copy the objects the current commit refers to: `push` the ones
the remote lacks, `pull` the ones missing here. What is needed is read from the commit, never from the
working files, so an edit that isn't committed sends no data anywhere. Each object is checked against its fingerprint as it
arrives, written under a temporary name first, and given its name only when it is whole and matches. Nothing
under an object's name on a remote is ever removed or written in place, since another copy of the project
may have just put it there. On a URL remote whose move fails where it can't be put right, part of an object can be left under its
name: `push` compares lengths, so it isn't counted as there and the next `push` moves the whole object
onto it, and `pull` refuses it. A `push` from a copy of the project that doesn't hold an object has no
length to compare, so it reads what the remote holds under that name and counts it as there only when
it is the object; otherwise the object is `missing`. Both answer `ok`, `remote`,
`needed` (how many objects the current commit refers to), `copied` (the fingerprints that arrived now),
`already_there` (how many the destination held), `missing` (the ones the side they were to come from
doesn't hold either) and `refused` (each with its `fingerprint` and a `message`), and exit 1 when
anything is missing or refused. A second push or pull copies nothing. A remote that fails (it can't be
reached, its disk is full, a file is locked) ends the command with exit 1 and a message naming the
remote, and the object it was sending isn't kept there. `data store status` adds `needed`
(the fingerprints of the objects the commit refers to; in a push's or a pull's answer `needed` is how
many) and `missing` (the ones of those that aren't here), and prints each needed object as here or
missing.

A machine needn't hold every object. `data run` fetches from the remote what a step reads that isn't
here (a registered dataset's bytes when the run first reads it, an earlier step's stored output just before
the step runs; for a grid kept as a folder, every file of the folder) and the output of a step it reuses, each checked as it
arrives; its answer lists them as `fetched` (their fingerprints). `data step try` fetches the same way for
the steps a draft reads. A step whose output the remote can't
give whole and unchanged isn't reused: it runs again. The environment variable `LATRIS_STORE_LIMIT` keeps the local store under a size: a
number of bytes, or a number with a unit (`500MB`, `20GB`, `1.5TB` in thousands; `KiB`, `MiB`, `GiB`,
`TiB` in 1024s); anything else is refused. It is this machine's setting and is never written into the
project. Past it, a run removes the objects used longest ago, before each step and when it ends, but
never one the step reads, never one of a grid the run still has open, and never one the remote doesn't hold: the remote's copy is read and hashed
before the one here goes. An object that was never pushed stays, and so does everything when no remote
is set, so the store can stay over its limit.
`data store status` shows it as `limit_bytes` (`null` when no limit is set) beside `total_bytes`, and
says when the store is over it. `data view` fetches nothing: for a table that isn't here it says so,
and `data pull` brings it. `data remote show` is also
`GET /api/data/remote`. `data remote set`, `data push` and `data pull` are commands only: each makes
the machine it runs on reach a place the caller names, and whether a server should do that for whoever
calls its API is [#403](https://github.com/Shannon-Bengtson/latris/issues/403). What the commit refers
to is the object each committed step run record in `data/runs.jsonl` names as its output (a run that
failed names none), and the bytes each dataset registered in `data/datasets.yaml` names, with the earlier
bytes in its history.

### Recipes

```bash
latris data recipe list              # the project's recipes: steps and outputs
latris data recipe show <recipe>     # its steps in running order, with what each reads
latris data recipe check <recipe>    # whether it can run, running nothing; exits 1 and says what to change
latris data run <recipe> [--output NAME] [--fresh]   # run it: the steps its outputs need, each recorded or reused
latris data view <recipe> <step> [--sample N] [--listed N] [--html FILE]   # what the step did: its output, and what it changed
latris data chart <recipe> <step> <column>... [--kind KIND] [--input]   # a chart of its output (and input), as a Plotly figure
latris data chart <recipe> <step> --own   # the step's own chart, as its chart function drew it
latris data grid <recipe> <step> [--variable NAME] [--at NAME=VALUE…] [--cells N] [--listed N]   # a step that made a grid: statistics, a slice, a series, what changed
latris data shapes <recipe> <step> [--sample N] [--listed N] [--drawn N]   # a step that made shapes: the layer, its attributes, a drawing, what changed
latris data map <recipe> <step> [--variable NAME] [--at NAME=VALUE…] [--cells N] [--value COLUMN] [--features N]   # a map preview of a step's grid or shapes: values to draw, not colours
latris data map-series <recipe> <step> --latitude LAT --longitude LON [--variable NAME] [--at NAME=VALUE…]   # a grid cell's values over time
latris data map-dataset <dataset> [--variable NAME] [--at NAME=VALUE…] [--cells N] [--value COLUMN] [--features N]   # the same map preview, of a registered grid or shapes dataset
latris data map-dataset-series <dataset> --latitude LAT --longitude LON [--variable NAME] [--at NAME=VALUE…]   # a grid dataset's cell over time
```

Building one, so nobody writes a recipe's YAML by hand:

```bash
latris data template list            # the starter steps Latris ships: name, version, what each does
latris data template show <template> # its docstring, data inputs, settings (type, default, choices, help) and version
latris data recipe new <name>        # an empty recipe: no datasets, steps or outputs
latris data recipe add-dataset <recipe> <dataset> [--as NAME]   # let it read a registered dataset
latris data step add <recipe> <name> --template <template> --input ARG=NAME… [--set KEY=VALUE…] [--key COLUMN…] [--rationale TEXT] [--keep]
latris data step add <recipe> <name> --run <file>:<function> --input ARG=NAME… [--set KEY=VALUE…]   # code already under data/steps/
latris data step set <recipe> <step> [--input ARG=NAME…] [--set KEY=VALUE…] [--unset KEY…] [--key COLUMN…] [--rationale TEXT] [--keep] [--chart FILE:FUNCTION | --clear-chart]
latris data step rename <recipe> <step> <new-name>   # and every input and output that names it
latris data step remove <recipe> <step>              # refused, naming them, while other steps read it
latris data recipe output <recipe> <step> [--remove] # keep its result in a full run, or no longer
latris data step show <recipe> <step>                # what it reads, who wrote it, and where its code came from
```

With `--json` (and from their routes, `GET /api/data/templates` and `/api/data/templates/{template}`) both
describe a template precisely enough to draw a form for it, with no code per template: its `summary`, its
`inputs` (the tables it reads) and its `settings`, each with `name`, `type`, `required`, `default` (left out
when the setting is required), `choices` (for a `choice`, left out otherwise) and a line of `help`. `type` is
one of `column` (a column of the table the step reads), `columns` (one or several), `integer`, `number`,
`text`, `boolean`, `choice` (one of `choices`) and `value` (anything YAML can write, such as a list or a
mapping, which `help` describes; given as `--set KEY=VALUE` reads one). All of it is read from the
template's own signature and docstring, so it can't drift from what the template takes.

`--template` copies the template's file into `data/steps/` when no file of that name is there (one that
is, edited or not, is used as it is), so the project holds every line it runs; `--run` names a function
already there (`steps/clean.py:tidy`, or `clean.py:tidy`). `--set` reads each value as YAML reads one:
`periods=3` is a number, `by=[station, day]` a list, `x='3'` the text 3, `x=` (nothing) null, and a value
holding `: ` must be quoted. Every change is held to what `data recipe check` holds a recipe to before it
is written, and refused, writing nothing, while the check finds anything wrong with the recipe as it would
be (bar naming no outputs yet, which is how every recipe starts); a step and a dataset of one recipe never
share a name, in any case. Each commits like any other change. Changing a step (or the name of a step it
reads) clears a person's check of it; a step an AI agent adds or changes is also `ai-proposed`, and the
commit carries `Provenance: ai-proposed`. None runs a step: each has a route (`GET /api/data/templates`,
`GET /api/data/templates/{template}`, `POST /api/data/recipes`, `POST /api/data/recipes/{recipe}/datasets`,
`POST /api/data/recipes/{recipe}/outputs/{step}`, `POST /api/data/recipes/{recipe}/steps`,
`GET`, `PATCH` and `DELETE /api/data/recipes/{recipe}/steps/{step}`, and
`POST /api/data/recipes/{recipe}/steps/{step}/rename`). `data step show` gives the step's `code`: its
`file`, the `template` it is a copy of, the `version`, a `status` (`unmodified`, `edited` with the `edit`
as a diff from the template's text, `other-version` when the file is of another version of the template
than this Latris ships, `own` or `missing`) and the `sentence` that says it ("from template `lag`,
version 1, unmodified"), and the `text` of the file as it is now (empty when the file is missing; its
line ends are `\n` whatever the file's are), read and never imported or run; line endings don't count as
an edit. It also gives the step's `output_type`: the kind of data its newest successful run made
(`table`, `grid` or `shapes`, so an app knows whether `data view`, `data grid`, `data shapes` or `data map`
shows it), and `null` when no run of it has succeeded. A hand edit is a step too: `set_cells`,
`add_rows` and `remove_rows` find a row by its key and carry each edit's rationale.

Trying a step before it joins the recipe ([DATA.md](DATA.md) → "Seeing each step": a draft step):

```bash
latris data step try <recipe> <name> --template <template>|--run <file>:<function> --input ARG=NAME… [--set KEY=VALUE…] [--key COLUMN…] [--rationale TEXT]
latris data step try <recipe> <step> --replace <step> [--input ARG=NAME…] [--set KEY=VALUE…] [--key COLUMN…] [--template <template>|--run <file>:<function>]
latris data step try <draft>         # try a draft already here (one `data step propose` wrote) as it is, in place
latris data step keep <draft>        # add it to the recipe as it was tried, and commit it
latris data step discard <draft>     # remove it (and a template's file copied in for it, unless edited or used elsewhere)
latris data step drafts [--recipe <recipe>]   # the drafts on this machine
```

`data step try` takes the options of `data step add` for a new step, or `--replace <step>` for a new version
of one of the recipe's steps (its name stays; the settings, inputs, key, rationale or code given replace
those named, the rest stay as they are). It holds the recipe with the draft in it to the recipe check, runs
the step on its inputs without changing the recipe, and answers with its `view` (what `data view` shows of a
step: its output, and what it changed) and its draft's `checks`; `--sample` and `--listed` are `data view`'s.
The steps it reads are `reused` when an earlier run's stored output still matches their fingerprint, and
`ran` for it otherwise. A draft that made a grid or shapes has no `view` (those have views of their own, of a
step that is in its recipe): its `draft` says what it made instead, as a run's record does (`output_type`,
and `grid` or `shapes`; `rows` for a table), and the command prints it. Nothing of a try is recorded in `data/runs.jsonl` or committed, and no report shows a
draft: it is a file in `.graph-tooling/drafts/`, a folder that ignores itself, on this machine only. It exits
1 when the step raised or a check failed. `data step keep` adds the draft as it was tried, held to the recipe
check and committed with any template file copied in for it; it is refused for a draft that failed. A draft
is discarded when what it was tried against changes (the recipe, the code of the step or of any step it
reads, or a dataset they read): it is no longer listed, and keeping it is refused. A draft names its step by
the draft's ID (`draft_…`, or its start with at least four more characters). A step an AI agent tries is
`ai-proposed`, and stays so whoever keeps it. A draft `data step propose` wrote (below) has no run until it is
tried, and `keep` is refused for it, saying how to try it: `data step try <draft>`, the draft's ID alone, runs
that draft in place. The same draft gets the run and no second one is made, so its step keeps its `origin`
and `source_id` (the AI call) and the step kept is `ai-proposed` with that call; `--sample` and `--listed` may
be given, and any option that would change the step is refused (try a new one instead). A draft tried before
is run again the same way; one whose recipe, code or data changed since is discarded, a combined draft is
tried with `data step combine`, and one whose code was sent to a host's runner is tried there. `try` and `keep` have no route of the server's own, as
`data run` has none (trying runs a project's own code, and keeping goes with it); `GET /api/data/drafts` lists
drafts (`?recipe=`) and `DELETE /api/data/drafts/{draft}` discards one. A server whose host supplies a runner
also has `POST /api/data/recipes/{recipe}/steps/{name}/try`, whose body can carry the step's code as text
(`code`: `file` and `text`; written to the project only when the draft is kept), and
`POST /api/data/drafts/{draft}/keep`, which answers as `data step keep` does
([DATA.md](DATA.md) → "Where it runs").

Having the AI write a step from a description ([AI_LAYER.md](AI_LAYER.md) → "Writing a data step"):

```bash
latris data step propose <recipe> <name> --description TEXT [--input ARG=NAME…] [--model MODEL]
latris data step propose <recipe> <last step> --combine <step> --combine <step>… [--description TEXT]
```

`data step propose` asks the project's AI model to write the step: the use of a template Latris ships, with
its settings, when one does the job, or else a function under `data/steps/` (`<name>.py`, never over a file
that is there). `--input` fixes what some of its data arguments read; the model chooses the rest. The answer is
held to the recipe check and kept as a draft that nothing has run (`draft.tried` is false): its step is
`ai-proposed` and its `source_id` is the AI call, in `ai/interactions.jsonl` (the answer's `interaction_id`,
with the `model` and its `rationale`; `code` says where the step's code came from). Read the code, then try
it with `data step try <draft>` (the message gives the command); `data step keep` refuses a draft nobody has
tried, and `data step discard` removes it with the file the model wrote, unless it was edited since. An
answer that can't be used (no template and no code, code that isn't Python or lacks the function, wiring the
recipe check refuses) leaves no draft and no file, exits 2 with the reason, and the call is recorded as
rejected. It runs no project code, so it has a route: `POST /api/data/drafts`. With `--combine` (repeatable,
in order) the step replaces those consecutive steps, as `data step combine` (below) does: `<name>` is the
last of them, `--description` may be left out, and the model is shown each one's function, settings and
code; try what it wrote with `data step combine … --run`.

Combining consecutive steps into one ([DATA.md](DATA.md) → "Combining steps"):

```bash
latris data step combine <recipe> <step> <step>… [--run <file>:<function>] [--input ARG=NAME…] [--set KEY=VALUE…] [--key COLUMN…] [--rationale TEXT]
```

`data step combine` tries, as a draft, one step in place of the named steps: consecutive, each but the first
reading only the one before it, and only the last read by other steps, an output, marked `keep` or with
checks. The draft takes the last step's name, place, key, checks and `keep` and reads what the first one read
(`--input`, `--key` change those). Its code is `--run`; leave it out when every named step runs `set_cells`
on the same key, and Latris writes one `set_cells` with all their edits (a later edit of a cell wins; each
edit keeps its rationale). It answers as `data step try` does, and its `draft` also says which steps it
`combines`, whether its output's fingerprint is `identical` to the last named step's on the same inputs, and
the first `difference` when it isn't (a column, a column's type, the rows, or a cell by its column and row
key). Only two tables are compared cell by cell: steps that make a grid or shapes combine the same way, and
when their outputs differ the `difference` says that their fingerprints differ and what each output is. It exits 1 when the step failed or its output isn't identical. `data step keep` keeps a combined draft
only when it was identical, replacing the named steps with it, and its commit names the steps it replaced.
A combined draft is also discarded when a step it replaces changes (its code, or the data it reads). It has
no route of the server's own, as `data step try` has none; a server whose host supplies a runner has
`POST /api/data/recipes/{recipe}/steps/combine` (body: `steps` and these options), where that runner runs
both the draft and the steps it replaces ([DATA.md](DATA.md) → "Where it runs"). Drafts are listed and
discarded as any other.

```
latris data bind <factor> <recipe>/<output> --column NAME [--units U] [--attribute NAME]   # which data measures the factor
latris data binding list             # each binding: the factor, the data and column, how it stands, whether it is accepted
latris data binding remove <binding> # by its ID or the factor it binds; its citations go with it, what was argued stays
latris data trace <factor>           # the factor traced back to its data: output, steps, datasets, and what needs a look
```

A **binding** says once which data measures a factor: a column of a recipe's output, or of a registered
dataset (`<dataset>` in place of `<recipe>/<output>`), in the units given
([DATA.md](DATA.md) → "Binding outputs to factors"; SCHEMA_NOTES.md → "Bindings"). `data bind` refuses a
factor the model doesn't have, an output that has never run, a column the data doesn't have, and units that
can't be read as the factor's own (it names both); it exits 2 with the reason. A factor has one binding:
binding a bound factor changes its binding in place
([#474](https://github.com/Shannon-Bengtson/latris/issues/474)): the same ID, with what was recorded about
it, no longer checked, and a sign-off about it no longer standing. The answer's `changed` says which
happened: false for a new binding, true for one changed. Binding a factor to the data, column and units it
is bound to already changes nothing and exits 2, saying so. `--attribute` names one of the values a
factor holds (`sd:constant`) where the column measures that and not the factor itself; a value of a model
type that doesn't hold the factor (it isn't one of the factors the type computes on, nor one of its model's
inputs or outputs), or one the type says the factor doesn't hold (a system dynamics stock holds
`sd:initial_value`, not `sd:constant`), is refused, exit 2, naming the factor, the value and what it holds
([#479](https://github.com/Shannon-Bengtson/latris/issues/479)). The answer is the
binding with its `factor` and `dataset` by name, its `statement`, its `rung`, `accepted` (a sign-off about
it stands) and `column_present` (whether the data has the column now; null when that can't be said). They
run no project code, so they have routes: `GET` and `POST /api/data/bindings`, `DELETE
/api/data/bindings/{binding}`.

`analyse estimate`, `sd calibrate`, `bn learn` and the tests against data (`test add held-out-fit`,
`implied-independence`, `refutation`) read a factor's binding to the data they are given when no column is
named for it; a column named explicitly wins. Each says which it read: `bindings` in the answer and the
recorded result (the binding's `id`, the `factor_id` and `factor`, the `column`, the `units`), and in a
test's setup. A bound column is read as it is, never converted
([#473](https://github.com/Shannon-Bengtson/latris/issues/473)). An analysis whose bound column the data
no longer has exits 2 and says so.

A binding is a target: `latris provenance <binding ID>` shows what is recorded about it, and **accepting**
an output for a factor is a sign-off about its binding (`latris signoff add "…" --role "…" --target <binding ID>`),
which stands until the binding, the step that makes the output, or anything upstream of that step changes.
`latris check integrity` reports a binding to a column the output no longer has
(`binding_column_missing`, an error), and one whose data or factor is gone (`binding_data_removed`,
`binding_factor_removed`, warnings).

`data trace <factor>` follows a factor back to its data ([DATA.md](DATA.md) → "Binding outputs to
factors"): `rests_on` is `data` when it is bound and `judgement` when it isn't; each of its `bindings` gives
the `statement`, the `data` and `column`, whether it is `accepted` and by whom (`accepted_by`, "Name (role)"
for each sign-off that stands), its `steps` (the step that makes the output first, then upstream: each with
its docstring's first line as `summary`, what it reads, `code` and `code_words` as `data step show` gives
them, `origin`, whether a person's review stands and how it was made, its `checks` with what they found on
its latest run, its `tests` and where each stands, and `latest_run` with how it was `recorded`:
`isolated`, `observed` or `unobserved`) and its `datasets` (where each came from, its fingerprint, and
`recorded: claimed`). `concerns` names, in words, what in the chain is not accepted, unreviewed, untested,
never run, or whose latest run failed (a check that didn't hold named). It reads files and runs nothing, so
it has a route: `GET /api/data/trace/{factor}`. The report's datasets section draws the same trace for
every factor once anything is bound.

A recipe is a committed file, `data/recipes/<name>.yaml`, that wires steps into a graph
([DATA.md](DATA.md) → "The recipe"). A step is a plain Python function in a file under `data/steps/`,
named as `run: steps/<file>.py:<function>`; `inputs` says where each of its data arguments comes from
(a dataset of the recipe, or another step) and `params` are its settings. **The function's signature is
the contract**: its ordinary parameters are data inputs, and its keyword-only parameters (after a `*`)
are settings.

`data recipe check` reads each step's file without importing it and lists every problem at once, each
with the `step` it is about, a `kind` and a `message` that says what to change: an input or a setting
that names no parameter (`unknown_parameter`), a setting wired as data or the reverse (`wrong_kind`), a
required parameter given nothing (`missing_parameter`), a name that refers to nothing (`unknown_name`), a
step name used twice (`duplicate_step`), a step named like a dataset (`ambiguous_name`), steps that form
a cycle (`cycle`), a recipe with no outputs (`no_outputs`), a file or function that isn't there, or a
file or folder under `data/steps/` named like a module Python already has, such as `json.py` (`step_file`: a
step's file can import a helper beside it, and an import couldn't tell the two apart), or a check a step
lists that can't run as written (`check`: a setting it doesn't have or lacks, or a function that isn't
there or doesn't take the output as its one ordinary parameter).

**Checks.** A step lists conditions held on every run's output, under `checks`: a built-in one as
`check: <name>` (`no-new-missing`, `rows-unchanged`, `key-unique`, `columns-present`, `in-range`;
`operations/step_checks.py` says what each holds and its settings), or a function under `data/steps/` as
`run: steps/<file>.py:<function>`, which takes the output and returns a list of problems in words, empty
when it holds. Either takes its settings under `params`. `data recipe show` lists a step's checks
([DATA.md](DATA.md) → "Checks and tests").

`data run` refuses a recipe that doesn't pass that check before anything runs (exit 2). Otherwise it
runs the steps the outputs need (or the one `--output`, which must be one of the recipe's outputs) in
dependency order. Each step is handed its inputs as pandas tables, its own copies; an input the function
annotates as a pyarrow dataset (`pyarrow.dataset.Dataset`) is handed lazily instead, as a scan over its
stored table that reads only the columns and row groups the step uses (DATA.md → "A large table, lazily").
What it returns must
be a table (a pandas `DataFrame`; a named index becomes columns, an unnamed one is dropped) that
reads back from Parquet as it was written (a category of numbers doesn't; the step fails, naming the
column); it is stored in the data store as Parquet, and a record is appended to `data/runs.jsonl` and committed: the
step, the project's commit, the fingerprint of each input and of the output, the settings, the rows,
each column's type and statistics, the result of each check the step lists (`checks`: the check, its
settings, `passed` and the `problems` it found), what the runner saw the step read (`observed`, below),
who ran it and how long it took. A step that raises stops the run
(exit 1): its record holds the error, and the steps before it keep theirs. A step whose output fails a
check stops it the same way: `succeeded` is false and `error` names the checks, the steps after it don't
run, and its output is in no `outputs`; the record still describes the output, which is stored, so it can
be looked at.

A step reads only what it is handed: when, while its function runs, it opens a file to read, reaches
the network (a name lookup too) or starts a process (a process pool too), the runner stops it on that call. Its record fails
(exit 1) with an `error` saying what it did and what to do instead (for a file, to add it under
`datasets:` and pass it in as an input), the steps after it don't run, and the steps before it keep
theirs. Not stopped: the step's code and its imports, Python's own files, the system's shared data
(time zones, certificates, locale), the files of its own inputs (a step's stored output, a dataset's bytes in the store), writing, and reading back a
file it made itself while it ran ([DATA.md](DATA.md) → "What a step read: observed, not guaranteed").

While a step's function runs, the runner listens to Python's audit events and records under `observed`
what it saw the step do beyond what it was handed: `seen`, each a `kind` (`file`, `process` or `network`)
and `what` (a file's path, from the project's folder when inside it, and only its file name when it isn't,
with `outside` true, so no path of the machine is committed; a program, without its arguments; an
address), a file with the `mode` it was opened in (`read` or `write`); `more`, how many further ones
weren't listed; and `note`, the sentence a report prints with them. Code being loaded and Python's own
files aren't listed. It is what was seen and no more: reads through compiled libraries (Parquet through
pyarrow, HDF5) and inside child processes raise no event ([DATA.md](DATA.md) → "What a step read:
observed, not guaranteed"). `isolated` is true only when whatever ran the step did so with nothing but
the recipe's declared data present and no network; `data run` never sets it. A table's fingerprint is
over its column names, types and values, in row and column order, so the same table has the same
fingerprint whatever wrote it, and a run repeated on the same data gives the same fingerprints.

**What ran, and reuse.** Each record also holds the step's four identities ([DATA.md](DATA.md) → "What
ran: four identities"): the data (`inputs`), the settings (`params`), the code (`code`: `files`, each
project file the step ran by its path from `data/` and the fingerprint of its text, found by reading the
imports of the step's file and its checks' files; `commit`; `uncommitted`, whether any of those files
differed from it; and `note`, what the code identity doesn't cover) and the environment (`environment`:
`python`, `implementation`, `platform` and `packages`, every installed distribution with its version),
with `rules`, the version of the runner's rules, and `fingerprint` over them all (the commit and
`uncommitted` aren't in it). Before a step runs, `data run` works out its fingerprint; when an earlier
successful run of the same step has the same one and its output is still in the store, unchanged, the
step is reused: it doesn't run and nothing is appended. So after a change only the changed step and the
steps it changes the input of run. The output says `ran` or `reused` for each step; `--json` lists the
reused ones under `reused`, whose entries in `steps` are the earlier runs' records. A run that reuses
every step commits nothing. `--fresh` runs every step.

`data view` shows what a step did in its newest successful run ([DATA.md](DATA.md) → "Seeing each
step"). It reads the run's record and the stored tables and runs no step. It gives:

- **the output**: its fingerprint, how many rows, each column's type and statistics, and a sample of rows
  (the first `--sample`, 10 unless given);
- **the change**, when the step reads one table and its `key` identifies a row in both: rows added,
  removed and in both, whether the rows in both are in a different order, cells changed (in all, and per
  column), each column's statistics before and after, `largest` (the changes between two numbers, the
  largest absolute difference first, each with its row's key), `other_changes` (the first changes with no
  size: to or from a missing value, text, dates) and the keys of the first rows added and removed
  (`--listed` is how many of each list, 10 unless given);
- otherwise the inputs and the output **side by side**, rows not matched, and it is not called a change:
  the step has no key, it reads several tables, or its key can't match the input's rows (the input lacks a
  key column, holds it as another type, or has more than one row with one key). `explanation` says which.
- **the checks** (`checks`): what each check the step lists found on that run's output, as the run's
  record has it (`check`, `params`, `passed`, `problems`); none for a step that lists no check. A check
  that fails makes its run a failed one, so the results beside a `failed_since` are those of the run shown.
- **the step's own chart** (`own_chart`, null when the step names none): the drawing `data chart --own`
  gives, chosen the same way. `chart` (the function as the recipe names it), `run_id` (the step's run it is
  of: the one the recipe would reuse now, or else the newest successful one), `state` (`made`, `failed` or
  `not_drawn`), `current` (drawn by the chart's code as it is now, of a run the recipe would reuse), and, of
  the drawing, `chart_run_id`, `drawn_at`, and either `figure` (its fingerprint), `size` (bytes of Plotly
  JSON) and `stored_here` (in this project's store, so `data chart --own` can give it), or `error`. Nothing
  is drawn.

Counts, statistics and the lists of changes are worked out over every row; only the rows shown are a
sample, and they are labelled so (`sample.sampled`, and `whole_table` and `sampled` name the parts of the
JSON that are each). `--sample` and `--listed` change what is shown, never a count. `comparison` is
`change`, `side_by_side` or `output_only` (the step reads no table, or the table it read can't be shown:
a dataset that has changed since the run isn't passed off as what the step read; an input that is another kind of data, a grid or shapes, says its kind and the command that shows it, `data grid` or `data shapes` for a step's and `data show` for a dataset, and a lazy grid an earlier step handed on and nobody kept says it was never computed and that `--keep` keeps it). A key that names a
column the output doesn't have, or more than one row of the output, is refused (exit 2), naming the
duplicated keys and how many rows have each. A step with no successful run is refused, saying to run the
recipe; when a newer run of the step failed, the view is of the run before it and `failed_since` holds
the error. In a cell, a missing value is `null`, a date its ISO text, and an infinite number the text
`inf` or `-inf`. `--html FILE` also writes the same view as one self-contained page: no script, nothing
fetched.

**Grids in a recipe.** A dataset that is a grid reaches a step as an `xarray.Dataset`, lazily: nothing is
read until the step or Latris asks for values, and then a chunk at a time. A step that returns a `Dataset`,
or a `DataArray` with a name, made a grid: its record has `output_type: grid`, `grid` (its `dimensions`,
`coordinates` and `variables`, each variable with `cells`, `missing`, `minimum`, `maximum`, `mean` and `std`
over every cell, the mean and spread weighted by cell area where `area_weighted` is true: a variable on a
latitude–longitude grid), `output` (the grid's own fingerprint) and `stored_as` (its tree in the store, as
Zarr). A grid that is still lazy (dask-backed) when the step returns it is computed only when it is for
something: the step is an output, is marked `--keep` (`data step add` or `data step set`), lists checks, or
is the draft being tried. Otherwise its record says `lazy: true`, with no `output`, nothing stored and no
statistics (`grid.computed` is false), and the step that reads it records the `fingerprint` of the run that
made it. A lazy step whose fingerprint matches an earlier run isn't run again unless a step that reads it has
to run. A built-in check holds a table to something and fails on a grid, saying so; a function check is
handed the grid. `data push` and `data pull` carry a stored grid: its manifest, then each file it lists.

`data grid` shows the grid a step made in its newest successful run ([DATA.md](DATA.md) → "Seeing each
step"), reading the run's record and the stored grids and running no step (`GET
/api/data/recipes/{recipe}/steps/{step}/grid`). It gives:

- **the output**: its fingerprint, `dimensions`, `coordinates` and each variable's statistics, from the
  run's record;
- **a slice** of one variable (`--variable`; by default the one with the largest change, else the first by
  name) across latitude and longitude (the variable's last two dimensions where the grid doesn't say which
  those are), every other dimension fixed: `rows`, `columns`, `row_values`, `column_values` and `values`. A
  grid with more than `--cells` values along a side (60 unless given, at most 400) is coarsened to fit, each
  value the mean of a block of cells; `coarsened` and `how` say so;
- **the series** of that variable at one cell along time (`points` and `values`), thinned beyond 2,000
  points and labelled so;
- **the change**, when the step reads one grid that shares the output's dimensions and coordinates: its
  `level` (`identical`: one fingerprint; `equivalent`: every value within the tolerance, relative 1e-9;
  `different`), `aligned` (what was lined up first: a coordinate in another order, dimensions in another
  order, numbers of another width), `cells_compared`, `cells_changed`, `beyond_tolerance`, `other_changes`
  (the changes with no size: to or from a missing value, text, dates) and `largest`: the largest differences between two numbers, each with its
  variable, `where` (each dimension's coordinate value), `before`, `after` and `difference` (`--listed` is
  how many, 10 unless given). Otherwise what the step read is listed beside the output and it isn't called a
  change (`comparison` is `side_by_side` or `output_only`, and `explanation` says why: it reads several
  grids, whether or not each can still be shown, the grids don't share their coordinates, or what it read
  was a lazy grid nobody kept). An input known to be a table or shapes (a step's record says so, or a dataset
  of that kind not registered again since the run) doesn't count as a grid read.

`--at NAME=VALUE` (repeatable) says where: the slice is taken at that place along the dimension and the
series at that cell, at the coordinate value nearest the one given (`--at time=2001-01-02 --at lat=-30`; a
position from 0 for a dimension without a coordinate). What it leaves open is the place of the largest
change, so a change in one cell of a large grid is what the view opens on; with no change, the first place
along each dimension and the middle cell. Statistics, counts and the largest changes are over every cell
(`whole_grid`); only the slice and the series are cut down (`sampled`). A step that made a table or shapes
is refused, naming the command that shows it (`data view`, `data shapes`), and so is one whose grid was lazy
and never computed, saying to mark it `--keep`.

**Shapes in a recipe.** A dataset of shapes reaches a step as a `geopandas.GeoDataFrame`, a copy of the
step's own, in the coordinate system its file gives: Latris reprojects nothing, and a step that needs
another system calls `to_crs` itself. A step that returns a `GeoDataFrame` made shapes: its record has
`output_type: shapes`, `shapes` (`features`, `geometry_types`, `missing`, `empty`, `geometry_column`,
`coordinate_system`, `coordinate_system_name`, `geographic`, `extent`, `crosses_antimeridian`, and
`columns`: each attribute's statistics over every feature, as a table's columns have them), `output` (the
shapes' own fingerprint) and `stored_as` (one object in the store, GeoParquet with its geometries as WKB).
A `GeoSeries`, a `GeoDataFrame` whose geometry column was dropped or renamed and one with a second
geometry column are refused, saying what to return; a step that returns the plain table
(`pandas.DataFrame(frame)`) made a table. A built-in check holds a table to something and fails on shapes,
saying so; a function check is handed the `GeoDataFrame`. An input annotated as a pyarrow dataset (a scan)
can't be shapes. `data push` and `data pull` carry stored shapes as they do a table. A step that asks
geopandas for an area, a length, a distance, a centroid or a buffer of shapes in longitude and latitude gets
geopandas' warning that the answer is in degrees: run with the `latris` command, the warning is printed and
the step runs. geopandas builds that warning by reading the source of every program file that is running
(`inspect.stack()`), so where Latris is run from a program whose file is outside Python's own folders (a
script that calls it, a test), that read is one the step may not make, and the step is stopped naming the
file. Reprojected first (`to_crs`), there is no warning either way.

`data shapes` shows the shapes a step made in its newest successful run ([DATA.md](DATA.md) → "Seeing each
step"), reading the run's record and the stored shapes and running no step (`GET
/api/data/recipes/{recipe}/steps/{step}/shapes`). It gives:

- **the output**: its `fingerprint`; its `layer` (the record's description above, without the attributes);
  its `attributes`, as `data view` gives a table (`rows`, each column's statistics over every feature, a
  `sample` of rows, `--sample` being how many, 10 unless given, and the attribute table's own `fingerprint`,
  which a step that changed only geometries leaves as it was); and its `drawing`;
- **the drawing**: the `geometries` of the first features in the layer's order (`--drawn` is how many, 200
  unless given, at most 5000), each with its `row`, its `key` (when features are matched), its `type` and
  its `coordinates` as GeoJSON writes them (a geometry collection has `parts`), in the layer's own
  coordinates. They are simplified to fit a screen, no outline moving further than `tolerance` (a
  thousandth of the layer's longer side, in the layer's units; null when no point was left out and the
  geometries are as stored): `points` of `points_stored` are kept, `simplified` says whether any were left
  out, `shown` of `of` and `complete` say whether every feature is there, and `how` says all of it in words. It is for drawing, never for measuring: every count, statistic
  and comparison is worked out from the stored shapes;
- **the change**, when the step reads one set of shapes and something says which feature is which: the
  step's key (`--key` on `data step add`), or else a column named `id` that both have and that names each
  feature once (`key` says which was used). `features_before`, `features_after`, `features_matched`,
  `features_added`, `features_removed` and `features_changed`; of the changed, `geometries_changed` (the
  stored geometry differs at all, the test the fingerprint uses) and `attributes_changed`;
  `geometry_changes`, the first of those (`--listed` is how many, 10 unless given), each with its `key` and
  its geometry's type and number of points before and after; `coordinate_system_before` and
  `coordinate_system_after`, which differ when the step changed the system (geometries are still compared
  as stored, each in its own system: a reprojection gives every geometry that has coordinates other stored
  ones, a system named over the same coordinates changes none, and neither count says that anything
  moved); and `attributes`, the change in the
  attribute table as `data view` gives a table's (rows added and removed with their keys, cells changed,
  the largest changes, each column before and after). Otherwise what the step read is listed beside the
  output and it isn't called a change (`comparison` is `side_by_side` or `output_only`, and `explanation`
  says why: no key and no `id` column, an `id` that repeats, several sets of shapes (whether or not each
  can still be shown), or what it read has changed since the run).

Each `inputs` entry is a set of shapes the step read, shown as the output is, or says why it isn't shown
(`unavailable`: a table or a grid, which have views of their own). The layer, the statistics and every
count of the change are over every feature (`whole_layer`); only the rows shown and the drawing are cut
down (`sampled`). A key the step declares that doesn't name each feature once is refused (exit 2), as
`data view` refuses a table's. A step that made a table or a grid is refused, naming the command that
shows it.

`data map` gives a map preview of the grid or the shapes a step made in its newest successful run
([DATA.md](DATA.md) → "Map previews"), for an app to draw: values, never colours (`GET
/api/data/recipes/{recipe}/steps/{step}/map`). It reads the run's record and the stored data and runs no
step. The answer names the step and the run, and its `preview` is one format for both kinds of layer:

- `layer` (`grid` or `shapes`), `name` (the variable, or the value column) and `units`; `bounds` in degrees
  (`west`, `south`, `east`, `north`, longitudes from -180 to 180: a grid stored from 0 to 360 comes out
  shifted); `range`, the lowest and highest value (over every cell of the slice, or every feature); `scale`,
  the one suggested for colouring them: `sequential` from `low` to `high`, or `diverging` around a `centre`
  of zero for a difference (a variable or column whose name, `long_name` or `standard_name` says anomaly,
  difference or change); `how`, in words, how far it was coarsened or simplified; and `cap`, the most it
  holds;
- for a grid, `grid`: one slice of `--variable` (the first by name unless given) across latitude and
  longitude, every other dimension at the first place or where `--at` says (`at`; `time` lists the time
  steps and the one shown). `values` has a row for each of `latitudes`, north to south, and a column for
  each of `longitudes`, west to east; a missing value is null. It is coarsened to at most `--cells` values a
  side (100 unless given): each value is the mean of `coarsened_by` cells, `stored` and `shown` give the
  sizes;
- for shapes, `shapes`: the first `--features` features (2000 unless given) as a GeoJSON `geojson`
  FeatureCollection, each with its attributes as `properties` and its place in the layer as `id`, outlines
  simplified to within `tolerance` degrees; with `--value`, a numeric column, `values` has each feature's.

The cap is 400 values a side or 5000 features, and about a megabyte of JSON: a larger request is coarsened
or simplified further (then the last features left out), never refused, and `how` says so. Shapes in a
projected system are reprojected into latitude and longitude for the preview alone (`coordinate_system` stays
the layer's own), and a feature across the antimeridian is cut there. A grid on a rotated pole, in a projected
system its `grid_mapping` defines, or with two-dimensional latitude and longitude is resampled onto regular
latitudes and longitudes for display (`grid.latitude` and `grid.longitude` then name its two-dimensional
coordinates or its own dimensions, along which `stored` counts), and `how` says so; the data is never
reprojected. A grid whose place can't be worked out gives no preview (`unavailable` says why). So does an
empty grid (no values along one of
its dimensions; `data map-series` refuses one with no cells), and a step whose grid was lazy and never
computed (mark it keep and run the recipe), or whose output isn't in this machine's store (`data pull`). A
step that made a table, or never ran, is refused.

`data map-series` gives the values over time of the grid cell nearest `--latitude` and `--longitude` (from
-180 to 180, or 0 to 360) in the grid a step made (`GET /api/data/recipes/{recipe}/steps/{step}/map-series`):
the cell's own `cell_latitude` and `cell_longitude`, the time steps (`points`) and the `values`, thinned past
2,000 and saying so; on a grid not in latitude and longitude, the cell nearest there in its own coordinates.
A grid with no time dimension, or whose place can't be worked out, is refused.

`data map-dataset` gives the same preview of a registered grid or shapes dataset (`GET
/api/datasets/{dataset}/map`), with the same options, and `data map-dataset-series` a grid dataset's cell
over time (`GET /api/datasets/{dataset}/map-series`). Both read the bytes the dataset is registered with, as
a step is handed them, and run nothing: a dataset and a step that passes it on unchanged give the same
values and bounds. The answer names the `dataset`, its `dataset_id` and the `fingerprint` of the bytes drawn,
with the `preview` (or the `series`) in the format above. A table dataset is refused, saying `data show`
shows it; a dataset whose bytes aren't in this machine's store gives no preview and says so
(`preview.unavailable`; the series is refused).

`data chart --own` gives a step's own chart instead ([DATA.md](DATA.md) → "A step's own chart"): the
figure its chart function (`data step set --chart`) drew of the step as it stands (the figure the last
`data run` drew or reused; of the step's newest successful run when the step would run again), in the answer
a standard chart has, so whatever draws one draws the other: `chart.figure` is the stored figure, the same
Plotly JSON text; `chart.kind` is `own`, and `chart.columns` and `chart.series` are empty, since Latris
boiled nothing down (`chart.note` says which function drew it and when). `own`, null for a standard chart,
names the drawing: the function as the recipe names it (`chart`), its record in `data/charts.jsonl`
(`chart_run_id`), `drawn_at` and the figure's `size` in bytes. A step with no chart of its own, one whose
chart hasn't been drawn of that run, and one whose drawing failed (with why) are each refused saying what to
do; `--own` with columns, `--kind` or `--input` is refused. `data run` draws each step's own chart after the
step and answers with the drawings it recorded (`charts`, each a `data/charts.jsonl` record) and the steps
whose stored figure it reused (`charts_reused`). `data step set --chart` names a step's chart and
`--clear-chart` takes it off; a change of the chart alone leaves the step's review and its sign-offs
standing, since a chart is a way of looking at a step and no part of what they cover. A chart in the
step's own file, or in a file the step's code imports, is refused: it is kept in a file apart from the step's code.

`data chart` charts columns of what a step made in its newest successful run ([DATA.md](DATA.md) →
"Seeing each step"), reading the run's record and the stored tables like `data view`. The kind is
suggested from the columns' types (`suggested`): one number gives a `histogram`, one column of anything
else a `bar`, a time and one or more numbers a `line` (the time along the bottom, whichever order they are
named in), two numbers a `scatter`; `--kind` asks for another where it fits (a line against a number or
an ordered category rather than a time, the categories along the bottom in their order; a bar of a number's
values), and columns no kind is suggested for are refused, saying which kinds fit what. Complex numbers are
not numbers here (a chart would keep only their real part). With `--input`, a line's input and output must
draw against the same kind of column (a time, a number or an ordered category), or it is refused; two
ordered categories share one axis, each keeping its order and a category only one side has taking its place
from the other, and two that order the same categories differently are refused. A figure Plotly can't build
is refused with Plotly's reason, and a chart where Plotly isn't installed says how to install it (exit 2,
or 422 from the route). What each kind boils the table down to:

- **histogram**: counts over every row on `edges` from one rule (numpy's `auto`, at most 50 bins), with
  missing values counted apart (`missing`; `left_out` adds infinite numbers). Exact.
- **bar**: each value's rows over every row, the 30 largest (`categories`) and the rest as one "other"
  (`other`, and `folded` says how many categories). A category is named by its value's text, with
  its kind beside it when two values share a text (the number 1 and the text "1"). Exact.
- **line**: every point of each number in the order of the first column, up to 2,000 a series; beyond
  that it is thinned, keeping the lowest and highest point of each of 1,000 equal stretches, so a peak or
  a dip survives (`how` is `thinned`).
- **scatter**: every row with both numbers up to 5,000; beyond that a random sample of 5,000 with a fixed
  seed, so the same rows each time (`how` is `sampled`).

`--input` draws the step's input beside its output, both on the same bins, categories and axes, the input
in grey; the step must read one table, the one the run read. `chart.figure` is a Plotly figure as
Plotly's JSON text (a string Plotly's `from_json` or a browser's `JSON.parse` reads), built from the numbers alone (`chart.series`, the input's first): axes titled with the
column names, a note on the chart saying whether it is exact, thinned or sampled (`note`, also in the
JSON), and no colours of its own beyond the input's grey, so an app gives it its look. The command line
prints the numbers; `--json` gives the figure. Charts need the `data` extra (`pip install
"latris[data]"`), which brings Plotly.

`list`, `show`, `check`, `view` and `chart` have routes (`GET /api/data/recipes`,
`/api/data/recipes/{recipe}`, `/api/data/recipes/{recipe}/check`,
`/api/data/recipes/{recipe}/steps/{step}/view`, which takes `sample` and `listed`, and
`/api/data/recipes/{recipe}/steps/{step}/chart`, which takes `columns`, `kind` and `input`) and `--json`
prints what they answer. `data run` has a command and
no route: no route of Latris's own runs a project's step code, and a server has one only when its host
supplies a runner ([DATA.md](DATA.md) → "Where it runs"). A recipe
reads a registered dataset's bytes from the store, through the same loader as every analysis. A recipe is
written by hand, or built by command (above).

## FCM (Fuzzy Cognitive Maps)

```bash
latris fcm set-weight <edge> <value>     # set weight in [-1, +1]
latris fcm weights                       # list all edge weights
latris fcm settings                      # the inference settings the map runs with
latris fcm set-settings [--transfer sigmoid|tanh|step] [--steepness L] [--memory/--no-memory]
    [--threshold T] [--max-iterations N]
    # stored with the model: `fcm infer`, `predict` and the tests of the model all read them
latris fcm infer [--clamp entity=value] [--initial entity=value] [--memory/--no-memory] [--threshold T]
    # run inference to steady state with the model's settings; --memory and --threshold are for this run only
                 [--initial entity=value] # start a factor at a value (the rest start at 0.5)
                 [--memory]               # A ← f(A + A·W): each factor keeps its own level (Stylios & Groumpos)
                 [--threshold 1e-5]       # settled when no activation moves by more than this
latris fcm indices [--no-record]                 # density, hierarchy index, complexity; each factor's degrees and role
```

## BN (Bayesian Networks)

The discrete Bayesian Network engine: state spaces + CPTs with per-cell
provenance, exact inference (pgmpy), Noisy-OR canonical models, parameter
learning from data, and sensitivity analysis. Runs are logged as
`AnalysisRun` records in `analysis/runs.jsonl`.

```bash
latris bn set-state-space <node> <states...>   # define a node's discrete states
latris bn set-cpt <node> ...                   # set a conditional probability table cell/column
latris bn set-noisy-or <node> -c "Cause=yes:0.6" [--leak 0.02] [--active yes]   # Noisy-OR; --active = the effect state
latris bn set-weighted <node> --base 0.02,0.98 -w "Parent=state:3" ... [--toward STATE] [--origin] [--source]
                                               # a table from a base distribution and a weight (in logits) per parent state
latris bn remove-states <node>                 # take a factor out of the network (its states and table go; it stays in the model map)
latris bn learn <dataset> [--node N ...] [--estimator bayesian|mle] [--apply]
                                               # learn parameters from data (provenance-protecting merge): a preview,
                                               # written with --apply (or --yes); in a spec: bn.learn
latris bn state-spaces                         # list defined state spaces
latris bn cpts                                 # list every table (a Noisy-OR factor's expanded)
latris bn noisy-or                             # list the Noisy-OR factors: each cause's strength and the leak
latris check structure --type bn               # validate state-space / CPT completeness
latris bn marginals                            # compute prior marginals (recorded; --no-record)
latris bn query [-q node] [-e node=state] [-s "node=state:0.8"] [--likelihood "node=a:4,b:1"] [--set node=state] [--scenario NAME]
                                               # posterior query under hard / soft / likelihood evidence (recorded);
                                               # --set is an intervention (do-operator), --scenario a saved BN scenario
latris bn explain [-e node=state] [-s ...] [--likelihood ...] [--set node=state] [--over node ...]
                                               # most likely explanation (MPE / MAP), recorded
latris range set <node> --n 20 [--row "Parent=state,..."]   # how well a table is known; then `analyse uncertainty --target <node>`
                                               # and `analyse sensitivity -m tornado --target <node> --state s` (see Ranges)
latris bn set-scenario NAME [-e node=state] [-s ...] [--likelihood ...] [--set node=state] [-t "Node[Parent=state]=0.1,0.9"]
                            [--extends NAME] [-d DESCRIPTION] [--rationale] [--source] [--origin]
                                               # a named what-if: observations, settings and table overrides; the model is unchanged
latris bn scenarios                            # list them and what each changes
latris bn remove-scenario NAME                 # remove one (not one another extends)
latris bn compare <target> -S NAME [-S NAME ...] [--state s] [--reference baseline|NAME] [-e ...] [-s ...] [--likelihood ...]
                            [--runs 500] [--seed 1234] [--max-seconds 60] [--no-record]
                                               # P(target = state) under the baseline and each scenario, on the same table draws
```

A BN scenario tests a barrier upgrade or a policy (`--table`, `--set`) or
defines a situation (`--observe`) without editing the network. `bn query`
and `analyse uncertainty` take one with `--scenario`; evidence given in the call
about a factor replaces the scenario's. A factor can be set or observed, not
both, and a set factor must be in the network — both commands refuse
otherwise. `bn compare` measures each option against its reference draw by
draw: an option that extends a compared scenario against that one, the rest
against the baseline (`--reference` overrides).

## SD (System Dynamics)

Stock-and-flow models on the shared substrate: SD meaning is a view role,
material moves along `flow` edges (`stock → flow → stock`), and `causal`
edges are information links. Every stock, constant and equation carries
units and per-parameter provenance; `check structure --type sd` enforces structure, the
diagram/equation correspondence, and full dimensional consistency.
Simulations are logged as `AnalysisRun` records (`purpose: simulation`).

```bash
latris sd set-settings [--time-units month] [--final-time 36] [--initial-time] [--dt] [--saveper] [--method]
latris sd settings                             # the stored clock and the defaults for anything unset
latris sd set-role <node> <stock|flow|auxiliary|constant|source_sink>
latris sd unset-role <node>                    # take a factor out of the simulation (its role and SD values go; it stays in the model map)
latris sd set-initial-value <stock> <value> --units <u> [--non-negative]
latris sd set-constant <node> <value> --units <u>
latris sd set-equation <flow|aux> "<expression>" --units <u>   # names = slugified labels; TIME; MIN MAX ABS IF_THEN_ELSE STEP TABLE EXP LN SQRT
latris sd set-table <flow|aux> -p x:y -p x:y ... --x-units <u> --y-units <u> [--extrapolate clamp|linear]
latris sd roles                                # listings: roles
latris sd equations                            # flow and auxiliary equations
latris sd stocks                               # initial values
latris sd constants
latris sd tables
latris check structure --type sd               # readiness incl. dimensional consistency
latris sd simulate [--scenario NAME ...] [--set "Var=value [units]" ...] [--apply-to-all "Var=value [units]" ...] [--final-time T] [--dt DT] [--saveper S] [--method euler|rk2|rk4|adaptive] [--time-units U] [--max-points N] [--no-record]
latris sd calibrate <dataset> --time COL --fit NAME ... [--column "Var=col" ...] [--log] [--apply] [--no-record]   # least squares to data
latris sd set-scenario NAME --set "Var=value [units]" ... [--description] [--rationale] [--source] [--origin]
latris sd scenarios
latris sd remove-scenario NAME
latris scenario list                      # every saved scenario of every model type, with its ID and whether it is checked
latris scenario rename NAME NEW_NAME      # entries about it and the results that ran it stay with it
latris range set <constant|stock> <uniform|triangular|normal|lognormal|beta|gamma> [...]   # see Ranges; then
                                               # `analyse uncertainty` (bands) and `analyse sensitivity -m tornado --variable V`
latris sd compare <variable> -s NAME [-s NAME ...] [--reference baseline|NAME] [--metric final|peak|peak-time|min|mean|total|at:T]
                            [--apply-to-all "Var=value [units]" ...] [--threshold "Var < value [units] [at T]" ...]
                            [--runs 200] [--seed 1234] [--sampling lhs|random] [--max-seconds 60]
                                               # the baseline and each scenario on the same sampled draws;
                                               # --threshold: each option's share of the draws that meet it,
                                               # and the paired difference from its reference's share
latris sd loops [--scenario NAME] [--from T] [--to T]          # loop dominance (Loops That Matter)
```

Simulate, compare and loops take the run settings
(`--final-time`, `--dt`, `--method`; `analyse uncertainty|sensitivity` take them as `--set final_time=…`) and record their result
(`--no-record` to skip).

## ToC (Theory of Change)

A results chain on the shared substrate: each factor gets a level (view
role), links are ordinary causal links running forward through the levels,
and the impact is the outcome of interest. The check is recorded as an
`AnalysisRun` (`toc-pathways`) so reports show it.

```bash
latris toc level <node> <input|activity|output|short_term_outcome|long_term_outcome|impact>
latris toc levels                              # factors by level, and any without one
latris toc analyse [--no-record]                 # pathways activity → impact; per-link evidence status + assumptions
latris assumption add "<why the step happens>" --target "From -> To"   # counted per link by the check
latris toc prior "From -> To" <p> [--source ID] [--origin …] [--checked] [--notes …]   # process tracing: prior (default 0.5)
latris toc test "From -> To" <name> --if-true <P(E|holds)> --if-false <P(E|doesn't)> [--found|--not-found]
               [--description …] [--source ID] [--checked] [--notes …] [--clear-found]   # add / update a test
latris toc remove-test "From -> To" <name>
latris toc tests                               # every link's prior and tests, as recorded
latris toc trace [--no-record]                 # posterior per link, pathway confidence, most informative next test
latris toc impact <outcome> --dataset D --time COL --at T [--column C] [--no-record]   # interrupted time series
                 [--impact-model level_and_slope|level|slope] [--family linear|poisson|quasi_poisson]
                 [--offset COL] [--seasons N --period P]   # form of the effect; counts as a rate ratio; seasonality
latris toc impact <outcome> --dataset D --time COL --at T --group COL --treated V…     # difference-in-differences
```

Impact estimates are recorded as `toc-impact` (one per outcome, dataset and
design) and list a caution for each validity check that fails or can't be
made. Process tracing is recorded as `toc-process-trace`; tests are classified as
hoop, smoking gun, doubly decisive or straw in the wind from their two
probabilities. Each link's posterior comes with a word (`verdict`) from the project's
scale of probability words (`probability_scale`; ICD 203's unless another was
chosen: almost no chance, very unlikely, unlikely, roughly even chance, likely,
very likely or almost certain), and none on the counts scale (the bands are in
`latris foundations` and the theory-of-change help topic; REPORT-SURFACE.md →
"The reader's form"). A report and the interpretation's claims word a recorded
trace again on the project's scale as it is when they are made.

## FT (Fault Trees)

A fault tree on the shared substrate: each event's type is a view role, an
input links to the event it feeds (`logical` or `causal` edge), and every
top or intermediate event has a gate stored on it. Only events with a type
are in the tree. `ft analyse` is recorded as an `AnalysisRun`
(`ft-analysis`).

```bash
latris ft event <node> <top_event|intermediate_event|basic_event|undeveloped_event>
latris ft gate <event> <and|or|vote> [--k K]          # vote: at least K of the inputs
latris ft probability <event> <p> [--source KEY] [--origin ORIGIN] [--checked] [--notes]
latris ft show                                        # the tree from the top event down
latris check structure --type fault_tree              # structure; exits 1 until complete
latris ft analyse [--max-order N] [--no-record]       # cut sets, SPOFs, exact P(top), importance
# ranges and Monte Carlo: `latris range set <target> --median M --error-factor EF`, then `latris analyse uncertainty` (see Ranges)
```

## Bow-tie

Threats, barriers and consequences around one top event, on the shared
substrate: each element is a view role, lines are ordinary links, and each
barrier's type, status, owner and failure probability (PFD) are stored with
provenance. `bowtie analyse` is recorded as an `AnalysisRun` (`bt-analysis`).

```bash
latris bowtie element <node> <hazard|top_event|threat|consequence|barrier|escalation_factor>
latris bowtie barrier <barrier> [--type passive_hardware|active_hardware|active_hardware_human|human]
                      [--status in_place|degraded|not_in_place] [--owner] [--pfd P] [--source] [--origin] [--checked]
latris bowtie frequency <threat> <per_year> [--source] [--origin] [--checked] [--notes]
latris bowtie target <consequence> <per_year> [--source] [--origin] [--checked] [--notes]   # the frequency it must stay below
latris bowtie show                                    # line by line
latris check structure --type bow_tie                 # structure; exits 1 until complete
latris bowtie analyse [--no-record]                   # lines, flags, LOPA frequencies, RAW per barrier;
                                                      # each threat's contribution, the frequencies without the
                                                      # prevention barriers, and each target: met, or the PFD a further layer needs
# ranges and Monte Carlo: `latris range set <target> --median M --error-factor EF`, then `latris analyse uncertainty` (see Ranges)
```

## Event tree

From one initiating event through ordered yes/no headings to end states.
The tree is stored as data (heading order + sequences), not substrate
links. `et analyse` is recorded as an `AnalysisRun` (`et-analysis`).

```bash
latris et element <node> <initiating_event|functional_event|end_state>
latris et order <heading> <heading> ...               # left to right
latris et sequence <end_state> "Heading=yes" "Heading=no" ...   # one path; same answers replace it
latris et remove-sequence "Heading=yes" ...
latris et probability <heading> <p_yes> [--given "Heading=no" ...] [--source] [--origin] [--checked]
latris et frequency <initiating_event> <per_year> [--source] [--origin] [--checked]
latris et show                                        # sequences table (· = not asked)
latris check structure --type event_tree              # complete tree? exits 1 until it is
latris et analyse [--no-record]                       # sequence and end-state probabilities / frequencies
# ranges and Monte Carlo: `latris range set <target> --median M --error-factor EF`, then `latris analyse uncertainty` (see Ranges)
```

## MCDA (multi-criteria decision analysis)

Options against swing-weighted criteria. Options and criteria are view
roles; weights, directions, scales and scores are stored with provenance.
`mcda analyse` is recorded as an `AnalysisRun` (`mcda-analysis`).

```bash
latris mcda element <node> <option|criterion>
latris mcda criterion <criterion> [--weight W] [--direction higher|lower] [--worst X --best Y] [--extend|--hold] [--units U]
                      [--source] [--origin] [--checked] [--notes]      # only what you give changes
latris mcda score <option> <criterion> <value> [--source] [--origin] [--checked] [--notes]
latris mcda show                                      # options × criteria matrix with weights
latris check structure --type mcda                    # weights, directions, every score; exits 1 until complete
latris mcda analyse [--no-record]                     # ranking, contributions, dominance, weight thresholds
```

## ACH (analysis of competing hypotheses)

Hypotheses against evidence items (view roles); one rating per pair, and an
item's credibility and relevance, each with provenance. An item's sources
are ordinary citations on it. `ach analyse` is recorded (`ach-analysis`).

```bash
latris ach element <node> <hypothesis|evidence_item>
latris ach item <item> [--credibility high|medium|low] [--relevance high|medium|low] [--notes]
latris ach rate <item> <hypothesis> <CC|C|N|I|II> [--rationale] [--origin] [--checked]
latris ach show                                       # items × hypotheses matrix
latris check structure --type ach                     # every pair rated? exits 1 until so
latris ach analyse [--no-record]                      # ranking by evidence against, linchpins, non-diagnostic items
```

## Decision tree

Decision, chance and terminal nodes (view roles); branches are ordinary
links, each node with one parent. Branch labels, probabilities, values and
payoffs are stored with provenance. `dt analyse` is recorded (`dt-analysis`);
`analyse uncertainty` samples the ranges `range set` gives it (a PSA, `dt-psa`).

```bash
latris dt element <node> <decision|chance|terminal>
latris dt branch "Parent -> Child" [--label L] [-p P] [--value V] [--source] [--origin] [--checked]
latris dt payoff <terminal> <value> [--source] [--origin] [--checked] [--notes]
latris dt share-chance <chance node> <name>            # same name: one uncertainty under different choices
latris dt settings [--objective maximise|minimise] [--units U]
latris dt show                                         # the tree with expected values; → marks best choices
latris check structure --type decision_tree            # one root, a tree, payoffs, probabilities sum to 1
latris dt analyse [--no-record]                        # best strategy, EVPI, probability thresholds
# ranges and the PSA: `latris range set <target> <distribution> [--quantity payoff|value|probability|probabilities]`
# (a terminal, a branch "Parent -> Child", or a chance node: dirichlet --n N), `latris range correlate A B rho`,
# then `latris analyse uncertainty` (spread, how often best, EVPI, partial EVPI per input, drivers). See Ranges.
```

## Markov cohort model

States and strategies (view roles); transitions are ordinary links between
states. Probabilities, costs, utilities and the start are stored with
provenance. `markov analyse` is recorded (`markov-analysis`); `analyse uncertainty`
samples the ranges `range set` gives it (a PSA, `markov-psa`); `markov fit-survival` is
recorded (`markov-survival`).

```bash
latris markov element <node> <state|strategy>
latris markov transition "From -> To" <p> [--strategy S] [--from-cycle A] [--to-cycle B] [--clock model|state] [--source] [--origin] [--checked]
latris markov remove-transition "From -> To" [--strategy S] [--from-cycle A] [--to-cycle B] [--clock model|state]   # the value for exactly these cycles
latris markov hazard "From -> To" exponential|weibull|gompertz --rate L [--shape G] [--clock model|state] [--strategy S] [--source]
latris markov remove-hazard "From -> To" [--strategy S]
latris markov hazard "From -> To" --hazard-ratio HR --strategy S   # proportional hazards on the shared hazard
latris markov fit-survival <dataset> --time COL --event COL [--group COL] [--reference G] [--distribution D ...]
                           [--link "From -> To" [--use D] [--strategy "Group=Strategy" ...] [--ranges] [--clock model|state]] [--no-record]
latris markov reward <state> [--cost C] [--utility U] [--strategy S] [--from-cycle A] [--to-cycle B] [--clock model|state] [--source] [--checked]
latris markov remove-reward <state> [--strategy S] [--from-cycle A] [--to-cycle B] [--clock model|state]   # its cost and utility
latris markov start <state> <proportion>
latris markov settings                         # the horizon, discounting, counting, WTP and units
latris markov set-settings [--cycles N] [--cycle-length L] [--time-units years] [--discount R] [--outcome-discount R]
                       [--half-cycle/--no-half-cycle] [--count-at start|end] [--state-time-limit N] [--wtp W] [--cost-units U] [--outcome-units U]
latris markov show
latris markov analyse [--no-record]            # costs, outcomes, ICERs, dominance, the choice at the WTP
# ranges and the PSA: `latris range set <target> <distribution> [--quantity transition|cost|utility|leaving|rate|shape|hazard_ratio]
# [--strategy S] [--from-cycle N --to-cycle N --clock model|state]` (a transition "From -> To", or a state; the
# cycles name a value that holds for those cycles only), `latris range correlate A B rho [--other-strategy S]`,
# then `latris analyse uncertainty` (CEAC, EVPI, partial EVPI, drivers). See Ranges.
```

## Argument map

The conclusion, claims and an optional question (view roles); a link from a
premise to a claim is an ordinary link. Relations, reasons, warrants,
qualifiers and assessments are stored with provenance; a claim's grounds are
its citations, an open challenge on a link an objection to the inference.
`argument analyse` is recorded (`argument-analysis`). Design:
[ARGUMENT_MAP.md](ARGUMENT_MAP.md).

```bash
latris argument element <node> <conclusion|claim|question>
latris argument link "Premise -> Claim" [--relation supports|attacks] [--reason NAME] [--warrant W]
                     [--qualifier certainly|probably|possibly] [--notes] [--source] [--origin] [--checked]
latris argument claim <claim> <accepted|rejected|none> [--rationale R] [--source] [--checked]
latris argument show
latris check structure --type argument_map
latris argument analyse [--no-record]          # stands / defeated / undecided, reasons, objections (answered by a claim, or only dismissed by a person's rejection), linchpins
```

## Equation model

Quantities joined by sourced formulas, with units and no clock. Inputs,
parameters, computed quantities and outputs are view roles; a formula names
other quantities by slugified label and adds the links it reads. Values can
state a valid range; analyses report values outside it. `evaluate`, the sweep
(`analyse sensitivity`), the tornado and global sensitivity on the ranges (`analyse sensitivity --method
tornado|sobol|morris`) and the Monte Carlo (`analyse uncertainty`) are recorded (`eq-evaluation`, `eq-sweep`,
`eq-tornado`, `eq-gsa`, `eq-monte-carlo`). Design: [EQUATION_MODEL.md](EQUATION_MODEL.md).

```bash
latris eq input <node> <value> <units> [--min] [--max] [--source] [--origin] [--checked] [--notes]
latris eq parameter <node> <value> <units> [--min] [--max] [--source] [--origin] [--checked] [--notes]
latris eq formula <node> "<formula>" <units> [--output | --role computed|output] [--source] [--origin] [--checked] [--notes] [--no-link]   # adds a dependency link from each quantity it reads
latris eq role <node> <input|parameter|computed|output>
latris eq remove <node>                        # out of the equation model; the factor stays
latris eq show
latris eq scenario <name> --set "Quantity=value [units]" [-d DESCRIPTION] [--rationale] [--source]
latris eq remove-scenario <name>
latris eq scenarios
latris eq evaluate [--scenario NAME …] [--set "Quantity=value"] [--no-record]
# a range on an input or parameter: `latris range set <node> triangular --min --mode --max`; the sweep:
# `latris analyse sensitivity --input NODE [--target OUTPUT] [--low X] [--high X] [--steps 25]`; which ranged
# values move an output most: `latris analyse sensitivity --method tornado|sobol|morris [--output OUTPUT] [-n N]`;
# the Monte Carlo: `latris analyse uncertainty [--runs 2000] [--target OUTPUT]`. See Ranges.
```

## Contract and predict

A model's contract names the inputs a caller may set and the outputs it
returns (`views/contracts/<model_type>.yaml`); `predict` runs the model on
values for those inputs and records nothing. Equation models, system dynamics
and Bayesian networks. Design: [PREDICT.md](PREDICT.md).

```bash
latris contract types                             # which model types can have a contract, which have one
latris contract init <model_type> [--replace]     # draft it from the model
latris contract show [-m TYPE] [PIN]              # inputs, outputs, hash, whether it fits the model, what to pin
latris contract available <model_type>            # everything the model could expose
latris contract input <model_type> <node> [--name] [--units] [--default V|none] [--min] [--max]
                      [--mode observe|set] [--required|--optional] [-d DESCRIPTION] [--cell CELL]
latris contract output <model_type> <node> [--name] [--kind value|series|distribution]
                       [--metric final|peak|peak-time|min|mean|total|at:T] [-d DESCRIPTION]
latris contract remove <model_type> <name>
latris contract check [-m TYPE]                   # exit 1 if it no longer fits the model
latris contract diff <base> [head] [-m TYPE]      # breaking / compatible / internal; exit 1 if breaking
latris predict [--set name=value …] [--inputs FILE|-] [-m TYPE] [PIN] [--require checked|signed-off]
```

`PIN` names the version to run. Exactly: `--version NAME` and/or
`--milestone NAME` (a version's name, and a milestone on it; a version alone
is its latest save; a milestone alone must be the only one of that name).
Loosely: `--ref REF`, a milestone's name, a commit (or prefix, or branch) or
a version's name. Names resolve the same in a fresh clone. `contract show`
ends with what a pipeline writes down to run exactly that: the version, the
milestone, the commit, and the latris it was written with (the one to
install). `latris --json predict …` prints the whole result as one JSON
object.

## Test

Tests of the model: an expectation with a criterion that holds or doesn't,
and the record of every run (`tests/tests.yaml`, `tests/runs.jsonl`). The
stage never blocks, and `test run` exits 0 whatever the outcomes. Design:
[MODEL_TESTING.md](MODEL_TESTING.md).

```bash
latris test kinds [<kind>] [-m TYPE]              # the kinds of test (or one), whether this model type can have each, and the options each takes
latris test add direction --observe <factor> [--metric M] [--state S] [--cell C]
                          --change "factor=+20%" … [--set "factor=value" …] [--do "factor=state" …]
                          --expect increases|decreases|unchanged --rationale "..." ["statement"] [-m TYPE]
latris test add magnitude --observe <factor> [--metric M] [--state S] [--min X] [--max X]
                          [--change … | --set … | --do …] --rationale "..." ["statement"] [-m TYPE]
latris test add monotonic --observe <factor> --across "factor=low..high" [--points N]
                          --expect increases|decreases --rationale "..."
latris test add response-size --observe <factor> --change "factor=+100%" [--min F] [--max F] --rationale "..."
latris test add extreme-condition|limiting-case --observe <factor> --set "factor=value" …
                          --equals X [--tolerance 0.5|1%] --rationale "..."
latris test add ordering --observe <factor> --above|--below <factor> [--than-cell C] [--than-state S]
                          [--change … | --set … | --do …] --rationale "..."
latris test add choice --observe <factor|model> --chooses "<option>" [--change … | --set …] --rationale "..."
latris test add direction -m cld --observe <factor> --change "factor=+|-" --expect … --rationale "..."
                          # a causal loop diagram: the sign the links carry, as `analyse propagate` reads it
latris test add <kind> … --from-scenario "<scenario>"   # start from a saved scenario (sd, bn, equation model)
latris test add published-value --observe <factor> --equals X --tolerance 0.5|1% --source <bibkey>
                          [--change … | --set … | --do …] --rationale "..."
latris test add agreement --observe <factor> [--change … | --set … | --do …] [-m TYPE]
                          --with-type TYPE [--with-observe <factor>] [--with-cell C] [--with-metric M]
                          [--with-state S] [--with-change … | --with-set … | --with-do …]
                          [--tolerance 0.5|1%] --rationale "..."
latris test add held-out-fit --observe <factor> --dataset <name> [--time COL] [--column COL]
                          [--hold-out-after T | --split holdout|k-fold|leave-one-out|grouped
                           [--fraction F] [--folds K] [--seed N] [--group-by COL]]
                          [--fit NAME]… [--fit-column "Variable=column"]… [--log] [--where "column=value"]…
                          [--measure rmse|mae|bias|r2|coverage|log-loss|brier|accuracy]
                          [--max X | --min X] [--min-rows N] --rationale "..."
latris test add implied-independence --observe <factor> --independent-of <factor> [--given <factor>]…
                          --dataset <name> [--column-for "factor=column"]… [--dependence linear|rank]
                          --max X --rationale "..."
latris test add refutation --observe <outcome> --treatment <factor>
                          --refuter placebo|random-common-cause|subset|negative-control --dataset <name>
                          [--seed N] [--share 0.8] [--control-column COL] [--given <factor>]…
                          [--column-for "factor=column"]… [--max X | --tolerance X|N%] --rationale "..."
latris test add direction|monotonic|magnitude|extreme-condition|limiting-case --step <recipe>/<step>
                          --input "ARG=[{rows}]|<file>|dataset:<name>" … [--dates "ARG=column"]…
                          --column COL [--where "column=value"]… [--statistic min|max|mean|median|sum|std|
                          max-abs|count|missing|distinct] [--set "setting=value"]… [--change "setting=+1"]…
                          [--change "input.column=+20%"]… [--across "setting=low..high"|"input.column=low..high"]
                          [--points N] [the kind's criterion] --rationale "..."   # a test of a step of a recipe
latris test implied [-m dag]                      # the independences a causal DAG implies, and which are tested
latris test add-implied --dataset <name> --max X [--dependence rank] [--column-for "factor=column"]…
                          --rationale "..."      # a test for each implied independence that has none
latris test edit <id> [--statement "..."] [--rationale "..."] [--expect … --min … --max … --equals …
                          --tolerance … --above|--below …] [--clear min|max|tolerance]
latris test list [--retired]                      # where each stands: passed, failed, waived, inconclusive, not run
latris test show <id>                             # the test, every run, and everything recorded about it
latris test run [<id> …] [--stale]                # run them and record what happened
latris test confirm <id>                          # a person confirms a test (the same as checking anything)
latris test waive <id> --rationale "..."          # a person accepts a failure: a decision about the test
latris test retire <id> --rationale "..."         # off the active list, kept on the record with its runs
latris test remove <id>                           # only a test that has never run
```

In `--json`, a run (`last_run`, and each of `test show`'s `runs_history`)
gives `measured` and, when that number was read from a time series, the
series itself: `series` (`times`, `values`), and
`baseline_series` on a test that compares before and after. Which kinds keep
one, and how a long series is thinned:
[MODEL_TESTING.md](MODEL_TESTING.md) → "What a run keeps of a time series".

`--observe` names an output of the model by its factor's label; `--change`
moves an input by an amount relative to the model's own value (`+20%`,
`-5`), `--set` sets it to a value or observes a state, and `--do` makes a
state so (an intervention). `factor|cell=value` names one of a factor's
several parameters. `--metric` says which number of a time series to read
(`final` by default; `peak`, `peak-time`, `min`, `mean`, `total`, `at:T`),
and `--state` which state's probability when the output is a distribution.
Bounds are in the model's own units. The statement is written for you when
left out.

**Which options a kind takes.** `test kinds --json` (`GET /api/tests/kinds`;
`test kinds <kind>` gives one)
gives each kind a person writes `test_schema`, a JSON schema of the options of
`test add` a test of it takes (which are required, and of which it needs one),
and `edit_schema`, the same for `test edit`: each option with a title, a
description and, where it names something, `x-input` (`factor`, `assignments`,
`dataset`, `column` …, the values an analysis's options use in
`GET /api/analyses`). With `-m TYPE` the schema says what that model type
requires too (a test against data of a system dynamics model names the time
column). A kind nobody writes has neither (`null`). `test add` refuses an
option the kind doesn't take, naming the option and the kind, rather than
ignoring it.

**A test of a step** (`--step <recipe>/<step>`) holds a step of a recipe to a
known answer, with the kinds `direction`, `monotonic`, `magnitude`,
`extreme-condition` and `limiting-case`. `--input` hands each data input of
the step a table: rows written there (`'table=[{"day": 1, "rain": 0.5}]'`), a
CSV or Parquet file of the project by its path, or `dataset:<name>` for a
registered dataset; `--dates "ARG=column"` reads a column of rows or
of a CSV file as dates. A NetCDF file of the project hands the input a grid.
The test reads `--column` of the step's output over
the rows `--where` keeps: a `--statistic` of them, or, with none, the value
of the one row they name. Of a grid the step makes, `--column` is a variable
and `--where` gives values of its coordinates: the cells they keep are read
as rows are. `--set` gives a setting a value and `--change`
moves a setting or an input's column (`input.column`) by an amount;
`--across "setting=low..high"` takes a setting across a range, and
`--across "input.column=low..high"` multiplies the column by each factor of
it. The step runs with its own settings otherwise. A step test runs the
step's code, so `test run` runs it on the command line only: over the API
one that is named is refused, and running every test leaves step tests as
they stand. Adding a step from a template (`data step add --template`)
writes the template's own tests as tests of that step, with any fixture
file they name (`tests/fixtures/`).

The kinds: `direction` (an output moves up, down or not at all when inputs
change), `monotonic` (across a range of one input, read at 11 points unless
`--points` says otherwise, the output only rises or only falls), `magnitude`
(an output lies within bounds), `response-size` (the output changes by a
factor within `--min`/`--max`: 2 is doubling), `extreme-condition` and
`limiting-case` (with inputs set, the output takes a known value; without
`--tolerance`, equal allowing for arithmetic) and `ordering` (one output is
above or below another in the same units, read the same way unless
`--than-cell` or `--than-state` says otherwise). `published-value` is a
comparison test: the output is within `--tolerance` of the value a source
reports (`--equals`), and `--source` names the reference (`latris ref add`).
The citation is recorded as evidence on the test's criterion, in the same
commit, so it is shown and checked like any other; `--source` works on every
kind, and `published-value` needs it. `agreement` holds two model types of
one project to agree: `--with-type` names the other type, and the `--with-*`
options say what to read and change there, in that type's own terms (the
same factor is read when `--with-observe` is left out). With a change on
each side and no tolerance, the two outputs must move the same way; with
`--tolerance`, they must take the same value (same units; a share is of the
larger). When the output read on each side is a choice (name one side's with
`--cell`, e.g. `decision_tree:best`; the other side's is found), the two must
choose the same option, matched by name. The run counts only while both model
types are as they were.

`held-out-fit` is a test against data. For system dynamics it holds one output
against one column of a dataset over time (`--time` is on the model's
clock). With `--hold-out-after T`, rows later than T are held out; `--fit`
names constants or stocks' starting values to fit on the rows before, inside
the test and without writing them (`--fit-column` adds other series to fit
against, `--log` fits relative errors). With no split, every row tests the
model as it stands, for a model whose values did not come from the dataset.
The run reports the measure beside the same measure for a naive forecast
(the last value before the split; with no split, the mean of the
observations), the other measures, Theil's split of the error into bias,
unequal variation and unequal covariation, and how many rows it rests on.
`--max` (or `--min` for R²) is your threshold; with none, the test asks only
that the model beat the naive forecast, and says so. Latris ships no
thresholds. The test records the dataset's version and a hash of the
held-out rows: if they change, it is inconclusive. Values fitted to the same
dataset outside the test are named as not out of sample and the run is
marked contaminated; each further run says how many times the rows have been
evaluated.

Rows can be held out other ways with `--split`: `holdout` (a share, 20%
unless `--fraction` says, sampled with `--seed`), `k-fold` (`--folds`, 5),
`leave-one-out`, or `grouped` (`--group-by` names the column; each group is
held out in turn). The seed is recorded on the test, so the rows are the same
every run. Splits that hold rows out in turn fit once per turn and take the
measure over every held-out row together. With five or more held-out rows
the run adds a 95% interval on the measure, from those rows resampled; it
doesn't decide the test. `--min-rows N` makes the run inconclusive with
fewer held-out rows than N. `--where "arm=drug"` reads only the rows with
that value.

`--measure coverage --min 0.8` tests a system dynamics model's uncertainty:
the share of held-out observations inside the model's 90% interval (from its
uncertain values, sampled), with the 50% interval's share beside it. It
needs a threshold.

For a Bayesian network the dataset holds cases, a column per factor. For
each held-out row the network is given every other factor's value and asked
for the factor in `--observe`; the measure is `log-loss` (the default),
`brier` or `accuracy` (`--min`), beside the same for how often each state
was seen. `--fit <factor>` learns that factor's table on the training rows.
There is no `--time`, and no split by time.

For a Markov model, `--observe <strategy> --cell <its "share in …" output>`
is held to the Kaplan–Meier curve of the dataset's rows: `--time` is the
time column on the model's clock and `--column` the event column (1 the
event, 0 censored). The measure is the gap between the curves at each event
time the run reaches (`mae` by default). The model is tested as it stands;
a split is refused.

`refutation` is a test against data for a causal DAG: the effect of
`--treatment` on `--observe` is estimated again under a refuter. `placebo`
shuffles the treatment column and `negative-control` swaps in an outcome
column the treatment can't affect (`--control-column`): the estimate must
vanish (`--max` on its size). `random-common-cause` adds a random column to
what is adjusted for and `subset` keeps a random share of rows (`--share`,
80%): the estimate must not move (`--tolerance`). With no threshold the
original estimate's 95% interval decides, and the outcome says so. The seed
is recorded.

`implied-independence` is a test against data for a causal DAG. Where no
open path joins two factors once others are held fixed, the DAG implies they
are independent given those; the test measures that in a dataset before any
effect is read from the DAG. `--observe` and `--independent-of` name the two
factors and `--given` the ones held fixed; columns are matched to factors by
name, and `--column-for` gives one that is named differently. A test the DAG
doesn't imply is refused (`latris analyse d-sep` checks one; `latris test
implied` lists the ones it does imply: each factor against every earlier
factor that isn't one of its direct causes, given its direct causes). The run
reports the partial correlation of the two columns given the others, its 95%
interval and the number of rows. `--max` is how large a partial correlation
still counts as none (between 0 and 1): it is yours to set, with your
reason, and there is no default. The measure is linear unless you say
`--dependence rank` (Spearman's, which sees any dependence that only rises or
only falls), so it can miss a dependence that isn't a straight line; a column needs numbers or exactly two
values. If the dataset changes, or the DAG stops implying the independence,
the test is inconclusive.

Verification tests (`units`, `conservation`, `step-size`, `reproduces`,
`convergence`) are
checks Latris makes itself: nobody writes one. `latris test run` with no
test named adds the ones this model can have (dimensional consistency for
system dynamics and equation models; probabilities summing to one for
Bayesian networks, Markov models and an event tree's sequences; for system
dynamics also stocks declared non-negative, and whether halving the time
step moves a stock's final value by more than 1%; for any model with
recorded results, whether each comes out the same when run again, and
whether each sampled one holds with another seed and twice the samples: no
mean or interval end moving by more than 5% of the interval's width; neither
records anything). They are listed as set by Latris, and can be retired like
any test.

A `choice` test names the option the model must choose (an MCDA's top
option, a decision tree's best option, a Markov model's best strategy).
`--from-scenario` starts a test from a saved scenario: its values are in
place before the test's own changes, and a change is measured from them. A
Bayesian network scenario that gives uncertain evidence or changes a table
can't be started from. A causal loop diagram has one behaviour kind,
`direction`: one factor moved up (`+`) or down (`-`), another read; routes
of both signs leave it inconclusive.

`test edit` changes the words or the criterion, not what the test changes
and reads (write another test for that). A changed criterion is a different
test: it reads as not run, the record says it was edited after a run, a
person's confirmation lapses, and when an AI agent made the change the test
is AI-proposed from then on.

A build spec carries tests in a `tests:` block (the same fields: `kind`,
`observe`, `changes`, `sweep`, `expect`, `min`, `max`, `equals`,
`tolerance`, `rank` with `than`, `rationale`); `latris export spec` and
`latris link` write it. A build records them and runs them on the model it
built. Runs are never carried.

A test is found by its ID or the start of it. A run records the model it ran
on: once the model or the test changes, the test reads as not run until it
runs again (`--stale` runs only those). A failed or inconclusive test opens a
question about it, which Latris answers when the test passes or the failure
is accepted. `confirm` and `waive` are a person's call (an AI agent needs
`--confirmed-by-person`). A test is a target, so evidence, an assumption, a
challenge or a sign-off can be about it: `--target <test id>`.

```bash
latris prediction add "..." --horizon "by 2027-Q1" [--observe <factor> [--cell C] [--metric M] [--state S]]
                          [--value X | --low X --high X] [--units U] [--probability P] [--due YYYY-MM-DD]
latris prediction list                            # each claim, what it says, when it is due, what happened
latris prediction resolve <id> [--observed X] [--confirmed | --refuted | --superseded]
                          [--notes "..."] [--again]
```

`latris prediction add` records a claim about the world to check when the
outcome arrives: a test against outcomes, the stage's last step. It is not
`latris predict`, which runs the model on inputs. A statement and a horizon
are enough. Said in numbers, a claim is scored: a value or an interval for a
quantity (`--observe` names the model output it concerns, and gives its
units), or the `--probability` that the statement comes true. `--due` is the
date the outcome should be known by; `prediction list` and the report mark a
claim past it with no outcome recorded.

`latris prediction resolve` records what happened. Against a claimed
interval, `--observed` decides: inside it the claim is confirmed, outside it
refuted. Any other claim is resolved by hand (a probability claim is
`--confirmed` when the statement came true); `--superseded` is for a claim
that no longer applies, and needs `--notes`. The resolved probability claims
give a Brier score (0 is certain and right every time; 0.25 is what saying
50% every time scores). Latris computes the score and sets no threshold on
it. An outcome an AI agent records is named as recorded by it.

## Results

Recorded analysis results and which ones reports show (the latest run of
each analysis; results computed before the model changed are marked out of
date).

```bash
latris results list [--all]      # what reports use (--all: every recorded result)
latris results show <run>        # one result in full
latris results show <run> --reader   # its reader's form: summary and claims worded for someone deciding
latris results hide <run>        # leave it out of reports (stays in the log)
latris results unhide <run>
```

The routes are the same operations (`operations/specs/results.py`): `GET /api/results` (each row with its
model type and the heading reports give it), `GET /api/results/{run_id}` (the run, its payload, its report
section and the claims it supports, with their reader's form beside them as `reader_summary` and
`reader_claims`: null and empty for a kind that has none yet), and `POST /api/results/{run_id}/hide` and `…/unhide`.

## Checks and gates

Checks are facts about the model, with no stage: is it well-formed? A gate is what a stage asks before the
model moves on, composed from the checks and what the stage before it should leave behind
(ARCHITECTURE.md → "Checks and gates").

```bash
latris check summary                # how much of the map is described and cited, every type's structure, what's open
latris check structure [--type T]   # each model type's problems (gaps block; advisories never do) and score
                    [--all]         # (default: every model type the project is; --all: every registered type);
                                    # always a list, one entry per type; exit 1 while one isn't ready
latris check coherence              # links whose polarity contradicts their description, or a simulation's equation
                                    # (a '+' link whose target falls as its source rises); exit 1 when one likely does
latris check integrity [--all]      # does every reference between files resolve? (exit 1 on errors); --all also lists
                                    # history notes about removed elements
latris check fix                    # remove rows left by deleted nodes/links, and point records whose target was kept
                                    # as text at the factor or link it names; says what's still broken
latris gate                         # every gate's light and what's left, in stage order (exit 1 while one is red)
latris gate <stage> [-m TYPE]       # the gate into build|formalise|analyse|test|interpret|communicate
latris gate communicate             # the handover check: ready for a board? what's left, each with its fix
                                    # (exit 1 until clear)
```

A gate's light: green, nothing left; yellow, items left, none blocking; red, an item blocks (or an earlier gate
is red). `gate` is one operation with a route (`operations/specs/gate.py`): `GET /api/gates` answers every
gate, `GET /api/gates?stage=communicate&model_type=…` the one gate. Run by an AI agent, a gate named on its
own also carries the open `checkpoint` (the server, used by a person, never does). Prose generation (`interpret generate-prose`) refuses while the gate into Interpret has a blocking item:
required variables the completeness check found missing, where the project's `ai_config.yaml` sets
`completeness_gate_blocking`.

`check integrity` is listed in SCHEMA_NOTES.md § Invariants.

## Completeness

Variables the modelling question needs that the model lacks, found by an AI check; the open required ones
are items of the gate into Interpret (`latris gate interpret`). The same gate lists the decision thresholds
with no source, assumption or decision about them (`latris threshold list` shows which); that needs no AI
and never blocks.

```bash
latris completeness check [TYPE] [--claim "..."]…        # run the AI gate (default: the project's first type)
latris completeness list [TYPE] [--disposition open|added_to_model|excluded|dismissed]   # the report
latris completeness override <type> <id> --rationale "..."   # leave it out on purpose: records an exclusion
latris completeness dismiss <type> <id>                      # dismiss it, with no exclusion
latris completeness mark-added <type> <id> --entity-id <factor>   # the factor that fills the gap
```

With `completeness_gate_blocking` on in `ai_config.yaml` (off by default), AI prose for Interpret
(`interpret generate-prose` / `generate-all`, and the app's Generate) is refused while a required
gap is open (the gate into Interpret is red): the CLI exits with an error, the server answers 409
`gate_blocked` with the blocking items.

## Findings

```bash
latris finding add "<statement>" [--category structure] [--model-type TYPE] [--target <node|edge> ...] [--detail "..."]
latris finding list [--category C] [--model-type TYPE] [--maturity proposed|checked|signed-off] [--target T] [-n N]
latris finding show <finding-id>
latris finding edit <finding-id> [--statement "..."] [--detail "..."] [--category C]  # back to proposed
latris finding remove <finding-id>
latris finding check-stale    # flag findings whose underlying state changed
```

The routes are the same operations (`operations/specs/finding.py`): `POST /api/findings`, `GET /api/findings`,
`GET /api/findings/{finding_id}`, `PATCH /api/findings/{finding_id}`, `DELETE /api/findings/{finding_id}` and
`GET /api/findings/stale`. A finding carries the rung it is on (`maturity`) and moves on the ladder with
`latris mature` / `POST /api/maturity`, as anything else does.

## Interpret

Interpret-phase sections: template claims + AI-generated prose.

```bash
latris interpret initialise            # create the sections, with their claims
latris interpret list                  # list interpretation sections
latris interpret sections <type>       # the sections a model type's interpretation has, and each one's prompt
latris interpret refresh-claims        # re-derive claims after changing the model
latris interpret generate-prose <section>  # AI prose for one section
latris interpret generate-all          # AI prose for all sections
latris interpret show <section|type>   # a section's claims and prose (e.g. answer_to_question)
latris interpret set-prose <section|type> "..." [--by human|ai]   # write the prose yourself
latris interpret restore-prose <section|type> <version>   # bring back an earlier version (`show` lists them), as a new version
```

## Sync (collaboration)

Turn-based git push/pull through the Latris-native control plane +
invisible Gitea (see [`GIT_INTEGRATION.md`](GIT_INTEGRATION.md) →
"Remote collaboration").

```bash
latris sync login --email you@x.com            # request a one-time code
latris sync login --email you@x.com --code ... # finish signing in
latris sync share "Project name"                # create + push a remote project
latris sync link on|off [--pack client]         # public report link (owner only)
latris sync projects                            # the shared projects this account can open
latris sync clone "Project name"|<id> [folder]  # get one as a folder here: every published version and milestone
latris sync remote      # configure / show the project's sync remote
latris sync push        # push local commits to the shared project
latris sync pull        # pull + integrate remote commits
latris sync fetch       # fetch remote state without integrating
latris sync status      # show local vs remote sync state (and sign-in, sharing, a conflict)
latris sync members     # who the shared project is shared with, as last recorded here
latris sync report-link # the shared project's public report link
```

`status`, `remote`, `projects`, `members` and `report-link` are operations with routes
(`operations/specs/sync.py`: `GET /api/sync/status`, `/projects`, `/members`, `/report-link`,
`POST /api/sync/remote`), and `--json` prints what the route answers. `login`, `share`, `clone`, `push`,
`pull`, `fetch` and `link` stay hand-written: signing in takes two calls and an emailed code, and the rest is
network sync or changes the shared project for everyone in it.

`login`/`share` are the bridge from a local project to the hosted app
(`https://app.latris.app`). `share` prints
the hosted app's address (sign in there and pick the project from the
list) and, when the control plane provides one, the project's report
link. `link on` gives the shared project a public, unindexed report page
at `app.latris.app/r/...` (off by default); Markdown exports then link to
it. Turning it off and on again issues a new link.

## Semantic History

```bash
latris status                       # uncommitted changes against HEAD
latris diff [SHA | A..B]            # the working tree's changes; one commit's; or a range's
latris log [--limit N]              # the commits, most recent first
```

Each is one operation with a route (`operations/specs/log.py`, `status.py`, `diff.py`): `GET
/api/history/log?limit=`, `GET /api/history/status`, `GET /api/history/diff?revrange=`. `status` and `diff`
answer `{of, events}`: what was compared, and its semantic events.

## AI

```bash
latris ai prompts list
latris ai prompts show <prompt-name>
latris ai key set <provider>
latris ai key list
latris ai key unset <provider>
latris ai config show
latris ai config set default_model <model>   # also temperature | max_tokens | completeness_gate_blocking; commits

latris ai call explain <target-id>
latris ai call challenge <edge-id>
latris ai call draft
latris ai call attack
latris ai call scope-check
latris ai call find-connections
latris ai call suggest-citations <target-id> <attribute>
latris ai call peer-review
latris ai call research-gaps
latris ai call steelman
latris ai call project-view <view>
latris ai call find-counter-pathway [--scope-nodes ...]   # the strongest missing counter-mechanism
latris ai call run <prompt-name> [-i name=value | -i '<json>'] [--apply]  # any prompt in the library, by name

latris ai apply <interaction-id> [--select N] [--item N ...]   # apply a pending proposal: a framing, some items
latris ai reject <interaction-id> [--rationale TEXT]            # reject it, with the reason

latris ai chains list
latris ai chain start <chain> [-i name=value]     # runs the first step; its proposal waits
latris ai chain advance <chain-id> [--select N] [--item N ...]  # apply this step, run the next
latris ai chain reject-step <chain-id> [--rationale TEXT]
latris ai chain show <chain-id>
latris ai chain abort <chain-id>

latris ai task emit <prompt-name> --inputs '<json>' [--output task.json]  # self-contained task package for an external agent (no API key)
latris ai task apply --task task.json --from response.json [--actor NAME] [--yes]  # bring the agent's answer in, like a call

latris ai interactions list [--adoption pending]
latris ai interactions show <interaction-id>
```

All canonical AI operations are wired through structured response models and
the proposal/approval layer. A prompt that only answers is recorded as read.
A prompt that proposes a change records the proposal as **pending** and
prints its interaction ID; nothing changes until a person runs `ai apply ID`
or `ai reject ID` (from the CLI or the app: the routes are the same
operations). `--apply` (`--yes`) on a call applies at once: the first
framing, every item. Nothing asks interactively. `ai task emit`/`ai task
apply` let an external terminal agent answer any prompt without an API key —
the answer is recorded like a call and attributed to `external-agent[:name]`.

`latris ai call run ProposeTests [-i model_type=<type>] [-i focus=TEXT]`
proposes tests of one model type from the model, never its results. `ai
apply ID` writes each as `test add` does, AI-proposed and unconfirmed, and
runs nothing; a test Latris refuses is left out and listed with why
(`skipped` in `ai apply`'s JSON, a `skipped:` line each on the command line;
at the end of the text when the call was made with `--apply`).
AI_LAYER.md → "Proposing tests".
