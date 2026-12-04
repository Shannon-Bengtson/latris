---
title: Provenance Records
category: provenance
summary: Use assumptions, decisions, questions, exclusions, predictions, sessions, and sign-offs to make reasoning auditable.
place: evidence
---

## What provenance records capture

Provenance records explain the reasoning around the model, not just the model structure.

## Record types

- **Evidence:** a source cited for or against one claim (see *Evidence and Claims*).
- **Assumptions:** things treated as true for modelling purposes.
- **Decisions:** unforced choices such as scope or modelling judgement calls.
- **Questions:** unresolved issues for later review.
- **Exclusions:** deliberate out-of-scope items.
- **Predictions:** expected observations if the model is right.
- **Sessions:** workshops, interviews, or elicitation activities.
- **Sign-offs:** a named person signing off the model, or one part of it.
- **Challenges:** arguments against a model element or claim.

## What a record is about

A record is about the model as a whole, or about one part of it: a factor, a link, a finding. Name the part by its label, or a link as `From -> To`; Latris stores which one you meant, so the record follows it through renames, and the report says what each record is about. A target that names nothing is refused, so a typo can't leave a record about nothing.

Evidence and challenges can also name what about the part they concern: its description, that it belongs in the model (`existence`), a link's confidence, or a value it holds (`polarity`, `weight`).

## Who wrote it, and how it ends

Every record names the person responsible for it. When an AI agent wrote it for you, the record says that too, and the audit report reads "proposed by *agent*, for *you*". A question Latris raises itself, such as when a link's sign changes under the reason written for it, reads "raised by Latris".

A record that no longer applies is closed, not deleted: it keeps what happened to it, why, who closed it and when. A challenge is resolved, a sign-off is withdrawn, and a question Latris raised is answered when you deal with what raised it. Closed records stay in the audit report and are left out of the client report.

## Checked values

Every value a model holds (a probability, a score, a range, a formula) records where it came from and whether a person has checked it (see *Where a Thing Came From, and Who Has Checked It*). Marking a value checked (`--verified` on the command that sets it) stores who checked it and when. Change the value afterwards and the check is cleared, because what was checked is no longer what is there. Only a person checks: an AI can propose a value, never mark it checked. Results flag the values that matter most and that nobody has checked.

## Proposed, checked, signed off

Factors, links, findings, mappings, versions and milestones each stand on one ladder:

- **Proposed:** it has been added, by a person or an AI, and nobody has confirmed it.
- **Checked:** a person has looked at it and confirmed it. Latris records who and when (`latris mature review <thing>`).
- **Signed off:** a named person has signed it off in a given role (`latris mature approve <thing> --role "..."`). The sign-off is a record of its own, listed under Sign-offs.

Latris doesn't store which rung a thing is on: it works it out from the check and the sign-offs, so the two can't disagree.

A sign-off covers the thing as it was when signed. Change it afterwards (rename a factor, edit a finding, change the model under a signed-off version) and the sign-off no longer counts: the thing drops back, and the report shows the sign-off as given for an earlier state. Renaming or retyping a factor or link also clears its check. Nothing is deleted. `latris mature propose <thing>` takes a thing back to proposed: it clears the check and marks a standing sign-off withdrawn, with who withdrew it and when.

Only a person checks or signs off. An AI agent can record one only when you have looked at the thing yourself and asked it to.

## Best practice

Record why a choice was made, what it affects, and who was involved. This makes exports more credible and reduces the burden of reconstructing decisions later.

## Removing things keeps the history

Removing a node or link also removes what describes it — its description, confidence, polarity, citations, parameter values, roles and mappings — in the same change. Challenges, questions, sign-offs, assumptions, decisions and findings about it are kept: they are the record of what was argued and signed off.

`latris check integrity` checks that every reference between the project's files resolves: no link to a missing node, no citation of a source that isn't in the library, no two nodes with the same name, no duplicate links. The handover check includes it. It also reports a record about something that was never in the model (projects made with older versions could keep a label as text). `latris check integrity --fix` clears rows left behind by older removals or hand edits, and points those records at the factor or link they name.
