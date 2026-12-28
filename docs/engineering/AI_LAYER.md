# AI layer

How `latris` actually talks to an LLM. Design notes so the CLI, GUI,
and any future surfaces can wire into the same primitives.

## Architectural commitments

The AI contract is **not user-configurable**. It is fixed,
thoroughly tested, and updated with releases. Getting it right is
non-trivial and is treated as a first-class design artefact alongside the
schema. See the product workflow spec (held in the private product docs)
for the product-level workflow rules, gates, and canonical prompt
descriptions.

The code honours five non-negotiables:

1. **No AI-authored commits.** Git author is always the responsible human.
   Every auto-commit flows through the identity guard.
2. **Structured edit proposals, not free-form mutation.** AI returns a
   pydantic-validated proposal; `apply()` is the *only* way it becomes a commit.
3. **Closed prompt library.** A fixed set of canonical prompts (`latris ai prompts list`); no open chatbox.
4. **Never fabricate citations.** `SuggestCitations` refuses unknown bibkeys
   at the apply layer regardless of what the model returned.
5. **Rejected proposals are memory.** The interaction log preserves them,
   clearly tagged, and the context assembler replays them labelled
   `[REJECTED BY HUMAN]`.

Product rule: AI should reduce the provenance burden, not increase it.
For field-level provenance and rationale work, the intended pattern is
AI drafts the value, the user approves/edits/rejects, and approval records
the origin automatically, and the check when the person makes one. The user should rarely
feel like they are filling out a separate provenance form.

### Provenance is captured at the point of the structural edit

The structural authors (`DraftConceptualModel`, `FindNewConnections`) capture
each node/edge's provenance **in the same call that proposes it**, split by
epistemic source:

- **Endogenous** — assumptions, edge polarity + rationale, confidence: knowledge
  the model already holds while reasoning about the element. The draft/edge
  schemas carry optional `assumptions`, `polarity`/`polarity_rationale`,
  `confidence` fields; `apply()` binds each to the created element's ID (an
  assumption can now attach to an *edge*, not just a node). Polarity + rationale
  are persisted together to the CLD view store (`_persist_edge_polarity`), so
  the coherence check lints one coherent story rather than fragments authored by
  different prompts at different times. Assumptions are **rubric-gated**: added
  only where an element rests on a non-obvious premise, never one-per-element —
  filler provenance is worse than an honest gap.
- **Exogenous, already-grounded** — `source_bibkeys`: when the model names a
  supplied reference an element came from, `apply()` turns it into an
  `existence` evidence link. Bibkeys absent from the library are skipped, never
  invented (same fabrication guard as `SuggestCitations`).
- **Exogenous, needs grounding** — net-new citations stay a separate, routine,
  **batched** pass (`CrossReferenceCheck` over every entity and edge), run
  before Analyse so the coherence gate and evidence-gap scan see populated
  provenance.

An `apply()` that touches many elements groups its writes into one commit via
`operations/batch.py` (nested batches defer to the outer one).

### What an applied proposal writes says what produced it

No call site calls a proposal's `apply()` itself. All three (the CLI's
`ai call`, the server's approve route, a delegated task's apply) go through
`ai/interactions.py::apply_proposal(proposal, paths, interaction_id=,
model_id=)`, and a guard keeps it so (`tests/ai/test_applied_provenance.py`).
The call's ID is allotted before the apply, so everything the proposal adds
(factors, links, values, evidence, assumptions, questions, challenges)
carries `origin: ai-proposed`, `source_id: <that call>` and, on an entry,
the model as `agent`; the interaction is then logged under the same ID.
The responsible person is still the `author`. A prompt never marks its own
output in the text ("Surfaced by …"): the fields say it, and the report
reads them. SCHEMA_NOTES.md → "Source-id reference pattern".

### AI mutations enrich, they don't clobber

A cross-cutting rule for every mutating AI call, split by what it writes:

- **Unique-valued attributes** (one value per element: `description`,
  `confidence`, `polarity`, `weight`) — an AI apply **never overwrites an
  existing value**. The write chokepoint `upsert_entry`
  (`operations/_attribute_helpers.py`) takes `preserve_existing=True` (threaded
  through `set_attribute` / `set_view_attribute` / `batch_set_view_attributes`)
  and returns `written` / `kept` / `conflict`. AI applies pass it True; human/CLI
  writes overwrite as before. On a **conflict** (AI disagrees with the existing
  value) the value is preserved and the divergence is logged as a question on the
  element (`_record_value_conflict`) — the signal is captured, not dropped. This
  is why re-running `SuggestEdgePolarities` fills only gaps and flags
  disagreements instead of clobbering co-authored polarities.
