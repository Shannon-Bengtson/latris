"""The model library: textbook models that ship with Latris, to browse and to start a project from.

Browsing needs no project. Loading builds the model into the open project, which must hold no model yet.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter

from latris.operations import library as ops
from latris.server.deps import Root

router = APIRouter(prefix="/api/library", tags=["library"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "project"


@router.get("")
def list_library() -> dict[str, Any]:
    models = [asdict(m) for m in ops.list_library()]
    return {"models": models, "count": len(models)}


@router.get("/loaded")
def loaded(root: Root) -> dict[str, Any]:
    """The library model the open project started from; ``origin`` is null if it didn't start from one."""
    found = ops.origin(root)
    return {"origin": found.model_dump(mode="json") if found else None}


@router.get("/{model_id}")
def get_model(model_id: str) -> dict[str, Any]:
    """One model, with the results it must reproduce."""
    checks = [c.model_dump(mode="json", exclude={"measure"}) for c in ops.get_checks(model_id)]
    return {"model": asdict(ops.get_entry(model_id)), "checks": checks}


@router.post("/{model_id}/load")
def load(model_id: str, root: Root) -> dict[str, Any]:
    """Build the model into the open project (refused once it has factors) and run its analyses."""
    return {"loaded": asdict(ops.load_into_project(model_id, root=root))}
