"""Fault trees: each event's type, gates, leaf probabilities, the tree and its analysis (``latris ft …``,
``/api/ft``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import AnalyseInput, analyse_op
from latris.schema.common import ProvenanceOrigin
from latris.schema.fault_tree import FTEventType, FTGateEntry, FTProbabilityEntry, GateType

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, data-derived, literature, ai-proposed, …)."


class EventInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    event_type: FTEventType = Arg(help="top_event | intermediate_event | basic_event | undeveloped_event")


class Event(BaseModel):
    target_id: str
    event_type: str


@operation("ft.event", cli="ft event", route=("POST", "/api/ft/event"), step="formalise.definitions",
           mutates=True, output=Event, examples=[{"target": "Pump fails", "event_type": "top_event"}])
def event(inp: EventInput, ctx: OpContext) -> Done[Event]:
    """Give a factor its type in the fault tree.

    The top event is the undesired event the tree explains. Intermediate events combine their inputs through a
    gate. Basic events are the leaves you give probabilities to; undeveloped events are leaves not broken down
    further. Link each input to the event it feeds (`latris edge add <input> <event> --kind logical`, or a
    causal link).
    """
    from latris.operations import fault_tree as ft

    target_id, sha = ft.set_event(inp.target, inp.event_type, root=ctx.root)
    return Done(Event(target_id=target_id, event_type=inp.event_type), sha)


class GateInput(BaseModel):
    target: str = Arg(help="A top or intermediate event.")
    gate: GateType = Arg(help="and | or | vote")
    k: int | None = Opt(None, "--k", "-k", help="For vote: at least k of the inputs must occur.")


@operation("ft.gate", cli="ft gate", route=("POST", "/api/ft/gate"), step="formalise.definitions", mutates=True,
           output=FTGateEntry, examples=[{"target": "Pump fails", "gate": "and"}])
def gate(inp: GateInput, ctx: OpContext) -> Done[FTGateEntry]:
    """Say how a top or intermediate event's inputs combine.

    and: all of them must occur. or: any one is enough. vote: at least k of them (a k-out-of-n gate, e.g.
    2-out-of-3 redundant supplies).
    """
    from latris.operations import fault_tree as ft

    entry, sha = ft.set_gate(inp.target, inp.gate, k=inp.k, root=ctx.root)
    return Done(entry, sha)


class ProbabilityInput(BaseModel):
    target: str = Arg(help="A basic or undeveloped event.")
    probability: float = Arg(help="Probability in [0, 1] over the period the tree is about.")
    source_id: str | None = Opt(None, "--source", help="Where it came from (a reference key, dataset, …).")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified",
                        help="A person has checked this value against its source.")
    notes: str | None = Opt(None, "--notes", help="e.g. the failure rate and exposure time it came from.")


@operation("ft.probability", cli="ft probability", route=("POST", "/api/ft/probability"),
           step="formalise.values", mutates=True, output=FTProbabilityEntry,
           examples=[{"target": "Seal leaks", "probability": 0.02, "notes": "0.01/yr over two years."}])
def probability(inp: ProbabilityInput, ctx: OpContext) -> Done[FTProbabilityEntry]:
    """Set a basic or undeveloped event's probability, with its provenance."""
    from latris.operations import fault_tree as ft

    entry, sha = ft.set_probability(inp.target, inp.probability, root=ctx.root,
                                    **inp.model_dump(exclude={"target", "probability"}))
    return Done(entry, sha)


class TreeNode(BaseModel):
    event: str
    type: str
    gate: str | None  # "and", "or", or "vote k"
    probability: float | None
    shared: bool  # feeds more than one gate
    inputs: list[TreeNode]


class Problem(BaseModel):
    target_id: str | None
    kind: str
    message: str


class Tree(BaseModel):
    """The tree as stored (``top``, each event's type, each event's ``inputs``, ``gates`` and
    ``probabilities``), drawn from the top down (``tree``), and its ``problems``."""

    top: str | None
    events: dict[str, str]
    inputs: dict[str, list[str]]
    gates: list[FTGateEntry]
    probabilities: list[FTProbabilityEntry]
    tree: TreeNode | None
    problems: list[Problem]
    labels: dict[str, str]


def _drawn(t: Any) -> TreeNode | None:
    parents: dict[str, int] = {}
    for ins in t.inputs.values():
        for i in ins:
            parents[i] = parents.get(i, 0) + 1

    def node(eid: str, seen: frozenset[str]) -> TreeNode:
        g = t.gates.get(eid)
        p = t.probabilities.get(eid)
        return TreeNode(event=t.labels[eid], type=t.events[eid],
                        gate=(f"vote {g.k}" if g.gate == "vote" else g.gate) if g else None,
                        probability=p.probability if p else None, shared=parents.get(eid, 0) > 1,
                        inputs=[] if eid in seen else [node(i, seen | {eid}) for i in t.inputs.get(eid, [])])

    return node(t.top, frozenset()) if t.top else None


@operation("ft.show", cli="ft show", route=("GET", "/api/ft/tree"), step="formalise", output=Tree, examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> Tree:
    """The tree from the top event down, with gates and probabilities."""
    from latris.operations import fault_tree as ft

    t = ft.load_tree(root=ctx.root)
    return Tree(top=t.top, events=t.events, inputs=t.inputs, gates=ft.get_gates(root=ctx.root).entries,
                probabilities=ft.get_probabilities(root=ctx.root).entries, tree=_drawn(t),
                problems=[Problem(target_id=p.target_id, kind=p.kind, message=p.message) for p in t.problems],
                labels={k: v for k, v in t.labels.items() if k in t.events})


class FTAnalyseInput(AnalyseInput):
    max_order: int | None = Opt(None, "--max-order", help="List cut sets only up to this many events.")


analyse_op("ft", "fault_tree", model_type="fault_tree", inputs=FTAnalyseInput,
           options=lambda inp: {"max_order": inp.max_order},
           recordable=lambda p: not p["problems"] and not p["error"],
           doc="Minimal cut sets, single points of failure and — once every leaf has a probability — the exact "
               "top-event probability and each event's importance.\n\nImportance: Fussell–Vesely is the share "
               "of the top-event probability that needs the event; Birnbaum how much the top event's probability "
               "moves with it; RAW how many times likelier the top event becomes if it occurs. Values a person "
               "hasn't verified are flagged weak.")
