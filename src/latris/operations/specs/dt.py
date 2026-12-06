"""Decision trees: node types, branches, payoffs, uncertainties, settings, the tree and its analysis
(``latris dt …``, ``/api/dt``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import AnalysePayload, AsGiven, analyse_op
from latris.schema.common import ProvenanceOrigin
from latris.schema.decision_tree import DTBranchEntry, DTChanceEntry, DTElement, DTPayoffEntry, DTSettings

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, literature, data-derived, ai-proposed, …)."


class DtElementInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    element: DTElement = Arg(help="decision | chance | terminal")


class DtElementSet(BaseModel):
    target_id: str
    element: DTElement


@operation("dt.element", cli="dt element", route=("POST", "/api/dt/element"), step="formalise.definitions",
           mutates=True, output=DtElementSet, examples=[{"target": "Tree wait", "element": "terminal"}])
def element(inp: DtElementInput, ctx: OpContext) -> Done[DtElementSet]:
    """Give a factor its node type: decision (someone chooses), chance (the world does) or terminal (a payoff).

    Branches are ordinary links from parent to child (`latris edge add <parent> <child> --kind conditional`);
    each node has one parent. Repeat a node under each branch rather than sharing it.
    """
    from latris.operations import decision_tree as dt

    target_id, sha = dt.set_element(inp.target, inp.element, root=ctx.root)
    return Done(DtElementSet(target_id=target_id, element=inp.element), sha)


class BranchInput(BaseModel):
    link: str = Arg(help="The branch, written 'Parent -> Child'.")
    label: str | None = Opt(None, "--label", help="The option or state it stands for (default: the child).")
    probability: float | None = Opt(None, "--probability", "-p", help="For a branch from a chance node.")
    value: float | None = Opt(None, "--value", help="Incurred along the branch (e.g. a cost, as a negative).")
    source_id: str | None = Opt(None, "--source", help="Where it came from.")
    origin: ProvenanceOrigin | None = Opt(None, "--origin", help=ORIGIN_HELP)
    checked: bool | None = Opt(None, "--checked/--unchecked", "--verified/--unverified",
                               help="A person has checked the value.")
    notes: str | None = Opt(None, "--notes")


@operation("dt.branch", cli="dt branch", route=("POST", "/api/dt/branch"), step="formalise.values", mutates=True,
           output=DTBranchEntry, examples=[{"link": "Tree market -> Tree win", "probability": 0.7, "label": "High"}])
def branch(inp: BranchInput, ctx: OpContext) -> Done[DTBranchEntry]:
    """Set a branch's label, probability or value (only what you give changes)."""
    from latris.operations import decision_tree as dt

    entry, sha = dt.set_branch(inp.link, root=ctx.root, **inp.model_dump(exclude={"link"}, exclude_unset=True))
    return Done(entry, sha)


class PayoffInput(BaseModel):
    target: str = Arg(help="A terminal node.")
    value: float = Arg(help="Its value, in the tree's units.")
    source_id: str | None = Opt(None, "--source", help="Where it came from.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked the value.")
    notes: str | None = Opt(None, "--notes")


@operation("dt.payoff", cli="dt payoff", route=("POST", "/api/dt/payoff"), step="formalise.values", mutates=True,
           output=DTPayoffEntry, examples=[{"target": "Tree win", "value": 120, "notes": "Revised forecast."}])
def payoff(inp: PayoffInput, ctx: OpContext) -> Done[DTPayoffEntry]:
    """Set the payoff at a terminal node."""
    from latris.operations import decision_tree as dt

    entry, sha = dt.set_payoff(inp.target, inp.value, origin=inp.origin, source_id=inp.source_id, notes=inp.notes,
                               checked=inp.checked, root=ctx.root)
    return Done(entry, sha)


class ShareChanceInput(BaseModel):
    target: str = Arg(help="A chance node.")
    uncertainty: str = Arg(help="The uncertainty it resolves, e.g. 'Demand'.")


@operation("dt.share-chance", cli="dt share-chance", route=("POST", "/api/dt/share-chance"),
           step="formalise.definitions", mutates=True, output=DTChanceEntry,
           examples=[{"target": "Tree market", "uncertainty": "Demand"}])
def share_chance(inp: ShareChanceInput, ctx: OpContext) -> Done[DTChanceEntry]:
    """Name the uncertainty a chance node resolves. Chance nodes with the same name (the same uncertainty under
    different choices) are priced together for the value of information."""
    from latris.operations import decision_tree as dt

    entry, sha = dt.set_uncertainty(inp.target, inp.uncertainty, root=ctx.root)
    return Done(entry, sha)


class SettingsInput(BaseModel):
    objective: Literal["maximise", "minimise"] | None = Opt(
        None, "--objective", help="maximise (e.g. profit) | minimise (e.g. cost).")
    units: str | None = Opt(None, "--units", help="The payoffs' units, e.g. '$k'.")