- **Collection provenance** (many per element: assumptions, evidence, questions,
  decisions, exclusions, contested-views) — the AI stays **free to keep adding**;
  there is deliberately no dedup barrier. Enriching provenance is the goal.
- **Transition prompts** (evidence verdict demote/promote, `EdgeReclassify`,
  edge remove, `ChallengeEdge`) are exempt — changing existing state is their
  purpose.

Mutating prompts are also **context-aware**: they see the existing value they
might set, the element's neighborhood (endpoint labels/kinds/descriptions), and
its provenance (assumptions/evidence), so they propose only what is genuinely
correct or missing (see `_build_suggest_edge_polarities`,
`_build_challenge_edge`).

### The scope contract

`ProjectFoundation` carries three optional prose fields —
`coverage_dimensions`, `granularity_level`, `audience` — plus the
(previously unused, now injected) `predictions`. When set, they flow into
**every** prompt's user message through the single `_foundation_summary`
helper, and the structural authors (`DraftConceptualModel`,
`FindNewConnections`, the extract/suggest node+edge prompts) are told to
**honour** them via `_SCOPE_CONTRACT_GUIDANCE` in their system prompt: span
every declared coverage dimension, match the stated granularity, frame for the
audience. This is the highest-leverage lever on structural consistency — a
real-AI A/B showed it moves run-to-run agreement and dimension coverage (the
things prompt-wording alone could not), because it removes the underspecification
that made the model re-guess scope and resolution each run. The guidance is
defensively worded, so an empty scope contract is a no-op.

## The stack

```
litellm            → one chat-completion API across providers
instructor         → pydantic-native structured outputs + retry
keyring            → OS credential storage (Credential Manager / Keychain / Secret Service)
```

All pure-Python; wheels for every target OS; no native compilation.

## Module layout

```
src/latris/ai/
├── prompts/            # the PromptSpecs: name, input schema, template, output hint,
│                       #   response model, temperature, mode (mutating | read_only | hybrid | server_transformed)
│                       #   the spec type in _spec, input schemas in inputs, shared guidance in
│                       #   _guidance, the prompts by family, and the wiring and lookups in __init__
├── credentials.py      # env-var + keyring facade, key_in_env() context manager
├── config.py           # .graph-tooling/ai_config.yaml (committed)
├── context/            # per-prompt context builders → ContextPack: build_context and the builder
│                       #   registry in __init__, shared helpers in _shared, builders by family
│                       #   (elements, model, references, provenance, compose, configure, interpret,
│                       #   interrogation, testing)
├── proposals/          # pydantic proposal schemas + apply() dispatchers, by the same families as
│                       #   context/; the entry types and helpers they share are in _shared
├── render.py           # proposal/result rendering
├── validate_urls.py    # URL sanity-checks on AI-proposed references
├── chains.py           # fixed prompt-chain definitions (CHAIN_LIBRARY)
├── interactions.py     # JSONL log append/read/approval
├── call.py             # end-to-end orchestrator (each spec carries its response model)
├── delegated.py        # bring-your-own-agent: task packages + external-answer ingestion
└── adapters/
    ├── base.py         # ChatAdapter Protocol + ChatResult dataclass
    ├── mock_adapter.py # canned-response backend for tests and LATRIS_AI_MOCK=1
    ├── litellm_adapter.py  # real calls via instructor.from_litellm
    └── __init__.py     # get_adapter() picks mock or litellm from env
```

## Telemetry

`schema/events.py` defines the telemetry event envelope and the versioned
payload registry (mirroring ``register_prompt``); `telemetry/` is the
emitter (local `.graph-tooling/telemetry.jsonl` mirror — gitignored — plus
optional opt-in upload to the hosted service). Every terminal AI call
mirrors to an `ai.call.completed` event, and `AIInteraction` carries
`at` / `surface` / `session_id` / `latency_ms` / `rejection_reason`.
See `docs/engineering/TELEMETRY.md`.

## Prompt chains

