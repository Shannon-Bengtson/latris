"""Mapping registry operations — which factors and links are in which model type's view.

Every factor and link is in every chosen model type unless a person leaves it out: opening a type adds
whatever isn't mapped yet (``views.auto_project``), except what's been left out, which is recorded so it
stays out. Mapping an element again puts it back. Every mutation auto-commits.
"""

from __future__ import annotations

from pathlib import Path

from latris.operations._actor import check
from latris.operations._resolve import resolve_target as _resolve_l2_id
from latris.operations.commit import auto_commit
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import LeftOut, Mapping, MappingRegistry, Substrate
from latris.schema.common import default_origin


def _load(root: Path | None):
    paths = require_project(root)
    registry = load_model(MappingRegistry, paths.mappings_yaml)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    return paths, registry, substrate


def map_to_view(
    l2_query: str,
    view_kind: str,
    *,
    l3_id: str | None = None,
    ai_proposed: bool = False,
    root: Path | None = None,
) -> tuple[Mapping, str]:
    """Map a substrate element to a view (putting it back if it was left out). Returns (Mapping, commit_sha).

    Putting an element back into a view that still reads the whole map maps the rest of the map with it
    (``_rest_of_the_map``), so the view is what it was before the element was left out.

    A mapping an AI proposed lands unchecked, with ``origin="ai-proposed"``; one a person makes
    is checked by them in making it.
    """
    paths, registry, substrate = _load(root)
    l2_id = _resolve_l2_id(l2_query, substrate)
    effective_l3_id = l3_id or l2_id

    # Check for duplicate
    for m in registry.entries:
        if m.l2_id == l2_id and m.l3_view == view_kind:
            raise ValueError(f"{l2_id} is already mapped to {view_kind}")

    mapping = Mapping(
        l2_id=l2_id,
        l3_view=view_kind,
        l3_id=effective_l3_id,
        origin="ai-proposed" if ai_proposed else "human-direct",
        checked=None if ai_proposed or default_origin() != "human-direct" else check(paths.root),
    )
    rest = _rest_of_the_map(paths, registry, substrate, mapping)
    registry.entries.append(mapping)
    registry.entries.extend(rest)
    registry.left_out = [x for x in registry.left_out if not (x.l2_id == l2_id and x.l3_view == view_kind)]
    dump_model(registry, paths.mappings_yaml)
    sha = auto_commit(
        paths.root,
        subject=f"Map {l2_id[:20]} to {view_kind}",
        body=None,
        provenance="human-authored",
        paths=[paths.mappings_yaml],
    )
    return mapping, sha


def _rest_of_the_map(paths, registry: MappingRegistry, substrate: Substrate, back: Mapping) -> list[Mapping]:  # noqa: ANN001
    """The mappings that go with ``back``, which puts an element back into a view that still reads the whole map.

    A model type nothing is mapped to is the whole map, but for what was left out of it; once it has a
    mapping it is what is mapped to it (``operations/membership.py``). So the one mapping that puts an
    element back would make the type that element alone. Everything else the type was reading is mapped
    with it, as opening the type does (``views.auto_project``), and the type is the whole map again but
    for what is still left out. Empty in every other case: the element wasn't left out, or the type
    already has mappings or members of its own.

    They are as ``back`` is: proposed by an AI and unchecked when it is, checked by the person who made it
    when a person did. Nothing here records a check no person made."""
    from latris.operations import membership

    l2_id, view_kind = back.l2_id, back.l3_view
    if not registry.is_left_out(l2_id, view_kind) or not membership.reads_whole_map(paths, view_kind):
        return []
    out = {x.l2_id for x in registry.left_out if x.l3_view == view_kind}
    ids = [e.id for e in substrate.entities] + [e.id for e in substrate.edges]
    return [Mapping(l2_id=i, l3_view=view_kind, l3_id=i, origin=back.origin, checked=back.checked)
            for i in ids if i != l2_id and i not in out]


