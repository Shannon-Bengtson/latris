"""Theory of change: levels, the pathway check, process tracing and the impact estimate (``latris toc …``,
``/api/toc``)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import DatasetUsed
from latris.schema.attributes import Confidence
from latris.schema.common import ProvenanceOrigin
from latris.schema.process_tracing import PTPriorEntry, PTTestEntry

ORIGIN_HELP = "Where the judgement comes from (human-direct, human-elicited, literature, ai-proposed, …)."
Level = Literal["input", "activity", "output", "short_term_outcome", "long_term_outcome", "impact"]
EvidenceStatus = Literal["checked", "cited", "untested", "contested"]
TestType = Literal["hoop", "smoking gun", "doubly decisive", "straw in the wind"]  # Van Evera's


def _labelled(cls: type, entry: Any, ctx: OpContext, **extra: Any) -> Any:
    """``entry`` as ``cls``: the same fields, with what a reader calls its target (``label``)."""
    from latris.operations.targets import name_of

    return cls(**entry.model_dump(), label=name_of(entry.target_id, ctx.root), **extra)


class TocLevelInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    level: Level = Arg(help="input | activity | output | short_term_outcome | long_term_outcome | impact")


class TocLevelSet(BaseModel):
    target_id: str
    label: str
    level: Level


@operation("toc.level", cli="toc level", route=("POST", "/api/toc/level"), step="formalise.definitions",
           mutates=True, output=TocLevelSet, examples=[{"target": "Mentoring", "level": "activity"}])
def level(inp: TocLevelInput, ctx: OpContext) -> Done[TocLevelSet]:
    """Give a factor its level in the results chain.

    Activities are what the intervention does; outputs what it directly produces; short- and long-term
    outcomes the changes that follow; the impact is the long-term change it is for (the outcome of interest).
    Inputs are the resources it uses.
    """
    from latris.operations import nodes, toc

    target_id, sha = toc.set_level(inp.target, inp.level, root=ctx.root)
    label = nodes.get_node(target_id, root=ctx.root).label
    return Done(TocLevelSet(target_id=target_id, label=label, level=inp.level), sha)


class TocLevelRow(BaseModel):
    node: str  # the factor's label
    level: Level


class TocLevels(BaseModel):
    """``levels`` maps each factor's ID to its level; ``rows`` the same by label, from inputs to impact;
    ``no_level`` the factors without one; ``order`` and ``names`` the levels and how they read."""

    levels: dict[str, Level]
    order: list[Level]
    names: dict[Level, str]
    count: int
    rows: list[TocLevelRow]
    no_level: list[str]


@operation("toc.levels", cli="toc levels", route=("GET", "/api/toc/levels"), step="formalise.definitions",
           output=TocLevels, examples=[{}])
def levels(inp: NoInput, ctx: OpContext) -> TocLevels:
    """Factors by level, from inputs to impact."""
    from latris.operations import nodes, toc

    labels = {e.id: e.label for e in nodes.list_nodes(root=ctx.root)}
    lv = toc.get_levels(root=ctx.root)
    rows = sorted((TocLevelRow(node=labels[eid], level=lvl) for eid, lvl in lv.items() if eid in labels),
                  key=lambda r: (toc.LEVELS.index(r.level), r.node))
    return TocLevels(levels=lv, order=list(toc.LEVELS), names=toc.LEVEL_NAMES, count=len(lv), rows=rows,
                  no_level=sorted(name for eid, name in labels.items() if eid not in lv))


class TocRecordInput(BaseModel):
    record: bool = Opt(True, "--record/--no-record", help="Record the result for reports (--no-record shows it "
                                                         "without).")


class TocLink(BaseModel):
    """A link of the results chain: its ends and their levels, its sources for and against, its assumptions and
    confidence, whether it is on a pathway, whether it leaps a level, and its evidence status."""

    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True)

    edge_id: str
    from_id: str
    to_id: str
    from_level: Level | None
    to_level: Level | None
    sources_for: int
    sources_for_checked: int  # checked and found to support the link
    sources_against: int
    assumptions: int
    confidence: Confidence | None
    on_pathway: bool
    leap: bool  # skips two or more levels
    status: EvidenceStatus
    label: str  # "From → To"
    from_: str = Field(alias="from")
    to: str


class TocPathway(BaseModel):
    """A pathway from an activity to an impact: its factors and links (IDs and labels), its weakest link's
    status, and the links below checked."""

    node_ids: list[str]
    edge_ids: list[str]
    status: EvidenceStatus
    weak_edge_ids: list[str]
    path: list[str]
    weak_links: list[str]


class TocProblem(BaseModel):
    """A problem with the theory of change: what it is about, its kind, what is wrong and how to fix it."""

    target_id: str | None
    kind: str
    message: str
    severity: Literal["gap", "advisory"]
    label: str
    fix: str


class TocPathways(BaseModel):
    """A theory of change laid out: each factor's level (by label, and by ID in ``level_of``), how many at each
    level, every link and pathway with what holds it up, dead ends, impacts no activity reaches, and problems;
    ``run_id`` once recorded."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    levels: dict[str, Level]
    level_of: dict[str, Level]
    counts: dict[Level, int]
    links: list[TocLink]
    pathways: list[TocPathway]
    pathways_truncated: bool
    dead_ends: list[str]
    unreached_impacts: list[str]
    problems: list[TocProblem]
    run_id: str | None = None


