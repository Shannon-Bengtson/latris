"""A model type's view of the model map: projecting it, its model-specific attributes (a CLD link's polarity,
an FCM link's weight) and its factors' roles (``latris view …``, ``/api/views``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.schema import Mapping, View

STEP = "build.structure"


def _type_with(field: str) -> str:
    """The first stable model type that has ``field`` (model attributes, roles), for the examples: no type
    is named in shared code."""
    from latris.schema.model_types import list_model_types

    return next(t.id for t in list_model_types() if t.availability == "stable" and getattr(t, field))


def _first_stable() -> str:
    from latris.schema.model_types import list_model_types

    return next(t.id for t in list_model_types() if t.availability == "stable")


def _attribute_examples() -> list[dict[str, Any]]:
    from latris.schema.model_types import get_model_type

    model_type = _type_with("model_attributes")
    return [{"model_type": model_type, "attribute": get_model_type(model_type).model_attributes[0]}]


class ModelTypeInput(BaseModel):
    model_type: str = Arg(help="The model type (`latris capabilities` lists them).")


@operation("view.project", cli="view project", route=("POST", "/api/views/{model_type}/project"), step=STEP,
           mutates=True, output=View, examples=lambda: [{"model_type": _first_stable()}])
def project(inp: ModelTypeInput, ctx: OpContext) -> Done[View]:
    """Project the current mappings into the model type's view: the factors and links it reads."""
    from latris.operations.views import project_view

    return Done(project_view(inp.model_type, root=ctx.root), None)


@operation("view.auto-project", cli="view auto-project", route=("POST", "/api/views/{model_type}/auto-project"),
           step=STEP, mutates=True, output=list[Mapping], examples=lambda: [{"model_type": _first_stable()}])
def auto_project(inp: ModelTypeInput, ctx: OpContext) -> Done[list[Mapping]]:
    """Put every factor and link not yet in the view in it (except what's been left out), and project it.
    Gives the mappings it made."""
    from latris.operations.views import auto_project as auto

    return Done(auto(inp.model_type, root=ctx.root), None)


class SetInput(BaseModel):
    model_type: str = Arg(help="Model type the attribute belongs to.")
    target: str = Arg(help="Node ID/label or edge ID (or 'From -> To').")
    attribute: str = Arg(help="Model-specific attribute (`latris capabilities <type>` lists them).")
    value: str = Arg(help="Its value.")
    rationale: str | None = Opt(None, "--rationale", help="Why this value, e.g. the story behind a polarity. "
                                                         "Omitted: the stored reason is kept; blank: removed.")


class ViewAttributeSet(BaseModel):
    target_id: str
    model_type: str
    attribute: str
    value: str


def _set_examples() -> list[dict[str, Any]]:
    (given,) = _attribute_examples()
    return [{**given, "target": "Workload -> Burnout", "value": "+", "rationale": "More work, more burnout."}]


@operation("view.set", cli="view set", route=("PUT", "/api/views/{model_type}/attributes/{target}/{attribute}"),
           step=STEP, mutates=True, output=ViewAttributeSet, examples=_set_examples)
def set_(inp: SetInput, ctx: OpContext) -> Done[ViewAttributeSet]:
    """Set a model-specific attribute, such as a CLD link's polarity.

    Put ``--`` before a negative number so it isn't read as an option:
    ``latris view set fcm <edge> weight -- -0.7``.
    """
    from latris.operations.view_attributes import set_view_attribute

    target_id, sha = set_view_attribute(inp.target, inp.model_type, inp.attribute, inp.value,
                                        rationale=inp.rationale, root=ctx.root)
    return Done(ViewAttributeSet(target_id=target_id, model_type=inp.model_type, attribute=inp.attribute,
                                 value=inp.value), sha)


def _attribute_sets() -> Any:
    """The file a model-specific attribute's values are kept in: one of the attribute set models the model types
    register (``operations/activation.py``), whichever the attribute has."""
    import functools
    import operator

    import latris.operations._activations  # noqa: F401 — fills the registry
    from latris.operations.activation import ATTR_SET_MODELS

    return functools.reduce(operator.or_, dict.fromkeys(ATTR_SET_MODELS.values()))


class AttributesInput(BaseModel):
    model_type: str = Arg(help="Model type the attribute belongs to.")
    attribute: str = Arg(help="Model-specific attribute.")


@operation("view.attributes", cli="view attributes",
           route=("GET", "/api/views/{model_type}/attributes/{attribute}"), step=STEP, output=_attribute_sets(),
           examples=_attribute_examples)
def attributes(inp: AttributesInput, ctx: OpContext) -> BaseModel:
    """The values a model-specific attribute holds, one entry per factor or link that has one."""
    from latris.operations.view_attributes import get_view_attributes

    return get_view_attributes(inp.model_type, inp.attribute, root=ctx.root)


class RoleInput(BaseModel):
    model_type: str = Arg(help="Model type the role belongs to.")
    target: str = Arg(help="Node ID or label.")
    role: str = Arg(help="Role in that view, e.g. outcome (`latris capabilities <type>` lists them).")


class RoleAssigned(BaseModel):
    target_id: str
    model_type: str
    role: str


def _role_examples() -> list[dict[str, Any]]:
    from latris.schema.model_types import get_model_type

    model_type = _type_with("allowed_roles")
    return [{"model_type": model_type, "target": "Burnout", "role": get_model_type(model_type).allowed_roles[0]}]


@operation("view.role", cli="view role", route=("PUT", "/api/views/{model_type}/roles/{target}"),
           step="formalise.definitions", mutates=True, output=RoleAssigned, examples=_role_examples)
def role(inp: RoleInput, ctx: OpContext) -> Done[RoleAssigned]:
    """Give a factor a role in a view, e.g. mark the outcome the model explains.

    Marking the outcome keeps it out of the intervention points the report suggests.
    """
    from latris.operations.view_roles import set_role

    target_id, sha = set_role(inp.target, inp.model_type, inp.role, root=ctx.root)
    return Done(RoleAssigned(target_id=target_id, model_type=inp.model_type, role=inp.role), sha)
