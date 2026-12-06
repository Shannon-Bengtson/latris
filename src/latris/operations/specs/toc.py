"""Theory of change: levels, the pathway check, process tracing and the impact estimate (``latris toc …``,
``/api/toc``)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema.common import ProvenanceOrigin
from latris.schema.process_tracing import PTPriorEntry, PTTestEntry

ORIGIN_HELP = "Where the judgement comes from (human-direct, human-elicited, literature, ai-proposed, …)."
Level = Literal["input", "activity", "output", "short_term_outcome", "long_term_outcome", "impact"]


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
    level: str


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
    level: str


class TocLevels(BaseModel):
    """``levels`` maps each factor's ID to its level; ``rows`` the same by label, from inputs to impact;
    ``no_level`` the factors without one; ``order`` and ``names`` the levels and how they read."""

    levels: dict[str, str]
    order: list[str]
    names: dict[str, str]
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


@operation("toc.analyse", cli="toc analyse", route=("POST", "/api/toc/analyse"), step="analyse.structural",
           mutates=True, output=dict[str, Any], examples=[{"record": False}])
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
    type: str  # Van Evera's: hoop, smoking gun, doubly decisive, straw in the wind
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


@operation("toc.trace", cli="toc trace", route=("POST", "/api/toc/trace"), step="analyse.base_case",
           mutates=True, output=dict[str, Any], examples=[{"record": False}])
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
    dataset: str = Opt(..., "--dataset", help="Registered dataset (`latris data add`).")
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


@operation("toc.impact", cli="toc impact", route=("POST", "/api/toc/impact"), step="analyse.estimation",
           mutates=True, output=dict[str, Any],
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
