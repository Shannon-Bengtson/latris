"""Moving a factor, link or finding along proposed → reviewed → approved. Approving also records a sign-off
(who approved it, in what role, for what scope) — the audit row for the approval."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from latris.operations import maturity as ops
from latris.schema import Maturity
from latris.server.deps import Root

router = APIRouter(prefix="/api/maturity", tags=["maturity"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "review"


class MaturityRequest(BaseModel):
    target: str  # a factor, link or finding (id or label)
    level: Maturity  # the rung to move it to: proposed, checked or signed-off
    role: str = "Reviewer"  # signing off: the signer's role
    statement: str = "Model"  # signing off: what the sign-off covers
    rationale: str | None = None


@router.post("")
def set_maturity(body: MaturityRequest, root: Root) -> dict[str, Any]:
    """Move the target on the ladder: back to proposed (its check cleared, a standing sign-off withdrawn),
    checked by you, or signed off (a sign-off is written). Returns the rung it is now on."""
    level, sha = ops.set_rung(body.target, body.level, role=body.role, scope=body.statement, notes=body.rationale,
                              root=root)
    return {"result": level, "commit_sha": sha}
