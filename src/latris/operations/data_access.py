"""The one loader: what a dataset, or a recipe's output, holds as a table, and the fingerprint it read; and
read from it, a page of a dataset's rows and a column's statistics.

Every analysis, test and view that reads data reads it here (docs/engineering/DATA.md → "No data in git"):
estimation, BN learning, SD calibration, survival, impact, the tests against data, the data views. None of
them builds a path to a data file. What it is given is one of:

- **a dataset**, by its name or ID (``operations/datasets.py``): its bytes are the store object its
  registration's ``fingerprint`` names, re-hashed before they are read;
- **a recipe's output**, written ``<recipe>/<output>`` (each by its name or ID): the table the newest
  successful run of that step stored, under the fingerprint its record gives.

A dataset is looked for first, so a dataset whose name holds a ``/`` is still found by it. What a record
stores is the input's **reference**: a dataset's ID, or ``<recipe ID>/<step ID>`` for an output, so a later
rename changes nothing that was recorded.

Bytes that aren't here stop the reader with ``MissingDataError``, naming the dataset, its fingerprint and
where it came from; bytes that don't match their fingerprint are refused (``CorruptDataError``). Neither is
ever served quietly. What doesn't need the bytes (listing, showing, a report, whether a result is out of
date) works without them: ``current_fingerprint`` reads the registration or the run record alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.schema.datasets import KIND_SAID

if TYPE_CHECKING:
    import pandas as pd

    from latris.schema import Dataset, Recipe, StepRun

SEPARATOR = "/"  # between a recipe and its output, in a name and in a reference


class MissingDataError(LookupError):
    """The bytes something needs aren't in this project's store. Says which, and where they came from."""

    def __init__(self, what: str, fingerprint: str, came_from: str) -> None:
        self.what, self.fingerprint, self.came_from = what, fingerprint, came_from
        super().__init__(f"{what}: its bytes ({fingerprint}) aren't in this project's data store. "
                         f"They came from {came_from}; bring them here to read it.")


class CorruptDataError(ValueError):
    """The bytes something needs don't match their fingerprint: they are refused, never read."""

    def __init__(self, what: str, fingerprint: str) -> None:
        self.what, self.fingerprint = what, fingerprint
        super().__init__(f"{what}: the store's bytes no longer match their fingerprint ({fingerprint}), so they "
                         "aren't read. `latris data store verify` lists every object that fails.")


@dataclass(frozen=True)
class Source:
    """What a name resolved to: a dataset, or a recipe's output, without reading any bytes."""

    ref: str  # what a record stores: the dataset's ID, or "<recipe ID>/<step ID>"
    name: str  # how a person reads it: the dataset's name, or "<recipe>/<output>"
    dataset: Dataset | None = None
    recipe: Recipe | None = None
    step_id: str | None = None

    @property
    def came_from(self) -> str:
        """Where the bytes came from, in words."""
        if self.dataset is not None:
            return self.dataset.location
        return f"running recipe {self.recipe.name if self.recipe else '?'} (`latris data run`)"


@dataclass(frozen=True)
class Loaded:
    """A table read through the loader, and the fingerprint of what was read."""

    source: Source
    table: pd.DataFrame
    fingerprint: str

    @property
    def ref(self) -> str:
        return self.source.ref

    @property
    def name(self) -> str:
        return self.source.name

    @property
    def dataset(self) -> Dataset | None:
        return self.source.dataset

    def described(self) -> dict[str, Any]:
        """What a result records about the data it read (its payload's ``dataset``)."""
        return {"id": self.ref, "name": self.name, "location": self.source.came_from,
                "fingerprint": self.fingerprint}


def _paths(root: Path | ProjectPaths | None) -> ProjectPaths:
    return root if isinstance(root, ProjectPaths) else require_project(root)


def resolve(query: str, root: Path | ProjectPaths | None = None) -> Source:
    """The dataset *query* names (its name, ID or ID prefix), or else the recipe output it names
    (``<recipe>/<output>``, or a reference ``<recipe ID>/<step ID>``). ``ValueError`` when it names neither."""
    from latris.operations import datasets as dataset_ops

    paths = _paths(root)
    try:
        dataset = dataset_ops.get_dataset(query, root=paths.root)
    except ValueError as not_a_dataset:
        if SEPARATOR not in query:
            raise
        output = _output(query, paths)
        if output is None:
            raise ValueError(f"no dataset or recipe output named {query!r}") from not_a_dataset
        return output
    return Source(ref=dataset.id, name=dataset.name, dataset=dataset)


def _recipe(query: str, paths: ProjectPaths) -> Recipe | None:
    """The recipe *query* names (its ID, or its name in any case), read from its file. Read here rather than
    through ``operations/recipes.py``, which reads datasets through this module."""
    from latris.repo.yaml_io import load_model
    from latris.schema import Recipe

    if not paths.data_recipes_dir.is_dir():
        return None
    found = [load_model(Recipe, file) for file in sorted(paths.data_recipes_dir.glob("*.yaml"))]
    for match in (lambda r: r.id == query, lambda r: r.name == query, lambda r: r.name.lower() == query.lower()):
        named = [r for r in found if match(r)]
        if named:
            return named[0]
    return None


