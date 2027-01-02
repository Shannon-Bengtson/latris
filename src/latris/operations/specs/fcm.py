"""Fuzzy cognitive maps: a link's weight, the inference settings and inference to a steady state
(``latris fcm …``, ``/api/fcm``)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, field_validator

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, name_equals, operation
from latris.schema.settings import FCMSettings

MODEL_TYPE = "fcm"


class WeightInput(BaseModel):
    link: str = Arg(help="Link ID, ID prefix, or 'From -> To'.")
    weight: float = Arg(help="Its weight, from -1 to +1 (put `--` before a negative one).", ge=-1, le=1)


class Weight(BaseModel):
    target_id: str
    weight: float


@operation("fcm.set-weight", cli="fcm set-weight", route=("POST", "/api/fcm/weight"), step="formalise.values",
           mutates=True, output=Weight, examples=[{"link": "Workload -> Burnout", "weight": 0.6}])
def set_weight(inp: WeightInput, ctx: OpContext) -> Done[Weight]:
    """Set an FCM link's weight, from -1 to +1."""
    from latris.operations.view_attributes import set_view_attribute

    target_id, sha = set_view_attribute(inp.link, MODEL_TYPE, "weight", repr(inp.weight), root=ctx.root)
    return Done(Weight(target_id=target_id, weight=inp.weight), sha)


class LinkWeight(BaseModel):
    link: str  # 'From -> To'
    id: str
    weight: float | None
    rung: str  # how far the link has got (`latris mature`)


@operation("fcm.weights", cli="fcm weights", route=("GET", "/api/fcm/weights"), step="formalise.values",
           output=list[LinkWeight], examples=[{}])
def weights(inp: NoInput, ctx: OpContext) -> list[LinkWeight]:
    """Every link's FCM weight (blank where none is set)."""
    from latris.operations import edges, nodes
    from latris.operations.maturity import RUNG_WORDS, rungs
    from latris.operations.view_attributes import get_view_attributes

    store = get_view_attributes(MODEL_TYPE, "weight", root=ctx.root)
    links = edges.list_edges(root=ctx.root)
    labels = {e.id: e.label for e in nodes.list_nodes(root=ctx.root)}
    given = {e.target_id: e.value for e in store.entries}  # type: ignore[attr-defined]
    on = rungs(links)
    return [LinkWeight(link=f"{labels.get(e.from_id, e.from_id)} -> {labels.get(e.to_id, e.to_id)}", id=e.id,
                       weight=given.get(e.id), rung=RUNG_WORDS[on[e.id]]) for e in links]


@operation("fcm.settings", cli="fcm settings", route=("GET", "/api/fcm/settings"), step="formalise.definitions",
           output=FCMSettings, examples=[{}])
def settings(inp: NoInput, ctx: OpContext) -> FCMSettings:
    """The inference settings the map runs with: the transfer function and its steepness, whether a factor
    keeps its own previous level (the rule with memory), and when a run stops."""
    from latris.operations import fcm

    return fcm.get_settings(root=ctx.root)


class FCMSettingsInput(BaseModel):
    transfer_function: Literal["sigmoid", "tanh", "step"] | None = Opt(
        None, "--transfer", help="What squashes a factor's input to an activation: sigmoid | tanh | step.")
    lambda_steepness: float | None = Opt(None, "--steepness", gt=0,
                                         help="How sharply the transfer function turns (default 1).")
    memory: bool | None = Opt(None, "--memory/--no-memory",
                              help="Add each factor's own previous activation to what its links bring (Stylios & "
                                   "Groumpos's rule); without it, Kosko's.")
    convergence_threshold: float | None = Opt(
        None, "--threshold", gt=0, help="Settled when no activation moves by more than this in a step.")
    max_iterations: int | None = Opt(None, "--max-iterations", ge=1, help="Steps before a run gives up settling.")


@operation("fcm.set-settings", cli="fcm set-settings", route=("POST", "/api/fcm/settings"),
           step="formalise.definitions", mutates=True, output=FCMSettings,
           examples=[{"memory": True}, {"transfer_function": "tanh", "lambda_steepness": 2}])
def set_settings(inp: FCMSettingsInput, ctx: OpContext) -> Done[FCMSettings]:
    """Set the inference settings the map runs with, stored with the model: `fcm infer`, `predict` and the
    behaviour tests all read them. Only what you give changes."""
    from latris.operations import fcm

    given = inp.model_dump(exclude_none=True)
    if not given:
        raise ValueError("give at least one setting to change (`latris fcm set-settings --help`)")
    s, sha = fcm.set_settings(root=ctx.root, **given)
    return Done(s, sha)


