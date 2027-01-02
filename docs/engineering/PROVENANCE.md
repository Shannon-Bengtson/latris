# Provenance: one rule for everything

*Agreed 2026-12-04 and built (schema version 7). The code is the truth for
details: `schema/targets.py`, `schema/common.py` (`Provenanced`, `Check`),
`schema/provenance.py` (`Entry` and its kinds), `schema/origins.py`,
`operations/provenance.py` (the one writer), `operations/maturity.py` (the
ladder), `operations/provenance_view.py` (the block). SCHEMA_NOTES.md has the
stored shape; [`MODEL_TESTING.md`](MODEL_TESTING.md) relies on this rule.
Open work is under [Open](#open).*

Latris records where each part of a model came from and what has been said
about it. This is the one rule for all of it, and the guards that keep the
rule from eroding.

## The rule

1. **Anything in a project that asserts something is a target.** A factor,
   a link, a single value, a scenario, a dataset, a step of a recipe, a test,
   a result, a finding, a source, the choice of model type, the project
   itself. Each has
   an address, and one resolver finds it.
2. **Every thing and every entry carries the same four fields**: how it
   came to be (`origin`), what produced it (`source_id`), whether a person
   has checked it (`checked`), and the reason for it (`rationale`).
   **One ladder** says how far any of them has been accepted: proposed,
   checked, signed off.
3. **The kinds of provenance entry share one shape**: evidence,
   assumption, decision, exclusion, question, challenge, sign-off, and a
   contribution to a session. Any of them can be about any target (evidence
   and a contribution about one attribute of it).
4. **Entries are about parts of the model, never about each other.**
5. **An entry is closed, not deleted**, by a person, with a reason.
6. **Latris never asks for one.** The fields exist and are shown when
   filled.
7. **Wherever a thing is shown, its provenance is shown with it**, in the
   same order and words: the report, the CLI, the API.

## Why

Before this rule, provenance was recorded well for factors and links and
unevenly for everything else, because each feature made its own reasonable
choice with no rule to follow. Entries could be about a factor, a link or the
project and nothing else; some writers stored the text a person typed instead
of resolving it, so a typo became "history about a removed element"; one
address had three names (`attribute`, `parameter_cell_id`, `cell`); an
AI-written assumption was stored as the person's, with a text prefix as the
only trace; who and why each had eight or more names; only a challenge could
be closed; acceptance was stored three ways (`verification`, `maturity`, a
sign-off) that could disagree; and four separate mechanisms found a target.
The guards below exist so the next feature can't drift the same way.

## Words

| Word | Meaning | In code |
|---|---|---|
| **Target** | Anything in the project an entry can be about | a registered `TargetKind` |
| **Provenance fields** | The four fields on every thing and every entry | `Provenanced` |
| **Provenance entry** | A note about a target | `Entry` and its kinds (`ENTRY_KINDS`) |
| **A thing's provenance** | Its provenance fields and the entries about it | `latris provenance <thing>` |

"Record" is not used as a term: it meant entries, runs and files.

## Targets

### One address

```yaml
target_id: node_01J…        # null: the project as a whole
attribute: sd:constant      # null: the thing as a whole
```

Every entry uses this pair, and nothing else does the job. A value's
attribute is written with its model type (`sd:constant`,
`fault_tree:probability`, `bn:cpt`), so the pair names exactly one value
(attributes collide across model types otherwise). Each model type declares
the values it holds (`ModelTypeSpec.values`, held to the names the code uses
by `tests/schema/test_declared_values.py`), and a name it doesn't declare is
refused with the ones it does. Shared attributes (`description`, `polarity`,
`confidence`) have no prefix. The choice of model type and a type's settings
are attributes of the project (`model_type:<id>`, `settings:<id>`), since
neither has an id of its own.

Where a kind has one attribute, an entry needn't name it. Where it has
several, an entry about the whole thing leaves it out, except evidence,
which always names the claim it supports.

### One registry

`schema/targets.py` lists every kind of target (`TARGET_KINDS`): how to find
one, what to call it for a reader, which attributes it has. **Every id kind is
placed** in it, as a target or as not one with the reason (`NOT_TARGETS`):
the entries themselves (rule 4), the records a `source_id` points at, and
plumbing. Adding a target kind is one registry entry, and the guards then
hold it to the whole rule.

### One resolver

`operations/targets.py::resolve` takes what a person types and returns the
address, or refuses. With nothing named it is the model; it finds a factor
by label, a link as `A -> B`, a source by its key, a dataset, scenario or test
by name, a step of a recipe as `<recipe>/<step>`, and anything else (a
decision threshold and a binding among them) by its id or enough of its start. Where a name is
two things it asks for the kind (`dataset:Survey`). Every writer of an entry,
maturity and the AI's element context go through it; nothing stores a target
it hasn't resolved.

### Results

A result (`AnalysisRun`) carries the provenance fields like everything else:

| A result that was… | `origin` | `source_id` |
|---|---|---|
| computed here | `computed` | none: the run is itself the activity, and records what it read (the model's fingerprint, the datasets, the seed) |
| computed elsewhere and recorded here | `imported` | none |
| carried in a share link | as it was | the sender's run |

`checked` on a result means a person has looked at the numbers and accepts
them. An external estimate is checked this way too (`latris mature review
<run>`): its payload keeps no check of its own. A run that replaces an older one starts unchecked. `rationale` is why
it was run. `computed` is not `data-derived`: a value fitted from a dataset
is `data-derived` and points at the run that fitted it; the run is
`computed`.

An entry about a result names the run it was written about. When the
analysis runs again, the entry is shown with the newest run of the same
analysis, and says so if the numbers have changed since: an entry about a
number is about that number.

### Removal

Stated once per kind and applied to every kind:

- what **describes** a removed thing goes with it (its values, its
  evidence);
- what was **argued** about it stays (assumptions, decisions, exclusions,
  questions, challenges, sign-offs), shown as about something since
  removed.

`check integrity` tells both from a target that was never anything, which is
an error, not history. `operations/provenance.py` owns the removal.

## Provenance fields

One block, on every thing and every entry:

```python
class Provenanced:                # schema/common.py
    origin: ProvenanceOrigin = "human-direct"
    source_id: str | None = None  # the record of what produced it
    checked: Check | None = None  # author, at, given_in: who checked it, when, in whose model
    rationale: str = ""
```

There is no exception, so a surface can show the same two labels ("where it
came from", "how far it has been accepted") on anything. A factor's and a
link's own text stays their description; the reason for a link, and for its
polarity, is its `rationale`.

**Who** is one field, `author`, wherever the schema records a person.
Beside it, `agent` names the AI agent that did the writing when one did: an
agent driving the command line leaves no recorded AI call for `source_id` to
point at, so without it a file could say "AI-proposed" and not by what. The
report reads "proposed by *agent*, for *person*".

### One ladder

| Rung | Means | Stored as |
|---|---|---|
| **Proposed** | Nobody has confirmed it | nothing: `checked` is empty |
| **Checked** | A person confirms it is right as recorded | `checked`: who and when |
| **Signed off** | A named person, with a role, formally accepts it | a standing sign-off about it |

- **The rung is read, never stored.** `operations/maturity.py` computes it
  from `checked` and the sign-offs, so nothing can say "approved" after its
  sign-off was withdrawn: nothing says it twice.
- **Who did it is the rest of the story, not another rung.** A check by
  someone other than the author is independent; a sign-off whose role is
  "external auditor" is external. The block shows names and roles. A rung
  per kind of person (peer, lead, client, regulator) would never be finished.
- **Only a person checks.** `checked.author` is a person. An AI's check of a
  citation is recorded on the evidence, where it says what the AI did.
- **Evidence is checked by checking the citation.** Reading the source and
  saying whether it supports the claim writes `checked`; there is no second
  step. A citation's own axes stay on evidence: they say what was read and
  found, which one field can't.
- **Changing a thing clears its check.** An edited value is a new value
  nobody has checked. A sign-off records the fingerprint of what it covered;
  when that changes, the sign-off is shown as given for an earlier
  state, and the thing is no longer signed off. What a sign-off covers is
  one rule for every kind of thing: "What a sign-off covers", below.
- **A step's check is a review of its definition** (DATA.md → "Trust";
  `operations/step_review.py`): its code, settings, docstring, checks and
  key. A step can change without Latris, since its code is a file someone
  edits, so its check (`Review`, `schema/recipes.py`) records what it
  covered: the fingerprint of the definition (`definition`), how the review
  was made (`how`: `code`, by reading it, or `behaviour`, by what a run of it
  did), and the run it was made with (`run_id`). It holds while the
  definition has that fingerprint, so a change to any part clears it,
  whoever made the change and with what; the stored check is then shown as
  no longer standing. The step's own chart is no part of the definition, nor
  of what a sign-off about the step covers: a chart is a way of looking at a
  step, and a change of it clears nothing (DATA.md → "A step's own chart").
  A different environment clears nothing: when the step's latest
  run used other versions than the run it was reviewed with, the block says
  which.
- **A sign-off covers what it is about.** One about the project is the
  project's rung; it doesn't mark each value signed off, and one about a
  value says nothing of the project.
- **An entry stops at Checked**: a sign-off is an entry, and entries are
  never about entries.
- **A single value is checked by itself.** A value a factor or a link holds
  (`sd:constant`, `bn:cpt`, an argument map's assessment of a claim) carries
  its own `origin` and `checked`, stored with the value. `mature review` and
  `mature propose` with an `attribute` set and clear that check alone
  (`maturity.mark_checked`, `propose`), and a block narrowed to the value
  gives the value's origin, check and rung, not the factor's
  (`maturity.value_standing`). The factor's check says nothing of its values,
  and a value's nothing of the factor. Every value file has one shape (an
  `entries` list whose rows carry `target_id` and `attribute`), so a value is
  found by its address with no table of model types. Where an entry's parts
  carry checks of their own (each row of a probability table, which is what
  the network's analyses read), a check of the value is written on each, and
  the value is checked only while every part is. A value is proposed or
  checked: a sign-off is about the factor or the link, and signing off one
  value is not built. A claim about the thing itself (`description`,
  `existence`) is not a value and has no check of its own, and an attribute
  that narrows a value further (`event_tree:probability:pump=fails`) is
  refused: a check covers the whole value.

### What a sign-off covers

One rule, the same in the model and in its data (the founder, 2026-12-23;
[#469](https://github.com/Shannon-Bengtson/latris/issues/469)):

- **A thing a person made** carries its own check and sign-off, which lapse
  only when that thing changes. A change anywhere else leaves them standing:
  a factor's sign-off survives a new link, a step's survives another step
  in its recipe, a dataset's survives a change to the model.
- **A thing that is computed** loses its sign-off when anything it was
  computed from changes, however the change was made.

A lapsed sign-off stays on record and is shown as given for an earlier
state; nothing is signed off again by itself. Put what it covered back
exactly and it stands again. `schema/targets.py` says which each kind is
(`TargetKind.computed`), `operations/maturity.py::Ladder.fingerprint` takes
what a sign-off about it covers, and `tests/operations/test_signoff_rule.py`
walks every registered kind: this table must name it, a made thing's check
and sign-off must stand when everything around it changes, and a computed
thing's sign-off must lapse when something it was computed from does.

| Kind | Which | A sign-off about it covers |
|---|---|---|
| the model | **computed** | Everything the model says: the map and every file under `views/` (model types, values, mappings, saved scenarios), without the provenance fields; the project's own text in `project.yaml` (its question, background, boundary, exclusions, predictions, scope, audience, the model types chosen, its decision thresholds and its probability-word scale), without the provenance fields and not its name ([#520](https://github.com/Shannon-Bengtson/latris/issues/520)); and, for each factor bound to data, its binding with everything the bound column is made from (as for a binding, below). Tests, findings, sources and data no factor is bound to are not part of it: a sign-off records how the tests stood when it was given. |
| a version | **computed** | The same, as that version has it. |
| a result | **computed** | Its record, while the result is not out of date: the model it was computed from and each input it read are what they were (`analysis_results.is_stale`). While it is out of date no sign-off about it stands, and a new one is refused (`mature approve`, `signoff add`): run the analysis again and sign off the new result. |
| a binding of data to a factor | **computed** | The binding, and everything its column is made from: the step that makes the output and every step upstream of it, each by its definition and by what it reads, and the datasets they start from by their fingerprints (`_bindings.upstream`). This is the acceptance of an output for a factor (DATA.md → "Trust"). The binding's check is of the statement a person made, and follows the binding alone. |
| a factor | **made** | What it says. A link to or from it is not part of it. |
| a link | **made** | What it says. A change to the factor at either end is not a change to the link. |
| a finding | **made** | What it says. |
| a mapping | **made** | The mapping as stored. |
| a milestone | **made** | The milestone as recorded. |
| a source | **made** | Its record in the library. |
| a dataset | **made** | Its registration and the bytes of its file: a changed value changes it. |
| a scenario | **made** | The scenario: its name and what it changes. |
| a test | **made** | The test: what it changes, what it reads and what it holds the model to. That its latest run was of an earlier model is said of the run (MODEL_TESTING.md), and lapses nothing. |
| a decision threshold | **made** | The threshold as stored: the factor, the number and which side of it is meant. |
| a step of a recipe | **made** | Its definition, as a review of it covers: its code, settings, docstring, checks and key ("One ladder", above). Its name, what it reads and the environment are not part of it. |

For a made thing, "what it says" is every stored field but the provenance
fields that say where it came from and who checked it (`origin`,
`source_id`, `checked`): checking a thing, or recording where it came from,
lapses nothing. Its `rationale` is part of what it says. A field its file
leaves out while it is unset (`OMIT_WHEN_DEFAULT` on its schema class) is
not part of what it says until it is set, so adding such a field to the
schema lapses no sign-off given before.

A check (`checked`) is a person's own look at a thing as it is recorded, so
it follows that thing alone, on a computed thing too: a result's check is of
its numbers and stays when the model moves on, though the result is then
shown as out of date and no sign-off about it stands.

**A sign-off given before a kind's cover was widened** is read against the
wider cover, so it is shown as given for an earlier state and never as
standing. Bound data joined the model's cover in #469: a sign-off about the
model or a version given before that lapses in a project that has
bindings. The project's own text and its decision thresholds joined it in
#520, so a sign-off about the model or a version given before that lapses
in every project, once. A result's sign-off
records the same fingerprint as before, and stands only while the result is
not out of date.

### One shape for what a thing came from

`source_id` points at the record of what produced a thing: an AI call
(`ai-proposed`), an analysis run (`data-derived`), a session with people
(`human-elicited`), a person's checkpoint answer or a review session
(`human-direct`), an import. `schema/origins.py` registers each kind of
record and the origins that may point at it; `operations/origins.py` has one
reader per kind and `resolve_origin_record`, which returns any of them in one
shape (`OriginRecord`: who, the agent, when, what it read, a summary), so a
surface shows "what produced this" the same way for every origin and
`check integrity` reads the registry. A new kind is a registration, not a
new case.

The shape is one records are *read* in, not a class stored records inherit:
they keep their own field names (an AI call's `model_id`, a run's
`algorithm`), because renaming them would change the AI log and every result
file with no gain a reader sees. (The shape isn't called an activity, W3C
PROV's word, because `operations/activity.py` is the list of recent
changes.)

### Taken from somewhere else

A model started from the library, opened from a share link or built from a
spec arrives with work already in it. **It keeps the provenance it has**: a
value a person wrote and checked arrives as that; one an AI proposed and
nobody checked arrives as that; its entries arrive unchanged, closed ones
closed.

- **An import changes nothing.** The build spec carries the block:
  `made_in` (the model it was written from), and on each item its `origin`,
  its `checked` (`by`, `at`, `given_in`) and, for an entry, `by`; roles,
  gates, settings, descriptions and polarities with an origin of their own
  are named in the spec's `origins` (`operations/spec_carried.py`). A build
  stores a carried check as that person's, on that date, with `given_in`
  set: "checked by R. Haddad on 2026-11-02, in Asia (library)"
  (`operations/_actor.carry`, `formalisms.spec_checked`). A citation's
  check is one of them: a person's check of a source travels in
  `check.checked` beside the verdict and quote, and is kept the same way
  once the quote is found again in the text the copy holds
  (SHARE_LINK.md → "What's built").
- **Sign-offs travel** in `signoffs`: one that still covered its thing when
  the spec was written covers the thing as built; one that didn't, or was
  withdrawn, is on record and doesn't stand.
- **An AI agent's own build** of a spec drops the people it names, closed
  entries and sign-offs, and says how many: a spec can name anyone, and
  checking, closing and signing are a person's acts. An import
  (`build_from_spec(checks_from=…)`) and a person's own build keep them.
- **The import is recorded once** (`schema/imports.py`,
  `operations/imports.py`, `provenance/imports.yaml`): what was brought in,
  by whom, when, the Latris that built it, what came with it, and a
  fingerprint of each thing as the source stated it. It is an origin record,
  though nothing points at it: what came with an import keeps the pointer it
  had, which need not resolve here.
- **When the source changes, Latris asks.** `latris replicate changed`
  compares a library model as loaded with the one installed now; `--ask`
  raises one open question per difference, origin `computed`, about the
  factor or link where the project still has it, once each. `latris test
  run` with nothing named asks first. Nothing in the project is changed;
  the person takes the correction or keeps theirs. Restating where a thing
  came from is not a difference. Only a library model's source is at hand to
  compare; a share link's sender is not.
- **What happens next follows the usual rules.** Having been imported is
  not a state of its own.

`imported` keeps one meaning: the thing came from outside Latris with no
provenance of its own (another tool's file, an estimate computed elsewhere).
`latris import` is how another tool's file comes in (`operations/formats.py`):
everything it makes is `imported`, whoever ran it, nothing arrives checked,
and the import is recorded once like the others (kind `file`, with the
file's name and its format).

## Entries

The kinds share one base (`schema/provenance.py`):

```python
class Entry(Provenanced):
    id: str
    target_id: str | None = None
    attribute: str | None = None
    statement: str                # the assumption, the decision, the question, the argument
    author: HumanActor            # the responsible person
    agent: str | None = None      # the AI agent that wrote it, when one did
    closed: Closure | None = None # outcome, rationale, author, at; absent while it stands
```

| Kind | It says | Adds to the base | Closed as |
|---|---|---|---|
| **Evidence** | A source (`bibkey`) or a dataset (`dataset_id`, with columns, statistic and value) bears on this claim | for or against, what was read, the verdict and quote | never: a wrong citation is removed |
| **Assumption** | Taken as true without being shown | | withdrawn |
| **Decision** | Chosen where something else could have been | | reversed |
| **Exclusion** | Left out on purpose | | lifted |
| **Question** | Not settled; open until answered or abandoned | what raised it, when Latris did | answered, or abandoned |
| **Challenge** | Someone disputes this | the exchange of turns | by what happened to the thing challenged, or unresolved |
| **Sign-off** | A named person accepts this | role, date, fingerprint of what it covered, the tests' state | withdrawn |
| **Contribution** | Someone said this in a session's activity ([SESSIONS.md](SESSIONS.md)) | the session, the activity, the participant, the round, the answer as a value | withdrawn, excluded, or superseded |

- **A decision and an exclusion need a `rationale`**: without one neither
  says anything. Nothing else is required.
- **Every kind lives in `provenance/`**, one file per kind, written only by
  `operations/provenance.py`.
- **One set of verbs** for every kind: `add`, `list`, `show`, `edit`,
  `close`, `remove` (`ENTRY_VERBS`), less those a kind doesn't have, each
  with its reason (`VERBS_NOT_FOR`: a citation is never closed, a sign-off
  never edited, and a contribution is recorded in its session's activity
  and never edited or removed). `close` keeps the entry with its outcome and reason;
  `remove` is for a mistake. The verbs are registered once for the CLI
  (`cli/_entry_verbs.py`) and served under each kind's own path
  (`/api/provenance/assumptions`, `/decisions`, `/exclusions`, `/questions`,
  `/signoffs`, `/api/challenges`, `/api/evidence`).
- **An AI's entry says so**: `origin: ai-proposed`, with the AI call in
  `source_id`. A person confirms one by checking it.

### Never about each other

An entry's target is a part of the model, never another entry: no evidence
for an assumption, no challenge to a decision. This keeps every thing's
provenance one level deep and readable as a list, and matches how assurance
cases define the terms: an assumption is a statement deliberately left
unsupported. If it needs a source it is a claim, and in Latris a claim with a
source is a value, a link or a finding. A decision someone disagrees with is
disputed by challenging what it is about. A closed entry says how it closed
in its own words (`closed.rationale`).

### What this folds in

- **The choice of model type** is a decision about the project's
  `model_type:<id>` (`latris project choose <type> --rationale …`); the
  report's Modelling Approach section reads them.
- **A model type's settings** carry the block.
- **A waiver of a failed test** is a decision about the test's `failure`.
- **The prediction register** is tests against outcomes (MODEL_TESTING.md),
  not an entry kind.
- **A session with people** (a workshop, an interview, an elicitation) is
  not an entry, though what is said in one is (a contribution): the session
  is a record a
  `source_id` points at.

## What a person sees

A thing's provenance is always shown in one order, leaving out what is
empty (`operations/provenance_view.py`):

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

- **Report.** The block follows each thing where it appears: a factor or link
  in the model section, a scenario with its results, a test in Model testing,
  sources, datasets, results, findings and milestones where they are listed.
  The lists of all assumptions, decisions and open questions stay as an
  index, each line naming what it is about.
- **Command line.** `latris provenance <thing>` prints the block for
  anything the resolver finds; with no target, the register of every entry.
  `data show` and `results show` include it. Entry commands take the same
  options everywhere: `--target` (with `--attribute`) and `--rationale`.
- **API.** `GET /api/provenance?target=…` returns the block as data, so an
  editor draws one panel for every kind of thing; with no target, the
  register.
- **Build spec and chat tools.** One spelling per entry (`statement`,
  `target`, `attribute`, `rationale`), so an agent writes an assumption about
  a scenario exactly as it writes one about a link.

### Never prompting

Latris does not count empty provenance, score it, or list it as a gap. No
report says "this scenario has no stated reason". Two behaviours are not
prompts, because they describe what is there: a value shown as AI-proposed or
unchecked, and a claim that says it rests on such a value.

## Guards

The drift happened one reasonable feature at a time, so the rule is held by
tests that fail when the next feature makes its own choice. Where a guard has
a gap list, it only shrinks (TESTING.md → "Ratchets").

| Guard | Fails when | Test |
|---|---|---|
| **One block** | A schema model declares a provenance field without inheriting `Provenanced`; a target's or entry's model doesn't inherit it; a retired name for who, why or what (`authored_by`, `target_attribute`, `informants`, `verification`, `maturity`…) reappears; `reason` names anything but a linked reason; a missing `rationale` is null instead of empty | `tests/schema/test_one_block.py` |
| **Every id kind placed** | An `IDKind` is neither a target kind nor listed as not one; `new_id` is given a kind that isn't registered | `tests/schema/test_targets.py` |
| **One resolver** | An entry writer stores a target it didn't resolve; maturity finds a target another way | `tests/operations/test_targets.py` |
| **Every entry on every target** | For any entry kind on any target kind: it isn't added by name, doesn't resolve, isn't in the block or beside its target in the report, isn't in the semantic diff, or isn't kept or removed with its target as the registry says | `tests/operations/test_every_entry_every_target.py` |
| **One writer** | Anything outside `operations/provenance.py` constructs an entry or writes a file in `provenance/` | `tests/operations/test_one_writer.py` |
| **One vocabulary** | A kind lacks a verb without a reason; a CLI option spells "why" another way (`--reason`, `--why`, `--because`…); a request model or build-spec block uses a word the schema doesn't | `tests/cli/test_entry_verbs.py`, `tests/server/test_one_vocabulary.py` |
| **One ladder** | A schema model stores a second ladder (`maturity`, `verification`, `status`, an approval flag); anything outside `operations/maturity.py` computes a rung; `checked.author` isn't a person; an edit leaves `checked` in place | `tests/operations/test_one_ladder.py` |
| **Every `source_id` resolves** | An origin record kind isn't registered or has no reader; an origin points at a kind its registration doesn't allow, or at no record | `tests/operations/test_origins.py` |
| **An import changes nothing** | After exporting every example model as one person and building it in an AI agent's session under another name, a thing's origin, check or responsible person differs | `tests/operations/test_import_changes_nothing.py` |
| **Integrity** | `check integrity` can't tell a removed target from one that was never anything | `tests/operations/test_targets.py` |

"Every id kind placed" and "every entry on every target" matter most: they
turn "remember to support provenance on the new thing" into a registry entry
and a failing test.

## Decisions

| Question | Decision |
|---|---|
| Stored names | Unified in the files too, in one hard break (schema version 7), with no aliases kept in the schema |
| What can be a target | Values; scenarios, datasets and tests; results and findings; sources and the choice of model type |
| Entries about entries | Never |
| Prompting | Never |
| Names | The formal words: `rationale`, `author`, `statement`; the address stays `target_id` with `attribute` |
| An agent at the command line | Named on the entry, beside the responsible person |
| Renaming a scenario | Results refer to it by id and follow a rename (`latris scenario rename`) |
| A dataset's columns | Not targets yet: the dataset as a whole first |
| A step of a recipe | A target, named `<recipe>/<step>`; its check is a review of its definition, which says how it was made and holds while the definition is unchanged ([#459](https://github.com/Shannon-Bengtson/latris/issues/459)). The AI's prompts that fill a provenance field or propose assumptions, decisions and questions take one (AI_LAYER.md → "A step of a recipe as a target"). |
| A recipe's output | Not a target: no address and no sign-off of its own. What is said about it is said about the step that makes it; accepting it is a sign-off about its binding to a factor (a target, named by its ID; SCHEMA_NOTES.md → "Bindings"), because an output is computed and a sign-off of a computed thing lapses when anything it was computed from changes, which a sign-off filed under the step alone would not ([#463](https://github.com/Shannon-Bengtson/latris/issues/463)) |
| Taken from elsewhere | Keeps its fields and entries, so its rung comes with it; the import is recorded once; a check says whose model it was made in |
| How far a thing is accepted | One ladder; who checked or signed, and in what role, says whether it was independent or external |
| The records a `source_id` points at | One read shape and one resolver |

**Not changed**: the derived badges beside the ladder (has evidence, has
challenges), which describe what is recorded and are not rungs; evidence's
audit axes; the `.graph-tooling` directory and the keyring name.

## Where the ideas come from

Written from memory; to be checked against the originals before they are
cited in help or foundations
([#172](https://github.com/Shannon-Bengtson/latris/issues/172)).

- **W3C PROV** (2013): entities, the activities that generated them and the
  agents responsible. `origin` and `source_id` are the activity, `author` the
  agent, evidence the derivation.
- **Goal Structuring Notation** (GSN Community Standard): context, an
  assumption or a justification attaches to any claim, and an assumption is
  intentionally unsubstantiated. Rules 1 and 4.
- **Toulmin** (1958): claim, grounds, warrant, qualifier, rebuttal. The
  block's order follows it.
- **ALCOA** (data-integrity principles in regulated record-keeping):
  attributable and contemporaneous come from `author`, the id's timestamp and
  the git history.
- **ISPOR-SMDM** (Eddy et al. 2012): each input and structural choice with its
  source and justification, that is, a `rationale` and evidence.

## Open

- Library models stating who wrote and checked each part, so a load shows
  more than "proposed by an AI, unchecked":
  [#114](https://github.com/Shannon-Bengtson/latris/issues/114).
- Entries about a dataset or a result carried in a build spec, and the spec
  and share-link round trip in the every-entry guard:
  [#170](https://github.com/Shannon-Bengtson/latris/issues/170).
- `contested` and `contested_views` on a value, a third way to record a
  dispute: [#173](https://github.com/Shannon-Bengtson/latris/issues/173).
- A dataset's columns as targets, once cleaning steps can carry entries:
  [#174](https://github.com/Shannon-Bengtson/latris/issues/174).
- Share links carrying finding maturity and other review state:
  [#93](https://github.com/Shannon-Bengtson/latris/issues/93).
