# Contract and predict — design

*Status: built for every model type with a forward calculation (roadmap #17). The code is the truth for details: `schema/contract.py`,
`operations/contract.py`, `operations/predict.py`, `operations/predictors/`, `api.py`.*

## What it is for

A model that has been built and argued for in Latris should be usable somewhere else: a script, a
notebook, a scheduled job. That needs two things the workbench didn't have.

- **A contract.** The model says which of its values a caller may set (inputs) and which results it
  returns (outputs), under stable names.
- **A stateless run.** A caller gives values, gets outputs back, and nothing is written to the project.

Because a project is a git repository, a caller can **pin a version**: run the model exactly as it was
at a commit a person signed off, and know from the result which commit that was.

This is not a way to run black-box predictors. Every number a prediction returns still comes from
formulas, tables and parameters a person can source, check and challenge.

It is also not the *predictions* register (`latris prediction add`): that records a forecast a person
makes so it can be checked later. Predict runs the model.

## The contract

One file per model type, committed with the model: `views/contracts/<model_type>.yaml`.

| | Fields |
|---|---|
| Input | `name`, the factor it sets (and its `cell`, when the factor holds several parameters), `kind` (`value`: a number with `units`; `state`: one of a factor's states, observed or `set` as an intervention), optional `default`, valid range, `required`, description |
| Output | `name`, the factor (and its `cell`), `kind` (`value`, `series`, `distribution`, `choice`: one option's label), `units`, `metric` (which value of a run: final, peak…), description |

**Names are the interface.** A caller writes `flow_depth`, not a factor id or a label, and the name
stays when the factor is renamed.

**Declaring is deliberate.** `contract init` drafts a contract from the model (what it treats as given
goes in, what it is for comes out); a person then prunes it. An input is a promise to every caller, so
nothing is exposed by default beyond the draft.

**An input left out** takes the contract's default, else the model's own value. **A value outside its
valid range** is used as given and reported as a warning: an extrapolation is shown as one, never
clamped. The range is the contract's own where it states one, else the model's.

**An output's units are a promise too.** They are set when the output is declared and kept after that:
the model computes in its own units and `predict` converts the result to the contract's (a value, or
every value of a series). If the model's units stop being convertible (metres became seconds),
`contract check` says so and `predict` refuses; declaring the output again takes the model's units. A
measure of a run has the units of the measure: `peak-time` is in the clock's units, `total` in the
variable's units times time (a flow in tonne/year totals to tonne). `at:T` must lie inside the time the
model runs over; `contract output` and `contract check` both refuse one that doesn't.

**A name stands for one factor.** `contract output --name` changes the output of that name; it refuses
a name that already stands for a different factor (remove it first), so a caller is never silently
handed something else.

**The contract records the latris that wrote it** (`latris_version`, stamped on every write), and a
milestone the latris it was marked with. Neither is part of the contract's hash: a latris upgrade alone
doesn't change what a caller must send. See "Pinning a version".

The contract lives outside `views/parameters/` on purpose: editing it must not make recorded analysis
results look out of date. If a factor it names is deleted, the contract is not silently trimmed:
`contract check` reports the dangling entry.

## What each model type offers

`Formalism.predictor` names a module in `operations/predictors/` with `build(paths) -> Predictor`: the
model loaded and compiled once, listing what could be an input or an output, with a pure
`run(values, modes, outputs)`.

| Model type | Inputs | Outputs |
|---|---|---|
| Equation model | inputs and parameters (value, units) | any formula's value |
| System dynamics | constants and stocks' starting values | a variable's whole run (`series`) or a measure of it (`value` with a `metric`) |
| Bayesian network | a factor's state, observed or set | the probability of each state (`distribution`) |
| Fault tree | basic events' probabilities | the top event's, or any gate's, probability |
| Bow-tie | threats' frequencies; barriers' PFDs and status (a state) | the top event's and each consequence's frequency |
| Event tree | the initiating frequency; each heading's probability on each branch it is asked on | each end state's frequency (or probability) |
| Decision tree | payoffs; values along branches; chance probabilities (one per two-branch node; one input per recurring uncertainty) | each option's expected value; the best option (`choice`); the tree's expected value; EVPI |
| Markov | transitions, costs and utilities (per strategy where they differ); starting shares; discount rates, cycles and willingness to pay (on `model`) | per strategy: discounted and undiscounted cost and outcome, ICER, net monetary benefit, time in each state, each state's share as a `series`; the best strategy (`choice`, with a willingness to pay) |
| MCDA | criteria's weights; options' scores | each option's overall value (0–100); the top option (`choice`) |
| FCM | factors held at an activation, or started from one | each factor's activation at steady state (relative, 0–1) |

The risk types' predictors are also what their Monte Carlo samples through (`risk_uncertainty` builds
its model from the predictor), and the decision tree's and Markov model's `apply` is what their PSA
applies each draw with, so a prediction and a sampled run can't drift apart.

**The model as a whole.** What belongs to no one factor (a Markov model's discount rate, the base case's
totals, an MCDA's top option) has the target `model` (`predictors.MODEL`) and a cell; `contract input
markov model --cell markov:discount_rate`.

**A cell.** Where a factor holds several parameters (a barrier's PFD and its status; a heading's
probability on each branch), each is a candidate of its own, told apart by its `cell`: the address
uncertainty ranges use (`bow_tie:status`, `event_tree:probability:<given>`). `run` takes values by
`key(target_id, cell)`. A contract entry without a cell hashes as it did before cells existed.

**Impossible values.** A candidate marked `exact` (a probability; a frequency, which can't be negative)
refuses a value outside the model's range instead of warning about it.

**Units pint doesn't know** (GBP, QALY) are opaque: compatible only with exactly themselves, never
converted (`contract.units_compatible`, `contract.convert`).

Never: CLDs, DAGs, theory of change, ACH and argument maps, which have no forward calculation.

**What each predictor holds to:**

- With no inputs, a predictor gives the point estimate its type's own analysis gives
  (`tests/operations/test_predict_risk.py`, `test_predict_decisions.py`).
- A given value is never quietly repaired. A decision-tree chance node with more than two branches must
  still sum to 1, and is refused, naming the node, when it doesn't: rescaling would hide the caller's
  mistake. A Markov model's starting shares must sum to 1, and its number of cycles is a whole number.
- An undefined result is `None` with a warning, never ±inf: a Markov ICER when the incremental outcome is
  0; EVPI when it can't be computed.
- MCDA weights are normalised to sum to 1. A criterion with no fixed scale is scaled to the options' own
  range, so changing one option's score on it moves every option's value: a run that does so warns and
  points at `latris mcda criterion --worst --best`. It is a warning, not a `contract check` problem,
  because a problem would stop the contract running at all.
- An FCM's activations are relative: compare scenarios, don't read absolute levels. A map that doesn't
  settle returns where it stopped, with a warning.

## Predict

`predict.load(model_type=, ref=, version=, milestone=, root=)` returns a `LoadedModel`;
`LoadedModel.predict(inputs)` returns

```
outputs     {name: {value | series | distribution, units, label}}
inputs      {name: {value, units, source: given | default | model}}
warnings    [an input outside its valid range, unsaved changes, the model's own notes]
testing     {summary, counts by state, failed: tests nobody has accepted on a returned output,
             warnings: such a test, or a given input outside the range the tests exercised}
provenance  {project, model_type, ref, commit, uncommitted_changes, contract_hash,
             latris_version, written_with, review: {version, maturity, milestone}}
```

A given value is a number in the input's units, a string with units (`"250 cm"`), or
`{"value": 250, "units": "cm"}`; compatible units are converted, incompatible ones refused. An empty
`ref` means the working folder, as no `ref` does.

`model_type` is checked against the model types latris knows before anything is read, and the path
helper (`layout.contract_path`) refuses anything that isn't a plain identifier: a caller's text never
chooses a file.

`predict` never refuses a version for being unreviewed: it reports the review state and leaves the
decision to the caller. A pipeline that wants a gate passes `require="signed-off"` (or `"checked"`).
`review.maturity` is the version's rung on the ladder (`proposed`, `checked` or `signed-off`), read at
the pinned commit: a sign-off counts only if the model there is still the one that was signed
(SCHEMA_NOTES.md → "The ladder"). Up to schema v6 the values were `reviewed` and `approved`; a
caller that passed those to `require` now gets a `ValueError` naming the two accepted values.

## Pinning a version

A pipeline names three things, and each is recorded so that it can:

| What | How it is named | Where it is recorded |
|---|---|---|
| The **version** of the model (a line of work: a git branch) | `version="Wider channel"` | `.graph-tooling/lineage-node.yaml` on its branch |
| The **milestone** on it (the save someone signed off) | `milestone="Signed off"` | `milestones.yaml` on that branch |
| The **latris** it was written with | `latris==0.23.0` in the pipeline's own requirements | the milestone's `latris_version`, else the contract's |

`version` and `milestone` are the exact form (`pin` in `operations/predict.py`). A version alone is its
latest save. A milestone alone is found on whichever version has it, and refused when two versions have
one of that name: silently picking one is the mistake pinning exists to prevent. `ref` is the loose
form: a milestone's name, else anything git can name (a commit, a prefix, a branch), else a version's
name. `ref` can't be combined with the other two.

**A clone resolves the same names.** A fresh clone has only its default branch locally; the other
versions are remote-tracking branches. Versions and milestones are looked up on local branches first,
then on every remote's `main` and `lineage/*`, so `latris.load(clone, version=..., milestone=...)` works
straight after `git clone` or `latris sync clone`, with no checkout.

**Which latris.** `provenance.written_with` is the latris the pinned milestone was marked with (what was
signed off), else the one that last wrote the contract; `None` when neither recorded it (written before
0.23). `provenance.latris_version` is the one running now. When the running one is older, `predict`
adds a warning naming the version to install; it does not refuse. A version written by a much older or
newer latris may still fail to load, and the error says so. `latris contract show` prints the version,
milestone, commit and `written_with` together: what a pipeline writes down.

Everything in Latris reads a project from a folder, so a pinned run exports that commit once into a
cache folder (`~/.cache/latris/pinned/<commit>`, or `LATRIS_CACHE_DIR`) and loads from there
(`git.export_commit`: a local clone with no checkout, then a detached checkout; the source repository
is not touched). A commit never changes, so the cache is never stale.

## What changed between two versions

`contract.compare(base, head)` sorts the difference by what it means for a caller:

- **breaking**: an input or output removed or renamed, pointed at a different factor, its kind or units
  changed, an input made required, a new required input; also an output whose contract is unchanged
  but whose model no longer gives units the contract's can be converted from (found by loading the
  model at both versions);
- **compatible**: an optional input or an output added, a default or valid range changed;
- **internal**: the same contract, but the model behind it changed (anything under `substrate/`,
  `views/roles/`, `views/parameters/`), so the same inputs may give different outputs;
- **same**.

`latris contract diff` exits 1 on a breaking change, so a pipeline can refuse to upgrade.

The contract's hash covers the same things: names, the factors they stand for, kinds, units, modes,
metrics and whether an input is required. (The factor was added in 0.18.0, so a hash
recorded by an earlier latris differs from the one computed now for the same contract.)

## Surfaces

- **Python:** `latris.load(path, version=..., milestone=...)` (or `ref=...`) returns a `latris.Model`
  with `.contract`, `.written_with`, `.predict(inputs)` and `.predict_many(rows)`. This is the library's first public API; everything under
  `latris.operations` and `latris.schema` stays internal.
- **CLI:** `latris contract init | show | available | input | output | remove | check | diff` and
  `latris predict`.
- **Server:** `/api/contract*` and `POST /api/predict`.
- **Getting the project:** a project made with `latris init` is already a git repository: push it
  wherever the pipeline can clone it. One shared through the hosted service is fetched with
  `latris sync clone "<name>"` after `latris sync login` (`operations/sync.clone_named`). A CI job can't
  answer an emailed sign-in code; non-interactive credentials are not built yet.

## Not in the first cut

- **Time-series inputs** (forcing, roadmap #19). A caller who needs a series today loops over single
  values in their own code.
- **Uncertainty bands** on a prediction, from the model's stated ranges.
- **A hosted endpoint.** Pipelines clone the project and call the library. A hosted one needs API keys
  and read-only project access, neither of which exists.
- **Outputs that are analyses, not predictions:** fault-tree importance measures, the thresholds where a
  decision flips, rankings (ask for each option's value instead).
- **Changing a model's shape per call:** adding or removing MCDA options; an FCM's transfer function and
  steepness; a bow-tie barrier's effectiveness, which stays a model judgement.
- **Git tags for milestones.** A milestone is still a record in the project; `--milestone` (or `--ref`) finds it by name.
