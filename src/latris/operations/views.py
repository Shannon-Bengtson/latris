"""View projection operations — project substrate subsets into formal views.

Every mutation auto-commits.  Validation is registry-driven: the
``ModelTypeSpec`` for each view kind declares structural validators
and required model-specific attributes; how an attribute is stored comes
from the formalism whose links carry it (``Formalism.link_store``).
"""

from __future__ import annotations

import warnings
from pathlib import Path

from latris.operations import formalisms
from latris.operations.commit import auto_commit, bookkeeping
from latris.operations.mappings import map_to_view
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model, load_model_or_default
from latris.schema import (
    Mapping,
    MappingRegistry,
    Substrate,
    View,
)
from latris.schema.model_types import get_model_type

# ---------------------------------------------------------------------------
# Attribute warnings
# ---------------------------------------------------------------------------


def _check_model_attribute(paths, view_kind: str, edge_ids: list[str], attr_name: str) -> list[str]:
    """Warn about elements missing a model-specific attribute. Returns missing IDs."""
    kept = formalisms.link_store(attr_name)
    if kept is None:
        return []
    store = load_model_or_default(kept.set_model, paths.view_attribute_path(view_kind, attr_name))
    has_attr = {e.target_id for e in store.entries if e.attribute == attr_name}
    missing = [eid for eid in edge_ids if eid not in has_attr]
    if missing:
        warnings.warn(
            f"{view_kind.upper()} view: {len(missing)} edge(s) missing {attr_name} attribute: "
            + ", ".join(missing[:5])
            + ("…" if len(missing) > 5 else ""),
            stacklevel=3,
        )
    return missing


def _refuse_cycle(substrate: Substrate, edge_ids: list[str]) -> None:
    """Raise ValueError if the view's causal links form a cycle. Other kinds of link (decision_rule,
    governance, flow, ...) aren't part of the mechanism and don't count."""
    from latris.operations._graph_checks import find_cycle
    from latris.operations.graph_analysis import causal_edges

    wanted = set(edge_ids)
    has_cycle, _ = find_cycle(causal_edges(e for e in substrate.edges if e.id in wanted))
    if has_cycle:
        raise ValueError("DAG view contains a cycle. Remove or redirect edges to make the graph acyclic.")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def project_view(
    view_kind: str,
    *,
    root: Path | None = None,
):
    """Build a view from the current mappings for view_kind. Auto-commits."""
    spec = get_model_type(view_kind)
    if spec.availability != "stable":
        raise ValueError(
            f"Model type {view_kind!r} is not yet available (availability: {spec.availability})."
        )

    paths = require_project(root)
    registry = load_model(MappingRegistry, paths.mappings_yaml)
    substrate = load_model(Substrate, paths.conceptual_yaml)

    entity_id_set = {e.id for e in substrate.entities}
    edge_id_set = {e.id for e in substrate.edges}

    mapped = [m for m in registry.entries if m.l3_view == view_kind]
    entity_ids = [m.l2_id for m in mapped if m.l2_id in entity_id_set]
    # A link is in the view only with both its ends (leaving a factor out takes its links with it).
    ends = {e.id: (e.from_id, e.to_id) for e in substrate.edges}
    members = set(entity_ids)
    edge_ids = [m.l2_id for m in mapped if m.l2_id in edge_id_set and set(ends[m.l2_id]) <= members]

    # A type that must be acyclic refuses a projection with a cycle (the one check made at projection;
    # the rest of ``spec.structural_validators`` are reported by the structure check).
    if "acyclicity" in spec.structural_validators:
        _refuse_cycle(substrate, edge_ids)

    # Registry-driven model-attribute checks (warnings, not blockers)
    for attr_name in spec.model_attributes:
        _check_model_attribute(paths, view_kind, edge_ids, attr_name)

    view = View(kind=view_kind, entity_ids=entity_ids, edge_ids=edge_ids)
    view_path = paths.view_yaml(view_kind)
    if view_path.exists() and load_model(View, view_path) == view:
        return view  # unchanged: no write, so a watcher sees no edit and nothing is committed
    dump_model(view, view_path)
    with bookkeeping():  # a view is derived from the model: never an undo step by itself
        auto_commit(
            paths.root,
            subject=f"Project {view_kind} view ({len(entity_ids)} entities, {len(edge_ids)} edges)",
            body=None,
            provenance="human-authored",
            paths=[view_path],
        )
    return view


def auto_project(
    view_kind: str,
    *,
    root: Path | None = None,
) -> list[Mapping]:
    """Map every substrate element not yet in the view — except what a person left out — then project.
    Returns the mappings created."""
    spec = get_model_type(view_kind)
    if spec.availability != "stable":
        raise ValueError(
            f"Model type {view_kind!r} is not yet available (availability: {spec.availability})."
        )

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    registry = load_model(MappingRegistry, paths.mappings_yaml)
    existing = {(m.l2_id, m.l3_view) for m in registry.entries} | {(x.l2_id, x.l3_view) for x in registry.left_out}

    created: list[Mapping] = []
    with bookkeeping():  # catching a model type up with the model isn't a person's action
        for entity in substrate.entities:
            if (entity.id, view_kind) not in existing:
                mapping, _ = map_to_view(entity.id, view_kind, root=root)
                created.append(mapping)
        for edge in substrate.edges:
            if (edge.id, view_kind) not in existing:
                mapping, _ = map_to_view(edge.id, view_kind, root=root)
                created.append(mapping)

    # Now project the view
    project_view(view_kind, root=root)
    return created
