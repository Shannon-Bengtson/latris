---
title: Provenance Records
summary: Use assumptions, decisions, questions, exclusions, predictions, sessions, and sign-offs to make reasoning auditable.
place: references
---

## What provenance records capture

Provenance records explain the reasoning around the model, not just the model structure.

## Record types

- **Evidence:** a source, or a dataset in the project, cited for or against one claim (see *Evidence and Claims*).
- **Assumptions:** things treated as true for modelling purposes.
- **Decisions:** unforced choices such as scope or modelling judgement calls. Why you chose each model type is one of them (`latris project choose <type> --rationale "..."`), shown in the report's Modelling Approach.
- **Questions:** unresolved issues for later review.
- **Exclusions:** deliberate out-of-scope items.
- **Predictions:** a claim about the world to check when the outcome arrives. These are tests against outcomes: in the app they are written and resolved in the Test stage's last step (see *Testing a Model*).
- **Sessions:** workshops, interviews and expert elicitations: who took part, what was asked and what each person said (see "Sessions with People").
- **Sign-offs:** a named person signing off the model, or one part of it.
- **Challenges:** arguments against a model element or claim.

## What a record is about

A record is about the model as a whole, or about one part of it: a factor, a link, a finding, a source, a dataset, a result, a saved scenario, a test, a decision threshold, a step of a recipe (named `<recipe>/<step>`), a binding of data to a factor. Name a factor by its label, a link as `From -> To`, a source by its citation key, a dataset or a scenario by its name, a result by the ID `latris results list` shows, a test by the ID `latris test list` shows, a decision threshold by the ID `latris threshold list` shows, a step of a recipe as `<recipe>/<step>`, and a binding by the ID `latris data binding list` shows. If two things share a name, say which: `dataset:Survey`, `scenario:Programme`. Latris stores which one you meant, so the record follows it through renames, and the report says what each record is about. A target that names nothing is refused, so a typo can't leave a record about nothing.

Evidence and challenges can also name what about the part they concern: its description, that it belongs in the model (`existence`), a link's confidence, or a value it holds (`polarity`, `weight`, or written with the model type: `sd:constant`, `bn:cpt`, `fault_tree:probability`). A value the model type doesn't hold is refused, and the message lists the ones it does.

## Everything about one thing, in one place

`latris provenance <thing>` shows everything recorded about one factor, link or finding as one block, always in the same order: how it came to be and whether a person has checked it, the reason for it, what produced it, then the evidence, assumptions, decisions, exclusions, questions, challenges and sign-offs about it. What is empty is left out. `latris provenance --model` shows the same for the model as a whole, and `latris provenance` with no target lists every record in the project with what each is about (`--kind question --open` narrows it). In the app that list is the register, on the project home (see *The Register*).

The report shows the same block beside each factor and link that has something recorded about it, in the same words.

## In the app: one panel

Select a factor or a link, or select nothing for the model as a whole, and the inspector shows one provenance panel. It is the same block, in the same order: where the thing came from and how far it has been accepted (with **Mark as checked** and **Sign off…**), the reason for it, then the records about it under a heading for each kind. A kind with no records has no heading.

- **Add** a record with the row of buttons under the list, one for each kind (**+ Citation**, **+ Assumption**, **+ Decision**, **+ Exclusion**, **+ Question**, **+ Challenge**, **+ Sign-off**). The form asks for what that kind needs: a sign-off asks for your role, a citation for the source or the dataset.
- **Edit** changes what a record says or why.
- **Close…** ends a record and keeps it, with how it ended and why: a question is closed as answered or abandoned, and the reason is the answer.
- **Remove** is for a mistake. The panel asks before it removes anything.

Closed records are not deleted from view: when a thing has some, a switch above the list shows **Standing** or **With closed**. Each record carries the mark of where it came from, who it is by, and who checked it.

## The same commands for every kind of record

Evidence, assumptions, decisions, exclusions, questions, challenges and sign-offs are handled the same way. Put the kind first:

- `latris <kind> add "..."` records one. `--target` says what it is about, `--attribute` which claim about it, `--rationale` why.
- `latris <kind> list` lists them (`--target` for one thing, `--open` for those still standing).
- `latris <kind> show <id>` shows one in full.
- `latris <kind> edit <id>` changes its text, its reason or what it is about.
- `latris <kind> close <id> --rationale "..."` ends it and keeps it on record.
- `latris <kind> remove <id>` takes it off the record.

