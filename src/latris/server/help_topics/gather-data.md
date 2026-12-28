---
title: Data Workspace
summary: Register datasets, tables, grids and shapes (their bytes in the store, outside git), inspect rows and columns, and prepare data with recipes.
place: data
---

## What Data mode is for

Data mode is where you register the datasets a project starts from and look at them. A dataset is never changed in place: you prepare data with a recipe of steps (see the Recipes topic), so what was done to it is always there to read.

## Registering a dataset

`latris data add survey.csv` (or an upload in the app) puts the file's bytes in the project's data store, outside git, and commits its registration: the bytes' fingerprint (`sha256:` and their hash), their size, when they were retrieved, where they came from, the reference they are cited by when they have one, and the columns read from them. `--location` says where the file came from (a URL, an archive), and `--reference` the reference it is cited by. Nothing under `data/` holds the data itself.

A table that is already a Parquet file (`latris data add survey.parquet`) is registered as it is, with the column types it has, so there is no need to convert it to CSV first. It has to be one file holding one table: a column that holds lists or records, and a folder of Parquet parts, are refused with the reason.

Registering a changed file under a name already registered is a new version of that dataset: it gets a new fingerprint, the earlier one is kept in its history, and a person's check of it is cleared, since what was checked is no longer what is there. The same bytes again change nothing, with one exception: a table registered before Latris kept a copy of each table to read in part gets its copy then, which also clears a person's check of it. Results computed from the earlier bytes read as out of date.

## Main tasks

- Register a CSV, TSV or Parquet file (a table), a NetCDF file or a Zarr folder (a grid; see the Gridded Data topic), or a GeoPackage, GeoJSON, GeoParquet file or zipped shapefile (shapes; see the Shapes topic).
- Preview rows and columns, and a column's statistics.
- Assign column roles and descriptions.
- Prepare the data with a recipe, and name the recipe's output wherever an analysis or a test names a dataset: `<recipe>/<output>`, for example `--dataset weekly/filled`.

## Data evidence

Data does not automatically prove a model claim. When a dataset supports a specific claim about a factor or link, cite it as you would a source: through the inspector, or with `latris evidence add <thing> <attribute> --dataset <name> --column <column> --statistic <what was measured> --value <what it came to>`. It is an evidence record like any other: it shows beside the factor or link in `latris provenance` and in the report's Evidence section under "From the project's data", and `latris evidence list`, `show` and `remove` handle it. Removing a dataset removes the evidence that cites it.

## The data store

Data lives outside git, in the data store: a folder beside the project where each object is named by the fingerprint of its content (`sha256:` followed by its hash). The same bytes are kept once, and a name can never point at changed bytes. The store is in the project's `.gitignore`, so nothing in it reaches a commit.

Each dataset's bytes are there, and a recipe's run puts each step's output there (see the Recipes topic). A project copied without its store still opens, lists its datasets and reports; whatever needs bytes that aren't here stops and names the dataset, its fingerprint and where it came from. Bytes that don't match their fingerprint are refused, never read. `latris data store status` says how many objects it holds and their total size, which objects the current commit refers to, and which of those are missing here; `latris data store verify` re-hashes every object and names each one whose bytes no longer match its fingerprint (it exits non-zero when one fails).

## Moving data between machines

Because data isn't in git, a project cloned on another machine has its files and none of its data. The store has a remote for that: a place every copy of the project can reach.

- `latris data remote set <url-or-path>` names it: a folder (a shared drive, a path beside the project) or a URL such as `s3://bucket/project`. `latris data remote show` says what it is. The name is committed with the project, so everyone who clones it has it.
- `latris data push` copies to the remote every object the current commit refers to that the remote lacks.
- `latris data pull` copies from the remote every object the current commit refers to that is missing here.

What a project refers to is the bytes of every dataset it registers, with the earlier versions in each one's history, and the output of every step a recipe has run (each committed run record names the object its output is stored as; a step that failed stored nothing). Both read it from the commit, not from files you have edited and not yet committed, so data leaves your machine only for what the project's history records. After a pull, a step whose output arrived is reused rather than run again, as long as nothing else about it changed (its data, settings, code or environment). These three are run from the command line.

A project you share through Latris (see **Sharing & Syncing Projects**) can keep its data with the collaboration service, and then there is no key to set up: once you have run `latris sync login`, `latris data push` and `latris data pull` ask the service for a short-lived pass to that project's data and renew it when it runs out. Nothing is saved on your machine. If you aren't signed in, the command says to run `latris sync login`; if you aren't a member of the project, it says to ask the project's owner.

The remote is a place, never a credential. A URL with a user name, a password or a signed query is refused: keys stay in your environment, or in the configuration of the library that reaches that kind of place. A folder needs nothing extra. A URL needs `pip install "latris[remote]"`, plus the fsspec package for that kind of place.

You don't have to pull everything. When `latris data run` runs a step, it fetches from the remote whatever the step reads that isn't on your machine (a dataset's file, the table or shapes an earlier step stored, or a grid with every file of its folder), and the output of any step it reuses, and says how many it fetched. Trying a draft step (`latris data step try`) does the same. Looking at a step (`latris data view`) fetches nothing: if its table isn't here, it says so, and `latris data pull` brings it.

If your machine has little disk, set a limit for its store in the environment variable `LATRIS_STORE_LIMIT`, such as `20GB` (a number of bytes, or a number with `KB`, `MB`, `GB` or `TB`). It is a setting of your machine, never of the project. Past the limit, a run removes the objects used longest ago, but never one the step it is running reads or a grid the run still has open, and never one the remote doesn't hold (it reads the remote's copy and checks it first): an object you haven't pushed is never removed, and without a remote nothing is. So the store can stay over its limit until you push. `latris data store status` shows the limit beside what the store holds.

Every object is checked against its fingerprint as it arrives. One that doesn't match is refused and named, and nothing of it is kept, so a damaged copy on the remote can't quietly become your data. If a transfer is cut off, run the command again: an object that didn't fully arrive is never counted as there, and is sent again whole. A second push or pull copies nothing.
