"""Interpret phase routes — claims extraction, prose generation, CRUD."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from latris.schema.interpretation import InterpretSection
from latris.server.deps import Root

router = APIRouter(prefix="/api/interpret", tags=["interpret"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "interpret.interpretation",
    "generate_prose": "ai",
}


class ProseUpdateBody(BaseModel):
    prose: str


class InterpretSectionView(InterpretSection):
    """A section as the app reads it: the stored section plus its hedge signals, worked out when fetched
    (they follow the evidence coverage and accepted findings, so they aren't stored)."""

    hedge_active: bool  # coverage below half and no accepted findings: prose is held to hedged language
    coverage_ratio: float


class InterpretationView(BaseModel):
    sections: list[InterpretSectionView]


class SkippedModelType(BaseModel):
    """A chosen model type that got no sections: it isn't ready (a CLD with no loops, a DAG with a cycle)."""

    model_type: str
    reason: str


class InitialisedView(InterpretationView):
    commit_sha: str
    skipped: list[SkippedModelType]


def _decorate_with_hedge_signals(sections: list, root: Path) -> list[InterpretSectionView]:
    """Each section with its hedge signals."""
    from latris.operations.interpret import coverage_ratio, hedge_mode_active
    from latris.repo.layout import ProjectPaths

    paths = ProjectPaths(root)
    cache: dict[str, tuple[bool, float]] = {}
    decorated: list[InterpretSectionView] = []
    for section in sections:
        mt = section.model_type
        if mt and mt not in cache:
            _cited, _total, ratio = coverage_ratio(mt, paths)
            cache[mt] = (hedge_mode_active(mt, paths), ratio)
        active, ratio = cache.get(mt, (False, 1.0))
        decorated.append(InterpretSectionView(**section.model_dump(), hedge_active=active, coverage_ratio=ratio))
    return decorated


@router.get("", response_model=InterpretationView)
def get_interpretation(root: Root) -> dict[str, Any]:
    """Load the full interpretation store."""
    from latris.operations.interpret import load_interpretation

    store = load_interpretation(root=root)
    return {"sections": _decorate_with_hedge_signals(store.sections, root)}


@router.post("/initialise", response_model=InitialisedView)
def initialise(root: Root) -> dict[str, Any]:
    """Create interpretation sections for all applicable model types."""
    from latris.operations.interpret import initialise_sections

    store, sha, skipped = initialise_sections(root=root)
    return {
        "sections": _decorate_with_hedge_signals(store.sections, root),
        "commit_sha": sha,
        "skipped": [{"model_type": mid, "reason": reason} for mid, reason in skipped],
    }


@router.post("/refresh-claims/{section_id}")
def refresh_claims(section_id: str, root: Root) -> dict[str, Any]:
    """Re-extract claims for a single section."""
    from latris.operations.interpret import refresh_claims as _refresh

    section, sha = _refresh(section_id, root=root)
    decorated = _decorate_with_hedge_signals([section], root)[0]
    return {"section": decorated, "commit_sha": sha}


@router.post("/refresh-all-claims")
def refresh_all_claims(root: Root) -> dict[str, Any]:
    """Re-extract claims for all sections."""
    from latris.operations.interpret import refresh_all_claims as _refresh_all

    store, sha = _refresh_all(root=root)
    return {
        "sections": _decorate_with_hedge_signals(store.sections, root),
        "commit_sha": sha,
    }


@router.post("/generate-prose/{section_id}")
def generate_prose(section_id: str, root: Root) -> dict[str, Any]:
    """Run AI prompt to generate interpretation prose for a section.

    409 ``gate_blocked`` while the gate into Interpret has an item that blocks (required variables the
    completeness check found missing, where the project makes that block), with those items.
    """
    from fastapi import HTTPException

    from latris.operations.gates import GateBlockedError
    from latris.operations.interpret import generate_prose as _generate

    try:
        out = _generate(section_id, surface="server", root=root)
    except GateBlockedError as exc:
        raise HTTPException(
            status_code=409,
            detail={"error": "gate_blocked", "stage": exc.gate.to_stage, "message": str(exc),
                    "items": [asdict(i) for i in exc.items]},
        ) from exc
    decorated = _decorate_with_hedge_signals([out.section], root)[0]
    return {"section": decorated, "commit_sha": out.commit_sha}


@router.patch("/{section_id}/prose")
def patch_prose(section_id: str, body: ProseUpdateBody, root: Root) -> dict[str, Any]:
    """Save a human edit to section prose."""
    from latris.operations.interpret import update_prose

    section, sha = update_prose(section_id, body.prose, source="human-edit", root=root)
    decorated = _decorate_with_hedge_signals([section], root)[0]
    return {"section": decorated, "commit_sha": sha}


@router.get("/sections-for-model/{model_type}")
def sections_for_model(model_type: str) -> dict[str, Any]:
    """Return applicable section specs for a model type."""
    from dataclasses import asdict

    from latris.operations.interpret_registry import get_sections_for_model_types

    specs = get_sections_for_model_types([model_type])
    return {"specs": [asdict(s) for s in specs]}
