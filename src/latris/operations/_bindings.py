"""Reading the project's bindings, and what a sign-off about one covers.

The part of ``operations/bindings.py`` that the target resolver (``operations/targets.py`` names a binding
for a reader), the ladder (``operations/maturity.py`` fingerprints what an acceptance covers) and the
analyses that read data need, kept apart so none of them imports the operations that write entries, which
import them. Making, changing, describing and removing a binding are in ``operations/bindings.py``.

``upstream`` is the state of everything a bound column is made from: a sign-off about a binding covers it,
so the sign-off lapses when the binding, the step that makes the output, or anything upstream of that step
changes (docs/engineering/DATA.md → "Trust").
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from latris.operations import step_review
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model, load_model_from_string
from latris.schema import Substrate
from latris.schema.bindings import Binding, BindingRegister
from latris.schema.recipes import Recipe, Step

REMOVED_FACTOR = "a factor since removed"
REMOVED_DATA = "data since removed"


# ── reading ──────────────────────────────────────────────────────────


def load(paths: ProjectPaths, *, ref: str | None = None) -> list[Binding]:
    """The project's bindings, in the order they were made. With *ref*, as committed there."""
    if ref is not None:
        try:
            text = git.show_file(paths.root, ref, paths.data_bindings_yaml.relative_to(paths.root).as_posix())
            return list(load_model_from_string(BindingRegister, text).bindings)
        except (git.GitError, ValueError):  # no bindings at that ref, or not a readable register
            return []
    if not paths.data_bindings_yaml.exists():
        return []
    return list(load_model(BindingRegister, paths.data_bindings_yaml).bindings)


def save(paths: ProjectPaths, bindings: list[Binding]) -> Path:
    paths.data_bindings_yaml.parent.mkdir(parents=True, exist_ok=True)
    dump_model(BindingRegister(bindings=bindings), paths.data_bindings_yaml)
    return paths.data_bindings_yaml


def factor_labels(paths: ProjectPaths) -> dict[str, str]:
    return {e.id: e.label for e in load_model(Substrate, paths.conceptual_yaml).entities}


def dataset_name(paths: ProjectPaths, dataset_id: str) -> str | None:
    """What a person calls the data a binding reads: the dataset's name, or ``<recipe>/<output>``. None when
    it is gone (the dataset removed, the step removed or no longer an output). Read from the registrations
    and the recipes' files, as ``operations/data_access.py`` names them."""
    from latris.schema import DatasetLibrary

    recipe_id, sep, step_id = dataset_id.partition("/")
    if not sep:
        if not paths.data_datasets_yaml.exists():
            return None
        entries = load_model(DatasetLibrary, paths.data_datasets_yaml).entries
        return next((d.name for d in entries if d.id == dataset_id), None)
    for recipe in _recipes(paths, None):
        if recipe.id == recipe_id:
            return next((f"{recipe.name}/{s.name}" for s in recipe.steps
                         if s.id == step_id and s.name in recipe.outputs), None)
    return None


def words(binding: Binding, label: str | None, dataset: str | None) -> str:
    """A binding in a few words: "Catch: column catch_kt of landings/yearly (kt)"."""
    of = f"{label or REMOVED_FACTOR}" + (f" ({binding.attribute})" if binding.attribute else "")
    said = f"{of}: column {binding.column} of {dataset or REMOVED_DATA}"
    return f"{said} ({binding.units})" if binding.units else said


def names_of(paths: ProjectPaths) -> dict[str, str]:
    """Each binding's ID → what to call it for a reader."""
    found = load(paths)
    if not found:
        return {}
    labels = factor_labels(paths)
    return {b.id: words(b, labels.get(b.factor_id), dataset_name(paths, b.dataset_id)) for b in found}


def bound(paths: ProjectPaths, dataset_id: str) -> dict[str, Binding]:
    """The bindings an analysis of the data *dataset_id* names reads, by factor: each factor bound to a
    column of that data (as itself: a binding of one of several values a factor holds is not the factor's
    own measurement). *dataset_id* is the reference a record stores (``Loaded.ref``)."""
    return {b.factor_id: b for b in load(paths) if b.dataset_id == dataset_id and b.attribute is None}


