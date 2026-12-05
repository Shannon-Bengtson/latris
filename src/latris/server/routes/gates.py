"""Gate routes: can the model move on to the next stage, and what is left?"""

from __future__ import annotations

from fastapi import APIRouter

from latris.operations import gates as gates_ops
from latris.operations.gates import Gate
from latris.server.deps import Root

router = APIRouter(prefix="/api/gates", tags=["gates"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "checks"


@router.get("", response_model=list[Gate])
def all_gates(root: Root) -> list[Gate]:
    """Every gate, in stage order: its light (a red one holds every gate after it red) and its items."""
    return gates_ops.gates(root=root)


@router.get("/{stage}", response_model=Gate)
def gate(stage: str, root: Root, model_type: str | None = None) -> Gate:
    """The gate into ``stage`` on its own, for ``model_type`` or every model type the project is. The gate
    into ``communicate`` is the handover check: what's left before the model is ready to share."""
    return gates_ops.gate(stage, model_type=model_type, root=root)
