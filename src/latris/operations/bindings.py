"""Bindings: which data measures which factor (``latris data bind``, ``latris data binding …``).

A binding says once that a factor is measured by a column of a recipe's output, or of a dataset, in
these units (docs/engineering/DATA.md → "Binding outputs to factors"). Effect estimation, SD calibration,
BN learning and the tests against data read it when nobody names a column (``bound`` below), and say in
their record that they did. A column named explicitly still wins.

A binding is a target like any other (``schema/targets.py``). Accepting an output for a factor is a
sign-off about its binding, and that sign-off covers more than the binding's own fields: ``upstream``
is the state of everything the bound column is made from, so the sign-off lapses when the binding, the
step that makes the output, or anything upstream of that step changes (DATA.md → "Trust").

Removing one follows the rule for every target (PROVENANCE.md → "Removal"): the evidence about it goes
with it, and what was argued about it stays.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from latris.operations import _actor, data_access, step_review
from latris.operations._resolve import ResolveError, resolve_entity
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model, load_model_from_string
from latris.schema import Substrate
from latris.schema.bindings import Binding, BindingRegister
from latris.schema.ids import new_id
from latris.schema.recipes import Recipe, Step

_MIN_PREFIX = 4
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


def _labels(paths: ProjectPaths) -> dict[str, str]:
    return {e.id: e.label for e in load_model(Substrate, paths.conceptual_yaml).entities}


def dataset_name(paths: ProjectPaths, dataset_id: str) -> str | None:
    """What a person calls the data a binding reads: the dataset's name, or ``<recipe>/<output>``. None when
    it is gone (the dataset removed, the step removed or no longer an output)."""
    try:
        return data_access.resolve(dataset_id, paths).name
    except ValueError:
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
    labels = _labels(paths)
    return {b.id: words(b, labels.get(b.factor_id), dataset_name(paths, b.dataset_id)) for b in found}


def _find(ref: str, bindings: list[Binding], labels: dict[str, str]) -> Binding:
    """The binding *ref* names: its ID or an unambiguous start of it, or the factor it binds (its label or
    ID) when that factor has one binding."""
    ref = (ref or "").strip()
    exact = [b for b in bindings if b.id == ref]
    if exact:
        return exact[0]
    found = [b for b in bindings
             if ("_" in ref or len(ref) >= _MIN_PREFIX)
             and (b.id.startswith(ref) or b.id.partition("_")[2].startswith(ref))]
    if not found:
        found = [b for b in bindings
                 if ref and (b.factor_id == ref or labels.get(b.factor_id, "").lower() == ref.lower())]
    if len(found) == 1:
        return found[0]
    if found:
        raise ValueError(f"{ref!r} could be any of: {', '.join(b.id for b in found)}")
    raise NotFoundError(f"no binding's ID starts with {ref!r}, and no bound factor is called that "
                        "(`latris data binding list` shows them)")


def columns_of(paths: ProjectPaths, dataset_id: str) -> list[str] | None:
    """The columns the data a binding reads has now, without reading its bytes: a dataset's as registered,
    or those of the newest successful run of a recipe output's step. None when that can't be said: the data
    is gone, or the output has never been run."""
    try:
        source = data_access.resolve(dataset_id, paths)
    except ValueError:
        return None
    if source.dataset is not None:
        return [c.name for c in source.dataset.columns]
    run = data_access.latest_run(source, paths)
    return [c.name for c in run.columns] if run is not None else None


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


# ── describing ───────────────────────────────────────────────────────


def describe(binding: Binding, paths: ProjectPaths, *, labels: dict[str, str] | None = None,
             ladder: Any = None) -> dict[str, Any]:
    """A binding as a reader is given it: its fields, the factor's and the data's names, the sentence that
    states it, where it stands on the ladder, whether it is accepted (a sign-off about it stands) and
    whether the data still has its column."""
    from latris.operations.maturity import Ladder

    labels = labels if labels is not None else _labels(paths)
    ladder = ladder or Ladder(paths)
    dataset = dataset_name(paths, binding.dataset_id)
    columns = columns_of(paths, binding.dataset_id)
    return {
        **binding.model_dump(mode="json"),
        "factor": labels.get(binding.factor_id),
        "dataset": dataset,
        "statement": words(binding, labels.get(binding.factor_id), dataset),
        "rung": ladder.rung(binding),
        "accepted": bool(ladder.standing(binding)),
        "column_present": None if columns is None else binding.column in columns,
    }


def list_bindings(*, root: Path | None = None) -> list[dict[str, Any]]:
    """Every binding, described (``describe``)."""
    from latris.operations.maturity import Ladder

    paths = require_project(root)
    found = load(paths)
    if not found:
        return []
    labels, ladder = _labels(paths), Ladder(paths)
    return [describe(b, paths, labels=labels, ladder=ladder) for b in found]


def get_binding(ref: str, *, root: Path | None = None) -> dict[str, Any]:
    """One binding, by its ID, the start of it, or the factor it binds, described."""
    paths = require_project(root)
    return describe(_find(ref, load(paths), _labels(paths)), paths)


# ── units ────────────────────────────────────────────────────────────


def _check_units(paths: ProjectPaths, units: str, factor_id: str, label: str) -> None:
    """Refuse units the factor's own can't be read in, naming both. Nothing to check when the binding
    gives none or the factor has none."""
    from latris.operations.contract import units_compatible
    from latris.operations.thresholds import factor_units

    held = factor_units(paths, factor_id)
    if not units or not held or any(units_compatible(units, own) for own in held.values()):
        return
    own = " and ".join(dict.fromkeys(held.values()))
    raise ValueError(f"{label} is in {own}, and a column in {units} can't be read as it: bind a column in "
                     f"units that convert to {own}, or say the column's units as they are")


def units_differ(paths: ProjectPaths, binding: Binding) -> str | None:
    """The factor's own units when the binding's are another spelling or scale of them (kt against t), for
    an analysis to say so: a bound column is read as it is, never converted. None when they are the same,
    or either side has none."""
    from latris.operations.thresholds import factor_units

    if not binding.units:
        return None
    held = list(dict.fromkeys(factor_units(paths, binding.factor_id).values()))
    if not held or binding.units.strip() in (h.strip() for h in held):
        return None
    return " and ".join(held)


# ── writing ──────────────────────────────────────────────────────────


def _attribute(attribute: str | None) -> str | None:
    """Which of a factor's values a binding is about: a value a model type holds for it (``sd:constant``),
    checked as an entry's attribute is. Not its description or its existence, which no column measures."""
    from latris.operations.targets import check_attribute
    from latris.schema.targets import FACTOR

    checked = check_attribute(FACTOR, attribute)
    if checked in FACTOR.attributes:
        raise ValueError(f"a column measures a value a factor holds, not its {checked}: name the value as its "
                         "model type does (e.g. sd:constant), or leave it out for the factor itself")
    return checked


