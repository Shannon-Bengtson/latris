---
title: Interpret Phase
summary: Turn analysis results into structured findings, claims, and report-ready prose.
place: interpret.findings
---

## What Interpret does

Interpret converts model structure, analysis results, evidence, provenance, and your recorded observations into narrative sections. These sections answer the project foundation and prepare material for reports. Observations you record in the Analyse phase feed the matching section's claims by category.

## Typical sections

- Structural summary.
- Key findings.
- Sensitivity and robustness.
- Assumptions and limitations.
- Evidence gaps.
- Evidence coverage.
- Answer to the project question.
- Implications and interventions.
- Confidence assessment.
- Open questions and next steps.

## A model of several types

When a model is several types at once (a loop map with a simulation and a network on the same model map), the reader-facing sections — the answer, implications, confidence and open questions — are **one set for the whole model**: their claims pool every type's, each labelled by where it came from ("Simulation: …", "Network: …"). The technical sections (structure, key findings, sensitivity, assumptions, evidence) stay one per type, and describe only that type's own factors and links. When a model gains a second type, any answer already written is kept as the model-wide answer (earlier versions stay in its history).

## Findings

A finding is one thing the analysis showed, in a sentence: "the reinforcing loop through Demand dominates". The key-findings section's claims are drawn from them, and the report lists them.

- **`latris finding add "<statement>"`** records one, with `--category` (structure, dynamics, sensitivity, inference, diagnostics or recommendations; structure by default), `--detail` for the reasoning, `--target` for each factor or link it is about (`"From -> To"` for a link; repeatable) and `--model-type` when the project has several.
- **`latris finding list`** lists them, newest first; filter by `--category`, `--model-type`, `--target` or `--maturity` (proposed, checked or signed off). **`latris finding show <finding>`** shows one.
- **`latris finding edit <finding>`** changes what it says (`--statement`, `--detail`, `--category`); what you leave out stays. A checked or signed-off finding goes back to proposed, since the check was of what it said before.
- **`latris finding remove <finding>`** removes it, and any other finding's pointer to it.
- **`latris finding check-stale`** checks every finding not signed off against the model now: one is stale when a factor or link it is about was removed, or a link it rests on is no longer causal.

## Workflow

1. **`latris interpret initialise`** creates the sections, with their claims, for each selected model type (a type whose structure isn't ready, such as a CLD with no loops, gets none, and the result says why). **`latris interpret sections <model-type>`** lists a type's sections and the prompt that writes each.
2. **`latris interpret refresh-claims`** draws the claims again from the project as it is now (`--section` for one); prose written against the old claims is marked out of date.
3. Write the prose: yourself, with **`latris interpret set-prose <section> "<prose>"`** (no AI key needed; stick to the section's claims), or with the AI, **`latris interpret generate-prose <section>`** for one section or **`latris interpret generate-all`** for every one.
4. Read and edit: **`latris interpret list`** and **`latris interpret show <section>`** show the sections, their claims and their prose.
5. Use the sections in Communicate.

## Earlier drafts

Every version of a section's prose is kept, whether the AI or a person wrote it. `latris interpret show <section>` lists the earlier ones; `latris interpret restore-prose <section> <version>` brings one back. A restore is saved as a new version, so nothing is lost: it keeps who wrote the words and records who restored them. Choosing which draft stands is a person's call.

## Claims worded for the reader

The sections someone deciding reads (the answer, implications, the confidence assessment, sensitivity and key findings) take each result's claims in plain words, as `latris results show <run> --reader` prints them: a probability as a count with its group and the project's word ("about 81 in 100 cases like this (81%, very likely)"), a value rounded to what its spread supports, a range as how many runs in 100 fall in it. The AI writing these sections is told to keep each number as a claim words it, to use one or two numbers a paragraph and no statistics terms. The claims these sections work out from the model itself are worded the same way: the factors most chains of cause and effect run through are named without a score, how much of the model has a source is counted ("5 of the 12 links have a source"), and a model type's own measures (a fault tree's importance, a bow-tie's barriers, a Markov model's price per unit of outcome) are said as its results say them, once. The other sections, for the modeller, keep the exact figures. A section written against the exact figures before its claims were worded this way shows as out of date: refresh its claims and write it again. A kind of result with no plain wording yet gives its exact claims to every section.

## How the claims are counted

- **Evidence coverage** counts links (the model's claims) that have at least one source; factors aren't counted.
- **Intervention points** are factors many causal paths run through. The outcome the model explains is left out once it's marked: `latris view role cld "<factor>" outcome`.
- **Feedback loops** are counted as mechanisms: two cycles that differ by one alternative step count once.

## Keep it current

If the model changes after prose is generated, refresh claims and regenerate affected sections before exporting.

The client report opens with four of these sections, in this order: the answer, the confidence assessment ("How sure we are"), sensitivity ("What would change it") and implications ("What to do"). Once any section is written, one of these four that hasn't been is shown as not written, so write all four before sending a client report. The publication report opens with the answer.
