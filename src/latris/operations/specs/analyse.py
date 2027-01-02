"""The graph analyses (loops, propagation, drivers, d-separation, the Markov blanket, paths, adjustment sets:
each runs inside a model type that accepts it, never on the map as such), effect estimates and their
hand-off (a brief out, an external estimate back), each type's
uncertainty and sensitivity analysis, and influence and dependence and the network measures for the types
that are the whole map
(``latris analyse …``, ``/api/analysis``)."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from latris.operations.spec import Arg, Done, OpContext, Opt, name_equals, operation
from latris.operations.specs._data_bindings import BindingUsed
from latris.operations.specs._formalism import DatasetUsed
from latris.schema.common import ProvenanceOrigin, SupportVerdict

STRUCTURE = "analyse.structural"
ESTIMATION = "analyse.estimation"

# An external estimate the parity fixture records with this run id, so the examples can name it.
EXAMPLE_EXTERNAL = "analysis-run_" + "0" * 25 + "4"


def _labels(ctx: OpContext) -> dict[str, str]:
    from latris.operations import nodes

    return {e.id: e.label for e in nodes.list_nodes(root=ctx.root)}


def _node(query: str, ctx: OpContext) -> str:
    """A factor's ID, from its ID, label or ID prefix."""
    from latris.operations import nodes

    return nodes.get_node(query, root=ctx.root).id


