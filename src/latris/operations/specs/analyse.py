"""The model map's graph analyses (loops, propagation, d-separation, the Markov blanket, paths, adjustment
sets), effect estimates and their hand-off (a brief out, an external estimate back), and each type's
uncertainty and sensitivity analysis (``latris analyse …``, ``/api/analysis``)."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, name_equals, operation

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


# ── The model map's structure ─────────────────────────────────────────────────────────────────────────


class Loop(BaseModel):
    classification: Literal["R", "B", "unknown"]
    node_ids: list[str]
    edge_ids: list[str]
    labels: list[str]  # the factors round the loop, in order
    model_types: list[str]  # the selected model types it lies in


class Loops(BaseModel):
    loops: list[Loop]
    count: int


@operation("analyse.loops", cli="analyse loops", route=("GET", "/api/analysis/loops"), step=STRUCTURE,
           output=Loops, examples=[{}])
def loops(inp: NoInput, ctx: OpContext) -> Loops:
    """List all feedback loops with R/B classification."""
    from latris.operations.analysis import analyse_loops, loop_model_types

    found = analyse_loops(ctx.root)
    labels = _labels(ctx)
    tags = loop_model_types(found, root=ctx.root)
    return Loops(loops=[Loop(classification=lp.classification, node_ids=list(lp.node_ids),
                             edge_ids=list(lp.edge_ids), labels=[labels.get(n, n) for n in lp.node_ids],
                             model_types=tag) for lp, tag in zip(found, tags, strict=True)], count=len(found))


class TargetInput(BaseModel):
    target: str = Arg(help="The factor (ID, label or ID prefix).")


class Effect(BaseModel):
    entity_id: str
    label: str
    effect: Literal["+", "-", "ambiguous"]
    paths_positive: int
    paths_negative: int
    direct_effect: Literal["+", "-", "ambiguous"] | None  # the sign along the shortest route: what happens first
    direct_steps: int | None


class Propagation(BaseModel):
    source_id: str
    source: str
    effects: list[Effect]
    note: str | None = None


@operation("analyse.propagate", cli="analyse propagate", route=("GET", "/api/analysis/propagate/{target}"),
           step=STRUCTURE, output=Propagation, examples=[{"target": "Workload"}])
def propagate(inp: TargetInput, ctx: OpContext) -> Propagation:
    """Trace qualitative impact from a variable through the graph."""
    from latris.operations.analysis import analyse_propagation

    source = _node(inp.target, ctx)
    labels = _labels(ctx)
    effects = analyse_propagation(source, ctx.root)
    ambiguous = sum(e.effect == "ambiguous" for e in effects)
    note = (f"{ambiguous} of {len(effects)} effects are ambiguous: routes of both signs reach them, usually "
            "because feedback loops carry the change back round. direct_effect is the sign along the shortest "
            "route — what happens first, before the loops respond; which wins later depends on strengths and "
            "delays, which only a quantified model (a simulation) can say.") if ambiguous else None
    return Propagation(source_id=source, source=labels.get(source, source), note=note, effects=[
        Effect(entity_id=e.entity_id, label=labels.get(e.entity_id, e.entity_id), effect=e.effect,
               paths_positive=e.paths_positive, paths_negative=e.paths_negative, direct_effect=e.direct_effect,
               direct_steps=e.direct_steps)
        for e in effects])


class DSepInput(BaseModel):
    x: str = Arg(help="Source variable (ID, label, or prefix).")
    y: str = Arg(help="Target variable (ID, label, or prefix).")
    given: list[str] = Opt([], "--given", "-g", help="Conditioning variable (repeatable).")


class DSeparation(BaseModel):
    x_id: str
    y_id: str
    given_ids: list[str]
    x: str
    y: str
    given: list[str]
    d_separated: bool


@operation("analyse.d-sep", cli="analyse d-sep", route=("GET", "/api/analysis/d-separation"), step=STRUCTURE,
           output=DSeparation, examples=[{"x": "Age", "y": "Heart health", "given": ["Exercise"]}])
def d_sep(inp: DSepInput, ctx: OpContext) -> DSeparation:
    """Test d-separation between two variables given a conditioning set."""
    from latris.operations.analysis import analyse_d_separation

    x, y = _node(inp.x, ctx), _node(inp.y, ctx)
    given = sorted({_node(g, ctx) for g in inp.given})
    labels = _labels(ctx)
    return DSeparation(x_id=x, y_id=y, given_ids=given, x=labels[x], y=labels[y],
                       given=[labels[g] for g in given],
                       d_separated=bool(analyse_d_separation({x}, {y}, set(given), root=ctx.root)))


class Blanket(BaseModel):
    target_id: str
    label: str
    blanket_ids: list[str]
    blanket: list[str]  # their labels


@operation("analyse.blanket", cli="analyse blanket", route=("GET", "/api/analysis/blanket/{target}"),
           step=STRUCTURE, output=Blanket, examples=[{"target": "Exercise"}])
def blanket(inp: TargetInput, ctx: OpContext) -> Blanket:
    """Show the Markov blanket of a variable."""
    from latris.operations.analysis import analyse_blanket

    target = _node(inp.target, ctx)
    labels = _labels(ctx)
    ids = sorted(analyse_blanket(target, ctx.root), key=lambda n: labels.get(n, n))
    return Blanket(target_id=target, label=labels.get(target, target), blanket_ids=ids,
                   blanket=[labels.get(n, n) for n in ids])


class PathsInput(BaseModel):
    from_node: str = Arg(help="Source variable.")
    to_node: str = Arg(help="Target variable.")


class PathNode(BaseModel):
    entity_id: str
    label: str
    role: Literal["endpoint", "chain", "fork", "collider"]


class GraphPath(BaseModel):
    directed: bool
    nodes: list[PathNode]


class Paths(BaseModel):
    from_id: str
    to_id: str
    paths: list[GraphPath]
    count: int


@operation("analyse.paths", cli="analyse paths", route=("GET", "/api/analysis/paths"), step=STRUCTURE,
           output=Paths, examples=[{"from_node": "Exercise", "to_node": "Heart health"}])
def paths(inp: PathsInput, ctx: OpContext) -> Paths:
    """Enumerate all paths between two variables with classification."""
    from latris.operations.analysis import analyse_paths

    a, b = _node(inp.from_node, ctx), _node(inp.to_node, ctx)
    labels = _labels(ctx)
    found = analyse_paths(a, b, ctx.root)
    return Paths(from_id=a, to_id=b, count=len(found), paths=[
        GraphPath(directed=p.is_directed, nodes=[
            PathNode(entity_id=n.entity_id, label=labels.get(n.entity_id, n.entity_id), role=n.classification)
            for n in p.nodes])
        for p in found])


class EffectInput(BaseModel):
    treatment: str = Arg(help="Treatment/exposure variable.")
    outcome: str = Arg(help="Outcome variable.")


class AdjustmentSets(BaseModel):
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
           step=STRUCTURE, output=AdjustmentSets, examples=[{"treatment": "Exercise", "outcome": "Heart health"}])
def adjustment_sets(inp: EffectInput, ctx: OpContext) -> AdjustmentSets:
    """Find valid adjustment sets via the backdoor criterion."""
    from latris.operations.analysis import analyse_adjustment_search

    x, y = _node(inp.treatment, ctx), _node(inp.outcome, ctx)
    labels = _labels(ctx)
    search = analyse_adjustment_search(x, y, ctx.root)
    sets = [sorted(s) for s in search.sets]
    return AdjustmentSets(treatment_id=x, outcome_id=y, adjustment_sets=sets,
                          labels=[sorted(labels.get(n, n) for n in s) for s in sets], count=len(sets),
                          complete=search.complete, searched_to=search.searched_to, max_size=search.max_size,
                          max_checks=search.max_checks)


# ── Effect estimates ─────────────────────────────────────────────────────────────────────────────────


class EstimateInput(EffectInput):
    treatment: str = Arg(help="The factor whose effect you want (the treatment / exposure).")
    outcome: str = Arg(help="The factor it affects.")
    dataset: str = Opt(..., "--dataset", "-d", help="A registered dataset (`latris data` / the app).")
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


@operation("analyse.estimate", cli="analyse estimate", route=("POST", "/api/analysis/estimate"), step=ESTIMATION,
           mutates=True, output=dict[str, Any],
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
    dataset: str | None = Opt(None, "--dataset", "-d", help="A registered dataset: the brief then recommends a set "
                                                            "it measures and maps factors to columns.")
    columns: Pairs = Opt({}, "--column", help="'Factor=column' where the names differ; repeatable.")
    adjust: list[str] = Opt([], "--adjust", help="Adjust for exactly these (checked against the DAG); repeatable. "
                                                 "Default: the recommended set.")
    contrast: str | None = Opt(None, "--contrast", help="The contrast to estimate, in words (default: the average "
                                                        "causal effect).")


@operation("analyse.brief", cli="analyse brief", route=("POST", "/api/analysis/brief"), step=ESTIMATION,
           output=dict[str, Any],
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


@operation("analyse.record-estimate", cli="analyse record-estimate", route=("POST", "/api/analysis/external-estimates"),
           step=ESTIMATION, mutates=True, output=dict[str, Any],
           examples=[{"treatment": "Exercise", "outcome": "Heart health", "estimate": 2.0, "estimator": "IPW",
                      "ci_low": 1.8, "ci_high": 2.2, "software": "R 4.4, WeightIt 1.3"}])
def record_estimate(inp: RecordEstimateInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Record an estimate of TREATMENT → OUTCOME made outside Latris.

    It is recorded as external and unverified (until a person runs
    `latris analyse review-estimate`), and the report shows it beside
    Latris's own regression estimate of the same effect, never in its place.
    """
    from latris.operations import estimation_brief

    sha, run_id, payload = estimation_brief.record_external(
        inp.treatment, inp.outcome, inp.estimate, estimator=inp.estimator, ci_low=inp.ci_low, ci_high=inp.ci_high,
        software=inp.software, measure=inp.measure, n=inp.n, data_source=inp.data_source,
        adjust=inp.adjust or None, brief=inp.brief, code_ref=inp.code_ref, notes=inp.notes, root=ctx.root)
    return Done({**payload, "run_id": run_id}, sha)


class ReviewEstimateInput(BaseModel):
    run_id: str = Arg(help="The external estimate's run id (or its start).", metavar="RUN")


@operation("analyse.review-estimate", cli="analyse review-estimate",
           route=("POST", "/api/analysis/external-estimates/{run_id}/review"), step=ESTIMATION, mutates=True,
           person=True, output=dict[str, Any], examples=[{"run_id": EXAMPLE_EXTERNAL}])
def review_estimate(inp: ReviewEstimateInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Mark an external estimate reviewed by you: you have checked how it was made.

    The run log is append-only, so this records the estimate again, marked
    checked and naming you. An AI-driven session can't review.
    """
    from latris.operations import estimation_brief

    ctx.require_person("review an external estimate")
    sha, new_id, payload = estimation_brief.review_external(inp.run_id, root=ctx.root)
    return Done({**payload, "run_id": new_id}, sha)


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


class SensitivityInput(StepInput):
    method: str | None = Opt(None, "--method", "-m", help="sobol (variance shares) | morris (a cheaper screen) | "
                                                          "tornado (one input at a time) | sweep (equation models: "
                                                          "one input across a range). Required where the type "
                                                          "offers several.")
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