@operation("toc.analyse", cli="toc analyse", route=("POST", "/api/toc/analyse"), step="analyse.structural",
           mutates=True, output=TocPathways, examples=[{"record": False}])
def analyse(inp: TocRecordInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Lay out every pathway from an activity to an impact and what holds each link up.

    A link is *checked* when a source was read and found to support it, *cited* when it has a source nobody
    has checked yet, *untested* with no source, and *contested* when a source argues against it. A pathway is
    as strong as its weakest link. Recorded for reports unless --no-record.
    """
    from latris.operations import toc

    payload, sha = toc.pathways(record=inp.record, root=ctx.root)
    return Done(payload, sha)


# ── process tracing ─────────────────────────────────────────────────────────────────────────────────────


class TocPriorInput(BaseModel):
    link: str = Arg(help="The link, written 'From -> To' (or an edge ID).")
    prior: float = Arg(help="Probability the link holds before any test, strictly between 0 and 1.")
    source_id: str | None = Opt(None, "--source", help="Source ID the prior rests on.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked the prior.")
    notes: str | None = Opt(None, "--notes")


class TocPrior(PTPriorEntry):
    label: str  # the link, as a reader names it


@operation("toc.prior", cli="toc prior", route=("POST", "/api/toc/prior"), step="formalise.values", mutates=True,
           output=TocPrior, examples=[{"link": "Mentoring -> Attendance", "prior": 0.6}])
def prior(inp: TocPriorInput, ctx: OpContext) -> Done[TocPrior]:
    """Process tracing: how confident you are in a link before the tests (default 0.5)."""
    from latris.operations import process_tracing as pt

    entry, sha = pt.set_prior(inp.link, inp.prior, origin=inp.origin, source_id=inp.source_id,
                              checked=inp.checked, notes=inp.notes, root=ctx.root)
    return Done(_labelled(TocPrior, entry, ctx), sha)


class TocTestInput(BaseModel):
    link: str = Arg(help="The link, written 'From -> To' (or an edge ID).")
    name: str = Arg(help="A short name for the test; unique on its link.")
    p_if_true: float | None = Opt(None, "--if-true", help="P(evidence found | the link holds): certainty.")
    p_if_false: float | None = Opt(None, "--if-false", help="P(evidence found | it doesn't): low means the "
                                                            "evidence is unique to the link.")
    found: bool | None = Opt(None, "--found/--not-found", help="The result, once you've looked. Omit while the "
                                                               "test is still to run.")
    clear_found: bool = Opt(False, "--clear-found", help="Set the result back to 'not yet looked for'.")
    description: str | None = Opt(None, "--description", help="What evidence you'd expect to find.")
    notes: str | None = Opt(None, "--notes")
    source_id: str | None = Opt(None, "--source", help="Source ID where the evidence was (or wasn't) found.")
    origin: ProvenanceOrigin | None = Opt(None, "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked the judgements.")


class TocTest(PTTestEntry):
    type: TestType
    label: str  # the link, as a reader names it


@operation("toc.test", cli="toc test", route=("POST", "/api/toc/test"), step="formalise.values", mutates=True,
           output=TocTest,
           examples=[{"link": "Mentoring -> Attendance", "name": "register rise", "p_if_true": 0.9,
                      "p_if_false": 0.4, "found": True}])
def test(inp: TocTestInput, ctx: OpContext) -> Done[TocTest]:
    """Process tracing: add or update an evidence test on a link.

    A test is the evidence you'd expect to see if the link holds. --if-true is how likely you'd find it if the
    link holds; --if-false, if it doesn't. Van Evera's types follow: a *hoop* test (high --if-true) sinks the
    link if failed; a *smoking gun* (low --if-false) clinches it if passed; *doubly decisive* does both; *straw
    in the wind* nudges. Add the result with --found or --not-found. Updating a test changes only what you give.
    """
    from latris.operations import process_tracing as pt

    kw = inp.model_dump(exclude={"link", "name", "clear_found", "checked"}, exclude_none=True)
    if inp.clear_found:
        kw["found"] = None
    if inp.checked:
        kw["checked"] = True
    entry, sha = pt.set_test(inp.link, inp.name, root=ctx.root, **kw)
    return Done(_labelled(TocTest, entry, ctx, type=pt.classify(entry.p_if_true, entry.p_if_false)), sha)


class TocRemoveTestInput(BaseModel):
    link: str = Arg(help="The link, written 'From -> To' (or an edge ID).")
    name: str = Arg(help="The test's name.")


class TocRemoved(BaseModel):
    link: str
    removed: str


@operation("toc.remove-test", cli="toc remove-test", route=("POST", "/api/toc/test/remove"),
           step="formalise.values", mutates=True, output=TocRemoved,
           examples=[{"link": "Mentoring -> Attendance", "name": "mentor credited"}])
def remove_test(inp: TocRemoveTestInput, ctx: OpContext) -> Done[TocRemoved]:
    """Process tracing: remove a test from a link."""
    from latris.operations import process_tracing as pt

    sha = pt.remove_test(inp.link, inp.name, root=ctx.root)
    return Done(TocRemoved(link=inp.link, removed=inp.name), sha)


class TocJudgements(BaseModel):
    priors: list[PTPriorEntry]
    tests: list[PTTestEntry]


@operation("toc.tests", cli="toc tests", route=("GET", "/api/toc/trace"), step="formalise.values",
           output=TocJudgements, examples=[{}])
def tests(inp: NoInput, ctx: OpContext) -> TocJudgements:
    """Process tracing: every link's prior and tests, as recorded."""
    from latris.operations import process_tracing as pt

    return TocJudgements(priors=pt.get_priors(root=ctx.root).entries, tests=pt.get_tests(root=ctx.root).entries)




# The word beside a link's posterior, from the project's scale of probability words: every word of every
# scale in the reader's form's registry, ICD 203's first, then the IPCC's it lacks (operations/reader.py;
# tests/operations/test_process_tracing.py holds the two lists together). None on a scale with no words.
Verdict = Literal["almost no chance", "very unlikely", "unlikely", "roughly even chance", "likely", "very likely",
                  "almost certain", "exceptionally unlikely", "extremely unlikely", "about as likely as not",
                  "more likely than not", "extremely likely", "virtually certain"]


class TraceTest(BaseModel):
    """A test on a link: how telling it is, whether it was found, and the likelihood ratio it applied."""

    test: str
    type: TestType
    p_if_true: float
    p_if_false: float
    found: bool | None  # none: not looked for yet
    description: str | None
    ratio: float | None
    source: str | None
    weak: bool


class TracePending(BaseModel):
    """A test not yet run, and the link's posterior if it is found and if it isn't."""

    test: str
    type: TestType
    if_found: float
    if_not_found: float


class TraceLink(BaseModel):
    """A link's prior, its tests, its posterior from the tests done and what each pending one would do."""

    link: str
    on_pathway: bool
    prior: float
    prior_source: str | None
    tests: list[TraceTest]
    posterior: float
    verdict: Verdict | None  # none on the counts scale, which has no words
    pending: list[TracePending]


class TracePathway(BaseModel):
    """A pathway's confidence (the product of its links' posteriors) and its weakest link."""

    path: list[str]
    confidence: float
    weakest: str
    weakest_posterior: float


class TraceNextTest(TracePending):
    """The pending test that could move its link most, and the link."""

    link: str


class ProcessTrace(BaseModel):
    """Process tracing: each link's posterior from its tests, each pathway's confidence (most credible first),
    links on a pathway with no test done, the most informative next test, the tests resting on unverified
    judgements, and whether the theory of change is complete; ``run_id`` once recorded."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    links: list[TraceLink]
    pathways: list[TracePathway]
    untested: list[str]
    next_test: TraceNextTest | None
    rests_on_unverified: list[str]
    toc_complete: bool
    run_id: str | None = None


@operation("toc.trace", cli="toc trace", route=("POST", "/api/toc/trace"), step="analyse.base_case",
           mutates=True, output=ProcessTrace, examples=[{"record": False}])
def trace(inp: TocRecordInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Process tracing: how far the tests support each link, and each pathway.

    Each link starts at its prior; each test passed or failed multiplies the odds by P(E|holds)/P(E|doesn't)
    or its complement. A pathway's confidence is the product of its links' posteriors. Tests not yet run are
    ranked by how far they could move their link. Recorded for reports unless --no-record.
    """
    from latris.operations import process_tracing as pt

    payload, sha = pt.trace(record=inp.record, root=ctx.root)
    return Done(payload, sha)


# ── impact from data ────────────────────────────────────────────────────────────────────────────────────


class TocImpactInput(BaseModel):
    outcome: str = Arg(help="The outcome or impact factor whose change to estimate.")
    dataset: str = Opt(..., "--dataset", help="Registered dataset (`latris data add`), or a recipe's "
                                                      "output (<recipe>/<output>).")
    time: str = Opt(..., "--time", help="The dataset's time column (numbers or dates).")
    at: str = Opt(..., "--at", help="The first period the intervention could affect (a number or date).")
    group: str | None = Opt(None, "--group", help="Difference-in-differences: the column saying which group each "
                                                  "row is in.")
    treated: list[str] = Opt([], "--treated", help="Group value(s) that received the intervention (repeat for "
                                                   "several).")
    column: str | None = Opt(None, "--column", help="The outcome's column, if not the factor's label.")
    family: Literal["linear", "poisson", "quasi_poisson"] = Opt(
        "linear", "--family", help="Time series: linear (a difference), or poisson / quasi_poisson for counts (a "
        "rate ratio).")
    impact_model: Literal["level_and_slope", "level", "slope"] = Opt(
        "level_and_slope", "--impact-model", help="Time series: the effect's form, chosen in advance.")
    offset: str | None = Opt(None, "--offset", help="Time series, count model: the column of the population at "
                                                    "risk.")
    seasons: int = Opt(0, "--seasons", help="Time series: sine-cosine pairs for seasonality.")
    period: float | None = Opt(None, "--period", help="Time series: periods in one seasonal cycle (12 for "
                                                      "monthly data).")
    record: bool = Opt(True, "--record/--no-record", help="Record the result for reports.")


class ImpactCoefficient(BaseModel):
    """An estimate with its standard error, 95% interval and p-value (a ratio for a count model)."""

    estimate: float
    se: float
    ci_low: float
    ci_high: float
    p: float


class ImpactFit(BaseModel):
    """How well the model fits: R² (a linear model), or the dispersion and deviance (a count model)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    r2: float | None = None
    dispersion: float | None = None
    deviance: float | None = None


class _Impact(BaseModel):
    """What every impact estimate gives: the outcome and its level, the data read and how, warnings and
    assumptions; ``run_id`` once recorded."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    outcome: str
    outcome_id: str
    level: Level
    dataset: DatasetUsed
    column: str
    time: str
    at: str
    time_is_date: bool
    group: str | None
    treated: list[str]
    offset: str | None
    n: int
    effect: ImpactCoefficient
    se_type: str
    periods_before: int
    periods_after: int
    fit: ImpactFit
    warnings: list[str]
    assumptions: list[str]
    library_version: str
    run_id: str | None = None


class ItsPoint(BaseModel):
    """A period: observed, fitted, the counterfactual without the intervention, and whether it is after the
    start."""

    time: float
    observed: float
    fitted: float
    counterfactual: float
    post: bool


class ImpactIts(_Impact):
    """An interrupted time series: the pre-period trend, the step and change of slope at the start, the effect
    by the last period against the trend projected forward, and each period."""

    method: Literal["its"]
    family: Literal["linear", "poisson", "quasi_poisson"]
    impact_model: Literal["level_and_slope", "level", "slope"]
    seasons: int
    period: float | None
    scale: Literal["difference", "ratio"]
    pre_trend: ImpactCoefficient
    level_change: ImpactCoefficient | None
    slope_change: ImpactCoefficient | None
    counterfactual_end: float
    relative: float | None
    durbin_watson: float
    ar1: float
    series: list[ItsPoint]


class DidMeans(BaseModel):
    """The outcome's mean in each group, before and after the start."""

    treated_before: float
    treated_after: float
    comparison_before: float
    comparison_after: float


class PreTrendDifference(BaseModel):
    """How far the groups' trends differed before the start (``testable`` false with one period before)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    testable: bool
    estimate: float | None = None
    se: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    p: float | None = None


class ImpactDid(_Impact):
    """A difference-in-differences against a comparison group: the effect, each group's means, and the check of
    parallel trends before the start."""

    method: Literal["did"]
    groups: int
    group_periods: int  # what the fit is on: the rows averaged to one value per group per period
    means: DidMeans
    pre_trend_difference: PreTrendDifference


ImpactEstimate = Annotated[ImpactIts | ImpactDid, Field(discriminator="method")]


@operation("toc.impact", cli="toc impact", route=("POST", "/api/toc/impact"), step="analyse.estimation",
           mutates=True, output=ImpactEstimate,
           examples=[{"outcome": "Attendance", "dataset": "attendance", "time": "month", "at": "5",
                      "record": False}])
def impact(inp: TocImpactInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Estimate the intervention's impact on an outcome from data.

    Without --group: an interrupted time series — the step and change of slope at --at (or one of them, with
    --impact-model), and the effect by the last period against the pre-period trend projected forward. For
    counts, --family poisson or quasi_poisson with --offset gives a rate ratio; --seasons and --period add
    seasonal terms. With --group and --treated: difference-in-differences against the comparison group, after
    checking whether the groups were on parallel trends before. Every check that fails or can't be made is
    listed as a caution. Recorded unless --no-record.
    """
    from latris.operations import impact as ops

    payload = ops.estimate(inp.outcome, inp.dataset, time=inp.time, at=inp.at, group=inp.group,
                           treated=inp.treated or None, column=inp.column, family=inp.family,
                           impact_model=inp.impact_model, offset=inp.offset, seasons=inp.seasons,
                           period=inp.period, root=ctx.root)
    sha = None
    if inp.record:
        sha, payload["run_id"] = ops.record(payload, root=ctx.root)
    return Done(payload, sha)
