# Provenance: one rule for everything

*Proposed 2026-12-03, agreed 2026-12-04. Built so far: the target
registry and the one resolver ("Order of work", step 1), and step 2, one
block and one ladder (what was built, and where it differs from the
proposal, is noted there); the rest is proposed. It changes [`SCHEMA_NOTES.md`](SCHEMA_NOTES.md) (the provenance
sections, the file map and the schema version); that doc is updated when
the schema changes, not before. [`MODEL_TESTING.md`](MODEL_TESTING.md)
relies on it.*

Latris records where each part of a model came from and what has been said
about it. It does so well for factors and links, and unevenly for
everything else. This proposal states one rule for all of it, and the
guards that keep the rule from eroding.

## The rule

1. **Anything in a project that asserts something is a target.** A factor,
   a link, a single value, a range, a scenario, a dataset, a test, a
   result, a finding, a source, the choice of model type, the project
   itself. Each has an address, and one resolver finds it.
2. **Every thing and every entry carries the same four fields**: how it
   came to be (`origin`), what produced it (`source_id`), whether a person
   has checked it (`checked`), and the reason for it (`rationale`). A
   result carries them too: its origin is `computed`.
   **One ladder** says how far any of them has been accepted: proposed,
   checked, signed off.
3. **There are seven kinds of provenance entry, and they share one shape**:
   evidence, assumption, decision, exclusion, question, challenge,
   sign-off. Any of them can be about any target.
4. **Entries are about parts of the model, never about each other.**
5. **An entry is closed, not deleted**, by a person, with a reason.
6. **Latris never asks for one.** The fields exist and are shown when
   filled.
7. **Wherever a thing is shown, its provenance is shown with it**, in the
   same order and words: the report, the CLI, the API.

## What is there today

Read from the code on 2026-12-03 (`schema/`, `operations/`, `cli/`,
`exporters/`), with each behaviour tried in a new project.

### What works, and is kept

- Every value on a factor or link (38 entry types, one base,
  `schema/attributes.EntryBase`) carries `origin`, `verification` and
  `source_id`. The origin says which log `source_id` points into
  (SCHEMA_NOTES.md → "Source-id reference pattern"), and `check integrity`
  checks it.
- A citation is on a specific claim, `(target, attribute)`, never on a
  factor as a whole, and carries what the person citing it actually read
  and whether the source supports the claim.
- Removing a factor removes what describes it and keeps what was argued
  about it.

### Where it has drifted

| What | Today |
|---|---|
| **What an entry can be about** | A factor, a link, or the project. Nothing else: not a scenario, a dataset, a result or a source. |
| **Resolving the target** | `assumption add`, `evidence add` and `challenge open` resolve what they are given to an id. `decision log` and `question add` store the text as typed, as does the sign-off route. `decision log --target no-such-thing` succeeds; `question add --target Staffing` stores the label, not the factor's id. `check integrity` then lists both as "history about a removed element". |
| **How finely** | A citation and a challenge can be about one attribute of a factor. An assumption, a question and a decision can't. A citation's attribute is any text: `evidence add Staffing not-an-attribute smith2020` succeeds. |
| **Naming a single value** | Three names for the same address: `attribute` on the value, `parameter_cell_id` on its range, `cell` on a contract input. Value attributes also collide across model types (`probability` is a fault tree's and an event tree's), so `(target, attribute)` doesn't name one value. |
| **Who proposed it** | Factors, links and values record `ai-proposed`. An assumption, decision, question or exclusion has no such field: one written by an AI is stored, and printed in the report, as written by the person who ran it. One prompt works around this by starting the text with "Surfaced by AttackThisModel:", which the report then strips with a pattern. |
| **The name for who** | `authored_by`, `raised_by`, `opened_by`, `reviewer`, `created_by`, `set_by`, `registered_by`, `run_by`. |
| **The name for why** | `rationale`, `reason`, `notes`, `resolution_rationale`, and on the command line `--rationale` (12 places), `--reason` (12), `--notes` (29) and `--why` (1). The help for `--rationale` and `--reason` nearly always begins "Why". 15 of the 38 value types have no such field at all, including every system dynamics value and a Bayesian network's probability table. |
| **The entry's own text** | `statement`, `question`, `argument`; in a build spec `text`, `statement`, `argument`, or a bare string. |
| **`informants`** | Four lists of actors on every value and citation. No operation writes them and no surface reads them. |
| **Lifecycle** | A question has a `resolved` state and no command or route that sets it; open questions in a report only accumulate. An assumption can't be withdrawn. Only a challenge can be closed. |
| **Where it shows** | The report prints assumptions, decisions and open questions as three lists near the end. None says what it is about, even when it has a target. |
| **Scenarios** | Carry `origin`, `verification` and `reason`, have no id, and can't be cited for, questioned or challenged. |
| **Finding the target** | Four separate mechanisms: `_resolve.resolve_target`, the maturity module's own dispatch (factors, links, findings, mappings, versions, milestones), the AI context's `_resolve_target`, and the contract's special `model` target. |
| **Ids** | `log_model_choice` writes ids of kind `model-choice`, which isn't a registered kind; `parse_id` rejects ids the tool itself wrote. |

