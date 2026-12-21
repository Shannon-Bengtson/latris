"""The one loader: what a dataset, or a recipe's output, holds as a table, and the fingerprint it read.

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


def _output(query: str, paths: ProjectPaths) -> Source | None:
    from latris.operations import recipes

    recipe_query, _, step_query = query.rpartition(SEPARATOR)
    try:
        recipe = recipes.get_recipe(recipe_query, paths.root)
    except (ValueError, LookupError):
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
    from latris.operations import recipes

    assert source.recipe is not None
    found = None
    for run in recipes.list_runs(root=paths.root):
        if run.recipe_id == source.recipe.id and run.step_id == source.step_id and run.succeeded and run.stored_as:
            found = run
    return found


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
    """Read what *source* holds."""
    import pandas as pd

    from latris.operations._tables import read_table

    paths = _paths(root)
    if source.dataset is not None:
        dataset = source.dataset
        return Loaded(source, read_table(dataset_bytes(dataset, paths), dataset.format), dataset.fingerprint)
    run = _latest_run(source, paths)
    if run is None or run.stored_as is None or run.output is None:
        assert source.recipe is not None
        raise ValueError(f"recipe output {source.name!r} has no successful run yet: "
                         f"`latris data run {source.recipe.name}` makes one")
    where = _checked(paths, run.stored_as, f"recipe output {source.name!r}", source.came_from)
    return Loaded(source, pd.read_parquet(where, engine="pyarrow"), run.output)


def load(query: str, root: Path | ProjectPaths | None = None) -> Loaded:
    """The table a dataset or a recipe output holds (``resolve`` says how *query* is read), and the
    fingerprint of what was read."""
    paths = _paths(root)
    return load_source(resolve(query, paths), paths)
