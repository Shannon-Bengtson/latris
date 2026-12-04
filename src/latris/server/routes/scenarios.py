"""Saved scenarios of every model type: list them, rename one. Setting and removing a scenario are its
model type's own routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from latris.operations import scenarios as ops
from latris.server.deps import Root

router = APIRouter(prefix="/api/scenarios", tags=["scenarios"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "formalise.scenarios"


class RenameRequest(BaseModel):
    scenario: str  # its name or ID
    new_name: str


@router.get("")
def list_scenarios(root: Root) -> dict[str, Any]:
    return {"result": ops.list_scenarios(root=root)}


@router.post("/rename")
def rename_scenario(body: RenameRequest, root: Root) -> dict[str, Any]:
    """Rename a saved scenario; entries about it and results that ran it stay with it."""
    renamed, sha = ops.rename_scenario(body.scenario, body.new_name, root=root)
    return {"result": renamed.model_dump(mode="json"), "commit_sha": sha}
