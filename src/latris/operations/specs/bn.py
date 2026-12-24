"""Bayesian networks: state spaces, tables, learning, queries, explanations, scenarios and options
(``latris bn …``, ``/api/bn``)."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, field_validator

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, name_equals, operation, split_commas
from latris.operations.specs._data_bindings import BindingUsed
from latris.schema.bn import BNScenario, CPTEntry, NoisyOrEntry, StateSpaceEntry
from latris.schema.common import ProvenanceOrigin

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, data-derived, literature, ai-proposed, …)."
RECORD_HELP = "Save the result for reports + log a run."

Commas = Annotated[list[str], BeforeValidator(split_commas)]
Numbers = Annotated[list[float], BeforeValidator(split_commas)]


def _labels(ctx: OpContext) -> dict[str, str]:
    from latris.operations import nodes

    return {e.id: e.label for e in nodes.list_nodes(root=ctx.root)}


def _states(value: Any, what: str) -> Any:
    """``["Node=state", …]`` as ``{"Node": "state"}``."""
    return name_equals(value, what)


def _dists(value: Any) -> Any:
    """``["Node=yes:0.8", "Node=a:0.6,b:0.4"]`` as ``{"Node": {"yes": 0.8}, …}``; a dict passes through."""
    if not isinstance(value, list):
        return value
    from latris.operations.bn import parse_distribution

    return dict(parse_distribution(str(item)) for item in value)


States = Annotated[dict[str, str], BeforeValidator(lambda v: _states(v, "evidence"))]
Dists = Annotated[dict[str, dict[str, float]], BeforeValidator(_dists)]


# ── state spaces ───────────────────────────────────────────────────────────────────────────────────────


class StateSpaceView(StateSpaceEntry):
    label: str


class StateSpaces(BaseModel):
    state_spaces: list[StateSpaceView]
    count: int


@operation("bn.state-spaces", cli="bn state-spaces", route=("GET", "/api/bn/state-spaces"),
           step="formalise.definitions", examples=[{}])
def state_spaces(inp: NoInput, ctx: OpContext) -> StateSpaces:
    """Every factor's states."""
    from latris.operations import bn

    labels = _labels(ctx)
    rows = [StateSpaceView(**e.model_dump(), label=labels.get(e.target_id, e.target_id))
            for e in bn.get_state_spaces(root=ctx.root).entries]
    return StateSpaces(state_spaces=rows, count=len(rows))


class SetStateSpaceInput(BaseModel):
    node: str = Arg(help="Node ID, ID prefix, or label.")
    states: Commas = Arg(help="Its states, e.g. 'low,med,high'.")
    ordered: bool = Opt(False, "--ordered", help="Mark as an ordinal (ordered) state space.")


@operation("bn.set-state-space", cli="bn set-state-space", route=("POST", "/api/bn/state-space"),
           step="formalise.definitions", mutates=True, output=StateSpaceView,
           examples=[{"node": "Season", "states": "wet,dry"}])
def set_state_space(inp: SetStateSpaceInput, ctx: OpContext) -> Done[StateSpaceView]:
    """Set the discrete state space of a chance node."""
    from latris.operations import bn

    entry, sha = bn.set_state_space(inp.node, inp.states, ordered=inp.ordered, root=ctx.root)
    return Done(StateSpaceView(**entry.model_dump(), label=_labels(ctx).get(entry.target_id, entry.target_id)), sha)


class RemoveStatesInput(BaseModel):
    node: str = Arg(help="Node ID, ID prefix, or label.")


class StatesRemoved(BaseModel):
    target_id: str
    label: str
    removed: int  # rows that went: its states, its table, the table's uncertainty


@operation("bn.remove-states", cli="bn remove-states", route=("DELETE", "/api/bn/state-space/{node}"),
           step="formalise.definitions", mutates=True, output=StatesRemoved, examples=[{"node": "Wet"}])
