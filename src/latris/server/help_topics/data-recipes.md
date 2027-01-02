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

## Building a recipe

Nobody has to write the YAML by hand. Start a recipe, let it read a dataset, add steps and say which results it keeps:

```bash
latris data recipe new weekly
latris data recipe add-dataset weekly rain
latris data template list                  # the starter steps Latris ships
latris data template show fill_value       # what one does, its version, and each setting: its type, default and what to give
latris data step add weekly filled --template fill_value --input table=rain --set column=rain --set value=0
latris data step add weekly shared --run steps/rain.py:share --input table=filled
latris data recipe output weekly shared
```

`--template` copies the template's file into `data/steps/`, so the project holds every line it runs and a later Latris can't change it underneath; edit the copy if it doesn't do quite what you need. `--run` wires in a function already there. `--input ARG=NAME` says what each data argument reads (a dataset's name in the recipe, or another step's), and `--set KEY=VALUE` gives a setting, read as YAML reads a value: `3` is a number, `[station, day]` a list, and a value holding `: ` goes in quotes.

`latris data step set` changes a step's inputs and settings (`--unset` takes a setting out), `data step rename` renames one and everything that reads it, and `data step remove` takes one out, refused while another step reads it. Each change is checked as `data recipe check` checks the recipe, and refused, with nothing written, while anything would be wrong with the recipe (a new recipe may name no outputs yet). Each is committed. Changing a step clears a person's check of it, and a step an AI agent adds or changes is marked AI-proposed, unchecked until a person checks it.

Most templates work on a table, their one data argument `table`. Three work on grids: `climatology` (a daily climatology by month and day over the baseline years you give; its input is `field`), `anomaly` (a field minus its climatology on the same calendar day; its inputs are `field` and `climatology`) and `area_weighted_mean` (a grid's mean over each region of a set of shapes, as a table; its inputs are `field` and `regions`). The Gridded Data topic says what each does with 29 February, how the regions' cells are weighed, and what each refuses.

A template comes with its own tests: adding a step from one writes them as tests of that step (`latris test list`), and `latris test run` runs them on your copy of the code. A grid template's tests hand the step a small NetCDF file, which is copied into your project with them (`tests/fixtures/`).

`latris data step show weekly filled` says where a step's code came from: "from template `fill_value`, version 1, unmodified", or "edited from" it, with the edit. It says how long the code is, and with `--json` gives the code itself: the text of the step's file, which is read and never run.

### Trying a step first

To see what a step does before it joins the recipe, try it as a draft:

```bash
latris data step try weekly filled --template fill_value --input table=rain --set column=rain --set value=0
latris data step try weekly filled --replace filled --set value=-1   # a new version of a step already there
latris data step keep draft_01J…        # add it to the recipe as it was tried
latris data step discard draft_01J…     # or throw it away
latris data step drafts                 # the drafts waiting
```

`data step try` runs the step on its inputs without changing the recipe, and shows what `data view` shows of a step (its output and what it changed) and whether its checks held. The steps it reads are reused when their stored results still match, and run for it otherwise. Nothing of a try is recorded or committed, and no report shows a draft: it stays on this machine until you keep it or discard it. `data step keep` adds the step exactly as it was tried and commits it. A draft is thrown away when what it was tried against changes (the recipe, the code of a step it uses, or a dataset), so what you keep is what you saw. A step an AI agent tries is marked AI-proposed, and stays so when a person keeps it.

Where Latris is hosted for you and runs your steps in a sandbox, you can try a step with code you edit in the app: the code is tried as you wrote it, and it becomes part of the project only when you keep the draft. Discarding the draft leaves the project as it was.

To change a step in the app, select it on the recipe's diagram and open its **Code** tab. **Change the code** turns the code into a field you can edit, and **Save as a draft** tries your edit: nothing is written to the project yet. The data in the centre then shows what the draft read and what it gave, with the step's current output beside it, each marked with what it changed in the input, and a line saying whether the two outputs are the same. **Keep** and **Discard** are at the top of the step's panel. Keep makes the step the draft's: the project has the new code, committed, and the step's **Record** tab says where its review now stands (a changed step is no longer a checked one). Discard throws the draft and your edit away. A draft that fails says why, with its checks, and can't be kept: change the code and save again. If the recipe, the code or the data changes while a draft waits, the draft is discarded and the app says so; **Try it again** tries the same edit on what is there now. When the file is one that other steps run too, the app names them: keeping the change changes what they run. On your own machine the app runs no step code, so the Code tab is read-only there and gives the command to use instead.

To add a step in the app, use **Add step** above the recipe's diagram. It opens the step library: Latris's templates, each with a line saying what it does and the tables it reads; type in the box to narrow the list. Choose one and fill in its form: a name for the step, what each table is read from (one of the recipe's datasets or steps), the template's settings, each with a line of help and its default already filled in, and, if you like, the key (the columns that name each row). **Try it as a draft** runs the new step without changing the recipe, and the centre shows what it read and what it gave. **Keep** adds the step to the recipe, with the template's code and its tests, committed; **Discard** leaves the recipe as it was. If the try fails or is refused (a column the table doesn't have, say), the app says why, and **Change its settings** opens the form again as you filled it in. A new step you tried and haven't kept yet is listed beside **Add step**, so you can come back to it. On your own machine the app runs no step code, so it gives the command to use instead (`latris data step add`).

You can also describe a step and have the AI write it, as a draft:

```bash
latris data step propose weekly dry_days --description "Keep the days with no rain" --input table=rain
```

The AI uses one of Latris's templates when one does the job, and otherwise writes a function in `data/steps/`. Nothing runs it: the draft is marked AI-proposed and points at the AI call that wrote it. Read its code, try it with `latris data step try <draft>` (the answer gives the command: the draft's ID alone tries that draft as it is), then keep or discard it; a draft nobody has tried can't be kept. The step you keep stays marked AI-proposed, with the AI call that wrote it. Where Latris is hosted for you and runs your steps, it is that same draft that is tried there, so the step you keep is marked the same way. If the AI's answer can't be used (code that isn't Python, wiring that doesn't fit the recipe), nothing is left behind and you're told why.

