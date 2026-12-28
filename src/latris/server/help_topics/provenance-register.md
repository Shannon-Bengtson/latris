---
title: The Register
summary: Every provenance record in the project in one list, filtered, searched and downloaded, on the project home.
place: references
---

## Every record in one list

The register lists every record in the project: the evidence, assumptions, decisions, exclusions, questions, challenges and sign-offs, each with what it is about. It is the list to read when you want every assumption an AI proposed, every open question, or everything said about one factor, without clicking through the model.

On the command line it is `latris provenance` with no target (`--kind question --open` narrows it); in the app it is the **Register** tab on the project home, beside **Overview**.

## What each row says

One row per record: its mark (who wrote it, and whether a person has checked it; see *Where a Thing Came From, and Who Has Checked It*), its kind, what it says, what it is about, who wrote it (an AI is named with the person it wrote for), when, and whether it stands. A record that was closed (withdrawn, answered, reversed) stays in the list, greyed, with how it ended: closing a record keeps it on file.

What it is about is a link where the app can open the thing: a factor or a link on the Build canvas, a source in References, a dataset in Data, a test in the Test stage, the model as a whole in Frame.

## Filtering

- **Kind**: one chip for each kind of record, with how many there are.
- **About**: the model as a whole, any thing of one kind (any factor, any link…), or one thing by name.
- **Model type**: records about one of the project's model types (a value written with its type, the choice of the type, a test of it).
- **Standing and closed**: both, only what stands, or only what was closed.
- **Proposed by an AI, not checked**: only the records an AI proposed that nobody has checked yet.
- **Search** finds words in what a record says and why.

**Download** saves the list as it is filtered, as a CSV file, for someone who wants it outside the app.

## Selecting a record

Select a row and the inspector shows the record as the provenance panel does, with the same actions (Edit, Close…, Remove) and **Go to it**, then everything recorded about the same thing, so the other records about it are one glance away.

## On the project home

The **Provenance** card on the overview counts what is there: the records about the model, how many factors and links are Proposed, Checked and Signed off, the open questions and open challenges, and what an AI proposed that nobody has checked. Each line's **Show** opens the register filtered to it. The **Test** card beside the stages counts the tests by outcome (see *Testing a Model*).

Neither card counts what is missing: Latris shows what has been recorded and never asks for more.