def remove_states(inp: RemoveStatesInput, ctx: OpContext) -> Done[StatesRemoved]:
    """Take a factor out of the network (its states and table go; it stays in the model map).

    Refused while another table uses it as a parent.
    """
    from latris.operations import bn

    target_id, removed, sha = bn.remove_states(inp.node, root=ctx.root)
    return Done(StatesRemoved(target_id=target_id, label=_labels(ctx).get(target_id, target_id), removed=removed), sha)


# ── tables ─────────────────────────────────────────────────────────────────────────────────────────────


class CPTView(CPTEntry):
    label: str
    kind: str  # "table", or "noisy-or" for a table expanded from its Noisy-OR
    parent_labels: list[str]


class CPTs(BaseModel):
    cpts: list[CPTView]
    count: int


def _cpt_view(cpt: CPTEntry, labels: dict[str, str], kind: str = "table") -> CPTView:
    return CPTView(**cpt.model_dump(), label=labels.get(cpt.target_id, cpt.target_id), kind=kind,
                   parent_labels=[labels.get(p, p) for p in cpt.parents])


@operation("bn.cpts", cli="bn cpts", route=("GET", "/api/bn/cpts"), step="formalise.values", examples=[{}])
def cpts(inp: NoInput, ctx: OpContext) -> CPTs:
    """Every factor's conditional probability table, one row per conditional distribution.

    A Noisy-OR factor's table is shown expanded (``kind`` says which).
    """
    from latris.operations import bn

    labels = _labels(ctx)
    canonical = {e.target_id for e in bn.get_noisy_or(root=ctx.root).entries}
    rows = [_cpt_view(c, labels, "noisy-or" if nid in canonical else "table")
            for nid, c in bn.effective_cpts(root=ctx.root).items()]
    return CPTs(cpts=rows, count=len(rows))