When a recipe has grown by many small steps (several hand edits one after another, say), you can replace a run of them with one step, and be sure the data comes out the same:

```bash
latris data step combine weekly fix_jan fix_feb fix_mar        # hand edits (set_cells) on one key: Latris writes the one step
latris data step combine weekly tidy dedupe --run steps/clean.py:tidy_and_dedupe
latris data step propose weekly fix_mar --combine fix_jan --combine fix_feb --combine fix_mar   # or have the AI write it
```

The steps must follow one another, each reading only the one before it; only the last may be read by other steps or be one of the recipe's results. The combined step takes the last one's name and place, so everything that read it reads the new one. Latris runs both the new step and the old ones on the same data and tells you whether the results are **identical**; if they aren't, it shows the first difference (a column, or a cell by its row's key). It is a draft like any other, and `data step keep` keeps it only when the results were identical, replacing the old steps with it. When the steps are hand edits on the same key, each edit keeps its rationale, and a later edit of the same cell wins.

A correction by hand is a step too: the `set_cells`, `add_rows` and `remove_rows` templates find a row by its key, never its position, and keep each edit's reason, so the correction survives a refreshed dataset and the report can say what was changed by hand, and why.

Where Latris is hosted for you and runs your steps, you can correct a table in the app. Select a step on the recipe's diagram, show its data, and double-click a cell of its output to type a new value (an empty field makes the cell missing; a key column can't be edited, since its value is how the edit finds the row). Your edits are gathered into one draft step that runs `set_cells` on that table, named after it (`clean_by_hand` for a step `clean`), and tried at once: the data then shows what the draft read and what it gave, with the edited cells marked, and you can go on editing there. A table whose step has no key asks first which columns identify a row. Nothing is in the project until you **Keep** the edits, which asks why they were made: the reason is kept with every edit, and the step joins the recipe, reading the step you edited, with the record every step has. **Discard the edits** throws them all away. The new step has no output of its own until the recipe is run, and the steps that read the one you edited still read it as it was: to have one read the corrected table, change its input (`latris data step set <recipe> <step> --input table=clean_by_hand`).