def bind(
    factor: str,
    dataset: str,
    column: str,
    *,
    units: str | None = None,
    attribute: str | None = None,
    checked: bool = False,
    root: Path | None = None,
) -> tuple[Binding, str]:
    """Say that *factor* is measured by *column* of *dataset*: a recipe's output (``<recipe>/<output>``) or
    a registered dataset. Refuses a factor the model doesn't have, data that isn't there, an output that
    has never been run (its columns aren't known yet), a column it doesn't have, and units that can't be
    read against the factor's own.

    A factor has one binding (one for each of its values where ``attribute`` names one): binding it again
    changes that binding, which keeps its ID, loses its check, and so is no longer accepted."""
    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    try:
        entity = resolve_entity((factor or "").strip(), substrate.entities)
    except ResolveError as exc:
        raise ResolveError(f"a binding is of a factor of the model, and {factor!r} isn't one: {exc}") from exc
    attribute = _attribute(attribute)
    source = data_access.resolve((dataset or "").strip(), paths)
    column = (column or "").strip()
    columns = columns_of(paths, source.ref)
    if columns is None:
        assert source.recipe is not None
        raise ValueError(f"recipe output {source.name!r} has no successful run yet, so its columns aren't "
                         f"known: `latris data run {source.recipe.name}` makes one")
    if column not in columns:
        raise ValueError(f"{source.name} has no column {column!r} (its columns: {', '.join(columns) or 'none'})")
    units = (units or "").strip()
    _check_units(paths, units, entity.id, entity.label)

    bindings = load(paths)
    was = next((b for b in bindings if b.factor_id == entity.id and b.attribute == attribute), None)
    made = Binding(
        id=was.id if was is not None else new_id("binding"), factor_id=entity.id, attribute=attribute,
        dataset_id=source.ref, column=column, units=units, checked=_actor.check(paths.root, checked),
        **_actor.written_by(paths.root),
    )
    bindings = [made if b.id == made.id else b for b in bindings] if was is not None else [*bindings, made]
    said = words(made, entity.label, source.name)
    sha = auto_commit(paths.root, subject=f"{'Binding changed' if was is not None else 'Bound'}: {said[:60]}",
                      body=f"id: {made.id}", paths=[save(paths, bindings)])
    return made, sha


def remove_binding(ref: str, *, root: Path | None = None) -> tuple[Binding, str]:
    """Take a binding away. The evidence about it describes it and goes with it; what was argued about it
    (assumptions, decisions, questions, challenges, sign-offs) stays, as history."""
    from latris.operations import provenance as _entries

    paths = require_project(root)
    bindings, labels = load(paths), _labels(paths)
    binding = _find(ref, bindings, labels)
    said = words(binding, labels.get(binding.factor_id), dataset_name(paths, binding.dataset_id))
    touched = [save(paths, [b for b in bindings if b.id != binding.id])]
    evidence_file, _ = _entries.drop_evidence_about(paths, {binding.id})
    if evidence_file is not None:
        touched.append(evidence_file)
    sha = auto_commit(paths.root, subject=f"Binding removed: {said[:60]}", body=f"id: {binding.id}",
                      paths=touched)
    return binding, sha
