"""Markov cohort models: states and strategies, transitions and hazards, costs and utilities, the start, the
settings, the model, its analysis and survival fits (``latris markov …``, ``/api/markov``)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, name_equals, operation
from latris.operations.specs._formalism import AnalysePayload, DatasetUsed, analyse_op
from latris.schema.common import ProvenanceOrigin
from latris.schema.markov import MarkovHazardEntry, MarkovRewardEntry, MarkovStartEntry, MarkovTransitionEntry
from latris.schema.settings import MarkovSettings

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, data-derived, literature, ai-proposed, …)."
DEFS = "formalise.definitions"
VALUES = "formalise.values"
Clock = Literal["model", "state"]
Distribution = Literal["exponential", "weibull", "gompertz"]
CLOCK_HELP = "Count the cycles from the start (model) or from entering the state (state)."


def _labelled(cls: type, entry: Any, ctx: OpContext, **extra: Any) -> Any:
    """``entry`` as ``cls``: the same fields, with what a reader calls its target (``label``)."""
    from latris.operations.targets import name_of

    return cls(**entry.model_dump(), label=name_of(entry.target_id, ctx.root), **extra)


class MarkovTransition(MarkovTransitionEntry):
    label: str  # the link, as a reader names it


class MarkovHazard(MarkovHazardEntry):
    label: str


class MarkovReward(MarkovRewardEntry):
    label: str  # the state


class MarkovStart(MarkovStartEntry):
    label: str


class MarkovElementInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    element: Literal["state", "strategy"] = Arg(help="state | strategy")


class MarkovElement(BaseModel):
    target_id: str
    label: str
    element: Literal["state", "strategy"]


@operation("markov.element", cli="markov element", route=("POST", "/api/markov/element"), step=DEFS,
           mutates=True, output=MarkovElement, examples=[{"target": "Well", "element": "state"}])
def element(inp: MarkovElementInput, ctx: OpContext) -> Done[MarkovElement]:
    """Make a factor a state the cohort can be in (Healthy, Sick, Dead) or a strategy being compared (Standard
    care, New drug). Transitions are ordinary links between states."""
    from latris.operations import markov
    from latris.operations.targets import name_of

    target_id, sha = markov.set_element(inp.target, inp.element, root=ctx.root)
    return Done(MarkovElement(target_id=target_id, label=name_of(target_id, ctx.root), element=inp.element), sha)


class MarkovCycles(BaseModel):
    strategy: str | None = Opt(None, "--strategy", help="Only under this strategy (default: every strategy).")
    from_cycle: int | None = Opt(None, "--from-cycle", help="Only from this cycle (1 is the first).")
    to_cycle: int | None = Opt(None, "--to-cycle", help="Only up to this cycle (default: every cycle).")
    clock: Clock = Opt("model", "--clock", help=CLOCK_HELP)


class MarkovProvenance(BaseModel):
    source_id: str | None = Opt(None, "--source", help="Source ID the value comes from.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked it against its source.")
    notes: str | None = Opt(None, "--notes")


class MarkovTransitionInput(MarkovProvenance, MarkovCycles):
    link: str = Arg(help="'From state -> To state' (an existing link).")
    probability: float = Arg(help="Probability of moving along it in one cycle.")


@operation("markov.transition", cli="markov transition", route=("POST", "/api/markov/transition"), step=VALUES,
           mutates=True, output=MarkovTransition,
           examples=[{"link": "Well -> Ill", "probability": 0.2}, {"link": "Well -> Ill", "probability": 0.3,
                                                                   "to_cycle": 2}])
def transition(inp: MarkovTransitionInput, ctx: OpContext) -> Done[MarkovTransition]:
    """Set a per-cycle transition probability. Whatever doesn't leave a state stays in it.

    With --from-cycle / --to-cycle it holds only in those cycles (a treatment effect for the first two years:
    --to-cycle 2); in the rest the value for every cycle holds. `markov remove-transition` takes one away.
    """
    from latris.operations import markov

    entry, sha = markov.set_transition(
        inp.link, inp.probability, strategy=inp.strategy, from_cycle=inp.from_cycle, to_cycle=inp.to_cycle,
        clock=inp.clock, origin=inp.origin, source_id=inp.source_id, checked=inp.checked, notes=inp.notes,
        root=ctx.root)
    return Done(_labelled(MarkovTransition, entry, ctx), sha)


class MarkovRemoveTransitionInput(MarkovCycles):
    link: str = Arg(help="'From state -> To state'.")


class MarkovRemoved(BaseModel):
    """What was taken away: of which link or state, under which strategy, in which cycles."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    of: str
    strategy: str | None = None
    from_cycle: int | None = None
    to_cycle: int | None = None


