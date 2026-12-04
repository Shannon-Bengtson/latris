---
title: Data Workspace
category: evidence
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