The `<id>` is the short code `list` prints. Two commands are missing on purpose: a citation is never closed (one that is wrong is removed), and a sign-off is never edited (withdraw it and sign again). `latris evidence add` names the claim and the source directly: `latris evidence add <thing> <attribute> <source>`, or `--dataset <name>` in place of the source when a dataset is the evidence.

## Who wrote it, and how it ends

Every record names the person responsible for it. When an AI agent wrote it for you, the record says that too, and the audit report reads "proposed by *agent*, for *you*". A question Latris raises itself, such as when a link's sign changes under the reason written for it, reads "raised by Latris".

A record that no longer applies is closed, not removed: it keeps what happened to it, why, who closed it and when. Each kind closes in its own way: an assumption or a sign-off is withdrawn, a decision reversed, an exclusion lifted, a question answered or abandoned, and a challenge is closed with what was done about it (see *Challenges*). A question Latris raised is answered when you deal with what raised it. Closed records stay in the audit report and are left out of the client report.

Closing a record is a person's call, and so is removing one. Remove is for a mistake, such as a record put on the wrong factor. An AI agent can remove what an AI proposed and nobody has checked; for anything else it needs you to have asked. Editing a record clears its check, because what was checked is no longer what is there.

## Checked values

Every value a model holds (a probability, a score, a range, a formula) records where it came from and whether a person has checked it (see *Where a Thing Came From, and Who Has Checked It*). Marking a value checked (`--checked` on the command that sets it) stores who checked it and when. Change the value afterwards and the check is cleared, because what was checked is no longer what is there. Only a person checks: an AI can propose a value, never mark it checked. Results flag the values that matter most and that nobody has checked.

## Proposed, checked, signed off

Factors, links, findings, sources, datasets, results, scenarios, tests, mappings, versions and milestones each stand on one ladder:

- **Proposed:** it has been added, by a person or an AI, and nobody has confirmed it.
- **Checked:** a person has looked at it and confirmed it. Latris records who and when (`latris mature review <thing>`).
- **Signed off:** a named person has signed it off in a given role (`latris mature approve <thing> --role "..."`). The sign-off is a record of its own, listed under Sign-offs.

Latris doesn't store which rung a thing is on: it works it out from the check and the sign-offs, so the two can't disagree.

A sign-off covers the thing as it was when signed. Change it afterwards (rename a factor, edit a finding, change the model under a signed-off version) and the sign-off no longer counts: the thing drops back, and the report shows the sign-off as given for an earlier state. Renaming or retyping a factor or link also clears its check. Nothing is deleted.

What counts as a change follows one rule, in the model and in its data:

- **Something you made** (a factor, a link, a finding, a source, a dataset, a scenario, a test, a decision threshold, a step of a recipe) keeps its check and its sign-off until that thing itself changes. Changing something else leaves them standing: signing off a factor is not undone by a new link, and a reviewed step is not undone by another step in its recipe.
- **Something that is computed** loses its sign-off when anything it was computed from changes. A sign-off about the whole model, or about a version, covers everything the model says, the project's own text and the data its factors are bound to: change the question, the boundary or the rest of the project's description, the model types chosen, a decision threshold or the probability-word scale, or a bound dataset, a step behind a bound output or the binding, and it lapses. Renaming the project, adding a test, a finding or a source doesn't lapse it. A sign-off about a result doesn't count while the result is out of date, that is, while the model or the data it was computed from has changed since, and Latris won't record a new one then: run the analysis again and sign off the new result. Accepting an output for a factor (a sign-off about its binding) lapses when anything the output is made from changes.

Put what a sign-off covered back exactly as it was and it counts again. `latris mature propose <thing>` takes a thing back to proposed: it clears the check and marks a standing sign-off withdrawn, with who withdrew it and when.

Only a person checks or signs off. An AI agent can record one only when you have looked at the thing yourself and asked it to.

## Best practice

Record why a choice was made, what it affects, and who was involved. This makes exports more credible and reduces the burden of reconstructing decisions later.

## Removing things keeps the history

Removing a node or link also removes what describes it — its description, confidence, polarity, citations, parameter values, roles and mappings — in the same change. Challenges, questions, sign-offs, assumptions, decisions and findings about it are kept: they are the record of what was argued and signed off.

`latris check integrity` checks that every reference between the project's files resolves: no link to a missing node, no citation of a source that isn't in the library, no two nodes with the same name, no duplicate links. The handover check includes it. It also reports a record about something that was never in the model (projects made with older versions could keep a label as text). `latris check fix` clears rows left behind by older removals or hand edits, and points those records at the factor or link they name.
