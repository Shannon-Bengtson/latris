---
title: Data Workspace
summary: Register datasets (their bytes in the store, outside git), inspect rows and columns, and prepare data with recipes.
place: data
---

## What Data mode is for

Data mode is where you register the datasets a project starts from and look at them. A dataset is never changed in place: you prepare data with a recipe of steps (see the Recipes topic), so what was done to it is always there to read.

## Registering a dataset

`latris data add survey.csv` (or an upload in the app) puts the file's bytes in the project's data store, outside git, and commits its registration: the bytes' fingerprint (`sha256:` and their hash), their size, when they were retrieved, where they came from, the reference they are cited by when they have one, and the columns read from them. `--location` says where the file came from (a URL, an archive), and `--reference` the reference it is cited by. Nothing under `data/` holds the data itself.

Registering a changed file under a name already registered is a new version of that dataset: it gets a new fingerprint, the earlier one is kept in its history, and a person's check of it is cleared, since what was checked is no longer what is there. The same bytes again change nothing. Results computed from the earlier bytes read as out of date.

## Main tasks

- Register a CSV or TSV file.
- Preview rows and columns, and a column's statistics.
- Assign column roles and descriptions.
- Prepare the data with a recipe, and name the recipe's output wherever an analysis or a test names a dataset: `<recipe>/<output>`, for example `--dataset weekly/filled`.

## Data evidence

Data does not automatically prove a model claim. When a dataset supports a specific claim about a factor or link, cite it as you would a source: through the inspector, or with `latris evidence add <thing> <attribute> --dataset <name> --column <column> --statistic <what was measured> --value <what it came to>`. It is an evidence record like any other: it shows beside the factor or link in `latris provenance` and in the report's Evidence section under "From the project's data", and `latris evidence list`, `show` and `remove` handle it. Removing a dataset removes the evidence that cites it.

## The data store

Data lives outside git, in the data store: a folder beside the project where each object is named by the fingerprint of its content (`sha256:` followed by its hash). The same bytes are kept once, and a name can never point at changed bytes. The store is in the project's `.gitignore`, so nothing in it reaches a commit.

Each dataset's bytes are there, and a recipe's run puts each step's output there (see the Recipes topic). A project copied without its store still opens, lists its datasets and reports; whatever needs bytes that aren't here stops and names the dataset, its fingerprint and where it came from. Bytes that don't match their fingerprint are refused, never read. `latris data store status` says how many objects it holds and their total size; `latris data store verify` re-hashes every object and names each one whose bytes no longer match its fingerprint (it exits non-zero when one fails).