def used(found: dict[str, Binding], factor_ids: Any, labels: dict[str, str]) -> list[dict[str, str]]:
    """What a record says about the bindings an analysis read: one row for each of *factor_ids* whose
    column came from its binding, in that order."""
    return [{"id": found[f].id, "factor_id": f, "factor": labels.get(f, f), "column": found[f].column,
             "units": found[f].units} for f in factor_ids if f in found]


# ── what an acceptance covers ────────────────────────────────────────


def _recipes(paths: ProjectPaths, ref: str | None) -> list[Recipe]:
    folder = paths.data_recipes_dir
    if ref is None:
        return [load_model(Recipe, f) for f in sorted(folder.glob("*.yaml"))] if folder.is_dir() else []
    found = []
    for rel in sorted(git.list_files(paths.root, ref, [folder.relative_to(paths.root).as_posix()])):
        if rel.endswith(".yaml"):
            found.append(load_model_from_string(Recipe, git.show_file(paths.root, ref, rel)))
    return found


def _dataset_fingerprints(paths: ProjectPaths, ref: str | None) -> dict[str, str]:
    from latris.schema import DatasetLibrary

    if ref is None:
        if not paths.data_datasets_yaml.exists():
            return {}
        library = load_model(DatasetLibrary, paths.data_datasets_yaml)
    else:
        try:
            text = git.show_file(paths.root, ref, paths.data_datasets_yaml.relative_to(paths.root).as_posix())
            library = load_model_from_string(DatasetLibrary, text)
        except (git.GitError, ValueError):
            return {}
    return {d.id: d.fingerprint for d in library.entries}


def steps_behind(recipe: Recipe, step_id: str) -> tuple[list[Step], list[str]]:
    """The step and every step upstream of it in *recipe*, the step first and then outward, and the IDs of
    the datasets any of them reads."""
    by_name = {s.name: s for s in recipe.steps}
    start = next((s for s in recipe.steps if s.id == step_id), None)
    steps: list[Step] = []
    datasets: list[str] = []
    waiting = [start] if start is not None else []
    while waiting:
        step = waiting.pop(0)
        if any(s.id == step.id for s in steps):
            continue
        steps.append(step)
        for source in step.inputs.values():
            if source in by_name:
                waiting.append(by_name[source])
            elif source in recipe.datasets and recipe.datasets[source] not in datasets:
                datasets.append(recipe.datasets[source])
    return steps, datasets


def upstream(paths: ProjectPaths, binding: Binding, *, ref: str | None = None) -> dict[str, Any]:
    """The state of everything the bound column is made from, for a sign-off about the binding to cover.

    For a recipe's output: the step that makes it and every step upstream of it, each by its definition (its
    code, settings, checks and key, as a review of it covers: ``step_review.definition``) and by what it
    reads, and each dataset they start from, by the fingerprint of its registered bytes. For a dataset: that
    fingerprint. Whether the step is still an output of its recipe is part of it. A step's name, its
    provenance and the environment it runs in are not. With *ref*, as committed there."""
    fingerprints = _dataset_fingerprints(paths, ref)
    recipe_id, sep, step_id = binding.dataset_id.partition("/")
    if not sep:
        return {"dataset": fingerprints.get(binding.dataset_id)}
    recipe = next((r for r in _recipes(paths, ref) if r.id == recipe_id), None)
    if recipe is None:
        return {"recipe": None}
    steps, datasets = steps_behind(recipe, step_id)
    names = {s.name: s.id for s in recipe.steps}
    return {
        "output": any(s.id == step_id and s.name in recipe.outputs for s in recipe.steps),
        "steps": {s.id: {"definition": step_review.definition(paths, s, ref=ref),
                         # what each argument reads, by ID, so renaming a step or a dataset's local name
                         # changes nothing
                         "inputs": {arg: names.get(src) or recipe.datasets.get(src) or src
                                    for arg, src in sorted(s.inputs.items())}}
                  for s in steps},
        "datasets": {d: fingerprints.get(d) for d in datasets},
    }


def upstream_digest(paths: ProjectPaths, binding: Binding, *, ref: str | None = None) -> str:
    """``upstream`` as one short hash."""
    blob = json.dumps(upstream(paths, binding, ref=ref), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