@operation("markov.remove-transition", cli="markov remove-transition",
           route=("POST", "/api/markov/transition/remove"), step=VALUES, mutates=True, output=MarkovRemoved,
           examples=[{"link": "Well -> Ill"}])
def remove_transition(inp: MarkovRemoveTransitionInput, ctx: OpContext) -> Done[MarkovRemoved]:
    """Take a transition probability away: the one for every cycle, or with the same --from-cycle / --to-cycle
    the one for those cycles."""
    from latris.operations import markov

    sha = markov.remove_transition(inp.link, strategy=inp.strategy, from_cycle=inp.from_cycle,
                                   to_cycle=inp.to_cycle, clock=inp.clock, root=ctx.root)
    return Done(MarkovRemoved(of=inp.link, strategy=inp.strategy, from_cycle=inp.from_cycle,
                              to_cycle=inp.to_cycle), sha)


class MarkovHazardInput(MarkovProvenance):
    link: str = Arg(help="'From state -> To state' (an existing link).")
    distribution: Distribution | None = Arg(None, help="exponential | weibull | gompertz (omit for a ratio "
                                                       "alone).")
    rate: float | None = Opt(None, "--rate", help="The rate λ (per unit of time).")
    shape: float | None = Opt(None, "--shape", help="The shape γ (Weibull: > 0; Gompertz: not 0).")
    hazard_ratio: float | None = Opt(None, "--hazard-ratio", help="Times the hazard; with --strategy and no "
                                     "distribution, times the hazard every strategy shares.")
    clock: Clock = Opt("model", "--clock", help="Time since the start (model) or since entering the from-state "
                                                "(state).")
    strategy: str | None = Opt(None, "--strategy", help="Only under this strategy (default: every strategy).")


@operation("markov.hazard", cli="markov hazard", route=("POST", "/api/markov/hazard"), step=VALUES, mutates=True,
           output=MarkovHazard,
           examples=[{"link": "Well -> Ill", "distribution": "weibull", "rate": 0.1, "shape": 1.2}])
def hazard(inp: MarkovHazardInput, ctx: OpContext) -> Done[MarkovHazard]:
    """Give a transition a probability from a survival distribution.

    Each cycle's is 1 − exp(−(H(t) − H(t − 1))) for the cumulative hazard H — λt (exponential), λt^γ
    (Weibull), (λ/γ)(e^(γt) − 1) (Gompertz) — with t the time since the start, or with --clock state the time
    since entering the from-state (a tunnel state). It replaces the link's value for every cycle; a value for
    some cycles only still holds in those. A strategy can give only --hazard-ratio: its hazard is the shared
    one times the ratio (proportional hazards). `markov remove-hazard` takes it away.
    """
    from latris.operations import markov

    entry, sha = markov.set_hazard(inp.link, inp.distribution, inp.rate, shape=inp.shape,
                                   hazard_ratio=inp.hazard_ratio, clock=inp.clock, strategy=inp.strategy,
                                   origin=inp.origin, source_id=inp.source_id, checked=inp.checked,
                                   notes=inp.notes, root=ctx.root)
    return Done(_labelled(MarkovHazard, entry, ctx), sha)


class MarkovRemoveHazardInput(BaseModel):
    link: str = Arg(help="'From state -> To state'.")
    strategy: str | None = Opt(None, "--strategy", help="The strategy's own hazard (default: the shared one).")


@operation("markov.remove-hazard", cli="markov remove-hazard", route=("POST", "/api/markov/hazard/remove"),
           step=VALUES, mutates=True, output=MarkovRemoved, examples=[{"link": "Ill -> Dead"}])
