---
title: Project Context & Scope Contract
summary: What the project-level context and scope fields are for and how AI uses them.
place: frame.question
---

## Why project context matters

The project's modelling question is the headline, but on its own it is rarely enough for AI suggestions to land in the right register. Latris reads these foundation fields into every AI prompt:

- **Modelling Question** — the specific question the model exists to answer.
- **Background / Context** — the broader situation: who is this for, what decision does it inform, what is already known, what is the policy or operational setting?
- **Model Boundary** — what is in scope and out of scope.
- **Exclusions** — things deliberately not modelled, with reasons.
- **Predictions** — the behaviour you expect the model to explain (a reference mode), checked against what the AI produces.

## The number the decision turns on

Many decisions turn on a number: "stock above 30 kt at year 10", "failure below 1 in 10,000 a year", "cost under 2 million". Record it as a **decision threshold**, so a result can be read against the line that matters and not only as a value and a range:

```bash
latris threshold add "Fish stock" above 30 --units kt --time 10 --description "The council's minimum stock"
latris threshold list
```

A threshold is about one factor, says which side of the value is meant (above or below), and may name a time on the model's clock. Its units must convert to the factor's own where the model gives the factor units.

In the app, thresholds are listed in Use, under **Decision thresholds**. **Add threshold…** records one there (the factor, above or below, the value, and optionally its units, the time it is read at and what it is in your words), and **Remove** takes one away after asking: the sources cited for it go with it, and the assumptions, decisions, questions and challenges about it stay on record. A threshold isn't changed in place: remove it and add the new one. Latris's own words are shown when it refuses either. `latris threshold remove <id>` does the same from the command line.

Say where the number comes from the way you would for any value in the model, naming the threshold by the ID `latris threshold list` shows: cite a source (`latris evidence add <id> value <key>`), record an assumption (`latris assumption add "..." --target <id>`) or the decision that set it (`latris decision add "..." --rationale "..." --target <id>`). A question, a challenge and a sign-off attach the same way, and `latris mature review <id>` records that a person has checked it. `latris provenance <id>` lists everything recorded about it.

A threshold with nothing attached is accepted. It is shown for what it is: the gate into Interpret lists it as having no source or reasoning, and the report says so beside it. The report states each threshold near its top, under "What the decision turns on", with what it rests on.

Results are then read against each threshold. The model's base-case run (a simulation, a fault tree's analysis, …) says which side of the line the factor falls and by how much; an uncertainty analysis run without `--threshold` gives the share of its runs that meet each recorded threshold on one of its outputs; and the client report follows its answer with one sentence per threshold, such as "The decision turns on Fish stock above 30 kt at time 10: across the sampled runs, it holds in 86 in 100 runs (86%)." A threshold on a factor the model gives as a distribution of states (a Bayesian network) isn't stated this way. When you change a threshold or add one after running, the statements made against the old line are shown as out of date: run the analysis again.

## The words beside a probability

Wherever Latris words a probability for a reader ("very likely (84%)"), the word comes from a published scale, and a project uses one scale throughout, so a reader never meets two. It is ICD 203's unless you choose another:

```bash
latris project set probability_scale ipcc   # or: latris project update --probability-scale ipcc
```

`latris foundations` lists the scales (`probability-words-…`), each with its bands and its source: ICD 203's (the words US intelligence analysis is written in), the IPCC's (climate assessment) and counts, which gives no word, only the count and the percentage ("about 84 in 100 (84%)"). Choose the one your readers already know. Changing it changes the words, never the numbers, and nothing has to be run again; an interpretation already written with the old words shows as out of date, as it does whenever its claims change.

Without Background filled in, AI prompts produce generic suggestions ("agricultural trends") instead of mechanistic ones ("phosphorus loading from catchment runoff"). Background is the difference between a textbook answer and a project answer.

## The scope contract (optional, high-leverage)

Three further fields sharpen the *structure* the AI builds. They are optional, but when set they make repeated AI runs cover the same ground at a consistent level of detail — the single biggest lever on model quality and consistency:

- **Coverage Dimensions** — the themes or subsystems the model must span (e.g. "economic, social, environmental drivers"). The AI is told to cover every one, so runs stop drifting to different corners of the problem.
- **Granularity Level** — the intended resolution (e.g. "each node a measurable variable a manager could track" vs "a high-level strategic sketch"). Keeps the abstraction level uniform.
- **Audience** — who the model is for, so variables and mechanisms are framed appropriately.

Leave them blank and the AI uses its judgement; fill them in and the structural prompts treat them as binding.

## What to write

A few sentences is usually enough. Useful elements include:

- The setting: organisation, jurisdiction, or system being modelled.
- The decision the model is meant to inform.
- Stakeholders who will read or act on the model output.
- Constraints, prior work, or upstream context the model should respect.

You can edit Background at any time from the project inspector. Updates are auto-committed and reach all subsequent AI calls immediately.

## How AI uses context

Every prompt that proposes content the user will live with — node descriptions, edge rationales, citation suggestions, evidence-gap detection, interpretation prose — receives these foundation fields as part of its context, and the structural prompts additionally honour the scope contract (coverage dimensions, granularity, audience). You do not need to repeat them in individual prompts; they are threaded automatically.
