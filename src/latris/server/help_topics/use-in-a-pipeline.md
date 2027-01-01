---
title: Using a Model Elsewhere (Contract and Predict)
summary: Declare a model's inputs and outputs, then run it from a script on a version you pin.
place: use
---

## What this is for

A model you have built and argued for can be used outside Latris: in a script, a notebook, a scheduled job. Two things make that safe.

- A **contract** says which of the model's values a caller may set (its inputs) and which results it returns (its outputs), under names that don't change when a factor is renamed.
- **Predict** runs the model on the values a caller gives and returns the outputs. Nothing is recorded in the project.

Every model type that computes something from inputs can have a contract: equation models, system dynamics, Bayesian networks, fuzzy cognitive maps, fault trees, bow-ties, event trees, decision trees, Markov models and MCDA. Theories of change, argument maps, analyses of competing hypotheses and loop maps don't compute anything, so they have none.

## Declaring the contract

`latris contract init equation_model` drafts one from the model: what the model treats as given goes in, what it is for comes out. Then prune it. Every input is a promise to whoever calls the model, so expose only what a caller should set.

- `latris contract available <model type>` lists everything the model could expose.
- `latris contract input <model type> <factor> --name depth --min 0.2 --max 3` adds or changes an input: its name, units, default and valid range. For a Bayesian network an input is a factor's state, observed (`--mode observe`, the default) or made so (`--mode set`).
- Some factors hold several things a caller could set: a bow-tie barrier has a failure probability and a status, and an event-tree heading has a probability on each branch. Each one is named by its **cell** (listed by `contract available`): `latris contract input bow_tie "Gas detection" --cell bow_tie:status`. What belongs to the whole model rather than one factor, such as a Markov model's discount rate, is named `model`: `latris contract input markov model --cell markov:discount_rate`.
- `latris contract output <model type> <factor>` adds an output. A system dynamics variable can be returned as its whole run (`--kind series`) or as one value of it (`--metric final`, `peak`, `mean`…).
- `latris contract show` prints the contract; `latris contract check` says whether it still fits the model.
- An output keeps the units the contract promised: if the model's own units change later, `predict` converts the result to the contract's units, and `contract check` says so when they can no longer be converted. An input or output name can stand for only one factor.

## Running it

`latris predict --set depth=2.5` runs the model once. An input you leave out takes its default, or the model's own value. The result gives:

- the **outputs**, with units. A *choice* output (a decision tree's best option, an MCDA's top option) is the option's name;
- the **inputs** it used, and where each came from;
- **warnings**: a value outside its valid range is used as given, and the result is flagged as an extrapolation. A value the model can't take at all, such as a probability above 1, is refused;
- **provenance**: the commit that produced it, the contract's hash, the review state of that version, and the latris it was written with.

This is different from an analysis. An analysis (a simulation, a query, an evaluation) is recorded for the report. A prediction is a call: make as many as you like.

## Getting the project

A pipeline runs the model from a copy of the project on its own machine.

- A project **shared from the app**: whoever runs the pipeline is added to the project, signs in once with `latris sync login --email you@example.com`, and fetches it with `latris sync clone "Project name"` (`latris sync projects` lists what the account can open). `latris sync pull` brings it up to date later.
- A project **made with `latris init`** is already a git repository: push it wherever the pipeline can clone it from.

Either way the copy has every published version and milestone.

## Pinning a version

A pipeline names exactly what it runs, in three parts:

- the **version** of the model (a line of work in Versions and history), by its name;
- the **milestone** on it: the save someone signed off;
- the **latris** that version was written with, which is the one to install.

`latris predict --version "Wider channel" --milestone "Signed off"` runs the model exactly as it was at that milestone, whatever has changed since. A version alone means its latest save. A milestone alone works when only one version has a milestone of that name. `--ref` is the loose form: a milestone's name, a version's name or a commit.

`latris contract show --version "Wider channel" --milestone "Signed off"` prints what to write down: the version, the milestone, the commit, and "written with latris 0.23.0". Put that latris version in the pipeline's requirements (`latris==0.23.0`). If the pipeline runs an older latris than the model was signed off with, every result carries a warning saying which to install. A model written before latris recorded this shows "(not recorded)".

Predict never refuses an unreviewed version: it reports the review state. A pipeline that wants a gate adds `--require signed-off` (or `--require checked`). A sign-off counts only while the model is still the one that was signed.

From Python:

```
import latris
model = latris.load("path/to/project", version="Wider channel", milestone="Signed off")
model.written_with            # "0.23.0": the latris to install
result = model.predict({"depth": 2.5}, require="signed-off")
```

## Moving to a newer version

`latris contract diff "Signed off"` compares that milestone's contract with the latest:

- **Breaking**: an input or output was removed or renamed, now stands for a different factor, its units changed, or an input became required. A caller written against the old version may fail.
- **Compatible**: something optional was added, or a default or range changed. The caller still works.
- **Internal only**: the contract is the same but the model behind it changed, so the same inputs may give different outputs.

## In the app

**Use** (the last area in the header's top row) shows the contract for one model type: the row under the areas lists the project's selected model types, and choosing one there shows its contract (with none selected, the row sends you to Frame, in Model, to choose). When the model isn't ready to share, a line under that row says what is missing and links to the stage in Model that puts it right; nothing is refused because of it. **Draft the contract** fills it from the model; the tables set each input's default and valid range and add or remove inputs and outputs. **Explore live** gives each number input a slider and each state a choice: move one and the model runs again, showing every output beside where it started (a run over time as the new curve over the starting one, dashed). A slider spans the input's valid range; with no range set it spans 0 to twice the default and says so, and the box beside it takes an exact value, outside the range too (the warning calls it an extrapolation). **Back to the start** returns every input to its default. **Try it** runs the model on values you type and shows the outputs, any warnings and the commit they came from. Neither records anything. The pane on the right gives the Python and command-line code for a pipeline. For a shared project it starts with the commands that get the project: install latris, sign in, and clone. Choose a milestone there to pin the code to it, by version and milestone, and to see whether the model as it is now would break a caller written against that milestone.

## Practical caution

Units the unit library doesn't know (a currency such as GBP, or QALY) are kept exactly as written: a value in them is never converted, and a value in different units is refused.

A contract doesn't make a model right for a use it wasn't built for. State valid ranges honestly: they are how a caller learns that it has left the ground the evidence covers. Time-series inputs aren't supported yet; a caller who needs one loops over single values.
