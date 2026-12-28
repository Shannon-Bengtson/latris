"""Everything recorded about one thing, or the register of every entry (``latris provenance``,
``GET /api/provenance``): what an editor draws one panel from, for every kind of thing."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.provenance_view import Block, EntryView
from latris.operations.spec import Arg, OpContext, Opt, operation


class ProvenanceInput(BaseModel):
    target: str | None = Arg(None, help="A factor's label or ID, a link as 'From -> To', or another thing's ID. "
                                        "Omit for the register.")
    attribute: str | None = Opt(None, "--attribute", "-a", help="Narrow to one claim about it (e.g. polarity), or to "
                                "one value it holds (e.g. sd:constant): the value's own origin and check.")
    model: bool = Opt(False, "--model", help="What is recorded about the model as a whole.")
    kind: str | None = Opt(None, "--kind", "-k", help="In the register, only this kind of entry.")
    open_only: bool = Opt(False, "--open", help="In the register, leave out closed entries.")


@operation("provenance", cli="provenance", route=("GET", "/api/provenance"), step="references",
           output=list[EntryView] | Block,
           examples=[{}, {"target": "Workload"}, {"target": "Workload -> Burnout", "attribute": "polarity"},
                     {"model": True}, {"kind": "assumption", "open_only": True}])
def provenance(inp: ProvenanceInput, ctx: OpContext) -> list[EntryView] | Block:
    """Everything recorded about one thing: where it came from, whether a person has checked it, the reason
    for it, and each entry about it. With no target, the register of every entry in the project.

    With --attribute naming a value a factor or link holds (sd:constant, bn:cpt), the origin, the check and
    the rung are the value's own, not the factor's or link's (`latris mature review <factor> --attribute
    <value>` checks it)."""
    from latris.operations import provenance_view

    if inp.target is None and not inp.model:
        return provenance_view.register(inp.kind, standing_only=inp.open_only, root=ctx.root)
    return provenance_view.block(inp.target, attribute=inp.attribute, root=ctx.root)