def map_all(l2_ids: list[str], view_kind: str, *, root: Path | None = None) -> tuple[list[Mapping], str | None]:
    """Map each of ``l2_ids`` (substrate IDs not yet in the view) to it, in one write of the mappings file and
    one commit, so a reader never sees part of them (#182). Returns (the mappings, commit_sha); no IDs, no
    write."""
    if not l2_ids:
        return [], None
    paths, registry, _ = _load(root)
    already = {m.l2_id for m in registry.entries if m.l3_view == view_kind}
    if dup := next((i for i in l2_ids if i in already), None):
        raise ValueError(f"{dup} is already mapped to {view_kind}")
    checked = None if default_origin() != "human-direct" else check(paths.root)
    created = [Mapping(l2_id=i, l3_view=view_kind, l3_id=i, origin="human-direct", checked=checked) for i in l2_ids]
    registry.entries.extend(created)
    ids = set(l2_ids)
    registry.left_out = [x for x in registry.left_out if not (x.l2_id in ids and x.l3_view == view_kind)]
    dump_model(registry, paths.mappings_yaml)
    sha = auto_commit(
        paths.root,
        subject=f"Map {len(created)} element(s) to {view_kind}",
        body=None,
        provenance="human-authored",
        paths=[paths.mappings_yaml],
    )
    return created, sha


def leave_out(
    l2_query: str,
    view_kind: str,
    *,
    rationale: str | None = None,
    root: Path | None = None,
) -> tuple[LeftOut, str]:
    """Leave a factor or link out of a model type's view, and keep it out (mapping it again puts it back).
    Returns (LeftOut, commit_sha)."""
    paths, registry, substrate = _load(root)
    l2_id = _resolve_l2_id(l2_query, substrate)
    if registry.is_left_out(l2_id, view_kind):
        raise ValueError(f"{l2_id} is already left out of {view_kind}")

    registry.entries = [m for m in registry.entries if not (m.l2_id == l2_id and m.l3_view == view_kind)]
    entry = LeftOut(l2_id=l2_id, l3_view=view_kind, rationale=rationale)
    registry.left_out.append(entry)
    dump_model(registry, paths.mappings_yaml)
    sha = auto_commit(
        paths.root,
        subject=f"Leave {l2_id[:20]} out of {view_kind}",
        body=rationale,
        provenance="human-authored",
        paths=[paths.mappings_yaml],
    )
    return entry, sha


def list_mappings(
    view_kind: str | None = None,
    *,
    root: Path | None = None,
) -> list[Mapping]:
    """List mappings, optionally filtered by view_kind."""
    _, registry, _ = _load(root)
    if view_kind is None:
        return list(registry.entries)
    return [m for m in registry.entries if m.l3_view == view_kind]


def list_left_out(view_kind: str | None = None, *, root: Path | None = None) -> list[LeftOut]:
    """What's been left out of a view (of ``view_kind``, or every view)."""
    _, registry, _ = _load(root)
    return [x for x in registry.left_out if view_kind is None or x.l3_view == view_kind]


def approve_mapping(
    l2_query: str,
    view_kind: str,
    *,
    root: Path | None = None,
) -> tuple[Mapping, str]:
    """Accept an existing mapping: record that a person has checked it."""
    paths, registry, substrate = _load(root)
    l2_id = _resolve_l2_id(l2_query, substrate)

    for m in registry.entries:
        if m.l2_id == l2_id and m.l3_view == view_kind:
            m.checked = check(paths.root)
            dump_model(registry, paths.mappings_yaml)
            sha = auto_commit(
                paths.root,
                subject=f"Approve mapping {l2_id[:20]} ↔ {view_kind}",
                body=None,
                provenance="human-authored",
                paths=[paths.mappings_yaml],
            )
            return m, sha

    raise ValueError(f"No mapping found for {l2_id} → {view_kind}")
