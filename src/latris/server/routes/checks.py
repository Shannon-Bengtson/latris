"""Check routes: the handover list (what's left before the model is ready to share), and putting right
broken references between the project's files."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from latris.operations.handover import HandoverReport, handover_check
from latris.operations.integrity import (
    IntegrityProblem,
    check_integrity,
    remove_dangling_rows,
    resolve_unknown_targets,
)
from latris.server.deps import Root

router = APIRouter(prefix="/api/checks", tags=["checks"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "validation"


@router.get("/handover", response_model=HandoverReport)
def handover(root: Root, model_type: str | None = None) -> HandoverReport:
    """What's left before the model is ready to share: each item with what to do, where in the model it is,
    and the factors and links concerned. Ready when the list is empty."""
    return handover_check(model_type=model_type, root=root)


class IntegrityFix(BaseModel):
    removed: int  # rows about factors and links that no longer exist, removed
    resolved: int = 0  # records whose target was kept as text, now pointed at the factor or link it names
    commit_sha: str  # the last commit made; "" when there was nothing to do
    remaining: list[IntegrityProblem]  # what's still broken (needs a person: a duplicate label, an unknown source…)


@router.post("/integrity/fix", response_model=IntegrityFix)
def fix_integrity(root: Root) -> IntegrityFix:
    """Remove the rows left behind by deleted factors and links (one commit; history kept), point records
    whose target was kept as text at the factor or link it names, and say what's still broken."""
    removed, sha = remove_dangling_rows(root=root)
    resolved, resolved_sha = resolve_unknown_targets(root=root)
    return IntegrityFix(
        removed=removed, resolved=resolved, commit_sha=resolved_sha or sha,
        remaining=check_integrity(root=root).errors,
    )
