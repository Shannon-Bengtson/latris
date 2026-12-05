"""Decision trees: node types, branches, payoffs, uncertainties, settings, the tree and its analysis
(``latris dt …``, ``/api/dt``)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import analyse_op
from latris.schema.common import ProvenanceOrigin
from latris.schema.decision_tree import DTBranchEntry, DTChanceEntry, DTElement, DTPayoffEntry, DTSettings

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, literature, data-derived, ai-proposed, …)."


class DtElementInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    element: DTElement = Arg(help="decision | chance | terminal")


class Element(BaseModel):
    target_id: str
    element: str


@operation("dt.element", cli="dt element", route=("POST", "/api/dt/element"), step="formalise.definitions",
           mutates=True, output=Element, examples=[{"target": "Tree wait", "element": "terminal"}])
def element(inp: DtElementInput, ctx: OpContext) -> Done[Element]:
    """Give a factor its node type: decision (someone chooses), chance (the world does) or terminal (a payoff).

    Branches are ordinary links from parent to child (`latris edge add <parent> <child> --kind conditional`);
    each node has one parent. Repeat a node under each branch rather than sharing it.
    """
    from latris.operations import decision_tree as dt

    target_id, sha = dt.set_element(inp.target, inp.element, root=ctx.root)
    return Done(Element(target_id=target_id, element=inp.element), sha)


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


class DtTree(BaseModel):
    """Everything the tree is made of (node ``elements``, ``branches`` by link ID, ``payoffs``, ``chances``
    named, ``settings``) and, from the root, the tree with its expected values (``analysis``, as `dt analyse`
    gives it, unrecorded)."""

    elements: dict[str, str]
    branches: list[DTBranchEntry]
    payoffs: list[DTPayoffEntry]
    chances: list[DTChanceEntry]
    settings: DTSettings
    analysis: dict[str, Any]


@operation("dt.show", cli="dt show", route=("GET", "/api/dt/tree"), step="formalise", output=DtTree, examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> DtTree:
    """The tree from the root, with expected values; → marks the best choice at each decision."""
    from latris.operations import decision_tree as dt

    return DtTree(elements=dt.get_elements(root=ctx.root), branches=dt.get_branches(root=ctx.root).entries,
                payoffs=dt.get_payoffs(root=ctx.root).entries, chances=dt.get_chances(root=ctx.root).entries,
                settings=dt.get_settings(root=ctx.root), analysis=dt.analyse(root=ctx.root))


analyse_op("dt", "decision_tree", model_type="decision_tree", doc="The best strategy by expected value, what "
           "perfect information on each uncertainty is worth (EVPI), and the probabilities at which the best "
           "choice changes.")