def _output(query: str, paths: ProjectPaths) -> Source | None:
    recipe_query, _, step_query = query.rpartition(SEPARATOR)
    recipe = _recipe(recipe_query, paths)
    if recipe is None:
        return None
    for step in recipe.steps:
        if step_query in (step.id, step.name):
            if step.name not in recipe.outputs:
                raise ValueError(f"step {step.name!r} isn't an output of recipe {recipe.name!r} "
                                 f"(its outputs: {', '.join(recipe.outputs) or 'none'})")
            return Source(ref=f"{recipe.id}{SEPARATOR}{step.id}", name=f"{recipe.name}{SEPARATOR}{step.name}",
                          recipe=recipe, step_id=step.id)
    return None


def _latest_run(source: Source, paths: ProjectPaths) -> StepRun | None:
    """The newest successful run of the output's step, with something stored."""
    from latris.repo.yaml_io import iter_jsonl
    from latris.schema import StepRun

    assert source.recipe is not None
    found = None
    for run in iter_jsonl(StepRun, paths.data_runs_jsonl):
        if run.recipe_id == source.recipe.id and run.step_id == source.step_id and run.succeeded and run.stored_as:
            found = run
    return found


def latest_run(source: Source, root: Path | ProjectPaths | None = None) -> StepRun | None:
    """The newest successful run of a recipe output's step, with something stored: its record says the
    output's columns without reading its bytes. None for a dataset, and for an output never run."""
    return _latest_run(source, _paths(root)) if source.recipe is not None else None


def current_fingerprint(ref: str, root: Path | ProjectPaths | None = None) -> str | None:
    """What the input a record names (*ref*) is now, without reading its bytes: a dataset's registered
    fingerprint, or the output fingerprint of the newest successful run of a recipe's step. None when it is
    gone (removed, or never run)."""
    paths = _paths(root)
    try:
        source = resolve(ref, paths)
    except ValueError:
        return None
    if source.dataset is not None:
        return source.dataset.fingerprint
    run = _latest_run(source, paths)
    return run.output if run is not None else None


def dataset_bytes(dataset: Dataset, root: Path | ProjectPaths | None = None) -> Path:
    """A path to read a dataset's current bytes from, after checking they match their fingerprint."""
    paths = _paths(root)
    return _checked(paths, dataset.fingerprint, f"dataset {dataset.name!r}", dataset.location)


def _checked(paths: ProjectPaths, fingerprint: str, what: str, came_from: str) -> Path:
    try:
        store.verify(paths.root, fingerprint)
    except store.MissingObjectError:
        raise MissingDataError(what, fingerprint, came_from) from None
    except store.CorruptObjectError:
        raise CorruptDataError(what, fingerprint) from None
    return store.path(paths.root, fingerprint)


def load_source(source: Source, root: Path | ProjectPaths | None = None) -> Loaded:
    """Read what *source* holds. Without pandas (``latris[data]``), says how to install it."""
    from latris.operations import _parquet_tables
    from latris.operations._tables import read_table, require_pandas

    require_pandas()
    import pandas as pd

    paths = _paths(root)
    if source.dataset is not None:
        dataset = source.dataset
        if dataset.kind != "table":
            raise ValueError(f"dataset {dataset.name!r} is {KIND_SAID[dataset.kind]}, and what reads it here reads "
                             "a table: "
                             "add a step that turns it into a table to a recipe, and name that output "
                             "(<recipe>/<output>)")
        where = dataset_bytes(dataset, paths)
        if dataset.format == _parquet_tables.FORMAT:  # read as registering fingerprinted it, a row group at a time
            return Loaded(source, _parquet_tables.read(where, f"dataset {dataset.name!r}"), dataset.fingerprint)
        return Loaded(source, read_table(where, dataset.format), dataset.fingerprint)
    run = _latest_run(source, paths)
    if run is None or run.stored_as is None or run.output is None:
        assert source.recipe is not None
        raise ValueError(f"recipe output {source.name!r} has no successful run yet: "
                         f"`latris data run {source.recipe.name}` makes one")
    if run.output_type != "table":
        raise ValueError(f"recipe output {source.name!r} is {KIND_SAID[run.output_type or 'table']}, and what "
                         "reads it here reads a table: add a step that turns it into a table, and name that output")
    where = _checked(paths, run.stored_as, f"recipe output {source.name!r}", source.came_from)
    return Loaded(source, pd.read_parquet(where, engine="pyarrow"), run.output)


def relative_path(loaded: Loaded, root: Path | ProjectPaths | None = None) -> str:
    """Where the bytes *loaded* read are, from the project's folder: the store's object for them, for someone
    outside Latris to read (an analyst answering a brief). Read it, never write it."""
    paths = _paths(root)
    if loaded.dataset is not None:
        where = store.path(paths.root, loaded.dataset.fingerprint)
    else:
        run = _latest_run(loaded.source, paths)
        assert run is not None and run.stored_as is not None
        where = store.path(paths.root, run.stored_as)
    return where.relative_to(paths.root).as_posix()


def load(query: str, root: Path | ProjectPaths | None = None) -> Loaded:
    """The table a dataset or a recipe output holds (``resolve`` says how *query* is read), and the
    fingerprint of what was read."""
    paths = _paths(root)
    return load_source(resolve(query, paths), paths)


def preview(query: str, *, offset: int = 0, limit: int = 100, root: Path | ProjectPaths | None = None) -> dict:
    """A page of the rows a dataset (or a recipe's output) holds."""
    from latris.operations._tables import dataframe_to_page

    return dataframe_to_page(load(query, root).table, offset, limit)


def column_stats(query: str, column: str, *, root: Path | ProjectPaths | None = None) -> dict:
    """Summary statistics for one column of a dataset (or a recipe's output)."""
    from latris.operations._tables import compute_column_stats

    return compute_column_stats(load(query, root).table, column)