def remove_hazard(inp: MarkovRemoveHazardInput, ctx: OpContext) -> Done[MarkovRemoved]:
    """Take a link's hazard away."""
    from latris.operations import markov

    sha = markov.remove_hazard(inp.link, strategy=inp.strategy, root=ctx.root)
    return Done(MarkovRemoved(of=inp.link, strategy=inp.strategy), sha)


class MarkovRewardInput(MarkovCycles):
    state: str = Arg(help="A state.")
    cost: float | None = Opt(None, "--cost", help="Cost per cycle in this state.")
    utility: float | None = Opt(None, "--utility", help="Utility weight per year (1 = full health, 0 = dead).")
    source_id: str | None = Opt(None, "--source", help="Source ID the values come from.")
    origin: ProvenanceOrigin | None = Opt(None, "--origin", help=ORIGIN_HELP)
    checked: bool | None = Opt(None, "--checked/--unchecked", "--verified/--unverified",
                               help="A person has checked it against its source.")
    notes: str | None = Opt(None, "--notes")


@operation("markov.reward", cli="markov reward", route=("POST", "/api/markov/reward"), step=VALUES, mutates=True,
           output=MarkovReward, examples=[{"state": "Well", "cost": 100, "utility": 0.9}])
def reward(inp: MarkovRewardInput, ctx: OpContext) -> Done[MarkovReward]:
    """Set a state's cost per cycle and/or utility (only what you give changes).

    With --from-cycle / --to-cycle it holds only in those cycles (a drug paid for in the first two years:
    --to-cycle 2). `markov remove-reward` takes them away.
    """
    from latris.operations import markov

    fields = inp.model_dump(include={"cost", "utility", "source_id", "origin", "checked", "notes"},
                            exclude_none=True)
    entry, sha = markov.set_reward(inp.state, strategy=inp.strategy, from_cycle=inp.from_cycle,
                                   to_cycle=inp.to_cycle, clock=inp.clock, root=ctx.root, **fields)
    return Done(_labelled(MarkovReward, entry, ctx), sha)


class MarkovRemoveRewardInput(MarkovCycles):
    state: str = Arg(help="A state.")


@operation("markov.remove-reward", cli="markov remove-reward", route=("POST", "/api/markov/reward/remove"),
           step=VALUES, mutates=True, output=MarkovRemoved, examples=[{"state": "Well"}])
def remove_reward(inp: MarkovRemoveRewardInput, ctx: OpContext) -> Done[MarkovRemoved]:
    """Take a state's cost and utility away: those for every cycle, or with the same --from-cycle / --to-cycle
    those for these cycles."""
    from latris.operations import markov

    sha = markov.remove_reward(inp.state, strategy=inp.strategy, from_cycle=inp.from_cycle, to_cycle=inp.to_cycle,
                               clock=inp.clock, root=ctx.root)
    return Done(MarkovRemoved(of=inp.state, strategy=inp.strategy, from_cycle=inp.from_cycle, to_cycle=inp.to_cycle),
                sha)


class MarkovStartInput(BaseModel):
    state: str = Arg(help="A state.")
    proportion: float = Arg(help="Share of the cohort starting here (all shares sum to 1).")


@operation("markov.start", cli="markov start", route=("POST", "/api/markov/start"), step=VALUES, mutates=True,
           output=MarkovStart, examples=[{"state": "Well", "proportion": 1}])
def start(inp: MarkovStartInput, ctx: OpContext) -> Done[MarkovStart]:
    """Set where the cohort starts."""
    from latris.operations import markov

    entry, sha = markov.set_start(inp.state, inp.proportion, root=ctx.root)
    return Done(_labelled(MarkovStart, entry, ctx), sha)


@operation("markov.settings", cli="markov settings", route=("GET", "/api/markov/settings"), step=DEFS,
           output=MarkovSettings, examples=[{}])
def settings(inp: NoInput, ctx: OpContext) -> MarkovSettings:
    """The horizon, discounting, how cycles are counted, willingness to pay and units."""
    from latris.operations import markov

    return markov.get_settings(root=ctx.root)


