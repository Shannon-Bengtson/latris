"""The one resolver for what a provenance entry is about.

Every operation, route and chat operation that takes a target passes what it
was given through ``resolve`` and stores the ``Address`` it returns, so an
entry is never written about something that isn't there (a typo, a label kept
as text, an attribute the thing doesn't have). The kinds of target are the
registry in ``schema/targets.py``; ``tests/operations/test_targets.py``
holds the entry writers to this module.

``operations/_resolve.py`` stays what it is: how a factor or a link is found
by label, "From -> To", ID or prefix. This module uses it for those two kinds
and adds the others: each by its ID or enough of its start, and a source, a
dataset or a step of a recipe also by the name a person knows it by (its
citation key, its name, ``<recipe>/<step>``).
Where a name could be two things, ``resolve`` says so and asks for the kind
(``dataset:Survey``).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from latris.operations._resolve import ResolveError
from latris.operations._resolve import resolve_target as _resolve_element
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import iter_jsonl, load_model
from latris.schema import Substrate
from latris.schema.targets import FACTOR, LINK, PROJECT, TARGET_KINDS, TargetKind, target_kind

MIN_PREFIX = 4  # characters of an ID after its kind, as for a factor or a link (operations/_resolve.py)


@dataclass(frozen=True)
class Address:
    """A resolved target: its kind, its stable ID (None for the project) and the attribute named, if any."""

    kind: str
    target_id: str | None
    attribute: str | None = None


def _paths(root: Path | ProjectPaths | None) -> ProjectPaths:
    return root if isinstance(root, ProjectPaths) else require_project(root)


def _substrate(paths: ProjectPaths) -> Substrate:
    return load_model(Substrate, paths.conceptual_yaml)


# -- finding the kinds that aren't in the model map --------------------------------------------------------


def _finding_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.schema import Finding

    if not paths.findings_jsonl.exists():
        return {}
    return {f.id: f.statement for f in iter_jsonl(Finding, paths.findings_jsonl)}


def _mapping_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.schema import MappingRegistry

    if not paths.mappings_yaml.exists():
        return {}
    # A mapping is addressed by its ID in the view (``l3_id``), which several views may share.
    return {m.l3_id: f"{m.l3_id} in {m.l3_view}" for m in load_model(MappingRegistry, paths.mappings_yaml).entries}


def _milestone_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.schema import MilestoneLog

    if not paths.milestones_yaml.exists():
        return {}
    return {m.id: m.name for m in load_model(MilestoneLog, paths.milestones_yaml).entries}


def _version_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.schema import LineageNode

    if not paths.lineage_node_yaml.exists():
        return {}
    node = load_model(LineageNode, paths.lineage_node_yaml)
    return {node.id: node.name}


def _references(paths: ProjectPaths) -> list:
    from latris.schema.references import ReferenceLibrary

    if not paths.references_yaml.exists():
        return []
    return load_model(ReferenceLibrary, paths.references_yaml).entries


def _source_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.schema.references import source_name

    return {r.id: source_name(r) for r in _references(paths)}


def _datasets(paths: ProjectPaths) -> list:
    from latris.schema.datasets import DatasetLibrary

    if not paths.data_datasets_yaml.exists():
        return []
    return load_model(DatasetLibrary, paths.data_datasets_yaml).entries


def _dataset_ids(paths: ProjectPaths) -> dict[str, str]:
    return {d.id: d.name for d in _datasets(paths)}


def result_name(run: object) -> str:
    """A result for a reader: its analysis and the day it was run ("Simulation, 2026-12-04")."""
    from latris.operations.analysis_results import result_surfaces
    from latris.schema.ids import id_timestamp

    titles = {s.kind: s.title for s in result_surfaces()}
    kind, algorithm, run_id = (getattr(run, a) for a in ("result_kind", "algorithm", "id"))
    return f"{titles.get(kind) or algorithm}, {id_timestamp(run_id).date().isoformat()}"


def _result_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.schema.analysis import AnalysisRun

    if not paths.analysis_runs_jsonl.exists():
        return {}
    return {r.id: result_name(r) for r in iter_jsonl(AnalysisRun, paths.analysis_runs_jsonl)}


def _scenarios(paths: ProjectPaths) -> list:
    from latris.operations.scenarios import saved

    return [s for _model_type, s in saved(paths)]


def _scenario_ids(paths: ProjectPaths) -> dict[str, str]:
    return {s.id: s.name for s in _scenarios(paths)}


def _test_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.schema.model_tests import ModelTestRegister

    if not paths.tests_yaml.exists():
        return {}
    return {t.id: t.statement for t in load_model(ModelTestRegister, paths.tests_yaml).tests}


def _threshold_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.operations._thresholds import names_of

    return names_of(paths)


def _binding_ids(paths: ProjectPaths) -> dict[str, str]:
    from latris.operations._bindings import names_of

    return names_of(paths)


def _steps(paths: ProjectPaths) -> list[tuple[str, str, str]]:
    """(step ID, recipe name, step name) of every step of every recipe, read from the recipes' files."""
    from latris.schema.recipes import Recipe

    if not paths.data_recipes_dir.is_dir():
        return []
    recipes = [load_model(Recipe, file) for file in sorted(paths.data_recipes_dir.glob("*.yaml"))]
    return [(step.id, recipe.name, step.name) for recipe in recipes for step in recipe.steps]


