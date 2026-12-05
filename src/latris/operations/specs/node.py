"""Factors (nodes) of the model map: adding, listing, renaming, retyping and removing them (``latris node …``,
``/api/nodes``)."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema import Entity, EntityKind

STEP = "build.structure"
QUERY_HELP = "Node ID, ID prefix, or label."


class NodeAddInput(BaseModel):
    label: str = Arg(help="Human-readable label for the node.")
    kind: EntityKind = Opt("concept", "--kind", "-k", help="concept | variable | event | actor | state | decision "
                                                           "| hazard")


@operation("node.add", cli="node add", route=("POST", "/api/nodes"), step=STEP, mutates=True, output=Entity,
           examples=[{"label": "Morale", "kind": "state"}])
def add(inp: NodeAddInput, ctx: OpContext) -> Done[Entity]:
    """Add a node (a factor) to the model map."""
    from latris.operations.nodes import add_node

    entity, sha = add_node(inp.label, kind=inp.kind, root=ctx.root)
    return Done(entity, sha)


@operation("node.list", cli="node list", route=("GET", "/api/nodes"), step=STEP, output=list[Entity],
           examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[Entity]:
    """Every node."""
    from latris.operations.nodes import list_nodes

    return list_nodes(ctx.root)


class QueryInput(BaseModel):
    query: str = Arg(help=QUERY_HELP)


@operation("node.show", cli="node show", route=("GET", "/api/nodes/{query}"), step=STEP, output=Entity,
           examples=[{"query": "Workload"}])
def show(inp: QueryInput, ctx: OpContext) -> Entity:
    """One node."""
    from latris.operations.nodes import get_node

    return get_node(inp.query, ctx.root)


class RenameInput(BaseModel):
    query: str = Arg(help=QUERY_HELP)
    new_label: str = Arg(help="New label.")


@operation("node.rename", cli="node rename", route=("PATCH", "/api/nodes/{query}"), step=STEP, mutates=True,
           output=Entity, examples=[{"query": "Burnout", "new_label": "Exhaustion"}])
def rename(inp: RenameInput, ctx: OpContext) -> Done[Entity]:
    """Rename a node's label (its ID stays)."""
    from latris.operations.nodes import rename_node

    entity, sha = rename_node(inp.query, inp.new_label, root=ctx.root)
    return Done(entity, sha)


class RetypeInput(BaseModel):
    query: str = Arg(help=QUERY_HELP)
    new_kind: EntityKind = Arg(help="concept | variable | event | actor | state | decision | hazard")


@operation("node.retype", cli="node retype", route=("PATCH", "/api/nodes/{query}/kind"), step=STEP, mutates=True,
           output=Entity, examples=[{"query": "Burnout", "new_kind": "variable"}])
def retype(inp: RetypeInput, ctx: OpContext) -> Done[Entity]:
    """Change what kind of thing a node is."""
    from latris.operations.nodes import retype_node

    entity, sha = retype_node(inp.query, inp.new_kind, root=ctx.root)
    return Done(entity, sha)


class Removed(BaseModel):
    """What a removal took: the nodes, the links (a node takes its links with it), and the audit records
    (findings, challenges) that now point at nothing, kept as history."""

    node_ids: list[str]
    edge_ids: list[str]
    records_left: list[str]


class RemoveInput(BaseModel):
    query: str = Arg(help=QUERY_HELP)
    rationale: str | None = Opt(None, "--rationale", help="Why it goes (kept in the commit).")


def _left(ctx: OpContext, ids: list[str]) -> list[str]:
    from latris.operations._cascade import records_about
    from latris.repo.project import require_project

    return records_about(require_project(ctx.root), ids)


@operation("node.remove", cli="node remove", route=("DELETE", "/api/nodes/{query}"), step=STEP, mutates=True,
           output=Removed, examples=[{"query": "Season"}, {"query": "Workload"}])
def remove(inp: RemoveInput, ctx: OpContext) -> Done[Removed]:
    """Remove a node, and the links that touch it, and everything recorded about them."""
    from latris.operations.nodes import remove_node

    entity, edges, sha = remove_node(inp.query, rationale=inp.rationale, root=ctx.root)
    return Done(Removed(node_ids=[entity.id], edge_ids=edges, records_left=_left(ctx, [entity.id, *edges])), sha)


class RemoveManyInput(BaseModel):
    nodes: list[str] = Opt([], "--node", help="A node to remove (ID or label; repeatable).")
    edges: list[str] = Opt([], "--edge", help="A link to remove (ID, or 'From -> To'; repeatable).")


@operation("node.remove-many", cli="node remove-many", route=("POST", "/api/nodes/remove"), step=STEP,
           mutates=True, output=Removed, examples=[{"nodes": ["Season"], "edges": ["Workload -> Burnout"]}])
def remove_many(inp: RemoveManyInput, ctx: OpContext) -> Done[Removed]:
    """Remove several nodes and links as one change: one commit, so one undo puts them all back."""
    from latris.operations.nodes import remove_many as remove

    node_ids, edge_ids, sha = remove(inp.nodes, inp.edges, root=ctx.root)
    return Done(Removed(node_ids=node_ids, edge_ids=edge_ids, records_left=_left(ctx, [*node_ids, *edge_ids])), sha)