class MarkovSettingsInput(BaseModel):
    num_cycles: int | None = Opt(None, "--cycles", help="Number of cycles (the time horizon).")
    cycle_length: float | None = Opt(None, "--cycle-length", help="Length of a cycle, in time units.")
    time_units: Literal["days", "weeks", "months", "years"] | None = Opt(None, "--time-units")
    discount_rate: float | None = Opt(None, "--discount", help="Annual discount rate for costs, e.g. 0.035.")
    outcome_discount_rate: float | None = Opt(None, "--outcome-discount", help="For outcomes (default: as costs).")
    half_cycle_correction: bool | None = Opt(None, "--half-cycle/--no-half-cycle", help="Half-cycle correction.")
    count_at: Literal["start", "end"] | None = Opt(
        None, "--count-at", help="Without half-cycle correction: count each cycle at its start or end.")
    state_time_limit: int | None = Opt(None, "--state-time-limit",
                                       help="Tunnel states: cycles in a state told apart (default: all).")
    wtp: float | None = Opt(None, "--wtp", help="Willingness to pay per unit of outcome, e.g. 20000 per QALY.")
    cost_units: str | None = Opt(None, "--cost-units", help="e.g. '£'")
    outcome_units: str | None = Opt(None, "--outcome-units", help="e.g. 'QALY'")


@operation("markov.set-settings", cli="markov set-settings", route=("POST", "/api/markov/settings"), step=DEFS,
           mutates=True, output=MarkovSettings, examples=[{"num_cycles": 20, "wtp": 20000}])
def set_settings(inp: MarkovSettingsInput, ctx: OpContext) -> Done[MarkovSettings]:
    """Set the horizon, discounting, how cycles are counted (half-cycle correction, or --no-half-cycle with
    --count-at start | end), willingness to pay and units. Only what you give changes."""
    from latris.operations import markov

    s, sha = markov.set_settings(root=ctx.root, **inp.model_dump(exclude_none=True))
    return Done(s, sha)


class MarkovProblem(BaseModel):
    target_id: str | None
    message: str


class MarkovModel(BaseModel):
    """Everything the model is made of, as stored (``elements``, ``transitions``, ``hazards``, ``rewards`` and
    ``start``, by ID), the ``states`` and ``strategies`` in order, their ``labels``, and the ``problems``."""

    elements: dict[str, str]
    transitions: list[MarkovTransitionEntry]
    hazards: list[MarkovHazardEntry]
    rewards: list[MarkovRewardEntry]
    start: list[MarkovStartEntry]
    states: list[str]
    strategies: list[str]
    labels: dict[str, str]
    problems: list[MarkovProblem]