Beyond single-shot prompts, `chains.py` defines a small set of fixed
multi-step **prompt chains** (`CHAIN_LIBRARY` — e.g. `draft-model`,
`find-connections`) and `operations/ai_chains.py` runs them one step at a
time. Each step is an ordinary call whose proposal is recorded as pending;
the person advances (`ai chain advance ID`: apply it, with their choices,
and run the next step), rejects the step with a reason (`ai chain
reject-step ID`), or aborts. A step whose target would come from what an
earlier step applied, when that applied nothing, is skipped. The chain in
progress is kept in the user's cache folder (`layout.chain_session_path`,
one folder per project), so the CLI can carry one on between commands and
the server keeps it across a restart. Chains compose existing prompts —
they add no new mutation paths.

## Credentials story (GUI-compatible)

- **Env vars are the contract.** `litellm` natively reads `ANTHROPIC_API_KEY`,
  `OPENAI_API_KEY`, etc. Our adapter never sees a key directly.
- **Keyring is the helper.** `latris ai key set anthropic` stashes it
  in the OS credential store. `ai/credentials.py::key_in_env([...])` is a
  context manager that stages keyring values into env just for the call and
  cleans up after. The GUI imports these same functions — no CLI
  duplication.
- **Precedence:** per-call override > env var > keyring > `CredentialError`.
- **What never happens:** keys in argv (use `typer.prompt(hide_input=True)`);
  keys in repo files (`ai_config.yaml` has a `*_api_key`-substring ValidationError);
  keys in logs (`ai key list` prints provider + source, never values);
  keys through a route or in JSON (`ai key set|list|unset` are commands only, with no
  operation spec: every other `ai` command is one, with a route).

## Model resolution

Precedence (first match wins):
1. `--model <name>` flag on `ai call`
2. `LATRIS_AI_MODEL` env var
3. `.graph-tooling/ai_config.yaml` → `default_model`
4. Hardcoded default (`gemini/gemini-3.8-flash`; 2.5-flash is closed to new API keys)

The provider → credential-name mapping is inferred from the model string
(`claude*` → anthropic, `gpt*` → openai, …) and is overridable via
`LATRIS_AI_PROVIDER`.

Some providers mandate fixed sampling params: Moonshot fixes temperature
per model/mode — 1.0 with thinking enabled, 0.6 with the
thinking-disabled `extra_body` Latris sends (anything else is a hard 400).
`ai/config.py::PROVIDER_TEMPERATURE_OVERRIDES` forces those per provider,
applied after per-prompt and project-config resolution.

Moonshot's thinking models also reject the explicit `tool_choice` that
instructor's default TOOLS mode sends ("tool_choice 'specified' is
incompatible with thinking enabled"). The adapter routes moonshot models
through its JSON-mode instructor client — the same client Gemini uses —
so structured output works without tool calling.


## Call flow (what `ai call challenge <edge>` does)

Every surface runs a prompt through one operation, `ai.call.run`
(`operations/specs/ai.py` → `operations/ai_calls.py`): `latris ai call run
PROMPT -i name=value`, its per-prompt shortcuts (`ai call challenge`, `ai
call draft`, …) and `POST /api/ai/call` alike. A prompt that only answers is
recorded as read (`approved`). A prompt that proposes a change records the
proposal as **pending**, and nothing changes until a person decides, by the
interaction's ID, from any surface:

```
latris ai interactions show ID                   # review it
latris ai apply ID [--select N] [--item N …]     # a framing; some items (default: every item)
latris ai reject ID --rationale wrong-scope      # rejections are how the prompts get better
```

`--apply` (`--yes`, or `"apply": true` on the route) applies at once: the
first framing, every item. Nothing asks interactively. A proposal that
writes its items one by one and leaves out one Latris refuses says so
(`ProposeTests`, below): `ai apply` answers with `skipped`, each with its
`statement` and `why` (empty for every other proposal), and a call applied
at once says the same at the end of its `rendered` text. The person's decision
is mirrored as an `ai.call.completed` telemetry event (with the rejection's
reason).

A bibliography search (`ExpandBibliography`, `FindFoundationalReferences`:
mode `server_transformed`) gets a search plan from the model; Latris runs
the search and records the references found on the interaction
(`AIInteraction.built_proposal`), so applying it later, after a restart or
from another surface, applies what the person was shown.

