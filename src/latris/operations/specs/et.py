"""Event trees: elements, heading order, sequences, probabilities, the initiating event's frequency, the tree and
its analysis (``latris et …``, ``/api/et``). An answer is ``Heading=yes`` on the command line, and
``{"heading": …, "answer": "yes"|"no"}`` (or the same text) in a request."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, field_validator

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import AnalysePayload, analyse_op
from latris.schema.common import ProvenanceOrigin
from latris.schema.event_tree import (
    ETElement,
    ETFrequencyEntry,
    ETProbabilityEntry,
    ETSequence,
    ETStructure,
)

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, literature, data-derived, ai-proposed, …)."


class Answer(BaseModel):
    heading: str
    answer: Literal["yes", "no"]


def _answers(value: Any) -> Any:
    """'Heading=yes' text (the CLI's form) as an answer; an answer given as an object passes through."""
    if not isinstance(value, list):
        return value
    out = []
    for item in value:
        if isinstance(item, str):
            if "=" not in item:
                raise ValueError(f"an answer is 'Heading=yes' or 'Heading=no', got {item!r}")
            heading, answer = item.rsplit("=", 1)
            item = {"heading": heading.strip(), "answer": answer.strip().lower()}
        out.append(item)
    return out


def _pairs(answers: list[Answer]) -> list[tuple[str, str]]:
    return [(a.heading, a.answer) for a in answers]


class EtElementInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    element: ETElement = Arg(help="initiating_event | functional_event | end_state")


class EtElementSet(BaseModel):
    target_id: str
    element: str


@operation("et.element", cli="et element", route=("POST", "/api/et/element"), step="formalise.definitions",
           mutates=True, output=EtElementSet, examples=[{"target": "ET explosion", "element": "end_state"}])
def element(inp: EtElementInput, ctx: OpContext) -> Done[EtElementSet]:
    """Give a factor its place in the event tree.

    The initiating event starts every sequence. A functional event is a heading: a question answered yes or no
    along the way (phrase it so "yes" reads naturally, e.g. "Gas detected", "Ignition"). End states are where
    sequences finish.
    """
    from latris.operations import event_tree as et

    target_id, sha = et.set_element(inp.target, inp.element, root=ctx.root)
    return Done(EtElementSet(target_id=target_id, element=inp.element), sha)


class OrderInput(BaseModel):
    headings: list[str] = Arg(help="Every heading, left to right.")


@operation("et.order", cli="et order", route=("POST", "/api/et/order"), step="formalise.definitions", mutates=True,
           output=ETStructure, examples=[{"headings": ["ET detected", "ET ignition"]}])
def order(inp: OrderInput, ctx: OpContext) -> Done[ETStructure]:
    """Set the order the headings are asked in, on every branch."""
    from latris.operations import event_tree as et

    store, sha = et.set_order(inp.headings, root=ctx.root)
    return Done(store, sha)


class SequenceInput(BaseModel):
    end_state: str = Arg(help="The end state this sequence reaches.")
    answers: list[Answer] = Arg([], help="The answers on the way, each 'Heading=yes' or 'Heading=no'.")

    _text = field_validator("answers", mode="before")(classmethod(lambda cls, v: _answers(v)))


@operation("et.sequence", cli="et sequence", route=("POST", "/api/et/sequence"), step="formalise.definitions",
           mutates=True, output=ETSequence,
           examples=[{"end_state": "ET fire", "answers": ["ET detected=no", "ET ignition=yes"]}])
def sequence(inp: SequenceInput, ctx: OpContext) -> Done[ETSequence]:
    """Add a sequence: its answers in order, and the end state it reaches.

    Headings a branch never asks are left out. The same answers again replace the sequence's end state.
    """
    from latris.operations import event_tree as et

    seq, sha = et.set_sequence(inp.end_state, _pairs(inp.answers), root=ctx.root)
    return Done(seq, sha)


class RemoveSequenceInput(BaseModel):
    answers: list[Answer] = Arg(help="The sequence's answers, each 'Heading=yes' or 'Heading=no'.")

    _text = field_validator("answers", mode="before")(classmethod(lambda cls, v: _answers(v)))


class EtRemoved(BaseModel):
    answers: list[Answer]


@operation("et.remove-sequence", cli="et remove-sequence", route=("POST", "/api/et/sequence/remove"),
           step="formalise.definitions", mutates=True, output=EtRemoved,
           examples=[{"answers": ["ET detected=yes"]}])
def remove_sequence(inp: RemoveSequenceInput, ctx: OpContext) -> Done[EtRemoved]:
    """Remove the sequence with exactly these answers."""
    from latris.operations import event_tree as et

    sha = et.remove_sequence(_pairs(inp.answers), root=ctx.root)
    return Done(EtRemoved(answers=inp.answers), sha)


class ProbabilityInput(BaseModel):
    target: str = Arg(help="A heading.")
    p_yes: float = Arg(help="Probability the answer is yes, in [0, 1].", ge=0, le=1)
    given: list[Answer] = Opt([], "--given", help="Only on branches with this earlier answer ('Heading=yes|no'); "
                                                  "repeatable.")
    source_id: str | None = Opt(None, "--source", help="Where it came from (a reference, a fault-tree run, …).")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked the value.")
    notes: str | None = Opt(None, "--notes")

    _text = field_validator("given", mode="before")(classmethod(lambda cls, v: _answers(v)))


@operation("et.probability", cli="et probability", route=("POST", "/api/et/probability"), step="formalise.values",
           mutates=True, output=ETProbabilityEntry,
           examples=[{"target": "ET ignition", "p_yes": 0.2, "given": ["ET detected=no"], "checked": True}])
def probability(inp: ProbabilityInput, ctx: OpContext) -> Done[ETProbabilityEntry]:
    """Set P(yes) for a heading: in general, or given earlier answers (the most specific match applies)."""
    from latris.operations import event_tree as et

    entry, sha = et.set_probability(inp.target, inp.p_yes, given=_pairs(inp.given), origin=inp.origin,
                                    source_id=inp.source_id, checked=inp.checked, notes=inp.notes, root=ctx.root)
    return Done(entry, sha)


class FrequencyInput(BaseModel):
    target: str = Arg(help="The initiating event.")
    frequency: float = Arg(help="How often it occurs, per year.", ge=0)
    source_id: str | None = Opt(None, "--source", help="Where it came from (a reference, a bow-tie or fault-tree "
                                                       "run).")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked the value.")
    notes: str | None = Opt(None, "--notes")


@operation("et.frequency", cli="et frequency", route=("POST", "/api/et/frequency"), step="formalise.values",
           mutates=True, output=ETFrequencyEntry, examples=[{"target": "ET leak", "frequency": 0.05}])
def frequency(inp: FrequencyInput, ctx: OpContext) -> Done[ETFrequencyEntry]:
    """Set how often the initiating event occurs."""
    from latris.operations import event_tree as et

    entry, sha = et.set_frequency(inp.target, inp.frequency, origin=inp.origin, source_id=inp.source_id,
                                  checked=inp.checked, notes=inp.notes, root=ctx.root)
    return Done(entry, sha)


class EtSequenceRow(BaseModel):
    """A sequence: its answers, its end state, and its probability (and frequency) once every value it needs is
    given; ``unverified`` names the headings whose values a person hasn't checked."""

    n: int
    answers: list[Answer]
    text: str
    end_state: str
    probability: float | None
    frequency: float | None
    unverified: list[str]


class EtDominant(BaseModel):
    """The sequence that contributes most to an end state, and its share of the end state's probability."""

    n: int
    text: str
    share: float | None


class EtEndState(BaseModel):
    """An end state's probability (and frequency), its sequences and the one that dominates it."""

    end_state: str
    probability: float
    frequency: float | None
    sequences: list[int]
    dominant: EtDominant


class EtFrequency(BaseModel):
    """How often the initiating event occurs, per year, and where the value comes from."""

    per_year: float
    origin: ProvenanceOrigin
    source: str | None
    weak: bool


class EtValue(BaseModel):
    """A branch probability the sequences use: P(heading = yes) given earlier answers, and its provenance."""

    heading: str
    given: str
    p_yes: float
    origin: ProvenanceOrigin
    source: str | None
    checked: bool
    weak: bool


class EtAnalysis(AnalysePayload):
    """An event tree's analysis: each sequence's probability (and frequency, with the initiating event's), the
    probabilities still ``missing``, the values used, and once quantified the total probability and each end
    state's."""

    initiator: str | None
    headings: list[str]
    counts: dict[ETElement, int]
    sequences: list[EtSequenceRow]
    end_states: list[EtEndState]
    missing: list[str]
    quantified: bool
    frequency: EtFrequency | None
    values: list[EtValue]
    total_probability: float | None = None  # once quantified


class EtTree(BaseModel):
    """Everything the tree is made of (``elements``, the ``structure`` (headings and sequences),
    ``probabilities``, ``frequencies``) and its sequences worked through (``analysis``, as `et analyse` gives
    it, unrecorded)."""

    elements: dict[str, ETElement]
    structure: ETStructure
    probabilities: list[ETProbabilityEntry]
    frequencies: list[ETFrequencyEntry]
    analysis: EtAnalysis


@operation("et.show", cli="et show", route=("GET", "/api/et/tree"), step="formalise", output=EtTree, examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> EtTree:
    """The tree as its sequences (· = not asked on that branch)."""
    from latris.operations import event_tree as et

    return EtTree(elements=et.get_elements(root=ctx.root), structure=et.get_structure(root=ctx.root),
                probabilities=et.get_probabilities(root=ctx.root).entries,
                frequencies=et.get_frequencies(root=ctx.root).entries, analysis=et.analyse(root=ctx.root))


analyse_op("et", "event_tree", model_type="event_tree", output=EtAnalysis,
           doc="Each sequence's probability (and frequency), the totals per end state, and the dominant sequences.")