def step_name(recipe: str, step: str) -> str:
    """A step for a reader, and what a person types to name it: ``<recipe>/<step>``."""
    return f"{recipe}/{step}"


def _step_ids(paths: ProjectPaths) -> dict[str, str]:
    return {step_id: step_name(recipe, step) for step_id, recipe, step in _steps(paths)}


def _step_names(paths: ProjectPaths) -> dict[str, str]:
    return {step_name(recipe, step).lower(): step_id for step_id, recipe, step in _steps(paths)}


# Kind name → {id: name for a reader}, for the kinds found by ID. Tried in this order.
_STORES = {
    "mapping": _mapping_ids,
    "finding": _finding_ids,
    "milestone": _milestone_ids,
    "version": _version_ids,
    "source": _source_ids,
    "dataset": _dataset_ids,
    "result": _result_ids,
    "scenario": _scenario_ids,
    "test": _test_ids,
    "threshold": _threshold_ids,
    "step": _step_ids,
    "binding": _binding_ids,
}


def _source_names(paths: ProjectPaths) -> dict[str, str]:
    return {r.bibkey: r.id for r in _references(paths)}


def _dataset_names(paths: ProjectPaths) -> dict[str, str]:
    return {d.name.lower(): d.id for d in _datasets(paths)}


def _scenario_names(paths: ProjectPaths) -> dict[str, str]:
    """Scenario name → ID. Two model types can each save a scenario under one name: that name then
    names neither, and asking for it says so."""
    from latris.operations.scenarios import saved

    held: dict[str, list[tuple[str, str]]] = {}
    for model_type, s in saved(paths):
        held.setdefault(s.name.lower(), []).append((model_type, s.id))
    return {name: _OneOfSeveral(name, found) if len(found) > 1 else found[0][1] for name, found in held.items()}


class _OneOfSeveral(str):
    """A name several scenarios share: looking it up refuses, naming them."""

    def __new__(cls, name: str, found: list[tuple[str, str]]) -> _OneOfSeveral:
        self = super().__new__(cls, name)
        self.found = found  # type: ignore[attr-defined]
        return self


# Kind name → {what a person calls one: its id}, for the kinds a person knows by a name that isn't in the
# model map: a source by its citation key, a dataset or a scenario by its name (any case), a step as
# ``<recipe>/<step>``.
_NAMED: dict[str, tuple] = {
    "source": (_source_names, lambda q: q),
    "dataset": (_dataset_names, str.lower),
    "scenario": (_scenario_names, str.lower),
    "step": (_step_names, str.lower),
}
assert {FACTOR.name, LINK.name, PROJECT.name} | set(_STORES) == {k.name for k in TARGET_KINDS}, (
    "every target kind in schema/targets.py needs a way to be found here"
)


# -- attributes --------------------------------------------------------------------------------------------


def _value_attributes() -> tuple[set[str], set[str]]:
    """(model type ids, the attribute names any model type declares for an element)."""
    from latris.schema.model_types import MODEL_TYPE_REGISTRY

    names: set[str] = set()
    for spec in MODEL_TYPE_REGISTRY.values():
        names.update(spec.model_attributes)
    return set(MODEL_TYPE_REGISTRY), names


