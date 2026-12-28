---
title: Challenges
summary: Challenge model elements and record the outcome instead of burying dissent.
place: review
---

## What challenges are for

Challenges capture counterarguments, doubts, alternative explanations, or review objections against a node, edge, or attribute.

## Raising and closing one

`latris challenge add "the argument" --target <thing> [--attribute polarity]` raises a challenge against a factor, a link, or one claim about it. `latris challenge turn <id> "reply"` adds to the exchange. `latris challenge close <id> --outcome <outcome> --rationale "..."` closes it with what was done about it:

- `retained-unchanged`: the element stands as it was.
- `retained-with-caveat`: it stands, with a caveat recorded.
- `modified`: it was changed.
- `split`: it became more than one element.
- `removed`: it was taken out.
- `unresolved`: the disagreement is recorded and left open to the reader.

A closed challenge stays on record, with who closed it and when. A challenge is listed, shown, edited and removed with the same commands as every other record (see *Provenance Records*), and `latris provenance <thing>` shows the challenges against a thing with everything else recorded about it.

## In the app

**+ Challenge** in the provenance panel raises one against the thing selected (see *Provenance Records*). Its row shows the exchange so far, with a box to add a response while it is open. **Close…** asks how it ended, from the outcomes above, and why. A closed challenge leaves the standing list and stays under **With closed**.

## Why use them

Challenges make the review process visible. A model is stronger when important links have survived explicit challenge or carry clear caveats.

## AI-assisted challenge

The AI can help draft challenges or counterarguments, but closing one is a person's call: review the result yourself before relying on it in outputs.
