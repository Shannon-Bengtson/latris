"""Graph analysis routes — loops, propagation, d-separation, blanket, paths, effect estimates (and their
hand-off: a brief out, an external estimate back), global sensitivity."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from latris.operations import analysis as analysis_ops
from latris.server.deps import Root

router = APIRouter(prefix="/api/analysis", tags=["analysis"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "analyse.structural",
    "global_sensitivity": "analyse.sensitivity",
    "tornado": "analyse.sensitivity",
    "estimation_brief": "analyse.estimation",
    "record_external_estimate": "analyse.estimation",
    "review_external_estimate": "analyse.estimation",
}


@router.get("/loops")
def loops(root: Root) -> dict[str, Any]:
    """List all feedback loops with R/B classification."""
    classified = analysis_ops.analyse_loops(root)
    return {
        "loops": [
            {
                "node_ids": list(loop.node_ids),
                "edge_ids": list(loop.edge_ids),
                "classification": loop.classification,
            }
            for loop in classified
        ],
        "count": len(classified),
    }


@router.get("/propagate/{entity_id}")
def propagate(entity_id: str, root: Root) -> dict[str, Any]:
    """Trace qualitative impact from a variable."""
    effects = analysis_ops.analyse_propagation(entity_id, root)
    return {
        "source_id": entity_id,
        "effects": [
            {
                "entity_id": e.entity_id,
                "effect": e.effect,
                "paths_positive": e.paths_positive,
                "paths_negative": e.paths_negative,
            }
            for e in effects
        ],
    }


@router.get("/d-separation")
def d_sep_route(
    root: Root,
    x: list[str] = Query(...),
    y: list[str] = Query(...),
    given: list[str] = Query(default=[]),
) -> dict[str, Any]:
    """Test d-separation: are X and Y independent given Z?"""
    result = analysis_ops.analyse_d_separation(x, y, given, root=root)
    return {
        "x": x,
        "y": y,
        "given": given,
        "d_separated": result,
    }


@router.get("/blanket/{entity_id}")
def blanket_route(entity_id: str, root: Root) -> dict[str, Any]:
    """Compute the Markov blanket of a variable."""
    mb = analysis_ops.analyse_blanket(entity_id, root)
    return {
        "entity_id": entity_id,
        "blanket": sorted(mb),
    }


@router.get("/paths")
def paths_route(
    root: Root,
    from_id: str = Query(...),
    to_id: str = Query(...),
) -> dict[str, Any]:
    """Enumerate paths between two variables with classification."""
    found = analysis_ops.analyse_paths(from_id, to_id, root)
    return {
        "from_id": from_id,
        "to_id": to_id,
        "paths": [
            {
                "nodes": [{"entity_id": pn.entity_id, "classification": pn.classification} for pn in p.nodes],
                "is_directed": p.is_directed,
            }
            for p in found
        ],
        "count": len(found),
    }


@router.get("/adjustment-sets")
def adjustment_sets_route(
    root: Root,
    exposure_id: str = Query(...),
    outcome_id: str = Query(...),
) -> dict[str, Any]:
    """Find valid adjustment sets via the backdoor criterion."""
    search = analysis_ops.analyse_adjustment_search(exposure_id, outcome_id, root)
    return {
        "exposure_id": exposure_id,
        "outcome_id": outcome_id,
        "adjustment_sets": [sorted(s) for s in search.sets],
        "count": len(search.sets),
        # False when the search stopped at its size or check limit: a larger minimal set may exist.
        "complete": search.complete,
        "searched_to": search.searched_to,
    }


class GlobalSensitivityRequest(BaseModel):
    model_type: str
    method: str = "sobol"
    n: int | None = None
    seed: int = 1234
    output: str | None = None
    variable: str | None = None  # SD: the variable; BN: the factor asked about
    metric: str | None = None  # SD only
    state: str | None = None  # BN only
    evidence: dict[str, str] = {}  # BN only
    record: bool = True


@router.post("/global-sensitivity")
def global_sensitivity(body: GlobalSensitivityRequest, root: Root) -> dict[str, Any]:
    """Sobol indices or Morris screening over every input with a range (operations/global_sensitivity.py)."""
    from latris.operations import global_sensitivity as gs

    payload = gs.analyse(body.model_type, method=body.method, n=body.n, seed=body.seed, output=body.output,
                         variable=body.variable, metric=body.metric, state=body.state,
                         evidence=body.evidence or None, root=root)
    sha = None
    if body.record:
        sha, payload["run_id"] = gs.record(payload, root=root)
    return {"result": payload, "commit_sha": sha}


class TornadoRequest(BaseModel):
    model_type: str
    output: str | None = None
    record: bool = True


@router.post("/tornado")
def tornado(body: TornadoRequest, root: Root) -> dict[str, Any]:
    """Each input with a range swung over its 5th–95th percentile, the rest at their points (operations/tornado.py)."""
    from latris.operations import tornado as t

    payload = t.analyse(body.model_type, output=body.output, root=root)
    sha = None
    if body.record:
        sha, payload["run_id"] = t.record(payload, root=root)
    return {"result": payload, "commit_sha": sha}


@router.get("/estimation-brief")
def estimation_brief(
    root: Root,
    treatment: str = Query(...),
    outcome: str = Query(...),
    dataset: str | None = Query(None),
    adjust: list[str] | None = Query(None),
    contrast: str | None = Query(None),
    format: str = Query("json", pattern="^(json|markdown)$"),
) -> dict[str, Any]:
    """A brief for estimating ``treatment`` → ``outcome`` outside Latris: the estimand, the adjustment set and
    why it is valid, what not to adjust for, the column mapping (with ``dataset``), the links it rests on and
    the model's commit. ``format=markdown`` adds the brief for a person as ``markdown``."""
    from latris.operations import estimation_brief as eb

    b = eb.brief(treatment, outcome, dataset=dataset, adjust=adjust, contrast=contrast, root=root)
    return {"result": b, **({"markdown": eb.render_markdown(b)} if format == "markdown" else {})}


class ExternalEstimateRequest(BaseModel):
    treatment: str
    outcome: str
    estimate: float
    estimator: str
    ci_low: float | None = None
    ci_high: float | None = None
    software: str | None = None
    measure: str | None = None
    n: int | None = None
    data_source: str | None = None
    adjust: list[str] | None = None
    brief: dict[str, Any] | None = None  # the brief it answers, as GET /estimation-brief returned it
    code_ref: str | None = None
    notes: str | None = None


@router.post("/external-estimates")
def record_external_estimate(body: ExternalEstimateRequest, root: Root) -> dict[str, Any]:
    """Record an effect estimate made outside Latris, external and unverified, beside Latris's own."""
    from latris.operations import estimation_brief as eb

    sha, run_id, payload = eb.record_external(
        body.treatment, body.outcome, body.estimate, estimator=body.estimator, ci_low=body.ci_low,
        ci_high=body.ci_high, software=body.software, measure=body.measure, n=body.n, data_source=body.data_source,
        adjust=body.adjust, brief=body.brief, code_ref=body.code_ref, notes=body.notes, root=root)
    return {"result": {**payload, "run_id": run_id}, "commit_sha": sha}


@router.post("/external-estimates/{run_id}/review")
def review_external_estimate(run_id: str, root: Root) -> dict[str, Any]:
    """A person marks an external estimate reviewed (recorded again, checked)."""
    from latris.operations import estimation_brief as eb

    sha, new_id, payload = eb.review_external(run_id, root=root)
    return {"result": {**payload, "run_id": new_id}, "commit_sha": sha}