@operation("dt.settings", cli="dt settings", route=("POST", "/api/dt/settings"), step="formalise.definitions",
           mutates=True, output=DTSettings, examples=[{"objective": "maximise", "units": "$k"}])
def settings(inp: SettingsInput, ctx: OpContext) -> Done[DTSettings]:
    """Set whether the best choice maximises or minimises expected value, and the units."""
    from latris.operations import decision_tree as dt

    s, sha = dt.set_settings(objective=inp.objective, units=inp.units, root=ctx.root)
    return Done(s, sha)


class DtOption(BaseModel):
    """A first choice and its expected value; ``best`` marks the one to take."""

    option: str
    ev: float
    best: bool


class DtStep(BaseModel):
    """A decision on the optimal strategy, the choice to make there and its expected value."""

    decision: str
    choose: str
    ev: float


class DtGivenState(BaseModel):
    """With an uncertainty known to be in this state: its probability, the expected value and the best first
    choice."""

    p: float
    ev: float
    choice: str | None


class DtUncertaintyValue(BaseModel):
    """What perfect information on one uncertainty is worth (EVPI), and what it would show in each state."""

    uncertainty: str
    states: dict[str, float]
    value_with_information: float
    evpi: float
    by_state: dict[str, DtGivenState]


class DtJointValue(BaseModel):
    """What perfect information on every uncertainty at once is worth."""

    value_with_information: float
    evpi: float


class DtEvpi(BaseModel):
    """The expected value of perfect information, per uncertainty and on all of them, the uncertainties it
    can't be worked out for and why, and the best first choice without it."""

    per_uncertainty: list[DtUncertaintyValue]
    all: DtJointValue | None
    skipped: list[str]
    base_choice: str | None


class DtCrossing(BaseModel):
    """The probability at which the best first choice changes, and the choice there."""

    p: float
    option: str | None


class DtThreshold(BaseModel):
    """A two-state uncertainty's probability now, the best first choice at it, and the nearest probabilities
    above and below at which that choice changes."""

    uncertainty: str
    state: str
    p: float
    best: str | None
    up: DtCrossing | None
    down: DtCrossing | None


class DtBranch(BaseModel):
    """A branch: its label, probability (at a chance node), the value along it, whether it is the best choice,
    and the node it leads to."""

    label: str
    probability: float | None
    value: float
    chosen: bool
    to: DtNode


class DtNode(AsGiven):
    """A node and its expected value, with its payoff (a terminal node) or its branches (any other)."""

    node: str
    type: DTElement
    ev: float | None
    payoff: float | None = None  # terminal nodes only
    branches: list[DtBranch] | None = None  # decision and chance nodes only


class DtAnalysis(AnalysePayload):
    """A decision tree's analysis: the expected value at the root, each first choice and the best, the optimal
    strategy, unverified values on it, what perfect information is worth (``evpi``), the probabilities at which
    the best choice changes, and the tree rolled back. Everything after ``units`` is absent while there are
    problems; ``options`` and ``best`` when the root isn't a decision."""

    objective: Literal["maximise", "minimise"]
    units: str | None
    root: str | None = None
    ev: float | None = None
    options: list[DtOption] | None = None
    best: str | None = None
    strategy: list[DtStep] | None = None
    unverified_on_path: list[str] | None = None
    evpi: DtEvpi | None = None
    thresholds: list[DtThreshold] | None = None
    tree: DtNode | None = None


class DtTree(BaseModel):
    """Everything the tree is made of (node ``elements``, ``branches`` by link ID, ``payoffs``, ``chances``
    named, ``settings``) and, from the root, the tree with its expected values (``analysis``, as `dt analyse`
    gives it, unrecorded)."""

    elements: dict[str, DTElement]
    branches: list[DTBranchEntry]
    payoffs: list[DTPayoffEntry]
    chances: list[DTChanceEntry]
    settings: DTSettings
    analysis: DtAnalysis


@operation("dt.show", cli="dt show", route=("GET", "/api/dt/tree"), step="formalise", output=DtTree, examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> DtTree:
    """The tree from the root, with expected values; → marks the best choice at each decision."""
    from latris.operations import decision_tree as dt

    return DtTree(elements=dt.get_elements(root=ctx.root), branches=dt.get_branches(root=ctx.root).entries,
                payoffs=dt.get_payoffs(root=ctx.root).entries, chances=dt.get_chances(root=ctx.root).entries,
                settings=dt.get_settings(root=ctx.root), analysis=dt.analyse(root=ctx.root))


analyse_op("dt", "decision_tree", model_type="decision_tree", output=DtAnalysis,
           doc="The best strategy by expected value, what perfect information on each uncertainty is worth (EVPI), "
               "and the probabilities at which the best choice changes.")