def _values_of(model_type: str) -> tuple[str, ...]:
    """The values a factor or link holds in ``model_type``, as the type declares them."""
    from latris.schema.model_types import MODEL_TYPE_REGISTRY

    spec = MODEL_TYPE_REGISTRY[model_type]
    return tuple(dict.fromkeys((*spec.values, *spec.model_attributes)))


def check_attribute(kind: TargetKind, attribute: str | None) -> str | None:
    """``attribute`` if a thing of this kind can have it; ValueError naming what it can have otherwise."""
    if attribute is None or not attribute.strip():
        return None
    attribute = attribute.strip()
    if attribute in kind.attributes:
        return attribute
    if kind.holds_values:
        model_types, declared = _value_attributes()
        if attribute in declared:
            return attribute
        model_type, sep, name = attribute.partition(":")
        if sep and model_type in model_types:
            # "sd:constant", or with what narrows it further ("event_tree:probability:pump=fails").
            held = _values_of(model_type)
            if name.partition(":")[0] in held:
                return attribute
            can = ", ".join(f"{model_type}:{v}" for v in held) or "none"
            raise ValueError(f"{kind.words} holds no {attribute!r}. In that model type it can hold: {can}.")
    if kind.per_model_type:
        name, sep, model_type = attribute.partition(":")
        if sep and name in kind.per_model_type:
            if model_type in _value_attributes()[0]:
                return attribute
            raise ValueError(f"{attribute!r} names no model type: {model_type!r} isn't one.")
    allowed = ", ".join(kind.attributes) or "none"
    more = (
        "; or a value it holds, named by its model type's attribute (polarity, weight) or written with the "
        "model type (sd:constant)"
        if kind.holds_values
        else "; or its choice of a model type or that type's settings (model_type:bn, settings:bn)"
        if kind.per_model_type
        else ""
    )
    raise ValueError(f"{kind.words} has no attribute {attribute!r}. It can be: {allowed}{more}.")


# -- the resolver ------------------------------------------------------------------------------------------


def resolve(
    query: str | None,
    root: Path | ProjectPaths | None = None,
    *,
    attribute: str | None = None,
    substrate: Substrate | None = None,
) -> Address:
    """The address ``query`` names, with ``attribute`` checked against its kind.

    ``query`` may be nothing (the model as a whole), a factor's label, a link as "From -> To", a full ID
    or an unambiguous prefix of a factor's or link's ID, or the full ID of a finding, mapping, milestone
    or version. Raises ``ResolveError`` (a ValueError) when nothing matches or more than one thing does.
    """
    paths = _paths(root)
    if query is None or not query.strip():
        return Address(PROJECT.name, None, check_attribute(PROJECT, attribute))
    query = query.strip()
    substrate = substrate if substrate is not None else _substrate(paths)
    named_kind, sep, rest = query.partition(":")
    if sep and rest.strip() and named_kind.strip().lower() in _KIND_NAMES:
        try:  # "dataset:Survey": the kind is said, so only that kind is looked in
            found = _find(rest.strip(), paths, substrate, only=named_kind.strip().lower())
        except ResolveError as not_that_kind:
            try:  # ... unless the whole text is itself a name ("Outcome: mortality" is a factor's label)
                found = _find(query, paths, substrate)
            except ResolveError:
                raise not_that_kind from None
    else:
        found = _find(query, paths, substrate)
    kind = target_kind(found[0])
    return Address(kind.name, found[1], check_attribute(kind, attribute))


_KIND_NAMES = {k.name for k in TARGET_KINDS if k.id_kind is not None}
_ALL_WORDS = [k.words for k in TARGET_KINDS if k.id_kind is not None]
_WORDS = ", ".join(_ALL_WORDS[:-1]) + " or " + _ALL_WORDS[-1]


def _by_name(query: str, paths: ProjectPaths, only: str | None) -> list[tuple[str, str]]:
    """(kind, id) of each source or dataset a person calls ``query``."""
    found = []
    for name, (names_of, normal) in _NAMED.items():
        if only in (None, name):
            target_id = names_of(paths).get(normal(query))
            if isinstance(target_id, _OneOfSeveral):
                which = ", ".join(f"{i} ({model_type})" for model_type, i in target_id.found)  # type: ignore[attr-defined]
                raise ValueError(f"{len(target_id.found)} scenarios are called {query!r}; "  # type: ignore[attr-defined]
                                 f"name one by its ID (`latris scenario list`): {which}")
            if target_id is not None:
                found.append((name, target_id))
    return found


