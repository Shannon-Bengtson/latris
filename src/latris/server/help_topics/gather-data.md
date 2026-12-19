---
title: Data Workspace
summary: Upload datasets, inspect rows and columns, apply data operations, and keep an audit trail.
place: data
---

## What Data mode is for

Data mode lets you register source datasets and perform lightweight wrangling while preserving the audit trail. The dataset itself can support model claims through data evidence links.

## Main tasks

- Upload CSV or TSV data.
- Preview rows and columns.
- Select columns for inspection.
- Assign column roles and descriptions.
- Apply supported data operations.
- Create dataset versions before or after major changes.
- Restore earlier dataset versions if needed.

## Data evidence

Data does not automatically prove a model claim. When a dataset supports a specific claim about a factor or link, cite it as you would a source: through the inspector, or with `latris evidence add <thing> <attribute> --dataset <name> --column <column> --statistic <what was measured> --value <what it came to>`. It is an evidence record like any other: it shows beside the factor or link in `latris provenance` and in the report's Evidence section under "From the project's data", and `latris evidence list`, `show` and `remove` handle it. Removing a dataset removes the evidence that cites it.

## Audit trail

Dataset operations are recorded as data actions. Reports can include datasets and data action history so reviewers can see what changed before the model used the data.

Operations that add a column (a ratio, a percentage change, a derived column, split text, date parts and the like) won't write over a column that already has that name: choose another target, or pass `overwrite: true` to replace it on purpose. Date parts can't be read from plain numbers; cast written dates such as `20240517` to text first. A column's statistics summarise its finite values and count how many are infinite (a ratio divided by zero), rather than showing an empty maximum or mean.

## The data store

Latris is moving data out of git. Its new home is the data store: a folder beside the project, outside git, where each object is named by the fingerprint of its content (`sha256:` followed by its hash). The same bytes are kept once, and a name can never point at changed bytes. The store is in the project's `.gitignore`, so nothing in it reaches a commit.

A recipe's run puts each step's output there (see the Recipes topic); datasets will follow. `latris data store status` says how many objects it holds and their total size; `latris data store verify` re-hashes every object and names each one whose bytes no longer match its fingerprint (it exits non-zero when one fails).
