"""Bindings: which data measures which factor (``latris data bind``, ``latris data binding …``).

A binding says once that a factor is measured by a column of a recipe's output, or of a dataset, in
these units (docs/engineering/DATA.md → "Binding outputs to factors"). Effect estimation, SD calibration,
BN learning and the tests against data read it when nobody names a column (``_bindings.bound``), and say in
their record that they did. A column named explicitly still wins.

A binding is a target like any other (``schema/targets.py``). Accepting an output for a factor is a
sign-off about its binding, which covers everything the bound column is made from (``_bindings.upstream``).
Reading the bindings, and that state, are in ``operations/_bindings.py``, which the resolver, the ladder
and the analyses import; this module makes, changes, describes and removes one.

Removing one follows the rule for every target (PROVENANCE.md → "Removal"): the evidence about it goes
with it, and what was argued about it stays.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import _actor, data_access
from latris.operations._bindings import (
    bound,
    dataset_name,
    factor_labels,
    load,
    names_of,
    save,
    steps_behind,
    upstream,
    upstream_digest,
    used,
    words,
)
from latris.operations._resolve import ResolveError, resolve_entity
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.bindings import Binding
from latris.schema.ids import new_id

__all__ = ["bind", "bound", "columns_of", "dataset_name", "describe", "factor_labels", "get_binding", "list_bindings",
           "load", "names_of", "remove_binding", "save", "steps_behind", "upstream", "upstream_digest", "used",
           "words"]

_MIN_PREFIX = 4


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



# ── describing ───────────────────────────────────────────────────────


def describe(binding: Binding, paths: ProjectPaths, *, labels: dict[str, str] | None = None,
             ladder: Any = None) -> dict[str, Any]:
    """A binding as a reader is given it: its fields, the factor's and the data's names, the sentence that
    states it, where it stands on the ladder, whether it is accepted (a sign-off about it stands) and
    whether the data still has its column."""
    from latris.operations.maturity import Ladder

    labels = labels if labels is not None else factor_labels(paths)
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
    labels, ladder = factor_labels(paths), Ladder(paths)
    return [describe(b, paths, labels=labels, ladder=ladder) for b in found]


def get_binding(ref: str, *, root: Path | None = None) -> dict[str, Any]:
    """One binding, by its ID, the start of it, or the factor it binds, described."""
    paths = require_project(root)
    return describe(_find(ref, load(paths), factor_labels(paths)), paths)


# ── units ────────────────────────────────────────────────────────────


def _check_units(paths: ProjectPaths, units: str, factor_id: str, label: str, attribute: str | None) -> None:
    """Refuse units the factor's own can't be read in, naming both. Nothing to check when the binding
    gives none or the factor has none.

    A binding of the factor itself follows the rule a decision threshold's units do: units that convert to
    the factor's in any model type that gives it units are accepted. A binding of one of its values, named
    with its model type (``sd:constant``), is held to that model type's units alone: a column that converts
    only to what another type holds the factor in is not that value's."""
    from latris.operations.contract import predictor_types, units_compatible
    from latris.operations.thresholds import factor_units

    model_type = (attribute or "").partition(":")[0] if ":" in (attribute or "") else None
    asked = [model_type] if model_type in predictor_types() else None
    held = factor_units(paths, factor_id, asked)
    if not units or not held or any(units_compatible(units, own) for own in held.values()):
        return
    own = " and ".join(dict.fromkeys(held.values()))
    of = f"{label} ({attribute})" if asked else label
    raise ValueError(f"{of} is in {own}, and a column in {units} can't be read as it: bind a column in "
                     f"units that convert to {own}, or say the column's units as they are")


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


def _holders(paths: ProjectPaths, factor_id: str, model_types: list[str]) -> list[str]:
    """Which of ``model_types`` hold the factor in this project: it is one of the factors the type computes
    on (it holds the type's parameters), or one of the type's inputs or outputs as its model reads now. A
    type with neither holds no factor's value. Read as ``thresholds.factor_units`` reads a factor's units,
    from the type's model as loaded for running; a model too unfinished to load holds nothing yet."""
    from latris.operations import contract, membership

    able = set(contract.predictor_types())
    found: list[str] = []
    for model_type in model_types:
        if factor_id in membership.left_out(paths, model_type):
            continue
        if factor_id in membership.parameterised_nodes(paths, model_type):
            found.append(model_type)
            continue
        if model_type not in able:
            continue
        try:
            predictor = contract.predictor_for(model_type, paths)
            candidates = [*predictor.inputs(), *predictor.outputs()]
        except Exception:  # noqa: BLE001 - a half-built model holds no value yet
            continue
        if any(c.target_id == factor_id for c in candidates):
            found.append(model_type)
    return found