Hand edits can be combined in the app too, where Latris is hosted for you and runs your steps. On the recipe's diagram, shift-click (or Ctrl- or Cmd-click) each step to combine; the strip above the diagram lists them in the order they read each other, and **Combine** tries one step in their place, as a draft of the last of them. The data then shows what it read and gave, beside what the last step gives now, with a line saying whether its output is identical to theirs or, if not, the first place it differs. **Keep** is offered only when they are identical: the steps are replaced by the one, committed, each edit keeping its reason. Steps that can't be combined (they don't follow one another, say) are refused, and the app says why. For now the app combines only hand edits (`set_cells` steps); other steps are combined from the command line, as above. On your own machine the app runs no step code, so it gives the command to use instead.

## Checking a recipe

`latris data recipe check <recipe>` says whether the recipe can run, without running anything. It lists every problem at once and says what to change: an input or a setting that names no parameter of the function, a required one that is given nothing, a name that refers to no dataset or step, a step name used twice, steps that feed each other in a circle, a check whose settings or function don't fit. `latris data recipe list` shows the recipes, and `latris data recipe show <recipe>` a recipe's steps in the order they run, with what each reads.

## Running a recipe

`latris data run <recipe>` runs the steps the recipe's outputs need, each after the steps it reads. `--output NAME` runs only what one output needs. A recipe that doesn't pass the check is refused before anything runs.

A step whose result is already stored isn't run again. Before a step runs, Latris works out what would run: the data it is handed, its settings and checks, its code (its file and every file of the project it imports) and the environment (the Python version, the platform and each installed package's version). When all of it matches an earlier successful run whose output is still in the store (fetched from the project's remote first, when it isn't on this machine and the remote holds it), the step is **reused**, and `latris data run` says so. So after you change a setting, a line of a step or a helper, a package or a dataset, only the steps that change touches run again. `--fresh` runs every step.

Each step is handed its inputs as pandas tables, unless it asks for one lazily (below). They are its own copies, so a step that changes a table changes nobody else's. What it returns must be a table: a column with one type (text, numbers, dates, true or false). An index with a name becomes columns; one without is dropped. A category column of text is kept as it is; a category of numbers isn't kept by the store's file format, so the step fails and names the column: return it as plain numbers.

For each step Latris stores the output in the data store, outside git, and adds a record to `data/runs.jsonl`, which is committed: the step, the fingerprint of each input and of the output, the settings, how many rows, each column's type and statistics (missing and distinct values, smallest, largest, mean and spread), the result of each check, what Latris saw the step read, the step's code (each file, the project's commit and whether the files had uncommitted changes) and environment, the fingerprint over all of it, who ran it and how long it took. The record says what the code identity can't cover: code loaded by a name worked out while the step runs, and compiled libraries. If a step fails, the run stops there; the record holds the error, and the steps before it keep their records.

## Checks

A step can list checks: conditions held on its output every time it runs.

```yaml
  - name: shared
    run: steps/rain.py:share
    inputs: {table: filled, totals: totals}
    key: [station, day]
    checks:
      - check: rows-unchanged
        params: {against: table}
      - check: key-unique
      - check: in-range
        params: {column: share, minimum: 0, maximum: 1}
      - run: steps/rain.py:shares_add_up
```

Five come with Latris:

| Check | Holds when | Settings |
|---|---|---|
| `no-new-missing` | no column has more missing values than it had in the step's input | `against`: which input, when the step has several; `columns`: which columns (a column named here that the input didn't have is held to none missing, which is how a join that found no match is caught) |
| `rows-unchanged` | the output has as many rows as the input | `against` |
| `key-unique` | no two rows share a key | `columns`, when they aren't the step's `key` |
| `columns-present` | the output has every column named | `columns` |
| `in-range` | every value of a numeric column is within the bounds (the bounds themselves are allowed; missing values are left out) | `column`, and `minimum`, `maximum` or both |