def _by_id(query: str, paths: ProjectPaths, only: str | None) -> list[tuple[str, str]]:
    """(kind, id) of everything outside the model map whose ID ``query`` is, or starts."""
    stores = {name: ids(paths) for name, ids in _STORES.items() if only in (None, name)}
    exact = [(name, query) for name, ids in stores.items() if query in ids]
    id_kind, sep, start = query.partition("_")
    if exact or not sep or len(start) < MIN_PREFIX:
        return exact[:1]  # an ID names one thing; an earlier store wins where IDs are shared (a mapping's)
    return [(name, i) for name, ids in stores.items() if target_kind(name).id_kind == id_kind
            for i in ids if i.startswith(query)]


def _find(query: str, paths: ProjectPaths, substrate: Substrate, only: str | None = None) -> tuple[str, str]:
    """(kind, id) of the one thing ``query`` names, among every kind or ``only`` the one said."""
    found: list[tuple[str, str]] = []
    element_error: ResolveError | None = None
    if only in (None, FACTOR.name, LINK.name):
        try:
            target_id = _resolve_element(query, substrate)
            kind = FACTOR if any(e.id == target_id for e in substrate.entities) else LINK
            if only in (None, kind.name):
                found.append((kind.name, target_id))
        except ResolveError as not_an_element:
            element_error = not_an_element
    if not found:
        found += _by_id(query, paths, only)
    found += [f for f in _by_name(query, paths, only) if f not in found]
    if len(found) == 1:
        return found[0]
    if found:
        kinds = [k for k, _ in found]
        if len(set(kinds)) == 1:
            raise ResolveError(f"{query!r} starts the ID of {len(found)} {kinds[0]}s; give more of it")
        say = " or ".join(f"`{k}:{query}`" for k in dict.fromkeys(kinds))
        words = " and ".join(target_kind(k).words for k in dict.fromkeys(kinds))
        raise ResolveError(f"{query!r} names {words}; say which: {say}")
    if element_error is not None and not str(element_error).startswith("nothing matches"):
        raise element_error  # an ambiguous label or prefix, or "A -> B" naming no link or several: say that
    if only is not None:
        raise ResolveError(f"nothing matches {query!r}: not {target_kind(only).words}")
    raise ResolveError(f"nothing matches {query!r}: not {_WORDS}")


def resolve_id(
    query: str | None,
    root: Path | ProjectPaths | None = None,
    *,
    attribute: str | None = None,
    substrate: Substrate | None = None,
) -> str | None:
    """``resolve(...).target_id``: what an entry stores."""
    return resolve(query, root, attribute=attribute, substrate=substrate).target_id


def exists(target_id: str | None, root: Path | ProjectPaths | None = None) -> bool:
    """Whether ``target_id`` (a full ID, or None for the project) names something in the project now."""
    if target_id is None:
        return True
    paths = _paths(root)
    substrate = _substrate(paths)
    if any(e.id == target_id for e in substrate.entities) or any(e.id == target_id for e in substrate.edges):
        return True
    return any(target_id in ids(paths) for ids in _STORES.values())


def names(root: Path | ProjectPaths | None = None) -> dict[str, str]:
    """Every target's ID → its name for a reader (a factor's label, a link as "A → B", a finding's statement)."""
    paths = _paths(root)
    substrate = _substrate(paths)
    labels = {e.id: e.label for e in substrate.entities}
    out: dict[str, str] = {}
    for ids in reversed(list(_STORES.values())):  # an earlier store wins where IDs are shared
        out.update(ids(paths))
    out.update(labels)
    for edge in substrate.edges:
        out[edge.id] = f"{labels.get(edge.from_id, edge.from_id)} → {labels.get(edge.to_id, edge.to_id)}"
    return out


def name_of(
    target_id: str | None,
    root: Path | ProjectPaths | None = None,
    *,
    attribute: str | None = None,
    known: dict[str, str] | None = None,
) -> str:
    """What to call a target for a reader. A target no longer in the project is named as that, by its kind."""
    if target_id is None:
        base = PROJECT.words
    else:
        known = known if known is not None else names(root)
        if target_id in known:
            base = known[target_id]
        else:
            from latris.schema.targets import kind_of_id

            kind = kind_of_id(target_id)
            base = f"{kind.words} since removed" if kind else f"{target_id!r}, which names nothing"
    return f"{base} ({attribute})" if attribute else base