def _as_json(value: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def _as_number(value: Any) -> Any:
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _options(value: Any) -> Any:
    """``["name=value", …]`` (``--option``) as a dict, each value read as JSON where it parses; a dict passes
    through as it is."""
    if not isinstance(value, list):
        return value
    return {k: _as_json(v) for k, v in name_equals(value, "--option").items()}


def _settings(value: Any) -> Any:
    """``["Name=value", …]`` (``--set``) as a dict, each value a number where it is one."""
    if not isinstance(value, list):
        return value
    return {k: _as_number(v) for k, v in name_equals(value, "--set").items()}


Pairs = Annotated[dict[str, str], BeforeValidator(lambda v: name_equals(v, "--column"))]
States = Annotated[dict[str, str], BeforeValidator(lambda v: name_equals(v, "--evidence"))]
Options = Annotated[dict[str, Any], BeforeValidator(_options)]
Settings = Annotated[dict[str, float | str], BeforeValidator(_settings)]


# ── Graph analyses, each inside a model type that accepts it ──────────────────────────────────────────


def _inside(analysis: str) -> Any:
    """The ``--type`` option of a graph analysis. Which model types accept it is declared with the
    formalisms (``Formalism.graph_analyses``); the help reads it from there."""
    from latris.operations import formalisms

    return Opt(None, "--type", "-t",
               help=f"The model type to read ({', '.join(formalisms.accepting(analysis))} accept this "
                    "analysis). Default: the project's only one of them; with several, name one.")


def _type_read(analysis: str, model_type: str | None, ctx: OpContext) -> str:
    from latris.operations.analysis import reading_type

    return reading_type(analysis, model_type, root=ctx.root)


def _graph_example(analysis: str, **example: Any) -> Any:
    """An operation's example, naming a model type that accepts the analysis: the first that is the whole
    map, so that the example's factors are part of it whatever else the project holds."""
    def examples() -> list[dict[str, Any]]:
        from latris.operations import formalisms

        whole = formalisms.whole_map_types()
        accept = formalisms.accepting(analysis)
        return [{**example, "model_type": next((t for t in accept if t in whole), accept[0])}]

    return examples



class Loop(BaseModel):
    classification: Literal["R", "B", "unknown"]
    node_ids: list[str]
    edge_ids: list[str]
    labels: list[str]  # the factors round the loop, in order
    model_types: list[str]  # the selected model types it lies in


class LoopsInput(BaseModel):
    model_type: str | None = _inside("loops")


class Loops(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    model_type: str  # the model type read
    loops: list[Loop]
    count: int  # how many are listed
    complete: bool = True  # false when there are more than the cap and the list stopped there


@operation("analyse.loops", cli="analyse loops", route=("GET", "/api/analysis/loops"), step=STRUCTURE,
           output=Loops, examples=_graph_example("loops"))
def loops(inp: LoopsInput, ctx: OpContext) -> Loops:
    """List a model type's feedback loops with R/B classification (up to a cap; ``complete`` says whether
    that is all).

    It runs inside a model type that accepts it and reads that type as its
    check does: without what was left out of it.
    """
    from latris.operations.analysis import analyse_loops, loop_model_types

    read = _type_read("loops", inp.model_type, ctx)
    found = analyse_loops(ctx.root, model_type=read)
    labels = _labels(ctx)
    tags = loop_model_types(found, root=ctx.root)
    return Loops(model_type=read, loops=[Loop(classification=lp.classification, node_ids=list(lp.node_ids),
                             edge_ids=list(lp.edge_ids), labels=[labels.get(n, n) for n in lp.node_ids],
                             model_types=tag) for lp, tag in zip(found, tags, strict=True)], count=len(found),
                 complete=found.complete)


class TargetInput(BaseModel):
    target: str = Arg(help="The factor (ID, label or ID prefix).")


class PropagateInput(TargetInput):
    model_type: str | None = _inside("propagate")


class BlanketInput(TargetInput):
    model_type: str | None = _inside("blanket")


class Effect(BaseModel):
    entity_id: str
    label: str
    effect: Literal["+", "-", "ambiguous"]
    paths_positive: int
    paths_negative: int
    direct_effect: Literal["+", "-", "ambiguous"] | None  # the sign along the shortest route: what happens first
    direct_steps: int | None


class Propagation(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    model_type: str  # the model type read
    source_id: str
    source: str
    effects: list[Effect]
    note: str | None = None


@operation("analyse.propagate", cli="analyse propagate", route=("GET", "/api/analysis/propagate/{target}"),
           step=STRUCTURE, output=Propagation, examples=_graph_example("propagate", target="Workload"))
def propagate(inp: PropagateInput, ctx: OpContext) -> Propagation:
    """Trace qualitative impact from a variable along a model type's links.

    It runs inside a model type that accepts it and reads that type as its
    check does: without what was left out of it.
    """
    from latris.operations.analysis import analyse_propagation

    read = _type_read("propagate", inp.model_type, ctx)
    source = _node(inp.target, ctx)
    labels = _labels(ctx)
    effects = analyse_propagation(source, ctx.root, model_type=read)
    ambiguous = sum(e.effect == "ambiguous" for e in effects)
    note = (f"{ambiguous} of {len(effects)} effects are ambiguous: routes of both signs reach them, usually "
            "because feedback loops carry the change back round. direct_effect is the sign along the shortest "
            "route — what happens first, before the loops respond; which wins later depends on strengths and "
            "delays, which only a quantified model (a simulation) can say.") if ambiguous else None
    from latris.operations import formalisms

    own = formalisms.FORMALISMS[read].propagate_note
    note = " ".join(n for n in (own, note) if n) or None
    return Propagation(model_type=read, source_id=source, source=labels.get(source, source), note=note, effects=[
        Effect(entity_id=e.entity_id, label=labels.get(e.entity_id, e.entity_id), effect=e.effect,
               paths_positive=e.paths_positive, paths_negative=e.paths_negative, direct_effect=e.direct_effect,
               direct_steps=e.direct_steps)
        for e in effects])


class DSepInput(BaseModel):
    x: str = Arg(help="Source variable (ID, label, or prefix).")
    y: str = Arg(help="Target variable (ID, label, or prefix).")
    given: list[str] = Opt([], "--given", "-g", help="Conditioning variable (repeatable).")
    model_type: str | None = _inside("d-sep")


class DSeparation(BaseModel):
    model_type: str  # the model type read
    x_id: str
    y_id: str
    given_ids: list[str]
    x: str
    y: str
    given: list[str]
    d_separated: bool


@operation("analyse.d-sep", cli="analyse d-sep", route=("GET", "/api/analysis/d-separation"), step=STRUCTURE,
           output=DSeparation,
           examples=_graph_example("d-sep", x="Age", y="Heart health", given=["Exercise"]))
def d_sep(inp: DSepInput, ctx: OpContext) -> DSeparation:
    """Test d-separation between two variables given a conditioning set, in a model type whose links are a
    causal graph.

    It runs inside a model type that accepts it and reads that type as its
    check does: without what was left out of it.
    """
    from latris.operations.analysis import analyse_d_separation

    read = _type_read("d-sep", inp.model_type, ctx)
    x, y = _node(inp.x, ctx), _node(inp.y, ctx)
    given = sorted({_node(g, ctx) for g in inp.given})
    labels = _labels(ctx)
    return DSeparation(model_type=read, x_id=x, y_id=y, given_ids=given, x=labels[x], y=labels[y],
                       given=[labels[g] for g in given],
                       d_separated=bool(analyse_d_separation({x}, {y}, set(given), root=ctx.root,
                                                                 model_type=read)))


class Blanket(BaseModel):
    model_type: str  # the model type read
    target_id: str
    label: str
    blanket_ids: list[str]
    blanket: list[str]  # their labels


@operation("analyse.blanket", cli="analyse blanket", route=("GET", "/api/analysis/blanket/{target}"),
           step=STRUCTURE, output=Blanket, examples=_graph_example("blanket", target="Exercise"))
def blanket(inp: BlanketInput, ctx: OpContext) -> Blanket:
    """Show the Markov blanket of a variable, in a model type whose links are a causal graph.

    It runs inside a model type that accepts it and reads that type as its
    check does: without what was left out of it.
    """
    from latris.operations.analysis import analyse_blanket

    read = _type_read("blanket", inp.model_type, ctx)
    target = _node(inp.target, ctx)
    labels = _labels(ctx)
    ids = sorted(analyse_blanket(target, ctx.root, model_type=read), key=lambda n: labels.get(n, n))
    return Blanket(model_type=read, target_id=target, label=labels.get(target, target), blanket_ids=ids,
                   blanket=[labels.get(n, n) for n in ids])


class PathsInput(BaseModel):
    from_node: str = Arg(help="Source variable.")
    to_node: str = Arg(help="Target variable.")


class PathsInsideInput(PathsInput):
    model_type: str | None = _inside("paths")


class PathNode(BaseModel):
    entity_id: str
    label: str
    role: Literal["endpoint", "chain", "fork", "collider"]


class GraphPath(BaseModel):
    directed: bool
    nodes: list[PathNode]


class Paths(BaseModel):
    model_type: str  # the model type read
    from_id: str
    to_id: str
    paths: list[GraphPath]
    count: int


@operation("analyse.paths", cli="analyse paths", route=("GET", "/api/analysis/paths"), step=STRUCTURE,
           output=Paths, examples=_graph_example("paths", from_node="Exercise", to_node="Heart health"))
def paths(inp: PathsInsideInput, ctx: OpContext) -> Paths:
    """Enumerate all paths between two variables in a model type, with classification.

    It runs inside a model type that accepts it and reads that type as its
    check does: without what was left out of it.
    """
    from latris.operations.analysis import analyse_paths

    read = _type_read("paths", inp.model_type, ctx)
    a, b = _node(inp.from_node, ctx), _node(inp.to_node, ctx)
    labels = _labels(ctx)
    found = analyse_paths(a, b, ctx.root, model_type=read)
    return Paths(model_type=read, from_id=a, to_id=b, count=len(found), paths=[
        GraphPath(directed=p.is_directed, nodes=[
            PathNode(entity_id=n.entity_id, label=labels.get(n.entity_id, n.entity_id), role=n.classification)
            for n in p.nodes])
        for p in found])


class EffectInput(BaseModel):
    treatment: str = Arg(help="Treatment/exposure variable.")
    outcome: str = Arg(help="Outcome variable.")


class AdjustmentInput(EffectInput):
    model_type: str | None = _inside("adjustment-sets")


class AdjustmentSets(BaseModel):
    model_type: str  # the model type read
    treatment_id: str
    outcome_id: str
    adjustment_sets: list[list[str]]  # factor IDs, each set sorted
    labels: list[list[str]]  # the same sets by label
    count: int
    complete: bool  # False when the search stopped at its limit: a larger minimal set may exist
    searched_to: int | None
    max_size: int
    max_checks: int


@operation("analyse.adjustment-sets", cli="analyse adjustment-sets", route=("GET", "/api/analysis/adjustment-sets"),
           step=STRUCTURE, output=AdjustmentSets,
           examples=_graph_example("adjustment-sets", treatment="Exercise", outcome="Heart health"))
def adjustment_sets(inp: AdjustmentInput, ctx: OpContext) -> AdjustmentSets:
    """Find valid adjustment sets via the backdoor criterion, in a model type whose links are a causal graph.

    It runs inside a model type that accepts it and reads that type as its
    check does: without what was left out of it.
    """
    from latris.operations.analysis import analyse_adjustment_search

    read = _type_read("adjustment-sets", inp.model_type, ctx)
    x, y = _node(inp.treatment, ctx), _node(inp.outcome, ctx)
    labels = _labels(ctx)
    search = analyse_adjustment_search(x, y, ctx.root, model_type=read)
    sets = [sorted(s) for s in search.sets]
    return AdjustmentSets(model_type=read, treatment_id=x, outcome_id=y, adjustment_sets=sets,
                          labels=[sorted(labels.get(n, n) for n in s) for s in sets], count=len(sets),
                          complete=search.complete, searched_to=search.searched_to, max_size=search.max_size,
                          max_checks=search.max_checks)


# ── Effect estimates ─────────────────────────────────────────────────────────────────────────────────


class EstimateInput(EffectInput):
    treatment: str = Arg(help="The factor whose effect you want (the treatment / exposure).")
    outcome: str = Arg(help="The factor it affects.")
    dataset: str = Opt(..., "--dataset", "-d", help="A registered dataset (`latris data` / the app), or a "
                                                    "recipe's output (<recipe>/<output>).")
    adjust: list[str] = Opt([], "--adjust", help="Adjust for exactly these (checked against the DAG); repeatable. "
                                                 "Default: the smallest valid measured set.")
    columns: Pairs = Opt({}, "--column", help="'Factor=column' where the names differ; repeatable.")
    estimator: Literal["auto", "linear", "logistic"] = Opt(
        "auto", "--model", help="auto | linear | logistic (auto: logistic for a two-valued outcome).")
    se: Literal["hc3", "model"] = Opt("hc3", "--se", help="A linear model's standard errors: hc3 (robust, default) "
                                                         "or model (classical, model-based, as most textbooks "
                                                         "report).")
    no_adjust: bool = Opt(False, "--no-adjust", help="Adjust for nothing (checked: only valid when no backdoor "
                                                     "path is open).")
    record: bool = Opt(True, "--record/--no-record", help="Record the estimate for reports (--no-record shows it "
                                                          "without).")


class Coefficient(BaseModel):
    """A regression coefficient: its estimate, standard error, 95% interval and p-value; for a logistic model
    also as an odds ratio (and, for the effect, the average marginal effect where it can be worked out)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    estimate: float
    se: float
    ci_low: float
    ci_high: float
    p: float
    odds_ratio: float | None = None  # logistic only
    or_ci_low: float | None = None
    or_ci_high: float | None = None
    marginal_effect: float | None = None  # logistic only, the effect only


class EstimateFit(BaseModel):
    """How well the adjusted model fits: R² (linear) or McFadden's pseudo-R² (logistic)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    r2: float | None = None
    pseudo_r2: float | None = None


class EffectEstimate(BaseModel):
    """An effect estimated from a dataset, adjusting as the DAG requires: the columns used (and how two-valued
    text was coded as 0/1), the adjustment set and how it was chosen, the effect beside the unadjusted
    association and the covariates' coefficients, the fit, warnings and assumptions; ``run_id`` once
    recorded."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    treatment: str
    outcome: str
    treatment_id: str
    outcome_id: str
    dataset: DatasetUsed
    columns: dict[str, str]  # factor → column
    bindings: list[BindingUsed]  # the factors whose column came from their binding (`latris data bind`)
    coding: dict[str, dict[str, str]]  # factor → {"0": value, "1": value}
    adjustment: list[str]
    adjustment_how: str
    minimal_sets: list[list[str]]
    measured: list[str]
    model: Literal["linear", "logistic"]
    se: Literal["hc3", "model"] | None  # none for a logistic model
    se_type: str
    effect: Coefficient
    unadjusted: Coefficient
    covariates: dict[str, Coefficient]
    n: int
    dropped: int
    fit: EstimateFit
    warnings: list[str]
    assumptions: list[str]
    library_version: str
    run_id: str | None = None


@operation("analyse.estimate", cli="analyse estimate", route=("POST", "/api/analysis/estimate"), step=ESTIMATION,
           mutates=True, output=EffectEstimate,
           examples=[{"treatment": "Exercise", "outcome": "Heart health", "dataset": "survey",
                      "columns": {"Exercise": "exercise_hours"}, "record": False}])
def estimate(inp: EstimateInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Estimate how big the effect of TREATMENT on OUTCOME is, from a dataset, adjusting as the DAG requires.

    Factors map to dataset columns by name (label or id, any case), or with
    --column. The adjustment set is the smallest valid backdoor set the
    dataset measures, unless you give one; if every valid set needs
    something the dataset lacks, it says what to measure instead of
    estimating something biased. Linear regression (HC3 robust standard
    errors, or model-based ones with --se model) for a numeric outcome, logistic for a yes/no one; the unadjusted
    association is shown beside it. The estimate is causal only under the
    DAG's assumptions, which the output repeats.
    """
    from latris.operations import estimation

    payload = estimation.estimate(inp.treatment, inp.outcome, inp.dataset,
                                  adjust=[] if inp.no_adjust else (inp.adjust or None),
                                  columns=inp.columns or None, estimator=inp.estimator, se=inp.se, root=ctx.root)
    sha = None
    if inp.record:
        sha, payload["run_id"] = estimation.record(payload, root=ctx.root)
    return Done(payload, sha)


class BriefInput(EffectInput):
    treatment: str = Arg(help="The factor whose effect is to be estimated.")
    outcome: str = Arg(help="The factor it affects.")
    dataset: str | None = Opt(None, "--dataset", "-d", help="A registered dataset (or a recipe's output, "
                                                            "<recipe>/<output>): the brief then recommends a set "
                                                            "it measures and maps factors to columns.")
    columns: Pairs = Opt({}, "--column", help="'Factor=column' where the names differ; repeatable.")
    adjust: list[str] = Opt([], "--adjust", help="Adjust for exactly these (checked against the DAG); repeatable. "
                                                 "Default: the recommended set.")
    contrast: str | None = Opt(None, "--contrast", help="The contrast to estimate, in words (default: the average "
                                                        "causal effect).")


class Estimand(BaseModel):
    """What is to be estimated: the treatment, the outcome and the contrast, in words."""

    treatment: str
    outcome: str
    treatment_id: str
    outcome_id: str
    contrast: str


class BlockedPath(BaseModel):
    """A backdoor path and what blocks it."""

    path: str
    blocked_by: str


class AdjustmentSet(BaseModel):
    """A valid adjustment set, and how it blocks each backdoor path."""

    set: list[str]
    why_valid: list[BlockedPath]


class RecommendedSet(AdjustmentSet):
    """The adjustment set the brief recommends, and how it was chosen."""

    how: str


class BriefAdjustment(BaseModel):
    """What to adjust for: the recommended set, the other valid ones, and the backdoor paths (each list says
    whether it is complete)."""

    recommended: RecommendedSet
    alternatives: list[AdjustmentSet]
    minimal_sets_complete: bool
    backdoor_paths: list[str]
    backdoor_paths_complete: bool


class LeaveOut(BaseModel):
    """A factor not to adjust for, and why."""

    factor: str
    kind: Literal["mediator", "descendant", "collider"]
    rationale: str


class BriefData(BaseModel):
    """The dataset the brief maps factors to: its name, where it came from, the fingerprint of what was read
    and the file to read it from (``path``, from the project's folder: the store's object for it), its rows,
    each factor's column and the factors it doesn't measure."""

    dataset: str
    location: str
    fingerprint: str
    path: str
    rows: int
    columns: dict[str, str]
    unmeasured: list[str]


class BriefSource(BaseModel):
    """A source cited on a link: whether it is offered for or against it, whether a person found it supports
    it, and the passage quoted (when there is one)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    source: str
    stance: Literal["for", "against"]
    support: SupportVerdict
    quote: str | None = None


class BriefLink(BaseModel):
    """A link the answer rests on, whether a person has checked it, the rationale given for it (when there
    is one), and its sources."""

    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True,
                              json_schema_serialization_defaults_required=True)  # every field is sent

    from_: str = Field(alias="from")
    to: str
    id: str
    checked: bool
    origin: ProvenanceOrigin
    rationale: str | None = None
    sources: list[BriefSource]


class BriefModel(BaseModel):
    """The model the brief was written from: its commit and the DAG's fingerprint."""

    commit: str
    fingerprint: str


class BriefReturn(BaseModel):
    """How to bring the estimate back, and the fields to give."""

    how: str
    fields: list[str]


class EstimationBrief(BaseModel):
    """A brief for estimating an effect outside Latris: the estimand, what to adjust for and why, what not to,
    the data, the links it rests on, the assumptions, the model it was written from and how to return the
    estimate."""

    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True,
                              json_schema_serialization_defaults_required=True)  # every field is sent

    brief_version: int
    question: str
    estimand: Estimand
    adjustment: BriefAdjustment
    leave_out: list[LeaveOut]
    data: BriefData | None  # with --dataset
    links: list[BriefLink]
    assumptions: list[str]
    model: BriefModel
    return_: BriefReturn = Field(alias="return")


@operation("analyse.brief", cli="analyse brief", route=("POST", "/api/analysis/brief"), step=ESTIMATION,
           output=EstimationBrief,
           examples=[{"treatment": "Exercise", "outcome": "Heart health", "dataset": "survey",
                      "columns": {"Exercise": "exercise_hours"}}])
def brief(inp: BriefInput, ctx: OpContext) -> dict[str, Any]:
    """Write a brief for estimating TREATMENT → OUTCOME outside Latris (IPW, g-formula, …).

    The brief is self-contained: the estimand; the adjustment set the DAG
    identifies, the alternatives, and which backdoor path each member blocks;
    the factors not to adjust for and why (mediators, other descendants of
    the treatment, colliders); the column mapping with --dataset; the links
    it rests on with their sources; and the model's commit and fingerprint.
    It prints for a person; with --json it is the brief for an agent, which
    `latris analyse record-estimate --brief` reads back from a file.
    """
    from latris.operations import estimation_brief

    return estimation_brief.brief(inp.treatment, inp.outcome, dataset=inp.dataset, columns=inp.columns or None,
                                  adjust=inp.adjust or None, contrast=inp.contrast, root=ctx.root)


class RecordEstimateInput(EffectInput):
    treatment: str = Arg(help="The treatment the estimate is of.")
    outcome: str = Arg(help="The outcome.")
    estimate: float = Opt(..., "--estimate", help="The estimated effect.")
    estimator: str = Opt(..., "--estimator", help="The method, e.g. IPW, g-formula, g-estimation, AIPW.")
    ci_low: float | None = Opt(None, "--ci-low", help="Lower end of the 95% interval.")
    ci_high: float | None = Opt(None, "--ci-high", help="Upper end of the 95% interval.")
    software: str | None = Opt(None, "--software", help="The software, e.g. 'R 4.4, WeightIt 1.3'.")
    measure: str | None = Opt(None, "--measure", help="What the number is, e.g. 'mean difference (kg)'.")
    n: int | None = Opt(None, "--n", help="The number of units it was made from.")
    data_source: str | None = Opt(None, "--data", help="The data it was made from (a name, file or citation).")
    adjust: list[str] = Opt([], "--adjust", help="What it adjusted for (default: the brief's set); checked against "
                                                 "the DAG. Repeatable.")
    brief: dict[str, Any] | str | None = Opt(None, "--brief", help="The brief it answers (a JSON file written from "
                                                                   "`latris --json analyse brief`): it then reads "
                                                                   "as out of date once the DAG changes.")
    code_ref: str | None = Opt(None, "--code", help="Where its code or run record is (a URL, commit or path).")
    notes: str | None = Opt(None, "--note", help="Anything a reader needs to know about how it was made.")


class BriefAnswered(BaseModel):
    """The brief an external estimate answers: the model's commit and fingerprint, and the set it
    recommended."""

    commit: str
    fingerprint: str
    recommended: list[str]


class LatrisEstimate(BaseModel):
    """Latris's own latest regression estimate of the same effect, to show beside an external one."""

    run_id: str
    estimate: float
    ci_low: float
    ci_high: float
    model: str | None
    se_type: str | None
    dataset: str | None
    adjustment: list[str]
    n: int | None


class ExternalEstimate(BaseModel):
    """An effect estimate made outside Latris, as recorded: the number and its interval, how and from what
    it was made, the brief it answers, Latris's own estimate of the same effect, and warnings."""

    treatment: str
    outcome: str
    treatment_id: str
    outcome_id: str
    estimate: float
    ci_low: float | None
    ci_high: float | None
    estimator: str
    software: str | None
    measure: str | None
    n: int | None
    data_source: str | None
    adjustment: list[str] | None
    brief: BriefAnswered | None
    code_ref: str | None
    notes: str | None
    external: bool
    origin: ProvenanceOrigin
    latris_estimate: LatrisEstimate | None
    warnings: list[str]
    run_id: str


@operation("analyse.record-estimate", cli="analyse record-estimate", route=("POST", "/api/analysis/external-estimates"),
           step=ESTIMATION, mutates=True, output=ExternalEstimate,
           examples=[{"treatment": "Exercise", "outcome": "Heart health", "estimate": 2.0, "estimator": "IPW",
                      "ci_low": 1.8, "ci_high": 2.2, "software": "R 4.4, WeightIt 1.3"}])
def record_estimate(inp: RecordEstimateInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Record an estimate of TREATMENT → OUTCOME made outside Latris.

    It is recorded as made outside Latris and not yet checked (until a person runs
    `latris mature review <run>`), and the report shows it beside
    Latris's own regression estimate of the same effect, never in its place.
    """
    from latris.operations import estimation_brief

    sha, run_id, payload = estimation_brief.record_external(
        inp.treatment, inp.outcome, inp.estimate, estimator=inp.estimator, ci_low=inp.ci_low, ci_high=inp.ci_high,
        software=inp.software, measure=inp.measure, n=inp.n, data_source=inp.data_source,
        adjust=inp.adjust or None, brief=inp.brief, code_ref=inp.code_ref, notes=inp.notes, root=ctx.root)
    return Done({**payload, "run_id": run_id}, sha)


# ── Each type's uncertainty and sensitivity analysis ──────────────────────────────────────────────────

TYPE_HELP = "The model type (default: the project's first)."
TARGET_HELP = ("What to analyse, where the type asks: a fault tree's, bow-tie's or event tree's result, a "
               "Bayesian network's factor, an equation model's output.")
EVIDENCE_HELP = "Bayesian network: an observed state, 'Factor=state' (repeatable)."
OPTION_HELP = "Any other option of the type's analysis, 'name=value' (JSON where it parses; repeatable)."
SET_HELP = "System dynamics: a setting for the run, 'Name=value' (repeatable)."
RECORD_HELP = "Record the result for reports (--no-record shows it without)."


class StepInput(BaseModel):
    """What every type's analysis at a step shares. The rest of a type's options go in ``options``
    (``GET /api/analyses`` lists them); an option the type doesn't take is refused, naming those it does."""

    model_type: str | None = Opt(None, "--type", "-t", help=TYPE_HELP)
    seed: int | None = Opt(None, "--seed", help="The same seed gives the same runs.")
    target: str | None = Opt(None, "--target", help=TARGET_HELP)
    state: str | None = Opt(None, "--state", help="Bayesian network: the state of --target.")
    evidence: States = Opt({}, "--evidence", "-e", help=EVIDENCE_HELP)
    scenario: str | None = Opt(None, "--scenario", help="A saved scenario to run under.")
    settings: Settings = Opt({}, "--set", help=SET_HELP)
    options: Options = Opt({}, "--option", help=OPTION_HELP)
    record: bool = Opt(True, "--record/--no-record", help=RECORD_HELP)

    def given(self) -> dict[str, Any]:
        """The analysis's options: the fields set here (not the type, method or record), then ``options``."""
        shared = self.model_dump(exclude={"model_type", "method", "options", "record"})
        return {**shared, **self.options}


class UncertaintyInput(StepInput):
    runs: int | None = Opt(None, "--runs", "-n", help="Number of sampled runs (default: the type's).")
    sampling: Literal["lhs", "random"] | None = Opt(None, "--sampling", help="lhs (Latin hypercube, the default) | "
                                                                           "random.")
    variables: list[str] = Opt([], "--variable", help="System dynamics: a variable to follow (repeatable; default "
                                                      "every stock).")
    thresholds: list[str] = Opt([], "--threshold", help="'Output < value [units]' (or >, <=, >=): the share of "
                                                        "the runs that meet it (repeatable). System dynamics: a "
                                                        "variable, and 'at T' for a time other than the end. "
                                                        "Decision tree: an option's expected value; Markov: a "
                                                        "strategy's cost or outcome; Bayesian network: the "
                                                        "target state's probability, 'Target < 0.3'.")


class SensitivityInput(StepInput):
    method: str | None = Opt(None, "--method", "-m", help="sobol (variance shares) | morris (a cheaper screen) | "
                                                          "tornado (one input at a time) | sweep (equation models: "
                                                          "one input across a range). Required where the type "
                                                          "offers several; an equation model given none "
                                                          "runs its sweep.")
    n: int | None = Opt(None, "-n", help="Sobol: base samples, a power of two (default 512; SD 128). Morris: "
                                         "trajectories (default 20; SD 10).")
    output: str | None = Opt(None, "--output", help="The result to headline (default: the model's main one: the top "
                                                    "event, the best option's advantage, the net benefit at the "
                                                    "willingness to pay).")
    variable: str | None = Opt(None, "--variable", help="System dynamics: the variable (default: the first stock).")
    metric: str | None = Opt(None, "--metric", help="System dynamics: final | peak | peak-time | min | mean | total "
                                                    "| at:T.")
    input: str | None = Opt(None, "--input", help="Equation model sweep: the input to vary.")
    low: float | None = Opt(None, "--low", help="Equation model sweep: the low end.")
    high: float | None = Opt(None, "--high", help="Equation model sweep: the high end.")
    steps: int | None = Opt(None, "--steps", help="Equation model sweep: how many points.")
    pct: float | None = Opt(None, "--pct", help="System dynamics tornado: swing each value ±pct% where it has no "
                                                "range.")


def _step_examples(step: str) -> list[dict[str, Any]]:
    """The first type with an analysis at ``step`` (the parity fixture gives it a range), without recording; no
    type is named in shared code."""
    from latris.operations import analyse_step

    model_type = analyse_step.model_types(step)[0]
    methods = analyse_step.methods(step, model_type)
    return [{"model_type": model_type, "record": False,
             **({"method": "tornado" if "tornado" in methods else methods[0]} if methods else {})}]


class StepResult(BaseModel):
    model_type: str
    step: str
    result_kind: str
    method: str | None
    result: dict[str, Any]
    run_id: str | None
    commit_sha: str | None


def _run(step: str, inp: StepInput, method: str | None, ctx: OpContext) -> Done[StepResult]:
    from latris.operations import analyse_step

    out = analyse_step.analyse(step, model_type=inp.model_type, method=method, options_given=inp.given(),
                               record=inp.record, root=ctx.root)
    return Done(StepResult(**out), out["commit_sha"])


@operation("analyse.uncertainty", cli="analyse uncertainty", route=("POST", "/api/analysis/uncertainty"),
           step="analyse.uncertainty", mutates=True, output=StepResult,
           examples=lambda: [{**e, "runs": 20, "seed": 1} for e in _step_examples("uncertainty")])
def uncertainty(inp: UncertaintyInput, ctx: OpContext) -> Done[StepResult]:
    """How sure is the result, given how sure its inputs are?

    Samples every value with a range (`latris range set`) together, many
    times, and runs the model each time: a Monte Carlo for every type, which
    for a decision tree or Markov model is a probabilistic sensitivity
    analysis (PSA: the chance each option is best, the expected value of
    perfect information, and for a Markov model the cost-effectiveness
    acceptability curve). A value with no range is held at its value.
    """
    return _run("uncertainty", inp, None, ctx)


@operation("analyse.sensitivity", cli="analyse sensitivity", route=("POST", "/api/analysis/sensitivity"),
           step="analyse.sensitivity", mutates=True, output=StepResult,
           examples=lambda: [{**e, "variable": "Water"} for e in _step_examples("sensitivity")])
def sensitivity(inp: SensitivityInput, ctx: OpContext) -> Done[StepResult]:
    """Which uncertain inputs does the result depend on?

    A tornado swings each input with a range from its 5th to its 95th
    percentile, the rest at their values, and ranks the inputs by how far the
    result moves: two runs per input, and the easiest to read. Sobol indices
    (global sensitivity) vary every input together and give the share of the
    result's variance each explains alone (S1) and with its interactions
    (ST); Morris screening ranks them in far fewer runs. A set of
    probabilities moves as a whole: the tornado holds it, Sobol and Morris
    count it as one input.
    """
    return _run("sensitivity", inp, inp.method, ctx)


# ── Influence and dependence ──────────────────────────────────────────────────────────────────────────


class InfluenceInput(BaseModel):
    model_type: str | None = Opt(None, "--type", "-t", help=TYPE_HELP)
    power: int | None = Opt(None, "--power", ge=1, le=50,  # operations/influence.MAX_POWER
                            help="Read the indirect figures from the map's matrix at this power: chains of "
                                 "this many links (1: the links themselves; 50 at most). Default: raise it "
                                 "until the ranking is stable.")
    record: bool = Opt(True, "--record/--no-record", help=RECORD_HELP)


class FactorInfluence(BaseModel):
    variable: str
    direct_influence: int  # how many factors it acts on
    direct_dependence: int  # how many act on it
    direct_class: Literal["influential", "relay", "dependent", "autonomous"]
    influence: float  # its share of the chains of ``power`` links, leaving it
    dependence: float  # and reaching it
    factor_class: Literal["influential", "relay", "dependent", "autonomous"]
    moved: bool  # its class differs once indirect links count


class Influence(BaseModel):
    model_type: str
    result_kind: str
    factors: int
    links: int
    # The power the indirect figures are read at. They count chains of exactly this many links, except in
    # a map without feedback asked for no power (``longest_chain`` set): there they count every chain, of
    # any length, and this is the longest.
    power: int
    settled: bool | None  # whether the ranking was stable there; None when the power was asked for or (below)
    longest_chain: int | None  # set for a map without feedback: the figures count every chain, up to this long
    cap: int
    classes: dict[str, int]
    by_factor: list[FactorInfluence]
    run_id: str | None


def _influence_examples() -> list[dict[str, Any]]:
    from latris.operations.formalisms.influence import model_types

    return [{"model_type": model_types()[0], "record": False}, {"model_type": model_types()[0], "power": 2}]


@operation("analyse.influence", cli="analyse influence", route=("POST", "/api/analysis/influence"),
           step=STRUCTURE, mutates=True, output=Influence, examples=_influence_examples)
def influence(inp: InfluenceInput, ctx: OpContext) -> Done[Influence]:
    """Which factors drive the map and which follow (structural analysis by a cross-impact matrix, Godet's
    MICMAC; recorded for reports).

    Each factor's influence is what it acts on and its dependence what acts on
    it: directly (its own links), and indirectly, through chains of links
    (the map's matrix raised to a power). From the two, against the mean, a
    factor is influential, relay (high on both), dependent or autonomous.
    With no power the matrix is raised until the ranking is stable; a map
    without feedback counts every chain. For a type whose model is the whole
    map; every link counts the same.
    """
    from latris.operations import influence as inf
    from latris.operations.formalisms.influence import analyse
    from latris.operations.project import active_model_type

    payload = analyse(active_model_type(inp.model_type, root=ctx.root), power=inp.power, root=ctx.root)
    sha = run_id = None
    if inp.record:
        sha, run_id = inf.record(payload, root=ctx.root)
    rows = [FactorInfluence(variable=r["label"], factor_class=r["class"],
                            **{k: r[k] for k in ("direct_influence", "direct_dependence", "direct_class",
                                                 "influence", "dependence", "moved")})
            for r in payload["by_factor"]]
    return Done(Influence(result_kind=inf.kind(payload["model_type"]), by_factor=rows, run_id=run_id,
                          **{k: payload[k] for k in ("model_type", "factors", "links", "power", "settled",
                                                     "longest_chain", "cap", "classes")}), sha)


# ── Network measures, drivers and the shortest path ───────────────────────────────────────────────────


class NetworkInput(BaseModel):
    model_type: str | None = Opt(None, "--type", "-t", help=TYPE_HELP)
    record: bool = Opt(True, "--record/--no-record", help=RECORD_HELP)


class FactorMeasures(BaseModel):
    variable: str
    in_degree: int
    out_degree: int
    weighted_in: float | None  # None where the type's links carry no numbers
    weighted_out: float | None
    betweenness: float
    closeness: float
    eigenvector: float
    reach: int  # factors a chain of directed links leads to
    reached_by: int
    outcomes_reached: int
    part: int  # which connected part of the map it is in, from 1 (the largest)
    community: int


class Network(BaseModel):
    model_type: str
    result_kind: str
    factors: int
    links: int
    parts: int
    communities: int
    modularity: float
    weighted: bool
    unweighted: list[str]  # links with no weight, where the type's links carry them
    # False when eigenvector centrality had not stopped moving in some part by the limit on its work (a
    # long, thin part): its values there are approximate.
    eigenvector_settled: bool
    outcomes: list[str]
    definitions: dict[str, str]  # each measure as it was computed
    by_factor: list[FactorMeasures]
    run_id: str | None


def _network_examples() -> list[dict[str, Any]]:
    from latris.operations.formalisms.network_measures import model_types

    return [{"model_type": model_types()[0], "record": False}, {"model_type": model_types()[0]}]


@operation("analyse.network", cli="analyse network", route=("POST", "/api/analysis/network"), step=STRUCTURE,
           mutates=True, output=Network, examples=_network_examples)
def network(inp: NetworkInput, ctx: OpContext) -> Done[Network]:
    """Network measures of the map, a row per factor (recorded for reports).

    In- and out-degree, weighted degree where the links carry weights,
    betweenness, closeness, eigenvector centrality, how many factors and
    outcomes it reaches, and its community. The measures aren't defined the
    same way on every graph, so the result states each as computed: what
    follows direction, that a link's sign is never read, and how a map in
    several unconnected parts is treated. For a type whose model is the
    whole map.
    """
    from latris.operations import network_measures as nm
    from latris.operations.formalisms.network_measures import analyse
    from latris.operations.project import active_model_type

    payload = analyse(active_model_type(inp.model_type, root=ctx.root), root=ctx.root)
    sha = run_id = None
    if inp.record:
        sha, run_id = nm.record(payload, root=ctx.root)
    rows = [FactorMeasures(variable=r["label"], **{k: v for k, v in r.items() if k not in ("id", "label")})
            for r in payload["by_factor"]]
    return Done(Network(result_kind=nm.kind(payload["model_type"]), by_factor=rows, run_id=run_id,
                        **{k: v for k, v in payload.items() if k != "by_factor"}), sha)


class DriversInput(BaseModel):
    target: str = Arg(help="The factor (ID, label or ID prefix).")
    steps: int | None = Opt(None, "--steps", "-n", ge=1, help="Only the factors within this many links of it "
                                                               "(default: every factor with a chain to it).")
    model_type: str | None = _inside("drivers")


class Driver(BaseModel):
    entity_id: str
    label: str
    steps: int  # links on the shortest chain to the target
    shortest_chains: int  # how many chains are that short
    next_id: str  # the factor the first such chain goes through next
    next_label: str


class Drivers(BaseModel):
    model_type: str  # the model type read
    target_id: str
    target: str
    steps: int | None
    drivers: list[Driver]
    count: int


@operation("analyse.drivers", cli="analyse drivers", route=("GET", "/api/analysis/drivers/{target}"),
           step=STRUCTURE, output=Drivers, examples=_graph_example("drivers", target="Burnout"))
def drivers(inp: DriversInput, ctx: OpContext) -> Drivers:
    """What drives a factor in a model type: every factor with a chain of directed links to it, nearest
    first (upstream; `analyse propagate` runs downstream). A link's sign isn't read.

    It runs inside a model type that accepts it and reads that type as its
    check does: without what was left out of it.
    """
    from latris.operations.analysis import analyse_drivers

    read = _type_read("drivers", inp.model_type, ctx)
    target = _node(inp.target, ctx)
    found = analyse_drivers(target, ctx.root, steps=inp.steps, model_type=read)
    return Drivers(model_type=read, target_id=target, target=_labels(ctx)[target], steps=inp.steps,
                   count=len(found), drivers=[
        Driver(entity_id=d["id"], label=d["label"], steps=d["steps"], shortest_chains=d["shortest_chains"],
               next_id=d["next"], next_label=d["next_label"]) for d in found])


class ShortestPath(BaseModel):
    from_id: str
    to_id: str
    found: bool
    node_ids: list[str]  # the factors along it, in order; empty when there is no directed chain
    labels: list[str]
    steps: int | None
    shortest_chains: int | None  # how many chains are that short


@operation("analyse.shortest-path", cli="analyse shortest-path", route=("GET", "/api/analysis/shortest-path"),
           step=STRUCTURE, output=ShortestPath, examples=[{"from_node": "Workload", "to_node": "Burnout"}])
def shortest_path(inp: PathsInput, ctx: OpContext) -> ShortestPath:
    """The shortest chain of directed links from one factor to another, and how many are that short."""
    from latris.operations import network_measures as nm

    a, b = _node(inp.from_node, ctx), _node(inp.to_node, ctx)
    found = nm.project_shortest_path(a, b, root=ctx.root)
    if not found:
        return ShortestPath(from_id=a, to_id=b, found=False, node_ids=[], labels=[], steps=None,
                            shortest_chains=None)
    return ShortestPath(from_id=a, to_id=b, found=True, node_ids=found["path"], labels=found["labels"],
                        steps=found["steps"], shortest_chains=found["shortest_chains"])

