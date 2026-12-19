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

Each step is handed its inputs as pandas tables, unless it asks for one lazily (below). They are its own copies, so a step that changes a table changes nobody else's. What it returns must be a table: a column with one type (text, numbers, dates, true or false). An index with a name becomes columns; one without is dropped. A category column of text is kept as it is; a category of numbers isn't kept by the store's file format, so the step fails and names the column: return it as plain numbers.

For each step Latris stores the output in the data store, outside git, and adds a record to `data/runs.jsonl`, which is committed: the step, the fingerprint of each input and of the output, the settings, how many rows, each column's type and statistics (missing and distinct values, smallest, largest, mean and spread), who ran it and how long it took. If a step fails, the run stops there; the record holds the error, and the steps before it keep their records.

## A large table, lazily

A step that needs one year or two columns of a large table doesn't have to be handed all of it. Annotate the input as a pyarrow dataset, and the step is handed a scan over the stored table that reads only what the step selects:

```python
import pyarrow.dataset as ds


def one_year(table: ds.Dataset, *, year):
    return table.to_table(columns=["year", "site", "level"], filter=ds.field("year") == year).to_pandas()
```

Only the columns named are read, and only the parts of the file the filter can't rule out, so a filter saves most on a table stored in the order it filters by. The step still returns a pandas table. Nothing changes in the recipe file, and the record is the same either way: the input's fingerprint is the whole table's, and the output's is what it would be had the step been handed everything. A dataset is still read from its committed file, so the saving is greatest on what a step reads from another step.

## Fingerprints

A table's fingerprint is worked out from its column names, types and values, in row and column order. The same table has the same fingerprint whether it was read from CSV, built in memory or read back from the store, and any change gives another. So two runs can be compared: the same recipe on the same data gives the same fingerprints.

## What a record does and doesn't say

A record says what ran on what and what came out. It doesn't say the step is right: read the code, look at the statistics, and test the step against a case you know the answer to. A step's fingerprint doesn't cover its code or the installed packages yet, and results are not reused from the store: every run computes every step it needs.

Running a recipe is for the command line: it runs the project's own code, so the hosted app doesn't run one. Writing a recipe by command comes later; for now it is a file written by hand or by an agent. Datasets are still read from their committed files.
