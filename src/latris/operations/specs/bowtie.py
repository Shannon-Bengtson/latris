"""Bow-ties: each element's place, barriers, threat frequencies, the bow-tie and its analysis
(``latris bowtie …``, ``/api/bowtie``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import AnalysePayload, analyse_op
from latris.schema.bow_tie import (
    BarrierStatus,
    BarrierType,
    BTBarrierEntry,
    BTElement,
    BTFrequencyEntry,
    BTTargetEntry,
)
from latris.schema.common import ProvenanceOrigin

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, data-derived, literature, ai-proposed, …)."


class BowtieElementInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    element: BTElement = Arg(help="hazard | top_event | threat | consequence | barrier | escalation_factor")


class BowtieElementSet(BaseModel):
    target_id: str
    element: str


@operation("bowtie.element", cli="bowtie element", route=("POST", "/api/bowtie/element"),
           step="formalise.definitions", mutates=True, output=BowtieElementSet,
           examples=[{"target": "Tank overflows", "element": "top_event"}])
def element(inp: BowtieElementInput, ctx: OpContext) -> Done[BowtieElementSet]:
    """Give a factor its place in the bow-tie.

    The top event is the moment control of the hazard is lost. Threats cause it; consequences follow it. Draw
    each line with ordinary links: threat → barrier → … → top event, and top event → barrier → … →
    consequence. An escalation factor degrades a barrier: link it (through any barriers that control it) to
    the barrier it degrades.
    """
    from latris.operations import bow_tie as bt

    target_id, sha = bt.set_element(inp.target, inp.element, root=ctx.root)
    return Done(BowtieElementSet(target_id=target_id, element=inp.element), sha)


class BowtieBarrierInput(BaseModel):
    target: str = Arg(help="A barrier.")
    barrier_type: BarrierType | None = Opt(None, "--type", help="passive_hardware | active_hardware | "
                                                               "active_hardware_human | human")
    status: BarrierStatus | None = Opt(None, "--status", help="in_place | degraded | not_in_place")
    owner: str | None = Opt(None, "--owner", help="Who is accountable for it.")
    pfd: float | None = Opt(None, "--pfd", help="Probability it fails when called on, in [0, 1].")
    source_id: str | None = Opt(None, "--source", help="Where the failure probability came from.")
    origin: ProvenanceOrigin | None = Opt(None, "--origin", help=ORIGIN_HELP)
    checked: bool | None = Opt(None, "--checked/--unchecked", "--verified/--unverified",
                               help="A person has checked the value.")
    notes: str | None = Opt(None, "--notes")


@operation("bowtie.barrier", cli="bowtie barrier", route=("POST", "/api/bowtie/barrier"),
           step="formalise.definitions", mutates=True, output=BTBarrierEntry,
           examples=[{"target": "High-level alarm", "barrier_type": "active_hardware_human", "pfd": 0.1,
                      "owner": "Operations"}])
def barrier(inp: BowtieBarrierInput, ctx: OpContext) -> Done[BTBarrierEntry]:
    """Set a barrier's type, status, owner, failure probability or provenance (only what you give changes)."""
    from latris.operations import bow_tie as bt

    entry, sha = bt.set_barrier(inp.target, root=ctx.root, **inp.model_dump(exclude={"target"}, exclude_none=True))
    return Done(entry, sha)


class BowtieFrequencyInput(BaseModel):
    target: str = Arg(help="A threat.")
    frequency: float = Arg(help="How often it occurs, per year.", metavar="PER_YEAR")
    source_id: str | None = Opt(None, "--source", help="Where it came from (a reference key, a fault-tree run, …).")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked the value.")
    notes: str | None = Opt(None, "--notes")


@operation("bowtie.frequency", cli="bowtie frequency", route=("POST", "/api/bowtie/frequency"),
           step="formalise.values", mutates=True, output=BTFrequencyEntry,
           examples=[{"target": "Inflow left on", "frequency": 0.5, "notes": "Shift logs."}])
def frequency(inp: BowtieFrequencyInput, ctx: OpContext) -> Done[BTFrequencyEntry]:
    """Set how often a threat occurs, with its provenance."""
    from latris.operations import bow_tie as bt

    entry, sha = bt.set_frequency(inp.target, inp.frequency, root=ctx.root,
                                  **inp.model_dump(exclude={"target", "frequency"}))
    return Done(entry, sha)


class BowtieTargetInput(BaseModel):
    target: str = Arg(help="A consequence.")
    frequency: float = Arg(help="The frequency it must stay below, per year.", metavar="PER_YEAR")
    source_id: str | None = Opt(None, "--source", help="Who set it (a reference key: a standard, a risk policy, …).")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked the value.")
    notes: str | None = Opt(None, "--notes")


@operation("bowtie.target", cli="bowtie target", route=("POST", "/api/bowtie/target"),
           step="formalise.values", mutates=True, output=BTTargetEntry,
           examples=[{"target": "Spill", "frequency": 0.001, "notes": "Site risk criteria."}])
