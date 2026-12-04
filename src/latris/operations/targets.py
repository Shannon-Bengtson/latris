"""The one resolver for what a provenance entry is about.

Every operation, route and chat operation that takes a target passes what it
was given through ``resolve`` and stores the ``Address`` it returns, so an
entry is never written about something that isn't there (a typo, a label kept
as text, an attribute the thing doesn't have). The kinds of target are the
registry in ``schema/targets.py``; ``tests/operations/test_targets_guard.py``
holds the entry writers to this module.

``operations/_resolve.py`` stays what it is: how a factor or a link is found
by label, "From -> To", ID or prefix. This module uses it for those two kinds
and adds the others.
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


# Kind name → {id: name for a reader}, for the kinds found by exact ID. Tried in this order.
_STORES = {
    "mapping": _mapping_ids,
    "finding": _finding_ids,
    "milestone": _milestone_ids,
    "version": _version_ids,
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
        if sep and name and model_type in model_types:
            return attribute
    allowed = ", ".join(kind.attributes) or "none"
    more = (
        "; or a value it holds, named by its model type's attribute (polarity, weight) or written with the "
        "model type (sd:constant)"
        if kind.holds_values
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
    try:
        target_id = _resolve_element(query, substrate)
    except ResolveError as not_an_element:
        for name, ids in _STORES.items():
            if query in ids(paths):
                kind = target_kind(name)
                return Address(kind.name, query, check_attribute(kind, attribute))
        if not str(not_an_element).startswith("nothing matches"):
            raise  # an ambiguous label or prefix, or "A -> B" naming no link or several: say that
        raise ResolveError(
            f"nothing matches {query!r}: not a factor, a link, a finding, a mapping, a milestone or a version"
        ) from None
    kind = FACTOR if any(e.id == target_id for e in substrate.entities) else LINK
    return Address(kind.name, target_id, check_attribute(kind, attribute))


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