*Since fixed, by step 1 of "Order of work": every writer resolves its
target and refuses one that names nothing; a citation's and a challenge's
attribute is checked; the four ways of finding a target are one;
`model-choice` was a registered id kind (and has since gone, with its log: step 4); and the report says what each
assumption, decision and question is about. The table is kept as the
record of what was found.*

Each of these was added correctly for the feature in front of it. There
was no rule to follow, so each feature made its own choice.

## Words

| Word | Meaning | In code |
|---|---|---|
| **Target** | Anything in the project an entry can be about | a registered target kind |
| **Provenance fields** | The four fields on every thing and every entry | `Provenanced` |
| **Provenance entry** | A note about a target: evidence, an assumption, a decision, an exclusion, a question, a challenge, a sign-off | `Entry` and its seven subclasses |
| **A thing's provenance** | Its provenance fields and the entries about it | `provenance_of(target)` |

"Record" is dropped as a term: it was used for entries, for runs and for
files.

## 1. Targets

### One address

A target is addressed by an id, and optionally a part of it:

```yaml
target_id: node_01J…        # null: the project as a whole
attribute: sd:constant      # null: the thing as a whole
```

This is the pair a citation already uses. Every entry uses it, and nothing
else does the job: `target_attribute`, `parameter_cell_id`, `cell` and
`target_ids` go.

A value's attribute is written with its model type (`sd:constant`,
`fault_tree:probability`, `bn:cpt`), as ranges already write it, so the
pair names exactly one value. Each model type declares the values it
holds (`ModelTypeSpec.values`), and a name it doesn't declare is refused
with the ones it does. The attributes every model type shares
(`description`, `polarity`, `confidence`) have no prefix.

### One registry

`schema/targets.py` lists every kind of target. Each entry says how to
find one, what to call it for a reader, which attributes it has, and what
happens to entries about it when it is removed.

| Target kind | Id | Attributes | For a reader |
|---|---|---|---|
| Project | none (`target_id: null`) | `question`, `boundary`, `audience`, `model_type:<id>`, `settings:<id>` | "the model", "the choice of a Bayesian network" |
| Factor | `node_…` | `description`, and each value it holds | its label |
| Link | `edge_…` | `description`, `polarity`, `confidence`, and each value it holds | "A → B" |
| Value or range | its factor's or link's id, with the attribute | | "the contact rate's value", "the range on …" |
| Scenario | `scenario_…` (new: scenarios get ids, and results refer to them by id, so a rename keeps its results) | `values` | its name |
| Dataset | `dataset_…` | `description` | its name |
| Test | `test_…` (MODEL_TESTING.md) | `statement`, `criterion`, `failure` | its statement |
| Result | `analysis-run_…` | | the analysis's name |
| Finding | `finding_…` | `statement` | its statement |
| Source | `reference_…` | | its citation key |
| Version, milestone, mapping | `version_…`, `milestone_…`, `mapping_…` | | its name |

The choice of model type and a model type's settings are attributes of the
project, since a project has one of each per type and neither has an id of
its own.

A target kind with one attribute doesn't need it named: evidence on a test
is evidence for its criterion. Where a kind has several, an entry about
the whole thing leaves the attribute out, except evidence, which must
always name the claim it supports (the existing rule, kept).