A check of your own is a function in `data/steps/`, named under `run` as a step's is. It takes the output and returns a list of problems in words, empty when it holds; its settings are keyword-only parameters, given under `params`. It is handed a copy, so it can't change what is stored.

```python
def shares_add_up(output):
    """Each station's shares add up to one."""
    sums = output.groupby("station")["share"].sum()
    off = sums[(sums - 1).abs() > 1e-9]
    return [f"shares at {station} add up to {total}" for station, total in off.items()]
```

The record of a run has each check's result, with the problems it found. A check that fails marks that output as failed: the run stops there and says which check and why, the steps after it don't run, and nothing reads the output. The output is still stored and described in the record, so you can look at what went wrong. Change the step or the check and run again: there is no way to accept a failed check.

A check holds on every run; it doesn't show the step is right. For that, test the step against a case you know the answer to: `latris test add limiting-case --step weekly/shares --input 'table=[…]' --column share --statistic max --equals 1 --rationale "…"` hands the step a small table and holds a number of its output to the answer. "Testing a Model" → "Testing a step of a recipe" has the kinds and the options.

## What Latris saw a step read

A step reads only what it is handed: its data comes in at the top of the recipe, under `datasets:`, and reaches it as an input. While a step's function runs, Latris stops it if it opens a file to read, reaches the network (a name lookup too) or starts a process (a process pool included: where heavy work runs is the runner's choice, not the step's; dask's default threads are fine). The step fails with what it did and what to do instead, for example: "Step `anomaly` opened `extra.csv`. A step reads only what it is handed: add it under `datasets:` at the top of the recipe and pass it in as an input." The steps after it don't run, and the ones before it keep their records. There is no way to allow a read. Not stopped: the step's own code and what it imports, what libraries read for themselves (Python's own files and packages, time zones, certificates, locale), the files of its own inputs, writing files, and reading back a file the step made itself while it ran. A library that starts a process while it is imported at the top of a step's file is fine: Latris listens only once the function runs.

While a step's function runs, Latris notes each file it opens, each process it starts and each network connection it makes, apart from code being loaded and Python's own files, and the record lists them under `observed`: a file with its path from the project's folder when it is inside it, or only its file name, marked `outside`, when it isn't (so no path of your machine goes into the committed record, and two outside files with one name look the same), and whether it was opened to read or to write, a process by its program, a connection by its address. `latris data run` prints them under the step.

This is what was seen, not everything the step read. Reads made through compiled libraries (a Parquet file through pyarrow, HDF5) and reads inside a process started in a way Latris doesn't see aren't seen, so the rule above can't stop them, and the record says so. An empty list is evidence, not a guarantee. The record also has `isolated`, true only when whatever ran the recipe did so with nothing but the recipe's data present and no network; `latris data run` never sets it.

## Seeing what a step did

`latris data view <recipe> <step>` shows what a step did the last time it ran successfully. You don't need to read its code to use it. If the step has failed since, the view is of the run before the failure and says so.

It always shows the step's output: how many rows, each column's type and statistics, and a few rows to look at. If the step lists checks, it shows how each came out on that run.

If the step has a chart of its own, the view names it and says whether it was drawn for that run, failed (and why), or hasn't been drawn yet, and whether it was drawn by the chart as it is now. `latris data chart <recipe> <step> --own` shows the figure.

If the step has a `key` (the columns that identify a row, such as `id`, or `station` and `day`), it also shows what the step changed: how many rows it added and removed, how many cells it changed in each column, each column's statistics before and after, and the largest changes, each with the key of its row. A change to one cell in a million rows is at the top of that list.

Without a key, the input and the output are shown side by side, and Latris doesn't call it a change: when a table is only sorted, every row has moved and nothing has changed, and without a key the two can't be told apart. The same happens when the step reads several tables, or when the key doesn't single out one row of the input; the view says which.

The counts, the statistics and the lists of changes are worked out from every row. Only the rows shown are a sample, and they are labelled as one. `--sample` and `--listed` set how many rows and changes are shown; they never change a count.

If more than one row of the output has the same key, the view is refused and names those keys: correct the step's key, or take it out to see the tables side by side. If the dataset has changed since the step ran, the view shows the output alone and says so; run the recipe again.

A step that makes a table from a grid or from shapes shows its output the same way, but not its inputs: those aren't tables. For each one the view says what kind of data it is and the command that shows it (`latris data grid` or `latris data shapes` for a step's, `latris data show` for a dataset). A grid an earlier step handed on without computing it (a lazy grid that is neither an output nor marked keep) was never stored, and the view says so: mark that step keep (`latris data step set <recipe> <step> --keep`) and run the recipe to look at it.