@operation("markov.show", cli="markov show", route=("GET", "/api/markov/model"), step="formalise",
           output=MarkovModel, examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> MarkovModel:
    """The states, transitions (by strategy), hazards, costs and utilities, and the start."""
    from latris.operations import markov

    m = markov.load(root=ctx.root)
    shown = set(m.states) | set(m.strategies)
    return MarkovModel(elements=markov.get_elements(root=ctx.root),
                       transitions=markov.get_transitions(root=ctx.root).entries,
                       hazards=markov.get_hazards(root=ctx.root).entries,
                       rewards=markov.get_rewards(root=ctx.root).entries,
                       start=markov.get_start(root=ctx.root).entries, states=m.states, strategies=m.strategies,
                       labels={k: v for k, v in m.labels.items() if k in shown},
                       problems=[MarkovProblem(target_id=p.target_id, message=p.message) for p in m.problems])


class MarkovRunSettings(BaseModel):
    """The settings the cohort ran with (``MarkovSettings`` without its provenance)."""

    cycle_length: float
    num_cycles: int
    discount_rate: float
    outcome_discount_rate: float | None
    half_cycle_correction: bool
    count_at: Literal["start", "end"]
    state_time_limit: int | None
    time_units: Literal["days", "weeks", "months", "years"]
    wtp: float | None
    cost_units: str | None
    outcome_units: str | None


class MarkovTrace(BaseModel):
    """The cohort over time: the share in each state (``rows``, one per listed cycle, in ``states`` order)."""

    cycles: list[int]
    states: list[str]
    rows: list[list[float]]


class MarkovStrategyResult(BaseModel):
    """A strategy's discounted (and undiscounted) cost and outcome per person, the time spent in each state, the
    share in each state at the end, and the cohort trace."""

    strategy: str
    cost: float
    outcome: float
    cost_undiscounted: float
    outcome_undiscounted: float
    time_in_state: dict[str, float]
    final: dict[str, float]
    trace: MarkovTrace


class MarkovIncremental(BaseModel):
    """A strategy in the incremental analysis: on the frontier (with its ICER against the one before), or
    dominated (by ``versus``) or extendedly dominated."""

    strategy: str
    cost: float
    outcome: float
    status: Literal["frontier", "dominated", "extendedly dominated"]
    icer: float | None
    versus: str | None


class MarkovAnalysis(AnalysePayload):
    """A Markov cohort model's run: each strategy's results, the incremental analysis (two or more strategies),
    the net monetary benefit and the strategy to choose (with a willingness to pay), and what the results rest on
    that isn't backed yet. Everything after ``problems`` is absent while there are problems."""

    states: list[str]
    strategies: list[str]
    settings: MarkovRunSettings
    results: list[MarkovStrategyResult] | None = None
    incremental: list[MarkovIncremental] | None = None  # two or more strategies
    nmb: dict[str, float] | None = None  # with a willingness to pay
    choice: str | None = None  # with a willingness to pay
    missing_cost: list[str] | None = None
    missing_utility: list[str] | None = None
    unverified_transitions: list[str] | None = None
    unsourced_transitions: list[str] | None = None


analyse_op("markov", "markov", model_type="markov", output=MarkovAnalysis,
           doc="Run the cohort: each strategy's discounted costs and outcomes, the incremental analysis (ICERs, "
               "dominance, extended dominance) and — with a willingness to pay — the strategy to choose.")


class MarkovFitSurvivalInput(BaseModel):
    dataset: str = Arg(help="Registered dataset (`latris data add`), or a recipe's output (<recipe>/<output>): "
                                    "one row per person.")
    time: str = Opt(..., "--time", help="Time to the event or to censoring, in the model's time units.")
    event: str = Opt(..., "--event", help="1 if the event happened, 0 if censored.")
    group: str | None = Opt(None, "--group", help="A group column: each group gets a hazard ratio.")
    reference: str | None = Opt(None, "--reference", help="The group the others are compared with.")
    distributions: list[Distribution] = Opt([], "--distribution", help="exponential | weibull | gompertz "
                                                                       "(repeatable; default all three).")
    link: str | None = Opt(None, "--link", help="'From -> To': write the fit onto this transition.")
    distribution: Distribution | None = Opt(None, "--use", help="The distribution to write (default: the best by "
                                                                "AIC).")
    strategies: dict[str, str] = Opt({}, "--strategy", help="'Group=Strategy': the strategy that takes a group's "
                                                            "hazard ratio (repeatable).")
    ranges: bool = Opt(False, "--ranges", help="Also give the hazard PSA ranges from the fit.")
    clock: Clock = Opt("model", "--clock", help="With --link: the hazard's time counts from the start (model) or "
                                                "from entering the from-state (state).")
    record: bool = Opt(True, "--record/--no-record", help="Record the fits (--link cites them, so needs it).")

    @field_validator("strategies", mode="before")
    @classmethod
    def _pairs(cls, value: Any) -> Any:
        return name_equals(value, "--strategy")


class SurvivalHazardRatio(BaseModel):
    """A group's hazard ratio against the reference group, with its 95% interval."""

    estimate: float
    ci_low: float | None  # none when the fit is singular
    ci_high: float | None


class SurvivalAft(BaseModel):
    """A Weibull fit as an accelerated failure time model: its scale and each group's coefficient."""

    scale: float
    coefficients: dict[str, float]


class SurvivalFit(BaseModel):
    """One distribution's fit: its rate and shape (with 95% intervals), each group's hazard ratio, the
    parameters on the scale fitted (estimates, standard errors, covariance), and how well it fits (log-likelihood,
    AIC, BIC, and its AIC above the best's)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    distribution: Distribution
    rate: float
    shape: float | None  # none for the exponential
    rate_ci: list[float | None]  # [None, None] when the fit is singular, as is every value that needs its covariance
    shape_ci: list[float | None] | None = None  # Weibull and Gompertz only
    hazard_ratios: dict[str, SurvivalHazardRatio]
    parameters: list[str]
    estimates: list[float]
    se: list[float | None]
    covariance: list[list[float | None]]
    loglik: float
    aic: float
    bic: float
    k: int
    converged: bool
    delta_aic: float
    aft: SurvivalAft | None = None  # Weibull only


class SurvivalKmPoint(BaseModel):
    """A point on the Kaplan-Meier curve."""

    time: float
    survival: float


class SurvivalGroupFit(BaseModel):
    """How one fit reads for a group: its largest gap from the Kaplan-Meier curve, its median, and the survival it
    gives at each checkpoint (keyed by the time, as text)."""

    max_gap: float | None
    median: float | None  # none if survival never falls to a half
    survival: dict[str, float]


class SurvivalGroup(BaseModel):
    """A group's people and events, its Kaplan-Meier curve, and each fit against it (by distribution)."""

    group: str
    n: int
    events: int
    km: list[SurvivalKmPoint]
    fits: dict[str, SurvivalGroupFit]


class SurvivalApply(BaseModel):
    """What was asked to be written: the transition, the distribution, the strategies taking a group's hazard
    ratio, whether PSA ranges too, and the hazard's clock."""

    link: str
    distribution: Distribution | None
    strategies: dict[str, str]
    ranges: bool
    clock: Clock


class SurvivalFits(BaseModel):
    """Survival distributions fitted to time-to-event data: the data, each fit (best by AIC first), each group
    against them, warnings and assumptions; with ``--link``, what was asked to be written (``apply``) and the
    commits that wrote it (``applied``); ``run_id`` once recorded."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    dataset: DatasetUsed
    time: str
    event: str
    group: str | None
    groups: list[str]
    reference: str
    n: int
    events: int
    time_at_risk: float
    follow_up: float
    checkpoints: list[float]
    fits: list[SurvivalFit]
    best: Distribution
    by_group: list[SurvivalGroup]
    warnings: list[str]
    assumptions: list[str]
    library_version: str
    apply: SurvivalApply | None = None
    run_id: str | None = None
    applied: list[str] | None = None


@operation("markov.fit-survival", cli="markov fit-survival", route=("POST", "/api/markov/fit-survival"),
           step="analyse.estimation", mutates=True, output=SurvivalFits,
           examples=[{"dataset": "followup", "time": "years", "event": "ill", "record": False}])
def fit_survival(inp: MarkovFitSurvivalInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Fit survival distributions to time-to-event data.

    Exponential, Weibull and Gompertz, by maximum likelihood with censoring, ranked by AIC, with each fit's gap
    from the Kaplan-Meier curve and the survival it implies past the data. --link writes the chosen fit onto a
    transition as its hazard, data-derived and citing the recorded fit; --strategy gives a group's hazard ratio
    to a strategy; --ranges adds PSA ranges from the fit; --clock state counts the hazard's time from entering
    the from-state, for data timed from that event.
    """
    from latris.operations import survival

    if inp.link and not inp.record:
        raise ValueError("--link cites the recorded fit, so it can't go with --no-record")
    if (inp.strategies or inp.ranges or inp.distribution or inp.clock != "model") and not inp.link:
        raise ValueError("--use, --strategy, --ranges and --clock say how to write the fit; give --link too")
    payload, sha = survival.run(inp.dataset, time=inp.time, event=inp.event, group=inp.group,
                                reference=inp.reference, distributions=list(inp.distributions) or None,
                                record_it=inp.record, link=inp.link, distribution=inp.distribution,
                                strategies=inp.strategies, ranges=inp.ranges, clock=inp.clock, root=ctx.root)
    return Done(payload, sha)
