---
title: Where a Thing Came From, and Who Has Checked It
summary: The four facts every part of a model carries: how it came to be, what produced it, whether a person has checked it, and why.
place: references
---

## The same four facts, on everything

Every part of a model carries the same four facts: a factor, a link, a value, a range, a scenario, a finding, a version, and every record about them (evidence, an assumption, a decision, a question, a challenge, a sign-off).

- **Origin:** how it came to be.
- **What produced it:** the record of the AI call, the analysis run or the session it came out of, when there is one.
- **Checked:** whether a person has looked at it and confirmed it, with who and when.
- **Rationale:** why it is this and not something else.

Latris never asks you to fill one in. They are recorded as you work and shown where they are filled. `latris provenance <thing>` shows all four for one thing, with every record about it.

## Origin

| Origin | It means |
|---|---|
| Written by a person | Someone typed it, or told an agent exactly what to record. |
| Elicited | It came out of a session with people: a workshop, an interview or an elicitation. |
| AI-proposed | An AI drafted it. A person approved adding it; nobody has yet confirmed it is right. |
| From data | It was fitted to, or learned from, a dataset. |
| Computed | Latris worked it out from the model: a result, or a question Latris raises itself. A result worked out elsewhere and recorded here is Imported. |
| Imported | It came from outside Latris with no record of its own: a model read from another tool's file, or a result worked out elsewhere. |
| Mixed | More than one of the above. |

Origin is about how a thing arrived, and it doesn't change when someone checks it. An AI-proposed link that a person has checked is still AI-proposed, and now also checked.

## What produced it

When you approve an AI proposal, everything it adds points at the AI call that proposed it: which model, when, what it was asked and what it read. A value fitted to data points at the analysis run. A value from a workshop points at the session. One lookup finds any of these and shows it the same way: who, when, with what.

An AI agent working at the command line is recorded differently. What it adds is AI-proposed and names the agent, but there is no recorded call to point at, only the note on each change it saved.

`latris check integrity` warns when a pointer names the wrong kind of record for the origin, or a record that isn't in the project.

## Checked

A check is a person's: it records who and when. An AI can propose and can report what it found, but it never marks anything checked. Change a checked thing and the check is cleared, because what was checked is no longer what is there.

How a check is recorded depends on the thing: `--checked` on the command that sets a value, or `latris mature review <factor> --attribute <value>` for a value already there (`--attribute sd:constant`); `latris mature review` for a factor, link or finding; and `latris evidence check --by human` for a citation. A value's check is its own: checking a factor doesn't check the values it holds, and checking one value leaves the factor and its other values as they were.

A source, a dataset and a result are checked the same way (`latris mature review <source>`). Correcting a source's details or changing a dataset clears its check, and a result that is run again starts unchecked, since nobody has looked at the new numbers. A note about a result stays with the analysis: when it is run again the note is shown with the new result, marked as about an earlier run, and says if the numbers have changed since.

A check is the second rung of one ladder: proposed, checked, signed off. See *Provenance Records*.

## The mark, in the app

In the app, everything that has an origin carries a small square mark, wherever it is listed: a factor or link in the table, a value in Formalise.

- **The glyph is where it came from:** a person (written or elicited), a star for an AI, bars for data, an equals sign for computed, an arrow for imported. A mark with no glyph stands for several things that came from different places, such as the rows of one table.
- **The fill is how far it has been accepted:** outlined is Proposed, filled is Checked, filled with a ring is Signed off.

In Formalise's table of links, each row writes out where its value came from and how far the link has been accepted, in the Origin and Maturity columns; sort the table by Maturity, or show only the links on one rung. A link and the polarity or weight on it are reviewed as one thing, so the row has one rung: the link's. Hover over a mark to read it in words. Select a factor, a link or an observation and the inspector spells it out under **Provenance**, with the one action that moves it up: **Mark as checked** on a Proposed thing, **Sign off…** on a Checked one, which asks for your role. **Back to proposed** undoes either. In a Formalise step, click a value's own mark to turn the inspector to that value: its line is the value's, and **Mark as checked** checks that value alone, leaving the factor's rung as it was. A value stops at Checked: a sign-off is about the factor or the link.

## A model brought in from somewhere else

A model opened from a share link, or built from a spec exported from another project (`latris export spec`, then `latris build --spec`), keeps what it said of itself. A link a person wrote arrives as written by a person; one an AI proposed arrives as AI-proposed. A check arrives as it was made: by that person, on that date, and it says which model it was made in ("checked by R. Haddad on 2026-11-02, in Volunteer retention"). It is never recorded as a check by whoever opened the copy. Assumptions, decisions, questions, challenges and citations name the person who wrote them there.

Changing a thing here is an edit like any other, and clears its check as usual.

Two limits. An AI agent building a spec by itself keeps the origins and drops the names: a spec can name anyone, and only a person's build or an import brings a check with it (the build says how many it left). And a share link carries names, never email addresses.

## Rationale

The reason goes with the thing it explains. A decision and an exclusion need one; everywhere else it is optional, and an empty one is shown as empty, not filled with a stock phrase.