`--html FILE` writes the same view as a page you can open in a browser or send to someone. `--json`, and the app, get the same numbers.

## A large table, lazily

A step that needs one year or two columns of a large table doesn't have to be handed all of it. Annotate the input as a pyarrow dataset, and the step is handed a scan over the stored table that reads only what the step selects:

```python
import pyarrow.dataset as ds


def one_year(table: ds.Dataset, *, year):
    return table.to_table(columns=["year", "site", "level"], filter=ds.field("year") == year).to_pandas()
```

Only the columns named are read, and only the parts of the file the filter can't rule out, so a filter saves most on a table stored in the order it filters by. The step still returns a pandas table. Nothing changes in the recipe file, and the record is the same either way: the input's fingerprint is the whole table's, and the output's is what it would be had the step been handed everything. A dataset can be read this way too: when you register a CSV or TSV file, Latris also keeps a copy of its table that can be read in part, and a step that asks lazily reads from that copy. A table registered from a Parquet file needs no copy: the step reads from the file you registered, as it is. Converting it to pandas is then your step's own code: by default pyarrow turns a whole-number column with gaps into decimals and a date column into Python dates, where a step handed the table whole gets whole numbers and datetimes. Where Latris is hosted for you and runs your steps in a sandbox, the copy goes with the run, so a step there reads it in part too. A dataset registered before Latris kept such copies is read whole once a run instead; register the same file again to give it one. A column of a CSV or TSV file gets its type from all of its values, whatever the file's size: one that is numbers in most rows and text in a few (codes such as `1017` and `A17`) is text, each value as the file writes it. A table with a column Latris can't give one type (true and false with some values missing, say) has no such copy.

A check that compares the output with a lazy input, such as `rows-unchanged` or `no-new-missing`, compares with the whole table, as it would had the step been handed everything. Latris counts its rows and missing values from the store a part at a time, and only when such a check asks, since that reads every row.

## Charts of a step

`latris data chart <recipe> <step> <column>...` charts what a step made. The kind follows from the columns you name: one number gives a histogram, one category a bar, a time and one or more numbers a line, and two numbers a scatter; `--kind` asks for another where it fits. `--input` draws the step's input beside its output, in grey, on the same bins, categories or axes, so you can see what the step did.

Histogram and bar counts are over every row. A line with more than 2,000 points is thinned, keeping the lowest and highest point of each stretch so peaks and dips survive, and a scatter of more than 5,000 rows is a sample that is the same each time; the chart says which. The command line prints the numbers; `--json` gives the chart as a Plotly figure, which an app draws so you can zoom, hover and download a picture. Charts need `pip install "latris[data]"`.

In the app, select a step on the recipe's diagram, switch the centre to **Data** and choose **Chart** beside **Table**. Tick the columns to chart: Latris suggests the kind for them, and **Kind** asks for another that fits. **Input**, **Output** and **What changed** choose what is drawn; What changed draws the step's input, in grey, and its output over each other on the same bins, categories or axes. A step with a chart of its own lists it first. The app remembers what you picked for each step until you close the page.