**Every id kind is in the registry**, as a target or as "not a target",
with the reason. The kinds that aren't: the entries themselves (rule 4);
the records a `source_id` points at (an AI interaction, an elicitation
session, a workshop session, a person's checkpoint answer); and plumbing
(a layout, a telemetry event). Adding a target kind later is one registry
entry. Versions, milestones and mappings are in it because they are
reviewed and signed off today.

### One resolver

`resolve_target(text, project)` takes what a person types and returns the
address, or refuses. It accepts an id, an id prefix, a factor's label, a
link as `A -> B`, a scenario, dataset or test by name, a source by its
key, and `model` for the project. Where a name could be two things it says
so and asks for the kind (`scenario:Programme`). Every command, route,
build-spec field and chat operation that names a target goes through it;
nothing stores a target it hasn't resolved. The maturity dispatch, the AI
context's resolver and the contract's `model` case become calls to it.

Built as `operations/targets.py::resolve` for the kinds registered so
far: with nothing named it returns the model, and it finds a factor or a
link by what a person types, a source by its key, a dataset by its name,
and anything else by its id or enough of its start. Where a name is two
things it asks for the kind, written `dataset:Survey`. Names for scenarios
and tests arrive with those kinds.

### Results

A result carries the provenance fields like everything else, with an
origin of its own:

| A result that was… | `origin` | `source_id` |
|---|---|---|
| computed here, by running the model | `computed` | none: the run is itself the activity, and records what it read (the model's fingerprint, the datasets, the seed) |
| computed elsewhere and recorded here (an external estimate) | `imported` | none |
| carried in a share link as the sender's | `computed`, as it was | the sender's run, through the import |

`checked` on a result means a person has looked at it and accepts it.
An external estimate already records this, inside its own payload, with
its own `origin`, `verification` and `reviewed_by` keys
(`operations/estimation_brief.py`): the need was real and had no standard
place. A run that replaces an older one starts unchecked, since nobody has
looked at the new numbers. `rationale` is why the analysis was run.

`computed` is not `data-derived`. A value fitted from a dataset is
`data-derived` and points at the run that fitted it; the run is
`computed`. A result's trust still depends on its inputs, as today: a
claim drawn from a result says when an influential value is unchecked.

A result can be the target of an entry: a question about a surprising
number, an assumption the analysis made, a challenge to it. The entry
names the run it was written about. When the analysis is run again, the
entry is shown with the newest run of the same analysis, and says so if
the numbers have changed since it was written, the way interpretation
prose is marked out of date today. An entry about a number is about that
number.

### Removal

Unchanged in principle, now stated once in the registry and applied to
every kind:

- what **describes** a removed thing goes with it (its values, its
  evidence);
- what was **argued** about it stays (assumptions, decisions, exclusions,
  questions, challenges, sign-offs), shown as about something since
  removed.

`check integrity` tells the two apart from a third case it can't tell
apart today: a target that was never anything is an error, not history.

## 2. Provenance fields

One block, on every thing and every entry:

```python
class Provenanced(SchemaModel):   # schema/common.py
    origin: ProvenanceOrigin = "human-direct"
    source_id: str | None = None  # the record of what produced it (below)
    checked: Check | None = None  # author, at: the person who checked it, and when
    rationale: str = ""
```

| Field | Question it answers | Change |
|---|---|---|
| `origin` | Did a person write this, an AI propose it, data produce it, an expert give it, or was it computed from the model? | One value added: `computed` |
| `source_id` | Which AI call, analysis run, session or import? | The records it points at share one shape (below) |
| `checked` | Has a person checked it, who, and when? | Replaces `verification` and `maturity` (below) |
| `rationale` | Why is it this, and not something else? | The one name: replaces `reason`, and `notes` where notes meant a reason |

Carried by: a factor, a link, every value and range, every scenario, a
model type's settings, a dataset, a test, a result, a finding, and every
entry. There is no exception, so a surface can show the same two labels
("where it came from", "how far it has been accepted") on anything. A
factor's and a link's own text stays their description; the reason given
for a link, and for its polarity, is its `rationale`.

### One ladder

Today three things say "a person accepts this", on different things, with
different words:

| Today | On | Says |
|---|---|---|
| `verification`: unverified, ai-verified, human-verified | values, findings | checked against its source, or not |
| `maturity`: proposed, reviewed, approved | factors, links, findings, mappings, versions, milestones | a reviewer's gate |
| A sign-off | anything, or the project | a named person approves; written again when `maturity` reaches approved |

A factor has a maturity and no verification; a value has a verification
and no maturity; approval is stored twice. They become one ladder, the
same on every thing:

| Rung | Means | Stored as |
|---|---|---|
| **Proposed** | Nobody has confirmed it | nothing: `checked` is empty |
| **Checked** | A person confirms it is right as recorded | `checked`: who and when |
| **Signed off** | A named person, with a role, formally accepts it | a standing sign-off entry about it |

- **The rung is read, never stored.** `maturity` stays the name of the
  ladder and `operations/maturity.py` its one place, but it is computed
  from `checked` and the sign-offs. Nothing can say "approved" after its
  sign-off was withdrawn, because nothing says it twice.
- **Who did it is the rest of the story, not another rung.** A check by
  someone other than the author is an independent check; a sign-off whose
  role is "external auditor" is an external verification. The block shows
  the names and roles, and the report says when the person who checked a
  thing also wrote it. A rung for each kind of person (peer, lead, client,
  regulator) would never be finished.
- **Only a person checks.** `checked.author` is a person. `ai-verified`
  goes: it is set almost nowhere today, and an AI's check of a citation is
  already recorded on the evidence, where it says what the AI did.
- **Evidence is checked by checking the citation.** When a person does the
  citation check (reads the source, finds the quote, says whether it
  supports the claim), that is the check, and `checked` is written by it.
  There is no second step. A citation's own axes stay on evidence: they
  say what was read and what was found, which one field can't.
- **Changing a thing clears its check.** A value that is edited is a new
  value nobody has checked. A sign-off records the fingerprint of what it
  covered, as a result does of its inputs; when the thing has changed
  since, the sign-off is shown as given for an earlier state, and the thing
  is no longer Signed off.
- **A sign-off covers what it is about.** A sign-off about the project is
  the project's rung and appears in the report as today. It doesn't mark
  each value signed off.
- **An entry stops at Checked.** A sign-off is itself an entry, and
  entries are never about entries.

**Who** is one field, `author`, wherever the schema records a person: who
wrote an entry, who registered a dataset, who ran an analysis. It replaces
the eight names above. Beside it, `agent` names the AI agent that did the
writing when one did. An agent driving the command line leaves no recorded
AI call for `source_id` to point at, only a trailer on the commit, so
without this the file can say "AI-proposed" and not by what. The report
then reads "proposed by *agent*, for *person*". For values the answer
stays with git, as SCHEMA_NOTES.md → "Layer ownership" has it.
`informants` is removed: it is on every value in every file and has never
been written.

### One shape for what a thing came from

`source_id` points at the record of what produced a thing. Each kind of
record has a shape of its own, and `check integrity` keeps a table of
which origin may point at which:

| What produced it | Record today | A thing's origin |
|---|---|---|
| An AI call | `AIInteraction` | `ai-proposed` |
| An analysis run | `AnalysisRun` | `data-derived` (a fitted value); the run's own result is `computed` |
| An elicitation session | `ElicitationSession` | `human-elicited` |
| A workshop session | `Session` | `human-elicited` |
| A person's answer at a checkpoint | `PersonInput` | `human-direct` |
| An import | `LibraryOrigin`, for the library only | whatever the thing had (below) |

They share a base, as entries do:

```python
class OriginRecord(SchemaModel):  # schema/provenance.py
    id: str                       # its kind is in the id, as for everything
    author: HumanActor            # the responsible person
    agent: str | None = None      # the AI model or agent, when one did the work
    at: datetime
    read: list[str] = []          # what it read: datasets, sources, a model fingerprint
    summary: str = ""
```

Each kind keeps its file and adds what is its own (an AI call its prompt
and cost, a run its seed and settings, a session its attendees). What
changes is that one function, `resolve_origin_record`, finds any of them,
the origin table is read from their registration, and a surface can show
"what produced this" the same way for every origin: who, when, with what.
A new kind is a registration, not a new case in the integrity check.
(The base isn't called an activity, though that is W3C PROV's word:
`operations/activity.py` is already the list of recent changes.)

**As built**, the shape above is the one every record is *read* in, not a
class the stored records inherit. `schema/origins.py` registers the kinds
and the origins that may point at each; `operations/origins.py` holds one
reader per kind and `resolve_origin_record`, which returns any of them as
an `OriginRecord`. The stored records keep the field names they have (an
AI call's `model_id` and `approved_by`, a run's `algorithm`): renaming
them would change the AI log and every result file for no gain a reader
sees, since nothing reads those files except through their own model or
the resolver. A review session is registered too, as a record a person's
own (`human-direct`) work may point at.

### Taken from somewhere else

A model started from the library, opened from a share link or brought in
from another project arrives with work already in it. **It keeps the
provenance it has.** A value a person wrote and checked arrives as written
by a person and checked; one an AI proposed and nobody checked arrives as
that. Its entries (evidence, assumptions, decisions, questions,
sign-offs) come with it unchanged, and so do its tests.

Today a library load does the opposite: it marks everything it creates as
AI-proposed, whatever the model's own state
([#114](https://github.com/Shannon-Bengtson/latris/issues/114)). A library
model's files state almost none of it (a factor is a label, a link its
sources), so there is nothing to carry.

- **An import changes nothing.** The provenance fields and the entries of
  every thing are the same after the load as in the source. The build
  spec already carries `origin` and whether a thing was checked, and a
  share link already carries a citation's check; the spec gains what is
  missing (`checked` with its name and date, `rationale`) so that nothing
  is lost on the way.
- **A library model states its own provenance.** Each textbook model's
  files say, for every factor, link, value and citation, who wrote it and
  who checked it, as its expected results already do (`checked: person`,
  `ai` or `no`). A load then shows the model as it truly stands, including
  the parts no person has checked.
- **The import is recorded once**, as an origin record: what was loaded (the
  library model and the Latris version, or the sender's project and
  version), who loaded it and when, and which things came with it.
  `provenance/library-origin.yaml` becomes this record. A `source_id` on a
  thing that came with an import may point into the source project and
  need not resolve here.
- **A check says where it was made.** `checked` carries its own name and
  date, so nothing is lost when the history stays behind. The block adds
  whose model it was given in: "Checked by R. Haddad, in *Asia*
  (library)". A sign-off that came with the import is shown the same way.
- **What happens next follows the usual rules.** Changing a thing here is
  an edit like any other. Nothing about having been imported is a state
  of its own.
- **When the source changes, Latris raises a question.** If the installed
  library model differs from the one loaded (a corrected value, an
  erratum), each thing that differs gets an open question saying what
  changed, with origin `computed`. Nothing in the project is changed. The
  person takes the correction or keeps theirs, and the question closes
  with which. A failed test raises its question the same way.

`imported` keeps the one meaning it has: the thing came from outside
Latris with no provenance of its own, such as a model read from another
tool's file or an estimate computed elsewhere.

## 3. Entries

Seven kinds, one base class:

```python
class Entry(Provenanced):         # schema/provenance.py
    id: str
    target_id: str | None = None
    attribute: str | None = None
    statement: str                # the assumption, the decision, the question, the argument
    author: HumanActor            # the responsible person
    agent: str | None = None      # the AI agent that wrote it, when one did
    closed: Closure | None = None # outcome, rationale, author, at; absent while the entry stands
```

| Kind | It says | Adds to the base | Closed as |
|---|---|---|---|
| **Evidence** | A source, or a dataset, bears on this claim | the source or dataset, for or against, what was read, the verdict and quote | removed when wrong |
| **Assumption** | This is taken as true without being shown | | withdrawn |
| **Decision** | This was chosen where something else could have been | | reversed |
| **Exclusion** | This was left out on purpose | | lifted |
| **Question** | This isn't settled; open until it is answered or abandoned | what raised it, when Latris did | answered, or abandoned |
| **Challenge** | Someone disputes this | the exchange of turns | as today, by what happened to the thing challenged (kept, kept with a caveat, changed, split, removed), or unresolved |
| **Sign-off** | A named person accepts this | their role, the date signed, the fingerprint of what it covered | withdrawn |

- **A decision and an exclusion need a `rationale`**, as today: without one
  neither says anything. Nothing else is required.
- **All seven live in `provenance/`**, one file per kind. Evidence moves
  there from `substrate/attributes/` (it is no longer only about the
  substrate), challenges from `ai/` (people raise them too).
- **One set of verbs** for every kind: `add`, `list`, `show`, `edit`,
  `close`, `remove`. `close` keeps the entry with its outcome and reason;
  `remove` is for a mistake, such as the wrong target. Today most kinds
  have `add` and nothing else.
- **An AI's entry says so.** `origin: ai-proposed`, with the AI call in
  `source_id`, replaces the text prefix. A person confirms one by checking
  it, as for a value.

### Never about each other

An entry's target is a part of the model. It can't be another entry: no
evidence for an assumption, no challenge to a decision, no question about
a sign-off.

This keeps every thing's provenance one level deep and readable as a
list. It also matches how assurance cases define the terms: an assumption
is a statement deliberately left unsupported. If it needs a source, it
isn't an assumption; it is a claim, and in Latris a claim with a source is
a value, a link or a finding. A decision someone disagrees with is
disputed by challenging the thing the decision is about.

A closed question or challenge says how it was closed in its own words
(`closed.rationale`), not by pointing at another entry.

### What this folds in

- **The model-choice log** becomes decisions about the project's
  `model_type:<id>`. `project choose bn --rationale "…"` writes one; the
  report's Modelling Approach section reads them. One fewer bespoke log,
  and the unregistered id kind goes with it.
- **A model type's settings** drop `set_by` and `rationale` for the block.
- **A waiver of a failed test** is a decision about the test
  (MODEL_TESTING.md).
- **The prediction register** leaves the provenance logs: it becomes
  tests against outcomes (MODEL_TESTING.md).
- **A workshop session** is not an entry. It is an activity that things
  came from, like an elicitation session, and a `source_id` may point at
  it.

## 4. What a person sees

### The same block everywhere

A thing's provenance is always shown in one order, leaving out what is
empty and saying nothing about what is missing:

```
Contact rate = 0.3 per day                     proposed by an AI · checked by M. Okafor
  Why           Fitted to the first six weeks of case counts.
  Evidence      Kermack & McKendrick 1927 (supports; quote found)
  Assumptions   Mixing is uniform across age groups.
  Decisions     Held constant over the outbreak: no data on behaviour change.
  Questions     Does it differ in care homes?
  Challenges    1 open
  Signed off    R. Haddad, reviewer, 2026-11-20
```

- **Report.** The block follows each thing where the thing appears: a
  factor in the model section, a scenario where its results are, a test in
  Model testing, a dataset where it is described. The lists near the end
  (all assumptions, all decisions, open questions) stay as an index, and
  each line now names what it is about.
- **Command line.** `latris provenance <thing>` prints the block for
  anything the resolver finds. The entry commands take the same two
  options everywhere: `--target` (with `--attribute`) and `--rationale`.
- **API.** `GET /api/provenance?target=…` returns the block as data, so an
  editor built on the server draws one panel for every kind of thing. With
  no target it returns every entry, each with the name of what it is about:
  the whole register in one list, which `latris provenance` prints too. Who
  checked a thing, and when, is in the block; for a value it is read from
  the history, where "who" already lives.
- **Build spec and chat tools.** One spelling per entry (`statement`,
  `target`, `attribute`, `rationale`), so an agent writes an assumption about a scenario
  exactly as it writes one about a link.

### Never prompting

Latris does not count empty provenance, score it, or list it as a gap. No
report says "this scenario has no stated reason". Two existing behaviours
are not prompts and stay, because they describe what is there, not what is
missing: a value shown as AI-proposed or unchecked, and a claim that says
it rests on such a value.

## 5. Guards

The drift above happened one reasonable feature at a time, so the rule is
enforced by tests that fail when the next feature makes its own choice.
Each starts as a ratchet where today's code falls short (TESTING.md →
"Ratchets"): the gap list only shrinks.

| Guard | Fails when |
|---|---|
| **One block** | A schema model declares `origin`, `source_id`, `checked` or `rationale` without inheriting `Provenanced`; a target kind's model, or an entry's, doesn't inherit it; or any schema model has a field named `reason`, `why`, `authored_by`, `raised_by`, `opened_by`, `set_by`, `created_by`, `registered_by`, `informants`, `target_attribute`, `parameter_cell_id` or `cell`. `notes` is allowed only on a short list with reasons (a session's notes are its content). An entry subclass adds no text field of its own: its words are its `statement`. |
| **Every id kind placed** | An `IDKind` is neither a target kind nor listed as not one, with a reason. `new_id` refuses a kind that isn't registered. |
| **Every entry on every target** | For each entry kind and each target kind, in a small project: the entry is added by name, resolves, appears in `latris provenance`, appears beside its target in the report, survives a build-spec round trip and a share link, shows in the semantic diff, and is kept or removed with its target as the registry says. A new target kind gets all of this by being registered, or the guard names what is missing. |
| **One writer** | Anything outside `operations/provenance.py` constructs an entry or writes a file in `provenance/`. (A sixth chokepoint, beside the five in the package notes.) |
| **One resolver** | An operation, route or chat operation takes a target and doesn't pass it through `resolve_target`. |
| **One vocabulary** | A CLI command has an option named `--reason`, `--why`, `--because` or `--target-attribute`; a request model or build-spec block uses a field name the schema doesn't. Read from the Typer app and the OpenAPI schema, as the places guard reads them. |
| **An import changes nothing** | After a library load, an opened share link or a build-spec round trip, a thing's provenance fields or entries differ from the source's; or a library model's files leave a thing's provenance unstated. |
| **One ladder** | A schema model stores `maturity`, `verification`, `status` or an approval flag; anything outside `operations/maturity.py` computes a rung; `checked.author` is not a person; or an operation changes a thing's content and leaves its `checked` in place. |
| **Every `source_id` resolves** | A `source_id` names an id kind that isn't a registered origin record; or an origin points at a kind its registration doesn't allow. |
| **Integrity** | `check integrity` passes a project holding an entry whose target is not a resolved address. |

The second and third are the ones that matter most. They turn "remember to
support provenance on the new thing" into a registry entry and a failing
test.

## Where the ideas come from

- **W3C PROV** (2013) describes provenance as entities, the activities
  that generated them and the agents responsible. Latris's `origin` and
  `source_id` are the activity, `author` the agent, evidence the derivation.
- **Goal Structuring Notation** (GSN Community Standard) lets context, an
  assumption or a justification attach to any claim or strategy in an
  assurance case, and defines an assumption as intentionally
  unsubstantiated. Rules 1 and 4 are this.
- **Toulmin** (1958): a claim, its grounds, its warrant, its qualifier,
  its rebuttal. The block's order follows it: why, evidence, assumptions,
  challenges.
- **ALCOA** (the data-integrity principles in regulated record-keeping):
  attributable, legible, contemporaneous, original, accurate. `author`, the
  id's timestamp and the git history give the first and third for every
  entry.
- **ISPOR-SMDM** (Eddy et al. 2012) asks a model's documentation to give,
  for each input and structural choice, its source and its justification.
  That is a `rationale` and evidence on every value, scenario and decision.

Written from memory; to be checked against the originals before they are
cited in help or foundations.

## Decisions taken

Settled with the founder while planning (2026-12-03):

| Question | Decision |
|---|---|
| Stored names | Unified in the files too. Existing projects need not load: a hard break is acceptable, and the examples and library models are rebuilt. The schema stays crisp, with no aliases or load-time conversion |
| What can be a target | Values and ranges; scenarios, datasets and tests; results and findings; sources and the choice of model type |
| Entries about entries | Never |
| Prompting | Never |
| Results | Carry the provenance fields like everything else, with the origin `computed` |
| Names | The formal words: `rationale`, `author`, `statement`; the address stays `target_id` with `attribute` |
| An agent at the command line | Named on the entry, beside the responsible person |
| Renaming a scenario | Results refer to a scenario by id and follow a rename, as they follow a renamed factor |
| A dataset's columns | Not targets yet: the dataset as a whole first |
| Taken from a library or another model | It keeps the provenance fields and entries it has, so its place on the ladder comes with it. The import is recorded once, and a check says whose model it was made in |
| How far a thing is accepted | One ladder on everything: proposed, checked, signed off. It replaces `verification` and the stored `maturity`; who checked or signed, and in what role, says whether it was independent or external |
| Evidence | Checked by the citation check; no second step |
| The kind's name | "Question". Open is its state while it stands, so a closed one reads "Question, answered" |
| The records a `source_id` points at | One shared shape and one resolver |

## Order of work

Each step is a pull request that leaves the suite green, and each brings
its guard with it. Schema version 7 is one hard break, in step 2, so the
renames land together.

1. **Targets** (built). The registry (`schema/targets.py`) and the one
   resolver (`operations/targets.py`); every writer of an entry moved to
   it, with maturity and the element-scoped AI context. A target that
   names nothing is refused, an attribute is checked against its kind,
   `check integrity` tells a removed target from one that was never
   anything, and the report names each entry's target. Guards: every id
   kind placed, one resolver. No change to any file's format.
2. **One block and one ladder** ([#144](https://github.com/Shannon-Bengtson/latris/issues/144)).
   `Provenanced`, `Entry` and `OriginRecord`: the renames (`rationale`,
   `author`, `statement`, `attribute`), `informants` removed, entries given
   `origin`, `checked` in place of `verification` and the stored
   `maturity`, the ladder computed in `operations/maturity.py`, the files
   moved under `provenance/`. Library models, examples and the worked
   example rebuilt. Guards: one writer, one ladder, every `source_id`
   resolves.
   Built so far: `checked` in place of `verification`, and the ladder
   (the stored `maturity` gone, the rung computed, a sign-off carrying
   the fingerprint of what it covered and standing only while that still
   matches; SCHEMA_NOTES.md → "The ladder"); `Entry` and its seven kinds
   with the renames and `origin` on entries; the block on every thing;
   the entry files under `provenance/` with `operations/provenance.py`
   their one writer, and evidence checked by the citation check; the
   guards one block, one writer and one ladder (SCHEMA_NOTES.md →
   "Provenance entries"); the registry of origin records and its one
   resolver, with `check integrity` reading it (as a read shape: "One
   shape for what a thing came from" → "As built"); an AI's applied
   proposal stamped with its call, in place of a prefix on the text
   (SCHEMA_NOTES.md → "Source-id reference pattern"). That completes this
   step, with two things moved to step 4 because each needs a kind of
   target that arrives there: evidence from a dataset is still a
   `DataLink`, beside the entries, until a dataset is a target; and the
   log of model-type choices is still its own record, until the choice of
   model type is one.
3. **The same verbs and one view** ([#145](https://github.com/Shannon-Bengtson/latris/issues/145)).
   `add`, `list`, `show`, `edit`, `close` and `remove` for every kind;
   `latris provenance`, the API route, and the block in the report beside
   each thing. Guard: one vocabulary.
   Built: the six verbs on all seven kinds, generic in
   `operations/provenance.py` and declared once as operations
   (`operations/specs/_entries.py`, #155), from which each kind's command
   and route are built, less the two a kind doesn't have (a citation
   is never closed, a sign-off never edited); `latris provenance` and
   `GET /api/provenance`, for one thing's block or the register; each
   kind's routes under its own path (`/api/provenance/assumptions`,
   `/decisions`, `/exclusions`, `/questions`, `/signoffs`, and
   `/api/challenges`, `/api/evidence`): `POST` to add, `GET` to list,
   `GET`/`PATCH`/`DELETE …/{entry}` to show, edit and remove,
   `POST …/{entry}/close`, under the command's names; the block in the
   report beside each factor and link something has been said about; all
   of them worded by `operations/provenance_view.py`. A reason is
   `--rationale` on every command. The commands that had their own names
   took the shared ones with no alias: `decision log`, `signoff record`
   and `challenge open` are `add`, and `challenge resolve --state` is
   `challenge close --outcome`. Guards: every kind has every verb with
   the shared options, and no command or new route spells the shared
   words another way (SCHEMA_NOTES.md → "Provenance entries").
   Three things are as they were, each for a reason. `evidence add` still
   takes its claim and its source as arguments, since a citation without
   them is nothing. The build spec and the older request bodies kept
   their field names (`reason`, `argument`, `question`, `scope`, `notes`)
   until step 5, which renamed them: the guard's list is empty. And the older route for each
   kind stays beside the shared ones until the app has moved to those.
   The guard "every kind of entry on every kind of target" arrives with
   step 4, where the new kinds of target have to pass it.
4. **More kinds of target** ([#146](https://github.com/Shannon-Bengtson/latris/issues/146)),
   one at a time, each passing the guard: values and ranges, scenarios
   (with ids), datasets, results, sources, the choice of model type.
   Tests arrive with MODEL_TESTING.md.
   Built so far: sources, datasets and results. Each carries the block,
   stands on the ladder and is found by the resolver; its block is shown
   where it is (`data show`, `results show`, and in the report beside
   sources, datasets, results, findings and milestones); an entry about
   a result follows the analysis to its newest run. The guard "every
   entry on every target" is written
   (`tests/operations/test_every_entry_every_target.py`), less the two
   parts that wait for step 5 (a build-spec round trip and a share link).
   It found two gaps on the way in: the integrity check called a
   citation on a finding dangling, and didn't know a source, a dataset or
   a result was there. The choice of a model type is a decision about
   the project's `model_type:<id>`; the model-choice log, its file and
   its id kind are gone. Evidence from a dataset is an evidence entry:
   `Evidence` names one of a source (`bibkey`) or a dataset
   (`dataset_id`, with the columns, the statistic and the value), in the
   one evidence log, written by the one writer; `DataLink` and its file
   are gone, `evidence add --dataset` cites one, and removing a dataset
   removes the evidence that cites it. Readers that look a source up
   read `EvidenceLog.citations`. Scenarios have IDs and are targets:
   an entry is written about one by its name, it stands on the ladder,
   its block sits with the results in the report, `latris scenario
   rename` keeps its entries and its results (a result records the IDs
   of the scenarios it ran and is judged by what they change), and
   removing one removes the evidence about it. A value's attribute is
   checked against what its model type declares (`ModelTypeSpec.values`,
   held to the names the code uses by
   `tests/schema/test_declared_values.py`): `sd:constant` is a value,
   `sd:anything` is refused. That completes this step.
5. **Imports keep what they bring** ([#147](https://github.com/Shannon-Bengtson/latris/issues/147)):
   the build spec carries the whole block, each library model states its
   own provenance, the import record, and the question raised when the
   source has changed (#114). Guard: an import changes nothing.

   Built so far. The spec and the request bodies use the shared words
   (`rationale`, `statement`); a spec that spells them the old way still
   reads, so links already in circulation open. And the spec carries the
   block: `made_in` (the model it was written from), `origin` and `by`
   for whatever states none of its own, and on each item its `origin`,
   its `checked` (`by`, `at`, and `given_in` when that model had it from
   another) and, for an entry, `by`. A build keeps them
   (`operations/_actor.carry`, `formalisms.spec_checked`): a carried
   check is stored as that person's, on that date, with `given_in` set,
   and reads "checked by R. Haddad on 2026-11-02, in Asia (library)". An
   import (`build_from_spec(checks_from=…)`: a library load, a share
   link) keeps them whoever opens it; so does a person's own build of a
   spec; an AI agent's own build drops the people it names and says how
   many checks it left, since a spec can name anyone. The guard
   (`tests/operations/test_import_changes_nothing.py`) builds every
   example model as one person, exports it and opens it in an agent's
   session under another name, then compares what each thing says of
   itself.

   The rest of what a model says of itself travels too
   (`operations/spec_carried.py`). A role, a gate, a setting, a
   description or a polarity whose origin isn't the spec's is named in the
   spec's `origins` (the file it is kept in, what it is about, which
   claim), and the build gives the same record the same origin. An entry
   closed in the original arrives closed, with its outcome, reason, person
   and date (`closed` on an assumption, a question, a challenge or a
   decision). Sign-offs travel in `signoffs`: one that still covered its
   thing when the spec was written covers the thing as built, one that
   didn't (or was withdrawn) is on record and doesn't stand. Closing and
   signing off are a person's acts, so an AI agent's own build leaves
   closed entries and sign-offs out and says how many.

   Latris looks for a changed library source by itself: running every
   test (`latris test run` with nothing named) asks about the changes
   first, once each.

   The import is recorded once (`schema/imports.py`,
   `operations/imports.py`, `provenance/imports.yaml`): what was brought
   in, by whom, when, the Latris that built it, the factors, links and
   sources that came with it, and a fingerprint of each thing as the
   source stated it. It is an origin record like the others
   (`resolve_origin_record` shows it), though no thing points at it: what
   came with an import keeps the pointer it had. A library load writes
   it in place of `provenance/library-origin.yaml`, which is still read
   for projects made before. `latris replicate changed` compares a
   library model as loaded with the one installed now, and `--ask`
   raises one open question per difference, origin `computed`, about the
   factor or link when the project still has it. Nothing else is
   changed, and a difference is asked about once. Restating where a
   thing came from or who checked it is not a difference.

   Left open. No library file states a check or a person's authorship
   yet, so a load still shows everything as proposed by an AI and
   unchecked: that is what the files can truthfully say until someone
   who checked a model against its source says so in its file. Latris
   doesn't look for changes by itself: a person or the app asks
   (`replicate changed`, `GET /api/library/changes`). Only a library
   model's source is at hand to compare; a share link's sender is not.

The Test stage (MODEL_TESTING.md → "Order of work") starts after step 2,
since a test carries the block and the ladder.

Every step changes the documents it makes wrong, in the same pull
request: the help topics (`provenance-records`, `evidence-claims`,
`challenges`, `verify-claim-against-source`, `ai-assistance`, `library`,
and a new one that explains origin and checking in one place),
CLI_REFERENCE.md, SCHEMA_NOTES.md, AI_LAYER.md, `llms.txt` and the worked
example.

## Not changed

- **The derived badges** beside the ladder (has evidence, has challenges,
  has values), which describe what is recorded and are not rungs.
- **`contested` and `contested_views`** on a value. They are a third way
  to record a dispute, beside a challenge and evidence against, and
  deserve their own look.
- **Evidence's audit axes.**
- **The `.graph-tooling` directory and the keyring name.**

## Left for later

- **A dataset's columns as attributes.** An entry is about a dataset as a
  whole; a note about one column says so in its statement. Cleaning steps
  rename and drop columns, so column-level entries wait until those steps
  can carry them.