class SetCPTInput(BaseModel):
    node: str = Arg(help="Node ID, ID prefix, or label.")
    parents: Commas = Opt([], "--parents", "-p", help="Its parents, e.g. 'Rain,Sprinkler'.")
    probs: Numbers = Opt(..., "--probs", help="The probabilities, row-major (first parent slowest), e.g. '0.2,0.8'.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help="Where every row comes from.")
    source_id: str | None = Opt(None, "--source", help="Source ID stamped on every row.")


@operation("bn.set-cpt", cli="bn set-cpt", route=("POST", "/api/bn/cpt"), step="formalise.values", mutates=True,
           output=CPTView, examples=[{"node": "Rain", "probs": "0.3,0.7"}])
def set_cpt(inp: SetCPTInput, ctx: OpContext) -> Done[CPTView]:
    """Set a node's conditional probability table from a flat probability list.

    Probabilities are read in blocks of (number of node states), one block per parent-state combination, with
    the first parent varying slowest. Each block should sum to 1.
    """
    from latris.operations import bn

    cpt, sha = bn.set_cpt(inp.node, inp.parents, inp.probs, origin=inp.origin, source_id=inp.source_id,
                          root=ctx.root)
    return Done(_cpt_view(cpt, _labels(ctx)), sha)


def _parent_state_value(raw: str, what: str) -> tuple[str, str, float]:
    """'<parent>=<state>:<number>'."""
    if ":" not in raw or "=" not in raw.rsplit(":", 1)[0]:
        raise ValueError(f"{what} must be '<parent>=<state>:<number>', got {raw!r}")
    head, number = raw.rsplit(":", 1)
    parent, state = head.split("=", 1)
    try:
        return parent.strip(), state.strip(), float(number)
    except ValueError as exc:
        raise ValueError(f"the number in {raw!r} is not a number") from exc


class SetWeightedInput(BaseModel):
    node: str = Arg(help="Node ID, ID prefix, or label.")
    base: Numbers = Opt(..., "--base", help="The node's distribution when every weight is 0, e.g. '0.1,0.9'.")
    weights: dict[str, dict[str, float]] = Opt(
        ..., "--weight", "-w", help="'<parent>=<state>:<weight>' in logits (±1 moderate, ±3 strong); repeatable.")
    toward: str | None = Opt(None, "--toward", help="The node's state positive weights push toward (its first or "
                                                    "last; default the first).")
    origin: ProvenanceOrigin = Opt("human-elicited", "--origin", help=ORIGIN_HELP)
    source_id: str | None = Opt(None, "--source", help="Source ID.")

    @field_validator("weights", mode="before")
    @classmethod
    def _weights(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        out: dict[str, dict[str, float]] = {}
        for raw in value:
            parent, state, w = _parent_state_value(str(raw), "--weight")
            out.setdefault(parent, {})[state] = w
        return out


@operation("bn.set-weighted", cli="bn set-weighted", route=("POST", "/api/bn/weighted"), step="formalise.values",
           mutates=True, output=CPTView,
           examples=[{"node": "Wet", "base": "0.1,0.9", "weights": ["Rain=yes:3"]}])
def set_weighted(inp: SetWeightedInput, ctx: OpContext) -> Done[CPTView]:
    """Set a table from a base distribution and a weight per parent state (ordinal logistic).

    For a node with several many-state parents, where a full table is dozens of numbers and Noisy-OR (yes/no
    causes) doesn't fit. Example:
    `bn set-weighted "Exceedance" --base 0.02,0.98 -w "Bloom=severe:3" -w "Bloom=moderate:1.5" -w "Barrier=failed:2.5"`
    """
    from latris.operations import bn

    entry, sha = bn.set_weighted_table(inp.node, inp.base, inp.weights, toward=inp.toward,
                                       origin=inp.origin, source_id=inp.source_id, root=ctx.root)  # type: ignore[arg-type]
    return Done(_cpt_view(entry, _labels(ctx)), sha)


class NoisyOrView(NoisyOrEntry):
    label: str


class NoisyOrs(BaseModel):
    noisy_or: list[NoisyOrView]
    count: int


@operation("bn.noisy-or", cli="bn noisy-or", route=("GET", "/api/bn/noisy-or"), step="formalise.values",
           examples=[{}])
def noisy_or(inp: NoInput, ctx: OpContext) -> NoisyOrs:
    """The factors given as Noisy-OR: each cause's strength and the leak."""
    from latris.operations import bn

    labels = _labels(ctx)
    rows = [NoisyOrView(**e.model_dump(), label=labels.get(e.target_id, e.target_id))
            for e in bn.get_noisy_or(root=ctx.root).entries]
    return NoisyOrs(noisy_or=rows, count=len(rows))


class Cause(BaseModel):
    parent: str
    active_state: str
    prob: float


class SetNoisyOrInput(BaseModel):
    node: str = Arg(help="Binary node ID, ID prefix, or label.")
    causes: list[Cause] = Opt(..., "--cause", "-c", help="A cause as '<parent>=<active_state>:<prob>' (repeatable).")
    leak: float = Opt(0.0, "--leak", help="P(node active | all causes inactive).")
    active: str | None = Opt(None, "--active", help="The node's state the causes push toward (the effect "
                                                    "happening), e.g. yes.")
    origin: ProvenanceOrigin = Opt("human-elicited", "--origin", help=ORIGIN_HELP)
    source_id: str | None = Opt(None, "--source", help="Source ID for the spec.")

    @field_validator("causes", mode="before")
    @classmethod
    def _causes(cls, value: Any) -> Any:
        out = []
        for c in value or []:
            if isinstance(c, str):
                parent, state, prob = _parent_state_value(c, "--cause")
                c = {"parent": parent, "active_state": state, "prob": prob}
            out.append(c)
        return out


@operation("bn.set-noisy-or", cli="bn set-noisy-or", route=("POST", "/api/bn/noisy-or"), step="formalise.values",
           mutates=True, output=NoisyOrView,
           examples=[{"node": "Flood", "causes": ["Rain=yes:0.8"], "leak": 0.05, "active": "yes"}])
def set_noisy_or(inp: SetNoisyOrInput, ctx: OpContext) -> Done[NoisyOrView]:
    """Set a node's Noisy-OR parameterisation (binary node + binary causes).

    A compact alternative to a full CPT for high-fan-in nodes: each cause contributes independently. Stored as
    a spec and expanded to a full CPT at compute time. Example:
    `bn set-noisy-or "Outage" -c "Storm=yes:0.6" -c "Maintenance=yes:0.3" --leak 0.02 --active yes`
    """
    from latris.operations import bn

    entry, sha = bn.set_noisy_or(inp.node, inp.leak, [(c.parent, c.active_state, c.prob) for c in inp.causes],
                                 active=inp.active, origin=inp.origin, source_id=inp.source_id,  # type: ignore[arg-type]
                                 root=ctx.root)
    return Done(NoisyOrView(**entry.model_dump(), label=_labels(ctx).get(entry.target_id, entry.target_id)), sha)


class LearnInput(BaseModel):
    dataset: str = Arg(help="Dataset ID or name, or a recipe's output (<recipe>/<output>).")
    nodes: list[str] = Opt([], "--node", "-n", help="Restrict to these nodes (repeatable).")
    estimator: str = Opt("bayesian", "--estimator", help="Estimator: 'bayesian' or 'mle'.")
    prior: str = Opt("BDeu", "--prior", help="Bayesian prior: BDeu | K2 | dirichlet.")
    equivalent_sample_size: int = Opt(5, "--ess", help="Equivalent sample size (Bayesian prior strength).")
    apply: bool = Opt(False, "--apply", "--yes", "-y", help="Write the learned tables (without it: a preview).")


class LearnedNode(BaseModel):
    node_id: str
    label: str
    parents: list[str]
    rows_learned: int
    rows_kept: int  # rows a person elicited or verified: never replaced
    zero_support_combos: int
    skipped_reason: str | None
    origin: str  # what its table becomes: data-derived, or mixed where rows were kept


class Learned(BaseModel):
    dataset_id: str
    rows_used: int
    rows_dropped_na: int
    preview: list[LearnedNode]
    bindings: list[BindingUsed]  # the factors whose column came from their binding (`latris data bind`)
    applied: bool
    run_id: str | None


@operation("bn.learn", cli="bn learn", route=("POST", "/api/bn/learn"), step="formalise.values", mutates=True,
           output=Learned, examples=[{"dataset": "weather"}, {"dataset": "weather", "nodes": ["Wet"], "apply": True}])
def learn(inp: LearnInput, ctx: OpContext) -> Done[Learned]:
    """Fit CPTs from a dataset, protecting expert-entered rows.

    Without --apply, a preview: what each table would learn and keep. With it, writes the merged tables and
    records the run. Learned rows are stamped data-derived; rows a human elicited or verified are kept.
    """
    from latris.operations import bn_learn

    proposal = bn_learn.learn_cpts(inp.dataset, nodes=inp.nodes or None, estimator=inp.estimator,
                                   prior=inp.prior, equivalent_sample_size=inp.equivalent_sample_size,
                                   root=ctx.root)
    labels = _labels(ctx)
    preview = [LearnedNode(node_id=d.node_id, label=labels.get(d.node_id, d.node_id), parents=d.parents,
                           rows_learned=d.rows_learned, rows_kept=d.rows_kept,
                           zero_support_combos=d.zero_support_combos, skipped_reason=d.skipped_reason,
                           origin="mixed" if (d.rows_kept and d.rows_learned) else "data-derived")
               for d in proposal.diffs]
    sha = run_id = None
    if inp.apply and proposal.affected_ids:
        sha, run_id = bn_learn.apply_learned(proposal, root=ctx.root)
    return Done(Learned(dataset_id=proposal.dataset_id, rows_used=proposal.rows_used,
                        rows_dropped_na=proposal.rows_dropped_na, preview=preview,
                        bindings=[BindingUsed(**b) for b in proposal.bindings], applied=run_id is not None,
                        run_id=run_id), sha)


# ── asking the network ─────────────────────────────────────────────────────────────────────────────────


class Evidence(BaseModel):
    evidence: States = Opt({}, "--evidence", "-e", help="Observed node=state (repeatable).")
    soft: Dists = Opt({}, "--soft", "-s", help="Soft evidence 'Node=state:0.8' (80% sure) or "
                                               "'Node=a:0.6,b:0.4' (repeatable).")
    likelihood: Dists = Opt({}, "--likelihood", help="Likelihood evidence 'Node=yes:4,no:1' (the observation "
                                                     "favours yes 4:1).")
    record: bool = Opt(True, "--record/--no-record", help=RECORD_HELP)


class Asked(Evidence):
    interventions: States = Opt({}, "--set", help="An intervention 'Node=state': SET it (what if we make it so?), "
                                                  "not observe it (repeatable).")


class QueryInput(Asked):
    query: list[str] = Opt([], "--query", "-q", help="Node to compute (repeatable; default every node).")
    scenario: str | None = Opt(None, "--scenario", "-S", help="Apply a saved BN scenario (its observations, "
                               "settings and table overrides); evidence given here about a factor replaces the "
                               "scenario's.")


class Posterior(BaseModel):
    """Each node's distribution given what was asked, by node ID (``labels`` names them), and what was asked
    (the scenario's evidence and settings folded in)."""

    marginals: dict[str, dict[str, float]]
    labels: dict[str, str]
    evidence: dict[str, str]
    soft: dict[str, dict[str, float]]
    likelihood: dict[str, dict[str, float]]
    interventions: dict[str, str]
    scenario: str | None
    scenario_changes: list[str]
    method: str
    run_id: str | None


def _posterior(ctx: OpContext, record: bool, **kwargs: Any) -> Done[Posterior]:
    from latris.operations import bn

    result = bn.infer(root=ctx.root, **kwargs)
    sha = run_id = None
    if record and result.marginals:
        sha, run_id = bn.record_query(result, root=ctx.root)
    labels = _labels(ctx)
    return Done(Posterior(
        marginals=result.marginals, labels={k: labels.get(k, k) for k in result.marginals},
        evidence=result.evidence, soft=result.soft, likelihood=result.likelihood,
        interventions=result.interventions, scenario=result.scenario, scenario_changes=result.scenario_changes,
        method=result.method, run_id=run_id), sha)


class MarginalsInput(BaseModel):
    record: bool = Opt(True, "--record/--no-record", help=RECORD_HELP)


@operation("bn.marginals", cli="bn marginals", route=("POST", "/api/bn/marginals"), step="analyse.base_case",
           mutates=True, output=Posterior, examples=[{"record": False}])
def marginals(inp: MarginalsInput, ctx: OpContext) -> Done[Posterior]:
    """Every node's prior distribution: the network with nothing observed."""
    return _posterior(ctx, inp.record)


@operation("bn.query", cli="bn query", route=("POST", "/api/bn/query"), step="analyse.base_case", mutates=True,
           output=Posterior, examples=[{"evidence": ["Wet=yes"], "query": ["Rain"]},
                                       {"interventions": ["Rain=yes"], "record": False}])
def query(inp: QueryInput, ctx: OpContext) -> Done[Posterior]:
    """Compute posterior marginals given evidence (recorded, so reports can show the posteriors).

    --set makes a factor so (the do-operator): what follows from it changes, its own causes don't — 'what if
    the barrier is upgraded?' rather than 'what does seeing it working tell us?'.

    Hard evidence (-e Wet=yes) says a node is observed. Soft evidence (-s Wet=yes:0.8) says how sure you are:
    afterwards P(Wet = yes) is 0.8, and the other states share the rest. --likelihood gives how much an
    observation favours each state instead.
    """
    return _posterior(ctx, inp.record, query=inp.query or None, evidence=inp.evidence or None,
                      soft=inp.soft or None, likelihood=inp.likelihood or None,
                      interventions=inp.interventions or None, scenario=inp.scenario)


class ExplainInput(Asked):
    over: list[str] = Opt([], "--over", help="Explain only these nodes (MAP); default every unobserved node (MPE).")


class Explanation(BaseModel):
    summary: str
    result: dict[str, Any]  # the combination, its probability, and each node's runner-up
    run_id: str | None


@operation("bn.explain", cli="bn explain", route=("POST", "/api/bn/explain"), step="analyse.base_case",
           mutates=True, output=Explanation, examples=[{"evidence": ["Wet=yes"], "record": False}])
def explain(inp: ExplainInput, ctx: OpContext) -> Done[Explanation]:
    """The single most likely combination of states, given the evidence.

    "Given the flood, what's the likeliest combination of causes?" Shows the combination, how probable it is,
    how many times likelier each state is than its runner-up, and where a node's own favourite differs from the
    combination. --set makes a factor so: it leaves the explanation, and its causes are explained as if unset.
    """
    from latris.operations import bn

    out = bn.explain(over=inp.over or None, evidence=inp.evidence or None, soft=inp.soft or None,
                     likelihood=inp.likelihood or None, interventions=inp.interventions or None, root=ctx.root)
    sha = run_id = None
    if inp.record:
        sha, run_id = bn.record_explanation(out, root=ctx.root)
    return Done(Explanation(summary=bn.describe_explanation(out), result=out, run_id=run_id), sha)


# ── scenarios and options ──────────────────────────────────────────────────────────────────────────────


class BnScenarioView(BNScenario):
    changes: list[str]  # what it changes, in words


class BnScenarios(BaseModel):
    scenarios: list[BnScenarioView]
    count: int


@operation("bn.scenarios", cli="bn scenarios", route=("GET", "/api/bn/scenarios"), step="formalise.scenarios",
           examples=[{}])
def scenarios(inp: NoInput, ctx: OpContext) -> BnScenarios:
    """The saved BN scenarios and what each one changes."""
    from latris.operations import bn_scenarios

    labels = _labels(ctx)
    rows = [BnScenarioView(**s.model_dump(), changes=bn_scenarios.describe_changes(s, labels))
            for s in bn_scenarios.list_scenarios(root=ctx.root)]
    return BnScenarios(scenarios=rows, count=len(rows))


class BnSetScenarioInput(BaseModel):
    name: str = Arg(help="Scenario name, e.g. 'Barrier upgraded' or 'Hot week'.")
    observe: list[str] = Opt([], "--observe", "-e", help="Observed 'Node=state' (repeatable).")
    soft: list[str] = Opt([], "--soft", "-s", help="Soft evidence 'Node=state:0.8' (repeatable).")
    likelihood: list[str] = Opt([], "--likelihood", help="Likelihood evidence 'Node=yes:4,no:1'.")
    interventions: list[str] = Opt([], "--set", help="An intervention 'Node=state': SET it (do-operator).")
    tables: list[str] = Opt(
        [], "--table", "-t", help="New probabilities for some rows: 'Node[Parent=state]=0.1,0.9' (rows with those "
        "parent states) or 'Node=0.1,0.9' (every row). The model's own table is unchanged.")
    extends: str | None = Opt(None, "--extends", help="Build on another saved BN scenario: its changes apply "
                                                      "first, these on top.")
    description: str = Opt("", "--description", "-d", help="What the scenario represents.")
    rationale: str = Opt("", "--rationale", help="Why these values (assumption, policy, source).")
    source_id: str | None = Opt(None, "--source", help="Source ID backing the values.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)


@operation("bn.set-scenario", cli="bn set-scenario", route=("POST", "/api/bn/scenario"),
           step="formalise.scenarios", mutates=True, output=BnScenarioView,
           examples=[{"name": "Dry", "tables": ["Rain=0.05,0.95"], "description": "A drought"}])
def set_scenario(inp: BnSetScenarioInput, ctx: OpContext) -> Done[BnScenarioView]:
    """Save a named BN what-if: observations, settings and table overrides, without changing the model.

    Use it to test a barrier upgrade or a policy (--table, --set) or to define a situation (--observe):
    `bn query --scenario NAME`, `latris analyse uncertainty --scenario NAME`, and `bn compare` to compare
    options.
    """
    from latris.operations import bn_scenarios

    s, sha = bn_scenarios.set_scenario(
        inp.name, observe=inp.observe, soft=inp.soft, likelihood=inp.likelihood, set_=inp.interventions,
        tables=inp.tables, extends=inp.extends, description=inp.description, rationale=inp.rationale,
        source_id=inp.source_id, origin=inp.origin, root=ctx.root,  # type: ignore[arg-type]
    )
    return Done(BnScenarioView(**s.model_dump(), changes=bn_scenarios.describe_changes(s, _labels(ctx))), sha)


class RemoveScenarioInput(BaseModel):
    name: str = Arg(help="Scenario name.")


class BnRemoved(BaseModel):
    removed: str


@operation("bn.remove-scenario", cli="bn remove-scenario", route=("DELETE", "/api/bn/scenario/{name}"),
           step="formalise.scenarios", mutates=True, output=BnRemoved, examples=[{"name": "Wet week"}])
def remove_scenario(inp: RemoveScenarioInput, ctx: OpContext) -> Done[BnRemoved]:
    """Remove a saved BN scenario (not one another scenario extends)."""
    from latris.operations import bn_scenarios

    return Done(BnRemoved(removed=inp.name), bn_scenarios.remove_scenario(inp.name, root=ctx.root))


class BnCompareInput(Evidence):
    target: str = Arg(help="The node whose probability the options are compared on.")
    scenarios: list[str] = Opt(..., "--scenario", "-S", help="A saved BN scenario (an option); repeat.")
    state: str | None = Opt(None, "--state", help="The state to compare (default: the first state).")
    reference: str | None = Opt(
        None, "--reference", "-r", help="What every option is measured against: 'baseline' or a compared "
        "scenario. Default: the scenario an option extends, if compared; otherwise the baseline.")
    runs: int = Opt(500, "--runs", "-n", help="Draws of the uncertain tables (0: point values only).")
    seed: int = Opt(1234, "--seed", help="Random seed; the same seed gives the same draws.")
    max_seconds: float = Opt(60.0, "--max-seconds", help="Refuse a run that would take longer.")


class Comparison(BaseModel):
    summary: list[str]  # one line per option
    result: dict[str, Any]  # the comparison as the report reads it
    run_id: str | None


@operation("bn.compare", cli="bn compare", route=("POST", "/api/bn/compare"), step="analyse.options",
           mutates=True, output=Comparison,
           examples=[{"target": "Wet", "scenarios": ["Wet week"], "runs": 0, "record": False}])
def compare(inp: BnCompareInput, ctx: OpContext) -> Done[Comparison]:
    """Compare options: P(target = state) under the baseline network and each saved BN scenario.

    With table uncertainty (`latris range set`), every option is asked on the same draws of the tables, so each
    difference is measured draw by draw. Each row names its reference: an option that extends a compared
    scenario is measured against it, the rest against the baseline (the network with no scenario changes).
    """
    from latris.operations import bn
    from latris.operations.bn_compare import describe_option

    out = bn.run_compare(inp.target, inp.scenarios, state=inp.state, evidence=inp.evidence or None,
                         soft=inp.soft or None, likelihood=inp.likelihood or None, reference=inp.reference,
                         runs=inp.runs, seed=inp.seed, max_seconds=inp.max_seconds, root=ctx.root)
    sha = run_id = None
    if inp.record:
        sha, run_id = bn.record_compare(out, root=ctx.root)
    return Done(Comparison(summary=[describe_option(out, r) for r in out["options"]], result=out, run_id=run_id),
                sha)