### A step's own chart

When the four charts don't show what a step did, give the step a chart of its own: a function under `data/steps/` that takes the step's output (and any of its inputs, by the input's name) and returns a Plotly figure, written by you or by an AI. Name it with `latris data step set <recipe> <step> --chart steps/charts.py:levels` (`--clear-chart` takes it off). Each `latris data run` draws it after the step, under the same rule as the step: it may read only what it is handed. The figure is kept in the data store, with a record of its own in `data/charts.jsonl`; `latris data chart <recipe> <step> --own` gives it. Keep the chart in a file of its own, not in the step's file or one the step imports: there, changing the chart would be changing the step, so Latris refuses it and says to move it (the chart's file may import the step's).

It is drawn again only when the step's output or the chart's code changed, so editing only the chart redraws it without running the step. A chart that fails (it raises, returns no figure, makes a figure over a megabyte, or opens a file) is recorded as failed, saying why, and the step's output still stands. Only a step that made a table has its own chart drawn.

A chart is a way of looking at a step, not part of the step: naming, changing or taking off a step's chart leaves your review of the step and any sign-off about it standing. Each figure's record says who drew it, where and when.

A step that made a grid has a view of its own: `latris data grid <recipe> <step>` (see the Gridded Data topic). So does one that made shapes: `latris data shapes <recipe> <step>` (see the Shapes topic).

## Fingerprints

A table's fingerprint is worked out from its column names, types and values, in row and column order. The same table has the same fingerprint whether it was read from CSV, built in memory or read back from the store, and any change gives another. So two runs can be compared: the same recipe on the same data gives the same fingerprints.

## Reviewing a step

A step is a part of your project like a factor or a dataset, named `<recipe>/<step>`. You can record a decision, an assumption, a challenge, evidence or a sign-off about it (`latris decision add "Missing rain is no rain" --target weekly/filled --rationale "…"`), and `latris provenance weekly/filled` shows everything recorded about it. The table a step gives has no name of its own: record a decision, an assumption, a question or a challenge about an output on the step that makes it. A sign-off on a step is about the step (what it does), not an acceptance of the table it gives. The AI can help here as it does for a factor or a link: it can draft a rationale for a step and propose assumptions, decisions and open questions about it, each a proposal you approve or reject. It is told what the step's page shows (its name, its function's docstring, where its code came from, what it reads, its settings and checks) and how many rows, cells and columns its newest run changed. It isn't sent the step's code or any value of your data.

Checking a step means reviewing what it does: its code, settings, docstring, checks and key. `latris mature review weekly/filled --how code` records that you read the code; `--how behaviour` records that you looked at what a run of it did (`latris data view`), and needs a successful run of the step as it is now. Only a person reviews a step.

A review covers the step as it was reviewed. Change a setting, a check, the key, the step's file or a file it imports, in Latris or in an editor, and the review no longer stands, nor does a sign-off about the step: the step reads as proposed until someone reviews it again. Installing other versions of packages doesn't undo a review; when the step's latest run used other versions than the run it was reviewed with, Latris says which, and running it again where it was reviewed settles whether that mattered. The report lists each step with how it stands, and what is recorded about it, beside the datasets.

## Binding an output to a factor

A **binding** says, once, which data measures a factor: `latris data bind "Heart health" survey/scored --column score --units points` says the factor Heart health is measured by the column `score` of the recipe output `survey/scored`. A registered dataset can be bound the same way, by its name. `latris data binding list` shows every binding, and `latris data binding remove <binding>` takes one away (name it by its ID, or by its factor).

Once a factor is bound, the analyses and tests that read that data read its column without being told: effect estimation (`latris analyse estimate`), system dynamics calibration (`latris sd calibrate`), learning a Bayesian network's tables (`latris bn learn`) and the tests against data (`latris test add held-out-fit`, `implied-independence`, `refutation`). Each says in its answer and its record which bindings it read. A column you name yourself (`--column`) still wins, and a binding says nothing about other data: bind the factor to the output you analyse.

