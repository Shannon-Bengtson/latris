"""Links (edges) of the model map: adding, listing, retyping and removing them (``latris edge …``,
``/api/edges``). A link's meaning comes from the model type (``ModelTypeSpec.default_edge_kind``)."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs.node import Removed, _left
from latris.schema import Edge, EdgeKind

STEP = "build.structure"
QUERY_HELP = "Edge ID or prefix, or 'From -> To' (labels)."
KIND_HELP = ("relation (a general link) | causal | dependency | temporal | decomposition | conditional | "
             "informational | flow | support | logical | association.")


class EdgeAddInput(BaseModel):
    from_node: str = Arg(help="Source: node ID, prefix, or label.", metavar="FROM")
    to_node: str = Arg(help="Target: node ID, prefix, or label.", metavar="TO")
    kind: EdgeKind | None = Opt(None, "--kind", "-k", help=KIND_HELP + " Default: a general link, until the "
                                "project has a model type; then that type's own (causal in the causal types, "
                                "dependency in an equation model, logical in a fault tree, support in an argument "
                                "map).")


@operation("edge.add", cli="edge add", route=("POST", "/api/edges"), step=STEP, mutates=True, output=Edge,
           examples=[{"from_node": "Burnout", "to_node": "Season"},
                     {"from_node": "Rain", "to_node": "Season", "kind": "association"}])
def add(inp: EdgeAddInput, ctx: OpContext) -> Done[Edge]:
    """Link two nodes."""
    from latris.operations.edges import add_edge

    edge, sha = add_edge(inp.from_node, inp.to_node, kind=inp.kind, root=ctx.root)
    return Done(edge, sha)


@operation("edge.list", cli="edge list", route=("GET", "/api/edges"), step=STEP, output=list[Edge], examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[Edge]:
    """Every link."""
    from latris.operations.edges import list_edges

    return list_edges(ctx.root)


class RetypeInput(BaseModel):
    query: str = Arg(help=QUERY_HELP)
    new_kind: EdgeKind = Arg(help=KIND_HELP)


@operation("edge.retype", cli="edge retype", route=("PATCH", "/api/edges/{query}/kind"), step=STEP, mutates=True,
           output=Edge, examples=[{"query": "Workload -> Burnout", "new_kind": "association"}])
def retype(inp: RetypeInput, ctx: OpContext) -> Done[Edge]:
    """Change what kind of link it is."""
    from latris.operations.edges import retype_edge

    edge, sha = retype_edge(inp.query, inp.new_kind, root=ctx.root)
    return Done(edge, sha)


class RemoveInput(BaseModel):
    query: str = Arg(help=QUERY_HELP)
    rationale: str | None = Opt(None, "--rationale", help="Why it goes (kept in the commit).")


@operation("edge.remove", cli="edge remove", route=("DELETE", "/api/edges/{query}"), step=STEP, mutates=True,
           output=Removed, examples=[{"query": "Workload -> Burnout"}])
def remove(inp: RemoveInput, ctx: OpContext) -> Done[Removed]:
    """Remove a link, and everything recorded about it."""
    from latris.operations.edges import remove_edge

    edge, sha = remove_edge(inp.query, rationale=inp.rationale, root=ctx.root)
    return Done(Removed(node_ids=[], edge_ids=[edge.id], records_left=_left(ctx, [edge.id])), sha)
