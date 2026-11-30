"""Markov routes — states, strategies, transitions, rewards, start, settings, check and analysis.

Mirrors the `markov` CLI surface. Mutations return ``{"result": ..., "commit_sha": sha}``.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel

from latris.operations import markov
from latris.schema.common import ProvenanceOrigin, ProvenanceVerification
from latris.server.deps import Root
from latris.server.routes import _formalism
from latris.server.routes._formalism import ProvenanceFields

router = APIRouter(prefix="/api/markov", tags=["markov"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "model": "formalise",
    "get_settings": "formalise.definitions",
    "set_settings": "formalise.definitions",
    "set_element": "formalise.definitions",
    "set_transition": "formalise.values",
    "remove_transition": "formalise.values",
    "remove_reward": "formalise.values",
    "set_hazard": "formalise.values",
    "remove_hazard": "formalise.values",
    "set_reward": "formalise.values",
    "set_start": "formalise.values",
    "fit_survival": "analyse.estimation",
}


class ElementRequest(BaseModel):
    node: str
    element: str


class TransitionRequest(ProvenanceFields):
    link: str
    probability: float
    strategy: str | None = None
    from_cycle: int | None = None  # only in cycles from_cycle–to_cycle; neither: every cycle
    to_cycle: int | None = None
    clock: Literal["model", "state"] = "model"  # the cycles count time since the start, or time in the from-state


class HazardRequest(ProvenanceFields):
    link: str
    distribution: Literal["exponential", "weibull", "gompertz"] | None = None  # None: a ratio on the shared one
    rate: float | None = None
    shape: float | None = None
    hazard_ratio: float | None = None
    clock: Literal["model", "state"] = "model"
    strategy: str | None = None


class RewardRequest(BaseModel):
    """Only the fields sent change (besides state and strategy)."""

    state: str
    strategy: str | None = None
    from_cycle: int | None = None
    to_cycle: int | None = None
    clock: Literal["model", "state"] = "model"
    cost: float | None = None
    utility: float | None = None
    notes: str | None = None
    origin: ProvenanceOrigin | None = None
    source_id: str | None = None
    verification: ProvenanceVerification | None = None


class StartRequest(BaseModel):
    state: str
    proportion: float




@router.get("/model")
def model(root: Root) -> dict[str, Any]:
    """Everything the model is made of: states and strategies, transitions (by edge id), costs and utilities,
    the starting cohort."""
    return {
        "elements": markov.get_elements(root=root),
        "transitions": markov.get_transitions(root=root).model_dump(mode="json")["entries"],
        "hazards": markov.get_hazards(root=root).model_dump(mode="json")["entries"],
        "rewards": markov.get_rewards(root=root).model_dump(mode="json")["entries"],
        "start": markov.get_start(root=root).model_dump(mode="json")["entries"],
    }


@router.get("/settings")
def get_settings(root: Root) -> dict[str, Any]:
    return markov.get_settings(root=root).model_dump(mode="json")


@router.post("/element")
def set_element(body: ElementRequest, root: Root) -> dict[str, Any]:
    target_id, sha = markov.set_element(body.node, body.element, root=root)
    return {"result": {"target_id": target_id, "element": body.element}, "commit_sha": sha}


@router.post("/transition")
def set_transition(body: TransitionRequest, root: Root) -> dict[str, Any]:
    entry, sha = markov.set_transition(
        body.link, body.probability, strategy=body.strategy, from_cycle=body.from_cycle, to_cycle=body.to_cycle,
        clock=body.clock, **body.provenance(), root=root
    )
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.delete("/transition")
def remove_transition(link: str, root: Root, strategy: str | None = None, from_cycle: int | None = None,
                      to_cycle: int | None = None, clock: Literal["model", "state"] = "model") -> dict[str, Any]:
    """Take away a link's probability: the one for every cycle, or the one for exactly these cycles."""
    sha = markov.remove_transition(link, strategy=strategy, from_cycle=from_cycle, to_cycle=to_cycle, clock=clock,
                                   root=root)
    return {"result": {"link": link, "strategy": strategy, "from_cycle": from_cycle, "to_cycle": to_cycle},
            "commit_sha": sha}