```
require_project()
→ check inputs against the prompt's input schema
      # in run_call, for every caller: a bad input is a ValueError
      # (422 on the server, exit 2 in the CLI); "_" keys are context hints
→ load ai_config.yaml
→ resolve_model()
→ build_context("ChallengeThisConnection", inputs, paths)
      # foundation + target + neighbours + existing challenges + past
      # interactions (tagged approved/rejected)
→ with key_in_env([provider]):
      adapter.chat(model, system, user, response_model=ChallengeProposal)
→ render the proposal for the human
→ without --apply: record_interaction(adoption="pending", response_full=proposal)
      later, `ai apply ID` → ai_calls.apply_pending: re-read the proposal, the
            person's choices onto it → apply_proposal(proposal, paths,
            interaction_id, model_id)
            # → ChallengeProposal.apply → open_challenge → auto-commit;
            #   the challenge points at this call
            → set_adoption(adoption="approved")
      or `ai reject ID` → set_adoption(adoption="rejected", rejection_reason)
            (no substrate mutation)
→ with --apply: apply_proposal at once, then
      record_interaction(interaction_id, adoption="approved", tokens, cost)
```

The orchestrator never commits directly. Every mutation path goes through an
existing `operations/*` function that already owns the auto-commit contract.

## Delegated calls (bring your own agent)

An external terminal agent (Claude Code, Kimi, …) can answer any of the
closed prompts **without an API key**. Two operations wrap the same
pipeline (`ai.task.emit`, `ai.task.apply`; routes `POST /api/ai/task/emit`
and `/api/ai/task/apply`, which take the package and the answer as JSON):

```
latris ai task emit ExplainThisElement --inputs '{"target_id": "…"}' \
    --output task.json          # self-contained task package (also printed)
# …the agent answers task.json with JSON matching response_schema…
latris ai task apply --task task.json --from response.json [--actor NAME] [--yes]
```

- **emit** (`delegated.build_task_package`) assembles
  `{task_version, prompt_name, title, intent, scope, inputs, system, user,
  response_schema, instructions}` — prompt metadata, the assembled context,
  and the prompt's pydantic response schema. It reads the project but writes
  nothing: no adapter call, no interaction log, no credentials, and
  `LATRIS_AI_MOCK` is irrelevant.
- **apply** (`delegated.finalize_delegated`) reads `prompt_name`/`inputs`
  back from the task file (single source of truth), validates the agent's
  answer with the same pydantic guarantee instructor provides
  (`response_model.model_validate_json`), then runs `call._finalize_call` —
  the exact render → record → apply-or-wait → interaction-log pipeline that
  adapter responses use. An answer is recorded as read; a proposal waits,
  pending, for `ai apply ID` or `ai reject ID` unless `--yes`.
- **Attribution:** the interaction's `model_id` is `external-agent` (or
  `external-agent:<name>` with `--actor`); `approved_by` remains the human
  who ran the apply. `token_usage` is `{}` and `cost_usd` is `None` — both
  already tolerated by the `AIInteraction` schema, so no schema change was
  needed.
- **Failures:** a schema-invalid answer is recorded as an
  `adoption="failed"` interaction (`error_class` set, raw excerpt run through
  `redact_secrets`) and the command exits 1 (502 on the route). No auto-repair — the agent
  fixes its answer and resubmits.

Refactor seam: the post-parse half of `call.run_call` (render → branches →
log/approval) is extracted into `call._finalize_call` so both the adapter
path and the delegated path share one implementation. The adapter phase
(credentials, model resolution, `adapter.chat`) stays in `run_call` only.

## Agents driving the CLI

