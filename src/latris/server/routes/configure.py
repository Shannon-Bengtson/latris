"""Configure endpoints — batch-apply model-specific attributes."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from latris.operations import configure as configure_ops
from latris.server.deps import Root
from latris.server.routes._envelope import Response

router = APIRouter(prefix="/api/configure", tags=["configure"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "composite"
CARRIES = ("build.structure", "formalise.values")


# ---------------------------------------------------------------------------
# Request / response bodies
# ---------------------------------------------------------------------------


class AttributeEntryDef(BaseModel):
    target_id: str
    value: str
    origin: str = "human-direct"
    source_detail: str = ""


class ApplyAttributesRequest(BaseModel):
    model_type: str
    attribute: str
    entries: list[AttributeEntryDef]


class AttributesApplied(Response):
    """The targets given a value (those that already had one are left out) and the commit made."""

    applied_ids: list[str]
    commit_sha: str  # the commit now checked out (the one before, when nothing was applied)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/apply-attributes")
def apply_attributes(body: ApplyAttributesRequest, root: Root) -> AttributesApplied:
    """Batch-apply model-specific attribute values in a single commit."""
    applied_ids, sha = configure_ops.batch_set_view_attributes(
        model_type=body.model_type,
        attribute=body.attribute,
        entries=[e.model_dump() for e in body.entries],
        root=root,
    )
    return AttributesApplied(applied_ids=applied_ids, commit_sha=sha)