class InferInput(BaseModel):
    clamp: dict[str, float] = Opt({}, "--clamp", "-c", help="'Factor=value' held fixed, e.g. 'Price=1.0' "
                                                             "(repeatable).")
    initial: dict[str, float] = Opt({}, "--initial", "-i", help="'Factor=value' to start from (the rest start at "
                                                                 "0.5; repeatable).")
    memory: bool | None = Opt(None, "--memory/--no-memory",
                              help="For this run, add each factor's own previous activation to what its links "
                                   "bring (Stylios & Groumpos's rule), or don't. Default: the model's setting "
                                   "(`latris fcm set-settings`).")
    threshold: float | None = Opt(None, "--threshold", help="For this run, settled when no activation moves by "
                                                            "more than this in a step. Default: the model's "
                                                            "setting.")
    record: bool = Opt(True, "--record/--no-record", help="Save the result for reports, and log a run.")

    @field_validator("clamp", "initial", mode="before")
    @classmethod
    def _pairs(cls, value: Any) -> Any:
        return name_equals(value, "A clamp or start")


class Activation(BaseModel):
    variable: str
    activation: float
    clamped: bool
    # With a clamp: the factor's level where the map settles with nothing held, and ``activation`` less it.
    baseline: float | None = None
    change: float | None = None


class FactorSeries(BaseModel):
    variable: str
    values: list[float]  # its activation at each of the trajectory's ``steps``


class Trajectory(BaseModel):
    """The run step by step, so it can be drawn. A long run is thinned, always keeping its first and last
    steps."""

    steps: list[int]  # 0 is the start
    series: list[FactorSeries]


class Inference(BaseModel):
    converged: bool
    iterations: int
    # The run with nothing held that a scenario is read against; none when the run has no clamp.
    baseline_converged: bool | None = None
    baseline_iterations: int | None = None
    activations: list[Activation]
    trajectory: Trajectory
    run_id: str | None


class FactorIndices(BaseModel):
    variable: str
    outdegree: float
    indegree: float
    centrality: float
    role: Literal["transmitter", "receiver", "ordinary", "unconnected"]


class Indices(BaseModel):
    factors: int
    connections: int
    density: float | None
    connections_per_factor: float | None
    transmitters: int
    receivers: int
    ordinary: int
    unconnected: int
    complexity: float | None  # receivers per transmitter; none with no transmitter
    hierarchy: float | None
    unweighted: list[str]  # links with no weight: counted, and adding nothing to a degree
    by_factor: list[FactorIndices]
    run_id: str | None


class IndicesInput(BaseModel):
    record: bool = Opt(True, "--record/--no-record", help="Save the result for reports, and log a run.")


@operation("fcm.indices", cli="fcm indices", route=("POST", "/api/fcm/indices"), step="analyse.base_case",
           mutates=True, output=Indices, examples=[{"record": False}, {}])
def indices(inp: IndicesInput, ctx: OpContext) -> Done[Indices]:
    """The map's structural indices (Özesmi & Özesmi 2004): density, the hierarchy index, complexity, and
    each factor's outdegree, indegree, centrality and role (recorded for reports)."""
    from latris.operations.fcm_indices import project_indices, record

    payload = project_indices(ctx.root)
    sha = run_id = None
    if inp.record:
        sha, run_id = record(payload, root=ctx.root)
    out = Indices(**{k: v for k, v in payload.items() if k != "by_factor"}, run_id=run_id,
                  by_factor=[FactorIndices(variable=f["label"], outdegree=f["outdegree"], indegree=f["indegree"],
                                           centrality=f["centrality"], role=f["role"])
                             for f in payload["by_factor"]])
    return Done(out, sha)


@operation("fcm.infer", cli="fcm infer", route=("POST", "/api/fcm/infer"), step="analyse.base_case", mutates=True,
           output=Inference, examples=[{"record": False}, {"clamp": ["Workload=1.0"]}])
def infer(inp: InferInput, ctx: OpContext) -> Done[Inference]:
    """Run FCM inference to a steady state with the model's settings (recorded for reports, one result per
    clamp scenario).

    With --clamp, the map is also run with nothing held (the baseline: the same settings and starting values),
    and each factor gets its baseline level and its change from it. The answer keeps the run step by step
    (`trajectory`), for a figure."""
    from latris.operations.analysis import fcm_steady_state, record_fcm

    payload = fcm_steady_state(clamp=inp.clamp, initial=inp.initial, root=ctx.root,
                               settings={"memory": inp.memory, "convergence_threshold": inp.threshold})
    sha = run_id = None
    if inp.record:
        sha, run_id = record_fcm(payload, root=ctx.root)
    out = Inference(converged=payload["converged"], iterations=payload["iterations"], run_id=run_id,
                    baseline_converged=payload["baseline_converged"],
                    baseline_iterations=payload["baseline_iterations"],
                    activations=[Activation(variable=a["label"], activation=a["activation"], clamped=a["clamped"],
                                            baseline=a["baseline"], change=a["change"])
                                 for a in payload["activations"]],
                    trajectory=Trajectory(steps=payload["trajectory"]["steps"],
                                          series=[FactorSeries(variable=s["label"], values=s["values"])
                                                  for s in payload["trajectory"]["series"]]))
    return Done(out, sha)