An AI agent (Claude Code, Codex, a chat with a shell) can run `latris`
directly. The commit is still the configured git identity — the
responsible person; there are no AI-authored commits — so without help
an agent's approval would look exactly like the person's.
`cli/_agent.py` recognises the agent from its shell (`LATRIS_AGENT`,
then the `AI_AGENT` convention, then Claude Code's `CLAUDECODE=1`) and,
for that invocation:

- sets `LATRIS_DEFAULT_ORIGIN=ai-proposed` unless already set, so what it
  creates is AI-proposed;
- defaults `--by` / `--verified-by` to `ai`;
- requires `--confirmed-by-person` for acts that record a person's
  judgement (`mature review|approve`, `signoff add`,
  `mapping approve`, `challenge close`, `--by human`). The flag is the
  agent stating that the person reviewed the item and asked for it to be
  recorded — the normal path for people who build in a chat;
- adds `Recorded-by-agent: <name>` (with "on the person's instruction"
  for confirmed acts) to every commit via `operations/commit.py`, and
  marks the agent's own commits `Provenance: ai-proposed`.

Only the CLI does this; the server and `operations/` are unaffected.

**What it does not do.** It catches the honest default — an agent
following its docs or a casual "just approve these" — not deliberate
impersonation: anything that can run a shell can unset the variables or
edit the YAML. An approval that only the person could have made needs an
identity check the agent can't pass: approving in the app while signed in
(recorded by the sync service against the account), or commits signed
with a key that needs the person present. That is the attestation work
in the schema review backlog, not something a local CLI can provide.

## Checkpoints: asking the person

An agent that knows the sources but not the person's situation builds
confidently and asks nothing. `operations/checkpoints.py` gives it six
places to stop, one per phase — **framing** (decision, reader, expected
answer, and whether there is a number the decision turns on: asked while
the project has no decision threshold, and recorded as one with `latris
threshold add`), **structure** (once the map is connected: what's missing, which
factors the person can change, the least-supported link), **values**
(once values are set: the estimates a recorded sensitivity result ranks
highest that nobody has checked, and, while the model has no test, what
it must do if it is right), **surprise** (a result next to the
person's expectation), **testing** (once the model has tests: each failure
nobody has accepted, and the tests an AI wrote that nobody has confirmed;
it opens again for a failure or a proposed test the person hasn't seen) and
**audience** (the reader, before the report is written). Questions are built from the model — named factors, links and
values — because an agent skips generic questions it thinks it can guess.

- **Never a refusal.** An open checkpoint is advice. The agent closes it
  with the person's words (`checkpoint record`), an explicit skip with a
  reason (`checkpoint skip`), or `checkpoint pace just-build`. Reads never
  write.
- **AI-built models only.** None opens when most factors are a person's.
  The CLI prints the open one after `build` and `gate communicate` only when
  an agent is driving (`cli/_agent.py`); the hosted chat connector returns
  it with every write.
- **Recorded, not approved.** `provenance/person-input.yaml`
  (`schema/person_input.py`) keeps the questions, the answers as relayed,
  the relaying agent and the responsible person. It is not a sign-off and
  adds nothing to the handover check; the report's "What the person
  reviewed" section shows each checkpoint answered, skipped or never asked.
- **Staleness.** An answered structure review records the factors it
  covered and reopens once the AI has added half as many again (and ≥3).

## Proposal layer

Three proposal kinds for the first cut:

- **`ExplanationResult`** (read-only): `ExplainThisElement` returns prose;
  logged, never applied. No approval gate because there's nothing to
  approve — the log entry IS the deliverable.
- **`ChallengeProposal`** → `open_challenge(...)` + optional `add_turn(...)`.
  Carries an advisory `recommended_state`; the human picks the actual state
  via `latris challenge close` later.
- **`CitationsProposal`** → `add_reference(...)` for any `new_references`
  (existing bibkeys skipped), then `add_evidence(...)` for each
  `evidence_links` entry. **Hard safety rail:** refuses to apply any
  `evidence_links` whose bibkey is neither in the library nor in
  `new_references`. Tested (`tests/ai/test_call_flow.py::test_suggest_citations_refuses_fabricated_bibkey`).

## Context assembler

Each prompt has a bespoke builder in the `context/` package (one module per family of prompts; the
helpers they share are in `context/_shared.py`). Goal: **relevant context,
not all context**. A big project's full state would blow the context window
and waste tokens.

| Prompt | What the builder injects |
|---|---|
| `ExplainThisElement` | foundation; target entity + neighbours (inbound/outbound edges); attributes on target; past interactions (approved/rejected tagged); assumptions + exclusions. |
| `ChallengeThisConnection` | foundation; target edge + endpoints; current attributes; existing challenges on same target (state annotated); past interactions; assumptions + exclusions. |
| `SuggestCitations` | foundation; target + attribute; **full reference library** (so AI can cite existing refs); existing evidence on this (target, attribute); scope exclusions. |

Every builder tags each past interaction with `[APPROVED BY HUMAN]`,
`[REJECTED BY HUMAN]`, or `[PENDING]` so rejected proposals appear as memory
but never as fact.

## Testing — mock spine

`LATRIS_AI_MOCK=1` swaps the adapter for `MockAdapter`. Tests pre-register
canned `ChatResult`s via `MockAdapter.shared().register_default(...)`.
No network, no keys, deterministic.

CI runs with mock mode enabled and the full suite stays green across
Win/Mac/Linux × py3.11/3.12/3.14.

## Trying a real call

```
latris ai key set anthropic
# prompts for key on stdin — never in argv

latris ai config show
latris ai config set default_model gemini/gemini-3.8-flash

latris ai call explain Price
latris ai call challenge <edge-id> --attribute polarity
latris ai call suggest-citations Price description
latris ai interactions list     # see the log + token usage
```

Every approved call produces one or more auto-commits (authored by you,
provenance `ai-proposed`), plus two audit-log commits for the interaction
record and its approval.

## What's been built since M10

Every built-in prompt is wired with a response model and callable
end-to-end, organised into categories:

**Core prompts (original M8–M15 + GUI):**

| Prompt | Milestone | Scope | Intent |
|--------|-----------|-------|--------|
| `DraftConceptualModel` | M12 | model | action (multi-framing picker) |
| `AttackThisModel` | M12 | model | insight (read-only) |
| `ScopeCheck` | M12 | model | insight (read-only) |
| `FindNewConnections` | M12 | model | action (selective approval) |
| `FindCounterPathway` | — | model | hybrid (critique + proposal) |
| `RunElicitationInterview` | M14 | model | workflow (multi-turn) |
| `GeneratePack` | M15 | model | insight |
| `ProjectToFormalView` | GUI | model | insight |
| `SteelmanOpposingView` | GUI | element | action |
| `SyntheticPeerReview` | GUI | model | insight |
| `IdentifyResearchGaps` | GUI | model | insight |
| `ExplainThisElement` | M10 | element | insight (read-only) |
| `ChallengeThisConnection` | M10 | element | action |
| `SuggestCitations` | M10 | element | action |

**Reference prompts** (3): `ExpandBibliography` (action),
`CrossReferenceCheck` (insight), `SummarizeReference` (insight).

**Provenance-assist prompts** (4): `GenerateAssumptions`,
`SuggestDecisions`, `SuggestExclusions`, `RaiseQuestions` — suggest
provenance log entries from the current model state. `GenerateAssumptions`,
`SuggestDecisions` and `RaiseQuestions` take a factor, a link or a step of
a recipe as their `target_id` (below, "A step of a recipe as a target").

**Compose prompts** (4): `ExtractVariablesFromEvidence`,
`ExtractCausalClaims` — extract candidates from reference abstracts.
`SuggestVariables`, `SuggestConnections` — AI-synthesised suggestions
for the compose staging area.

**Interpret prompts** (10): `InterpretStructuralSummary`,
`InterpretKeyFindings`, `InterpretSensitivity`,
`InterpretAssumptions`, `InterpretEvidenceGaps`,
`InterpretEvidenceCoverage`, `InterpretAnswer`,
`InterpretImplications`, `InterpretConfidence`,
`InterpretOpenQuestions` — generate audience-targeted prose for each
interpretation section type. The sections someone deciding reads (the
answer, the confidence assessment, sensitivity, implications and key
findings: `InterpretSectionSpec.reader_form`) are given each recorded
result's reader's form as their claims (`ResultKind.reader_claims`, where
the kind has one), and their prompt is told to write from the claims as
worded: every number kept exactly as a claim gives it, at most one or two
numbers a paragraph, no statistics terms, a probability as a count with
its group named (`READER_FORM_NOTE` in `ai/context/interpret.py`). The
wording itself is never the prompt's: it is `operations/reader.py`'s
(REPORT-SURFACE.md → "The reader's form").

**Configure prompt** (1): `SuggestEdgePolarities` — propose CLD/FCM
edge polarities or weights from evidence and model context.

**Interrogation / verification prompts** (Phase 3/4): `EdgeReclassify`
(action — propose a better edge kind), `ChallengeEdge` (action — open a
challenge against a connection), `EvidenceDemote` (action — flag
over-stated evidence for demotion), `VerifyClaimAgainstSource` (insight
— check a claim against its cited source), `CompletenessGate` (insight —
assess whether the model is complete enough to advance).

**Model-choice prompt** (1): `RecommendApproach` — recommend a modelling
formalism/approach as an auditable decision (Formalise phase).

**Provenance-fill prompt** (1): `FillProvenanceField` — draft a single
provenance-log field for user approval. Its `target_kind` is `project`,
`entity`, `edge` or `step` (a step of a recipe, `target_id` its ID).

**A step of a recipe as a target.** A step is a provenance target
(PROVENANCE.md → "Targets"), so `FillProvenanceField`,
`GenerateAssumptions`, `SuggestDecisions` and `RaiseQuestions` can be
pointed at one, by its ID or as `<recipe>/<step>`; what they propose
carries the step's ID as its `target_id`. The prompt is given what a
reader of the step knows (`ai/context/steps.py`), read through what shows
it to a person:

- from `data step show`: its name, the function it runs, where its code
  came from (a template unmodified, edited from one, or the project's
  own), who or what wrote it and whether a person has checked it, what
  each data argument reads, its settings, its key, its checks, and
  whether the recipe keeps its result;
- its function's whole docstring, read from the file's text;
- from the step's view (`data view`), when it has a run that can be
  shown: the output's row count and its columns with their types, and
  the counts of what the run changed (rows before and after, matched,
  added and removed; cells changed, per column; columns added, removed
  or retyped). A step with no key is not compared: the counts of what it
  read stand beside its output's. A step with no run to show says so.

The three proposing prompts also replay what was proposed about the step
before, tagged approved, rejected or pending.

No value of the data goes into the prompt (no row, cell or column
statistic), and neither does the step's code; the prompt says so and
tells the model to go only by what it was shown. Building the prompt
reads files, run records and stored tables: no step is imported or run,
so these prompts have routes like any other. Writing or changing a
step's code is `ProposeStep` alone.

**Reference prompt** (1): `FindFoundationalReferences` — propose
foundational citations for the model's subject area.

**Evidence-gap prompt** (1): `ScanEvidenceGaps` — scan the model for
attributes lacking adequate evidence coverage.

**Data prompt** (1): `ProposeStep` — write one step of a data recipe from
a description, as a draft step (below, "Writing a data step").

**Test prompt** (1): `ProposeTests` — propose tests of one model type, for a
person to confirm (below, "Proposing tests").

**Prompts from plugins.** A server plugin (`latris.server_plugins`) can
bring its own prompts with `latris.ai.registry.register_prompt` (spec,
response model, context builder, optional renderer, mode). A registered
prompt goes through the same call path as a built-in one: provider and
credentials, `LATRIS_AI_MOCK`, the `ai/interactions.jsonl` record (prompt
name and inputs, not the template) and the human-attributed commit. It
can't replace a built-in prompt. `registry.project_context(paths)` gives a
plugin's context builder the same project block the built-in prompts open
with. The Latris app's Story feature registers its prompts this way.

**Note:** `ScopeCheck` checks both the modelling question *and* the
model boundary. The context builder feeds both into the prompt.

**GUI integration:** The built-in prompts about the model are accessible through the AI panel
in the inspector (`ProposeStep` is asked by `data step propose`, below). Mutation prompts use the two-step preview/approve
workflow (`AIProposalOverlay`). Read-only prompts display results in
`AIResultDisplay`. An `AIActivityLog` in the bottom third of the right
sidebar shows full interaction history with timestamps, costs, and
approval status.

## Writing a data step

`latris data step propose <recipe> <name> --description TEXT [--input
ARG=NAME…]` (and `POST /api/data/drafts`) asks the configured model to
write one step of a recipe, the same way for every client
(`operations/step_proposals.py`). The prompt is the built-in `ProposeStep`,
read-only: its answer (`ProposedStep`) is never applied as a proposal. The
operation checks it and makes it a draft step (docs/engineering/DATA.md →
"A draft step"):

- **What the model sees**: the project block, the step contract (data inputs
  as ordinary parameters, settings keyword-only, one table returned, nothing
  read that it isn't handed, a docstring a person can read), every template
  Latris ships with its summary and settings, what the recipe can read (its
  datasets with their columns and types; its steps with their columns from
  their newest successful run) and the inputs the person fixed. It is asked
  to prefer a template.
- **What it answers**: a template's name and settings (`KEY=VALUE`, as
  `--set` takes them), or a function's name and its whole file; the inputs as
  `ARG=NAME`; a key; a rationale.
- **What Latris does with it**: a template's file is copied in as
  `data step add --template` copies it; code is parsed (never imported or
  run) and must define the function, and goes to `data/steps/<name>.py`
  (`<name>_2.py` and on when that is taken: a proposal never writes over a
  file). The step is held to the recipe check, as every change is, and kept
  as a draft whose step is `ai-proposed` with `source_id` the call's
  interaction. The draft has no run: `data step try <draft>` runs it in place,
  so the same draft gets the run and its step stays `ai-proposed` with the
  call's `source_id`; `data step keep` then keeps a step that says which call
  wrote it, committed with `Provenance: ai-proposed`. `keep` refuses a draft
  nobody has tried, saying how to try it. Discarding
  the draft takes out a file the proposal wrote unless it has been edited
  since.
- **An answer that can't be used** (neither a template nor code, a template
  Latris doesn't ship, a file that isn't Python or lacks the function,
  wiring the recipe check refuses, an input the person fixed changed) leaves
  no draft and no file, and the error says why. The call stays in
  `ai/interactions.jsonl`, marked `rejected` with that reason.

- **Combining steps** (`--combine <step>`, repeatable, in order): the step
  replaces those consecutive steps of the recipe (DATA.md → "Combining
  steps"). The prompt and its inputs are the same; the `description` the
  model is given (and the call records) is the person's words, if any,
  followed by each step's function, wiring, settings and code, asking for
  one step that makes exactly the table the last of them makes. The step
  takes the last one's name, an answer that reads anything the first step
  doesn't is refused, and `data step combine … --run` tries it and says
  whether its output is identical.

The command runs no project code, so it has a route, unlike `data step try`.

## Proposing tests

`latris ai call run ProposeTests [-i model_type=<type>] [-i focus=TEXT]`
(and `POST /api/ai/call`) asks the configured model for tests of one model
type: the project's first when none is named. It is how a person working
without an agent gets what an agent driving the command line gives with
`latris test add` (MODEL_TESTING.md → "Decisions": an AI may propose tests,
a person confirms them).

- **What the model sees** (`ai/context/testing.py`): the project block; the
  model type; the factors and links; where the type computes outputs from
  inputs, what a test can read (each output with its states and units) and
  what it can change (each input with its states, units, the value it is set
  to and its valid range); the assumptions; the kinds of test that type can
  have, each with the options it needs and takes and what each option holds
  (what `latris test kinds` gives); the tests already written, by kind and
  statement; and earlier calls of the prompt, tagged approved, rejected or
  pending. A kind that needs something the project doesn't have (a dataset,
  a reference to cite, a second model type) is left out, and the references
  and datasets there are listed by key and name.
- **What it never sees**: a result. No output's value, no analysis, no run
  of a test and not where a test stands, because an expectation set after
  seeing the result proves little
  (`test_the_context_never_shows_a_result`). The prompt says so and tells
  the model not to guess what the model gives.
- **What it answers** (`TestsProposal`): the model type, and a list of tests
  in the fields `test add` takes. A proposed test is `test add`'s own input
  schema (`ProposedTest` subclasses it), so a new option there is one a
  proposal can give; the schema the model is shown leaves out the options
  of a step's test and the model type.
- **What applying it does** (`ai apply ID`, `--item N` for some of them):
  each test goes through the `test add` operation, and so through
  `model_tests.add_test`, one commit each. Under `apply_proposal` that
  records it as `origin: ai-proposed`, `source_id` the call and `agent` the
  model, and never as checked: `test list` shows it `confirmed: never` until
  a person runs `latris test confirm`. Nothing is run.
- **A test Latris refuses** (a kind the model type can't have, a factor or
  state that isn't there, an option its kind doesn't take, no rationale, a
  source that isn't in the reference library, a test of a step, a model type
  the project doesn't use) is skipped, not written, and the rest are
  written. `ai apply` lists it under `skipped` with why (a `skipped:` line
  each on the command line); `ai call run ProposeTests --apply` says it at
  the end of what it prints (`rendered`), under "Skipped, not written:".

With `LATRIS_AI_MOCK=1` the placeholder answer names no factor of the
project, so applying it writes nothing and reports its one test as skipped.

## What's NOT yet built

Tracked as issues: caching and cost budgets [#58](https://github.com/Shannon-Bengtson/latris/issues/58).

The boundary prompts once planned here are one prompt, `ScopeCheck` ("Scope &
boundary check"): it flags elements outside the boundary, says where the
boundary is too vague or contradicts a recorded exclusion, and proposes a
boundary from the modelling question when there is none. Drafting the
project's boundary field is `FillProvenanceField`.

- Prompt caching (Anthropic `cache_control`) — cost optimisation for long
  system prompts; wire when a real user hits the bill.
- Streaming — not useful for structured outputs.
- Cost budgets / rate limits.