def target(inp: BowtieTargetInput, ctx: OpContext) -> Done[BTTargetEntry]:
    """Set the frequency a consequence must stay below, with its provenance.

    Once the bow-tie is quantified, `bowtie analyse` compares each consequence's frequency with its target: the
    ratio of target to result, whether it is met, and if not the probability of failure on demand a further
    independent layer would need.
    """
    from latris.operations import bow_tie as bt

    entry, sha = bt.set_target(inp.target, inp.frequency, root=ctx.root,
                               **inp.model_dump(exclude={"target", "frequency"}))
    return Done(entry, sha)


BarrierSide = Literal["prevention", "mitigation", "escalation control"]


class BtLine(BaseModel):
    """A line from a threat to the top event (prevention) or from the top event to a consequence (mitigation):
    its barriers, how many of them are effective and which aren't."""

    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True)

    side: Literal["prevention", "mitigation"]
    from_: str = Field(alias="from")
    to: str
    barriers: list[str]
    effective: int
    not_effective: list[str]


class BtEscalation(BaseModel):
    """An escalation factor, the barrier it degrades and the controls on it."""

    factor: str
    degrades: str
    controls: list[str]


class BtEscalationOn(BaseModel):
    """An escalation factor that degrades a barrier, and its controls."""

    factor: str
    controls: list[str]


class BtBarrier(BaseModel):
    """A barrier: its side, what is recorded about it, how many lines it is on, what degrades it, and how many
    times the risk would rise if it always failed (``raw``, once quantified)."""

    barrier: str
    side: BarrierSide
    type: BarrierType | None
    status: BarrierStatus
    owner: str | None
    pfd: float | None
    origin: ProvenanceOrigin | None
    source: str | None
    checked: bool | None
    weak: bool
    lines: int
    escalation_factors: list[BtEscalationOn]
    raw: float | None


class BtContribution(BaseModel):
    """One threat's own contribution to the top event's frequency and to each consequence's, per year."""

    top: float
    consequences: dict[str, float]


class BtWithoutPrevention(BaseModel):
    """The frequencies with no credit for the prevention barriers (mitigation still counted), per year."""

    top: float
    consequences: dict[str, float]


class BtTarget(BaseModel):
    """A consequence's frequency against its target: ``ratio`` is target / result (1 or more: met), and
    ``required_pfd`` the probability of failure on demand a further independent layer would need (none when
    the target is met)."""

    consequence: str
    target: float
    frequency: float
    ratio: float | None
    met: bool
    required_pfd: float | None
    origin: ProvenanceOrigin | None
    source: str | None
    checked: bool


class BtFrequency(BaseModel):
    """The top event's frequency, each consequence's and each threat's, per year; each threat's own
    contribution; the frequencies without the prevention barriers; and each target against its result."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    top: float
    consequences: dict[str, float]
    threats: dict[str, float]
    # Absent from an analysis recorded before these were computed.
    contributions: dict[str, BtContribution] = {}
    without_prevention: BtWithoutPrevention | None = None
    targets: list[BtTarget] = []


class BtAnalysis(AnalysePayload):
    """A bow-tie's analysis: its lines and their effective barriers, each barrier, the escalation factors, and
    once every threat has a frequency and every barrier a failure probability the frequencies (layer of
    protection); ``missing`` lists the values that stop it."""

    top: str | None
    hazard: str | None
    counts: dict[BTElement, int]
    outside_inputs: list[str]
    lines: list[BtLine]
    barriers: list[BtBarrier]
    escalation: list[BtEscalation]
    truncated: bool
    quantified: bool
    missing: list[str]
    frequency: BtFrequency | None


class BowtieView(BaseModel):
    """What the bow-tie is made of (``elements``; ``barriers``, ``frequencies`` and ``targets`` as stored, by
    ID), and the bow-tie line by line as the analysis reads it (``lines``), unrecorded."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    elements: dict[str, BTElement]
    barriers: list[BTBarrierEntry]
    frequencies: list[BTFrequencyEntry]
    targets: list[BTTargetEntry] = []
    lines: BtAnalysis


@operation("bowtie.show", cli="bowtie show", route=("GET", "/api/bowtie/elements"), step="formalise",
           output=BowtieView, examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> BowtieView:
    """The bow-tie line by line: each threat's and consequence's barriers, and the escalation factors."""
    from latris.operations import bow_tie as bt

    return BowtieView(elements=bt.get_elements(root=ctx.root), barriers=bt.get_barriers(root=ctx.root).entries,
                  frequencies=bt.get_frequencies(root=ctx.root).entries,
                  targets=bt.get_targets(root=ctx.root).entries, lines=bt.analyse(root=ctx.root))


analyse_op("bowtie", "bow_tie", model_type="bow_tie", output=BtAnalysis,
           doc="Lines and their effective barriers, what weakens them, and — once every threat has a frequency "
               "and every barrier a failure probability — the top-event and consequence frequencies (layer of "
               "protection), each threat's own contribution, the frequencies with no credit for the prevention "
               "barriers, and each consequence's frequency against its target (`bowtie target`): whether it is "
               "met, and the failure probability a further layer would need.\n\nRAW per barrier: how many times more "
               "often the top event (prevention) or its "
               "consequences (mitigation) would happen if the barrier always failed.")
