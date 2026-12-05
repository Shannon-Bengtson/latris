"""Readiness scores — computable from substrate + attributes + provenance."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from latris.operations.readiness import (
    BuildPhaseReadiness,
    InterpretReadiness,
    TransitionReadiness,
    assess_build_readiness,
    assess_interpret_readiness,
    assess_transition_readiness,
    project_readiness,
)
from latris.server.deps import Root

router = APIRouter(prefix="/api/readiness", tags=["readiness"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "checks"


@router.get("")
def readiness(root: Root) -> dict[str, Any]:
    """Project-wide scores, every model type's readiness, and the project-wide gaps."""
    return project_readiness(root=root)


@router.get("/build", response_model=BuildPhaseReadiness)
def build_readiness(root: Root) -> BuildPhaseReadiness:
    """Build-phase readiness: per-selected-model-type scores."""
    return assess_build_readiness(root=root)


@router.get("/interpret", response_model=InterpretReadiness)
def interpret_readiness(root: Root) -> InterpretReadiness:
    """Model→Interpret readiness: requires analysis runs + findings."""
    return assess_interpret_readiness(root=root)


@router.get("/transitions", response_model=TransitionReadiness)
def transition_readiness(root: Root) -> TransitionReadiness:
    """The traffic light on each step between phases (the last is the handover check)."""
    return assess_transition_readiness(root=root)