def _check_held(paths: ProjectPaths, factor_id: str, label: str, attribute: str | None) -> None:
    """Refuse a value the factor doesn't hold (latris#479): ``sd:constant`` is bound only for a factor the
    project's system dynamics model holds as a constant. The value is named with its model type
    (``sd:constant``), or by an attribute some types declare (``weight``), which any of them holding it will
    do. A type holds the factor when ``_holders`` says so, and holds that value of it when the type declares
    which values each factor holds (``membership.held_values``) and lists it, or declares nothing. The
    refusal says what the factor does hold, or that nothing does and it can be bound only as itself."""
    from latris.operations import membership
    from latris.schema.model_types import MODEL_TYPE_REGISTRY

    if attribute is None:
        return
    model_type, sep, rest = attribute.partition(":")
    if sep and model_type in MODEL_TYPE_REGISTRY:
        asked, name = [model_type], rest.partition(":")[0]
    else:
        asked, name = [t for t, spec in MODEL_TYPE_REGISTRY.items() if attribute in spec.model_attributes], attribute
    holders = _holders(paths, factor_id, asked)
    held = {t: membership.held_values(paths, t, factor_id) for t in holders}
    if any(values is None or name in values for values in held.values()):
        return
    if holders:
        said = [f"in {t} it holds " + (", ".join(f"{t}:{v}" for v in sorted(values)) if values else "none of its "
                "values yet") for t, values in held.items() if values is not None]
        which = "; ".join(said)
    else:
        holding = _holders(paths, factor_id, list(MODEL_TYPE_REGISTRY))
        which = (f"the model types that hold it here: {', '.join(holding)}" if holding
                 else "no model type of this project holds a value of it yet")
    raise ValueError(f"{label} holds no {attribute!r}: {which}. Bind it with no attribute to measure the "
                     "factor itself, or name a value it holds")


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
    has never been run (its columns aren't known yet), a column it doesn't have, a value (``attribute``) of a
    model type that doesn't hold the factor, and units that can't be read against the factor's own.

    A factor has one binding (one for each of its values where ``attribute`` names one). Binding a bound
    factor changes that binding in place (the founder's decision, latris#474): it keeps its ID, so what was
    recorded about it stays about it, and takes the new data, column and units. A person's check of it is
    cleared unless this call makes one, and a sign-off about it no longer stands, since it is no longer what
    was signed. Binding it to what it is already bound to, in the same units, changes nothing and is
    refused, saying so."""
    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    try:
        entity = resolve_entity((factor or "").strip(), substrate.entities)
    except ResolveError as exc:
        raise ResolveError(f"a binding is of a factor of the model, and {factor!r} isn't one: {exc}") from exc
    attribute = _attribute(attribute)
    _check_held(paths, entity.id, entity.label, attribute)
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
    _check_units(paths, units, entity.id, entity.label, attribute)

    bindings = load(paths)
    was = next((b for b in bindings if b.factor_id == entity.id and b.attribute == attribute), None)
    if was is None:
        made = Binding(
            id=new_id("binding"), factor_id=entity.id, attribute=attribute, dataset_id=source.ref, column=column,
            units=units, checked=_actor.check(paths.root, checked), **_actor.written_by(paths.root),
        )
        said = words(made, entity.label, source.name)
        sha = auto_commit(paths.root, subject=f"Bound: {said[:60]}", body=f"id: {made.id}",
                          paths=[save(paths, [*bindings, made])])
        return made, sha

    before = words(was, entity.label, dataset_name(paths, was.dataset_id))
    if (was.dataset_id, was.column, was.units) == (source.ref, column, units):
        raise ValueError(f"{before} is the binding already ({was.id}): nothing to change")
    # The same binding, saying something else: as whoever binds it now wrote it, and checked only if they
    # check it now (changing a thing through Latris clears its check).
    made = was.model_copy(update={"dataset_id": source.ref, "column": column, "units": units,
                                  "checked": _actor.check(paths.root, checked),
                                  **_actor.written_by(paths.root)})
    said = words(made, entity.label, source.name)
    sha = auto_commit(paths.root, subject=f"Binding changed: {said[:60]}", body=f"id: {made.id}\nwas: {before}",
                      paths=[save(paths, [made if b.id == was.id else b for b in bindings])])
    return made, sha


def remove_binding(ref: str, *, root: Path | None = None) -> tuple[Binding, str]:
    """Take a binding away. The evidence about it describes it and goes with it; what was argued about it
    (assumptions, decisions, questions, challenges, sign-offs) stays, as history."""
    from latris.operations import provenance as _entries

    paths = require_project(root)
    bindings, labels = load(paths), factor_labels(paths)
    binding = _find(ref, bindings, labels)
    said = words(binding, labels.get(binding.factor_id), dataset_name(paths, binding.dataset_id))
    touched = [save(paths, [b for b in bindings if b.id != binding.id])]
    evidence_file, _ = _entries.drop_evidence_about(paths, {binding.id})
    if evidence_file is not None:
        touched.append(evidence_file)
    sha = auto_commit(paths.root, subject=f"Binding removed: {said[:60]}", body=f"id: {binding.id}",
                      paths=touched)
    return binding, sha
