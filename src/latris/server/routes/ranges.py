"""Ranges: give any model type's value a distribution, and say which ranges move together (operations/ranges.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from latris.operations import ranges as rg
from latris.operations.project import active_model_type
from latris.server.deps import Root

router = APIRouter(prefix="/api/ranges", tags=["ranges"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "formalise.ranges"


class Names(BaseModel):
    """What else names the value, where the type asks (``Formalism.range_options``)."""

    quantity: str | None = None
    given: list[tuple[str, str]] | None = None  # event tree: [("Heading", "yes"), ...]
    strategy: str | None = None
    row: str | None = None  # Bayesian network: "Parent=state,Other=state"

    def options(self) -> rg.RangeOptions:
        return rg.RangeOptions(quantity=self.quantity, given=self.given, strategy=self.strategy, row=self.row)


class RangeRequest(Names):
    model_type: str | None = None  # default: the project's first
    target: str
    distribution: str | None = None  # optional where the params say it: n alone, a median and error factor
    params: dict[str, float]  # e.g. {"median": 1e-3, "error_factor": 3}, {"mean": 0.1, "sd": 0.02}, {"n": 50}
    rationale: str = ""
    source_id: str | None = None
    origin: str = "human-direct"
    checked: bool = False


class ClearRequest(Names):
    model_type: str | None = None
    target: str


class CorrelationRequest(BaseModel):
    model_type: str | None = None
    target: str
    other: str
    rho: float = 0.0
    names: Names = Names()
    other_names: Names = Names()
    rationale: str = ""
    source_id: str | None = None
    origin: str = "human-direct"
    checked: bool = False


@router.get("")
def list_ranges(root: Root, model_type: str | None = Query(None)) -> dict[str, Any]:
    """The type's ranges and correlations, each named by its thing's label."""
    return rg.list_ranges(active_model_type(model_type, root=root), root=root)


@router.post("")
def set_range(body: RangeRequest, root: Root) -> dict[str, Any]:
    """Give a value a distribution, replacing any earlier one on it."""
    entry, sha = rg.set_range(active_model_type(body.model_type, root=root), body.target, body.distribution,
                              body.params, options=body.options(), rationale=body.rationale,
                              source_id=body.source_id, origin=body.origin,  # type: ignore[arg-type]
                              checked=body.checked, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/clear")
def clear_range(body: ClearRequest, root: Root) -> dict[str, Any]:
    """Hold a value fixed again: remove its range and any correlation it was in."""
    sha = rg.clear_range(active_model_type(body.model_type, root=root), body.target, options=body.options(),
                         root=root)
    return {"result": {"cleared": body.target}, "commit_sha": sha}


@router.post("/correlation")
def set_correlation(body: CorrelationRequest, root: Root) -> dict[str, Any]:
    """Say two ranged values move together (a rank correlation), for the types whose uncertainty analysis
    samples them together."""
    entry, sha = rg.set_correlation(active_model_type(body.model_type, root=root), body.target, body.other,
                                    body.rho, options=body.names.options(), other_options=body.other_names.options(),
                                    rationale=body.rationale, source_id=body.source_id,
                                    origin=body.origin,  # type: ignore[arg-type]
                                    checked=body.checked, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/correlation/clear")
def clear_correlation(body: CorrelationRequest, root: Root) -> dict[str, Any]:
    sha = rg.clear_correlation(active_model_type(body.model_type, root=root), body.target, body.other,
                               options=body.names.options(), other_options=body.other_names.options(), root=root)
    return {"result": {"cleared": [body.target, body.other]}, "commit_sha": sha}