Latris checks what it can when you bind. The output must have run, so its columns are known, and must have the column. Where the model gives the factor units, the column's units must convert to them; units that can't (kilograms for a factor in people) are refused, naming both. Units that convert but differ (tonnes for a factor in kilotonnes) are accepted, and the column is still read as it is, never converted: rescale it in a step if the analysis needs the factor's own units.

A column can measure one of the values a factor holds rather than the factor itself: `--attribute sd:constant` names it, written with its model type. The factor must hold that model type's values: a factor the project's system dynamics model doesn't hold (it has no role there and isn't one of its inputs or outputs) can't be bound for `sd:constant`, and neither can a stock, which holds `sd:initial_value`. Other model types say the same of their own values: a Bayesian network factor holds its probabilities as `bn:cpt` or as `bn:noisy_or`, never both, a factor of a fuzzy cognitive map can be held or started at a level (`fcm:clamp`, `fcm:initial`) but holds no `weight`, which is a link's, a fault tree's basic event holds `fault_tree:probability`, not a gate, and an MCDA option its scores, not a weight. The refusal says what the factor does hold, or that no model type holds it yet.

A factor has one binding. To bind it to another column or another output, bind it again: `latris data bind` on a bound factor changes its binding and says that it did. It is the same binding, with the same ID, so the decisions, assumptions, challenges and evidence recorded about it stay with it. It is no longer checked, and a sign-off that accepted it no longer stands, because both were about the column it read before: look at what is recorded about it, and accept it again if the new column deserves it. Binding a factor to what it is already bound to, in the same units, changes nothing and says so.

**Accepting an output for a factor** is a sign-off about the binding: `latris signoff add "Accepted as the measure of heart health" --role "Lead modeller" --target <binding ID>`. It covers the binding, the step that makes the output, every step upstream of it and the datasets they start from. Change any of them (a column, a setting, a line of step code, a dataset's bytes), in Latris or in an editor, and the acceptance no longer stands until someone accepts it again. Renaming a step or installing other package versions doesn't undo it. Like any part of the project, a binding can have decisions, assumptions, challenges and evidence recorded about it (`--target <binding ID>`), and `latris provenance <binding ID>` shows them. The report lists each binding with how it stands, beside the datasets.

**Tracing a factor to its data.** `latris data trace "Heart health"` follows the factor back to where its values come from: the output and column it is bound to and who accepted it, each step that leads there (the first line of its docstring, where its code came from and who wrote it, whether a person has reviewed it and how, its checks, its tests, and how its latest run was recorded), and the datasets at the top, with where each came from and its fingerprint. A dataset's own history is claimed: Latris has the word of whoever registered it, not a record. It ends with what needs a look: anything in the chain not accepted, unreviewed, untested, never run, or whose latest run failed a check. A factor with no binding rests on judgement alone, and the trace says so. The report carries the same trace for every factor once anything is bound.

In the app, a bound factor carries a small **data mark** on every canvas that draws factors: hover it to see the output and column it is bound to, and whether that is accepted (the mark is filled once it is, outlined until then). Select the factor and its inspector has a **Data** section with the same trace: who accepted the binding, the step that makes the data and the steps and datasets before it, and what needs a look. **Open in data view** shows the recipe with that step selected; Back returns to the factor. Binding and accepting are done with the commands above.

`latris check integrity` reports a binding whose column the output no longer has (an analysis of that output stops until the factor is bound again), and one whose factor or data has been removed.

## What a record does and doesn't say

A record says what ran on what and what came out. It doesn't say the step is right: read the code, look at the statistics, and test the step against a case you know the answer to. 
Running a recipe is for the command line: it runs the project's own code, so the hosted app doesn't run one. Building one is not: the commands below edit files and run nothing, so the app can build a recipe too.
