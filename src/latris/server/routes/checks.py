"""Check routes: is the model well-formed? Each model type's structure, references between the project's
files (and putting right what can be), and stores that contradict each other. Facts, with no stage: what a
stage asks is ``/api/gates``."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from latris.operations.checks.integrity import (
    IntegrityProblem,
    check_integrity,
    remove_dangling_rows,
    resolve_unknown_targets,
)
from latris.operations.checks.structure import Structure, all_structures, project_summary, structure
from latris.server.deps import Root

router = APIRouter(prefix="/api/checks", tags=["checks"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "checks"


@router.get("")
def summary(root: Root) -> dict[str, Any]:
    """Two type-free scores (workshop: every factor described; report: every element cited), every model
    type's structure check, and the project-wide gaps."""
    return project_summary(root=root)


@router.get("/structure", response_model=list[Structure])
def structures(root: Root) -> list[Structure]:
    """Every registered model type's structure check: its problems, its score (0–100), whether it's ready."""
    return all_structures(root=root)


@router.get("/structure/{model_type}", response_model=Structure)
def structure_of(model_type: str, root: Root) -> Structure:
    """One model type's structure check."""
    return structure(model_type, root=root)


class Integrity(BaseModel):
    ok: bool  # no errors
    problems: list[IntegrityProblem]


@router.get("/integrity", response_model=Integrity)
def integrity(root: Root) -> Integrity:
    """Does every reference between the project's files resolve? Errors and warnings, each with where."""
    report = check_integrity(root=root)
    return Integrity(ok=report.ok, problems=report.problems)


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


@router.get("/coherence")
def coherence(root: Root) -> list[dict[str, Any]]:
    """Links whose description and polarity tell opposite stories."""
    from dataclasses import asdict

    from latris.operations.analysis import run_coherence_check

    return [asdict(f) for f in run_coherence_check(root=root)]