@router.post("/hazard")
def set_hazard(body: HazardRequest, root: Root) -> dict[str, Any]:
    """A transition's probability from a survival distribution (exponential, Weibull, Gompertz)."""
    entry, sha = markov.set_hazard(body.link, body.distribution, body.rate, shape=body.shape,
                                   hazard_ratio=body.hazard_ratio, clock=body.clock,
                                   strategy=body.strategy, **body.provenance(), root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.delete("/hazard")
def remove_hazard(link: str, root: Root, strategy: str | None = None) -> dict[str, Any]:
    sha = markov.remove_hazard(link, strategy=strategy, root=root)
    return {"result": {"link": link, "strategy": strategy}, "commit_sha": sha}


@router.post("/reward")
def set_reward(body: RewardRequest, root: Root) -> dict[str, Any]:
    fields = body.model_dump(exclude={"state", "strategy", "from_cycle", "to_cycle", "clock"}, exclude_unset=True)
    entry, sha = markov.set_reward(body.state, strategy=body.strategy, from_cycle=body.from_cycle,
                                   to_cycle=body.to_cycle, clock=body.clock, root=root, **fields)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.delete("/reward")
def remove_reward(state: str, root: Root, strategy: str | None = None, from_cycle: int | None = None,
                  to_cycle: int | None = None, clock: Literal["model", "state"] = "model") -> dict[str, Any]:
    """Take away a state's cost and utility: those for every cycle, or those for exactly these cycles."""
    sha = markov.remove_reward(state, strategy=strategy, from_cycle=from_cycle, to_cycle=to_cycle, clock=clock,
                               root=root)
    return {"result": {"state": state, "strategy": strategy, "from_cycle": from_cycle, "to_cycle": to_cycle},
            "commit_sha": sha}


@router.post("/start")
def set_start(body: StartRequest, root: Root) -> dict[str, Any]:
    entry, sha = markov.set_start(body.state, body.proportion, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/settings")
def set_settings(body: dict[str, Any], root: Root) -> dict[str, Any]:
    s, sha = markov.set_settings(root=root, **body)
    return {"result": s.model_dump(mode="json"), "commit_sha": sha}


_formalism.add_check_route(router, "markov")
_formalism.add_analyse_route(router, markov, model_type="markov")


from latris.server.routes import _psa  # noqa: E402

_psa.add_routes(router, "markov")


class FitSurvivalRequest(BaseModel):
    dataset: str
    time: str
    event: str
    group: str | None = None
    reference: str | None = None
    distributions: list[Literal["exponential", "weibull", "gompertz"]] = []
    record: bool = True
    link: str | None = None  # write the fit onto this transition (needs record)
    distribution: Literal["exponential", "weibull", "gompertz"] | None = None  # default: the best by AIC
    strategies: dict[str, str] = {}  # group → the strategy that takes its hazard ratio
    ranges: bool = False
    clock: Literal["model", "state"] = "model"  # the written hazard's time: since the start, or in the state


@router.post("/fit-survival")
def fit_survival(body: FitSurvivalRequest, root: Root) -> dict[str, Any]:
    """Fit survival distributions to time-to-event data; optionally write one onto a transition as its hazard."""
    from latris.operations import survival

    payload, sha = survival.run(body.dataset, time=body.time, event=body.event, group=body.group,
                                reference=body.reference, distributions=list(body.distributions) or None,
                                record_it=body.record, link=body.link, distribution=body.distribution,
                                strategies=body.strategies, ranges=body.ranges, clock=body.clock, root=root)
    out: dict[str, Any] = {"result": payload, "commit_sha": sha}
    for key in ("run_id", "applied"):
        if key in payload:
            out[key] = payload[key]
    return out
