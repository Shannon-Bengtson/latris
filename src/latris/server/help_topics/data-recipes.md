---
title: Recipes
summary: Prepare data with steps of your own code; Latris runs them, stores what each produced and records what ran on what.
place: data
---

## What a recipe is

A recipe prepares data for a model. It names the datasets it starts from, the steps it applies and the results it keeps. Each step is a plain Python function in the project: it takes tables and settings and returns a table. Latris runs the steps, keeps each one's output, and records what ran on what.

A recipe is a file in the project, `data/recipes/<name>.yaml`, committed with it. The step code lives beside it under `data/steps/`. A recipe can branch and join: one step's output can feed several others, and a step can read several.

## A step

```python
def fill(table, *, value=0.0):
    """Missing rain becomes `value`."""
    table["rain"] = table["rain"].fillna(value)
    return table
```

The function's signature says how it is wired. Its ordinary parameters (`table`) are data: a dataset, or another step's output. Its keyword-only parameters, the ones after the `*` (`value`), are settings. In the recipe, a step gives each under `inputs` and `params`:

```yaml
steps:
  - id: step_…
    name: filled
    run: steps/rain.py:fill
    inputs: {table: rain}
    params: {value: 0.0}
outputs: [filled]
```

A step has a name of its own in the recipe, so one function can serve several steps. The file needs nothing from Latris and runs without it. It can import another file beside it in `data/steps/`; don't give a file or folder there the name of a module Python already has (`json.py`, `statistics.py`), or the recipe is refused until it is renamed.

## Checking a recipe

`latris data recipe check <recipe>` says whether the recipe can run, without running anything. It lists every problem at once and says what to change: an input or a setting that names no parameter of the function, a required one that is given nothing, a name that refers to no dataset or step, a step name used twice, steps that feed each other in a circle. `latris data recipe list` shows the recipes, and `latris data recipe show <recipe>` a recipe's steps in the order they run, with what each reads.

## Running a recipe

`latris data run <recipe>` runs the steps the recipe's outputs need, each after the steps it reads. `--output NAME` runs only what one output needs. A recipe that doesn't pass the check is refused before anything runs.

Each step is handed its inputs as pandas tables. They are its own copies, so a step that changes a table changes nobody else's. What it returns must be a table: a column with one type (text, numbers, dates, true or false). An index with a name becomes columns; one without is dropped. A category column of text is kept as it is; a category of numbers isn't kept by the store's file format, so the step fails and names the column: return it as plain numbers.

For each step Latris stores the output in the data store, outside git, and adds a record to `data/runs.jsonl`, which is committed: the step, the fingerprint of each input and of the output, the settings, how many rows, each column's type and statistics (missing and distinct values, smallest, largest, mean and spread), who ran it and how long it took. If a step fails, the run stops there; the record holds the error, and the steps before it keep their records.

## Seeing what a step did

`latris data view <recipe> <step>` shows what a step did the last time it ran successfully. You don't need to read its code to use it. If the step has failed since, the view is of the run before the failure and says so.

It always shows the step's output: how many rows, each column's type and statistics, and a few rows to look at.

If the step has a `key` (the columns that identify a row, such as `id`, or `station` and `day`), it also shows what the step changed: how many rows it added and removed, how many cells it changed in each column, each column's statistics before and after, and the largest changes, each with the key of its row. A change to one cell in a million rows is at the top of that list.

Without a key, the input and the output are shown side by side, and Latris doesn't call it a change: when a table is only sorted, every row has moved and nothing has changed, and without a key the two can't be told apart. The same happens when the step reads several tables, or when the key doesn't single out one row of the input; the view says which.

The counts, the statistics and the lists of changes are worked out from every row. Only the rows shown are a sample, and they are labelled as one. `--sample` and `--listed` set how many rows and changes are shown; they never change a count.

If more than one row of the output has the same key, the view is refused and names those keys: correct the step's key, or take it out to see the tables side by side. If the dataset has changed since the step ran, the view shows the output alone and says so; run the recipe again.

`--html FILE` writes the same view as a page you can open in a browser or send to someone. `--json`, and the app, get the same numbers.

## Fingerprints

A table's fingerprint is worked out from its column names, types and values, in row and column order. The same table has the same fingerprint whether it was read from CSV, built in memory or read back from the store, and any change gives another. So two runs can be compared: the same recipe on the same data gives the same fingerprints.

## What a record does and doesn't say

A record says what ran on what and what came out. It doesn't say the step is right: read the code, look at the statistics, and test the step against a case you know the answer to. A step's fingerprint doesn't cover its code or the installed packages yet, and results are not reused from the store: every run computes every step it needs.

Running a recipe is for the command line: it runs the project's own code, so the hosted app doesn't run one. Writing a recipe by command comes later; for now it is a file written by hand or by an agent. Datasets are still read from their committed files.
