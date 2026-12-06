"""A node's or link's description and confidence (``latris attr set``, ``/api/attributes``)."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.attributes import AttributeName
from latris.operations.spec import Arg, Done, OpContext, operation


class SetInput(BaseModel):
    target: str = Arg(help="Node ID/label or edge ID (or 'From -> To').")
    attribute: AttributeName = Arg(help="description | confidence")
    value: str = Arg(help="Its value. Confidence: low | medium | high | quantitative-pending | by-definition (true "
                          "by definition or accounting — needs no source).")


class AttributeSet(BaseModel):
    target_id: str
    attribute: str
    value: str


@operation("attr.set", cli="attr set", route=("PUT", "/api/attributes/{target}/{attribute}"),
           step="build.structure", mutates=True, output=AttributeSet,
           examples=[{"target": "Workload", "attribute": "description", "value": "Hours per volunteer per week."},
                     {"target": "Workload -> Burnout", "attribute": "confidence", "value": "high"}])
def set_(inp: SetInput, ctx: OpContext) -> Done[AttributeSet]:
    """Set a node's or link's description or confidence. (Maturity is `latris mature`.)"""
    from latris.operations.attributes import set_attribute

    target_id, sha = set_attribute(inp.target, inp.attribute, inp.value, root=ctx.root)
    return Done(AttributeSet(target_id=target_id, attribute=inp.attribute, value=inp.value), sha)
