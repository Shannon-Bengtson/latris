"""Which factors and links are in which model type's view (``latris mapping …``, ``/api/views/mappings``):
put one in (or back), leave one out and keep it out, list them, and accept one an AI proposed. A change
re-projects the view, so it stays current."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.schema import LeftOut, Mapping

STEP = "build.structure"


def _first_stable() -> str:
    from latris.schema.model_types import list_model_types

    return next(t.id for t in list_model_types() if t.availability == "stable")


class MapInput(BaseModel):
    target: str = Arg(help="Model-map factor or link (ID, ID prefix, label, or 'From -> To').")
    model_type: str = Arg(help="The model type.")
    ai_proposed: bool = Opt(False, "--ai-proposed", help="Mark it AI-proposed: unchecked until `mapping approve`.")


@operation("mapping.add", cli="mapping add", route=("POST", "/api/views/mappings"), step=STEP, mutates=True,
           output=Mapping, examples=lambda: [{"target": "Workload", "model_type": _first_stable()}])
def add(inp: MapInput, ctx: OpContext) -> Done[Mapping]:
    """Put a factor or link in a model type's view (back in, if it was left out)."""
    from latris.operations.mappings import map_to_view
    from latris.operations.views import project_view

    mapping, sha = map_to_view(inp.target, inp.model_type, ai_proposed=inp.ai_proposed, root=ctx.root)
    project_view(inp.model_type, root=ctx.root)
    return Done(mapping, sha)


class LeaveOutInput(BaseModel):
    target: str = Arg(help="Model-map factor or link (ID, ID prefix, label, or 'From -> To').")
    model_type: str = Arg(help="The model type to leave it out of.")
    rationale: str | None = Opt(None, "--rationale", "-r", help="Why it doesn't belong in this model type.")


@operation("mapping.leave-out", cli="mapping leave-out", route=("POST", "/api/views/mappings/leave-out"),
           step=STEP, mutates=True, output=LeftOut,
           examples=lambda: [{"target": "Workload", "model_type": _first_stable(), "rationale": "Not in scope."}])
def leave_out(inp: LeaveOutInput, ctx: OpContext) -> Done[LeftOut]:
    """Leave a factor or link out of a model type, and keep it out (`mapping add` puts it back)."""
    from latris.operations.mappings import leave_out as leave
    from latris.operations.views import project_view

    entry, sha = leave(inp.target, inp.model_type, rationale=inp.rationale, root=ctx.root)
    project_view(inp.model_type, root=ctx.root)
    return Done(entry, sha)


class ListInput(BaseModel):
    model_type: str | None = Opt(None, "--model-type", "-v", help="Only this model type's.")


class Mappings(BaseModel):
    mappings: list[Mapping]
    left_out: list[LeftOut]


@operation("mapping.list", cli="mapping list", route=("GET", "/api/views/mappings"), step=STEP, output=Mappings,
           examples=lambda: [{}, {"model_type": _first_stable()}])
def list_(inp: ListInput, ctx: OpContext) -> Mappings:
    """The mappings, and what's been left out, optionally of one model type."""
    from latris.operations.mappings import list_left_out, list_mappings

    return Mappings(mappings=list_mappings(view_kind=inp.model_type, root=ctx.root),
                    left_out=list_left_out(view_kind=inp.model_type, root=ctx.root))


class ApproveInput(BaseModel):
    target: str = Arg(help="Model-map factor or link (ID, ID prefix, label, or 'From -> To').")
    model_type: str = Arg(help="The model type.")


def _approve_examples() -> list[dict[str, Any]]:
    from latris.schema.model_types import list_model_types

    return [{"target": "Burnout", "model_type": [t.id for t in list_model_types() if t.availability == "stable"][1]}]


@operation("mapping.approve", cli="mapping approve", route=("POST", "/api/views/mappings/approve"), step="ai",
           mutates=True, person=True, output=Mapping, examples=_approve_examples)
def approve(inp: ApproveInput, ctx: OpContext) -> Done[Mapping]:
    """Accept an AI-proposed mapping: record that you have checked it."""
    from latris.operations.mappings import approve_mapping

    ctx.require_person("Approving a mapping")
    mapping, sha = approve_mapping(inp.target, inp.model_type, root=ctx.root)
    return Done(mapping, sha)
