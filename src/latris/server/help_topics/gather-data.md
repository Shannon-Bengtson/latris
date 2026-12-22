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

A recipe's run puts each step's output there (see the Recipes topic); datasets will follow. `latris data store status` says how many objects it holds and their total size, which objects the current commit refers to, and which of those are missing here; `latris data store verify` re-hashes every object and names each one whose bytes no longer match its fingerprint (it exits non-zero when one fails).

## Moving data between machines

Because data isn't in git, a project cloned on another machine has its files and none of its data. The store has a remote for that: a place every copy of the project can reach.

- `latris data remote set <url-or-path>` names it: a folder (a shared drive, a path beside the project) or a URL such as `s3://bucket/project`. `latris data remote show` says what it is. The name is committed with the project, so everyone who clones it has it.
- `latris data push` copies to the remote every object the current commit refers to that the remote lacks.
- `latris data pull` copies from the remote every object the current commit refers to that is missing here.

What a project refers to is the output of every step a recipe has run (each committed run record names the object its output is stored as; a step that failed stored nothing). Both read it from the commit, not from files you have edited and not yet committed, so data leaves your machine only for what the project's history records. After a pull, a step whose output arrived is reused rather than run again, as long as nothing else about it changed (its data, settings, code or environment). These three are run from the command line.

A project you share through Latris (see **Sharing & Syncing Projects**) can keep its data with the collaboration service, and then there is no key to set up: once you have run `latris sync login`, `latris data push` and `latris data pull` ask the service for a short-lived pass to that project's data and renew it when it runs out. Nothing is saved on your machine. If you aren't signed in, the command says to run `latris sync login`; if you aren't a member of the project, it says to ask the project's owner.

The remote is a place, never a credential. A URL with a user name, a password or a signed query is refused: keys stay in your environment, or in the configuration of the library that reaches that kind of place. A folder needs nothing extra. A URL needs `pip install "latris[remote]"`, plus the fsspec package for that kind of place.

Every object is checked against its fingerprint as it arrives. One that doesn't match is refused and named, and nothing of it is kept, so a damaged copy on the remote can't quietly become your data. If a transfer is cut off, run the command again: an object that didn't fully arrive is never counted as there, and is sent again whole. A second push or pull copies nothing.
