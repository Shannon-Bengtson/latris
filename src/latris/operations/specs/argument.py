"""Argument maps: the conclusion and claims, how premises bear on claims, assessments, the map and its
analysis (``latris argument …``, ``/api/argument``)."""

from __future__ import annotations

from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, field_validator

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import AnalysePayload, analyse_op
from latris.schema.argument_map import (
    ArgumentClaimEntry,
    ArgumentElement,
    ArgumentLinkEntry,
    Assessment,
    Qualifier,
    Relation,
)
from latris.schema.common import ProvenanceOrigin

ORIGIN_HELP = "Where it comes from (human-direct, human-elicited, literature, ai-proposed, …)."


class ArgumentElementInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    element: ArgumentElement = Arg(help="conclusion | claim | question")


class ArgumentElementSet(BaseModel):
    target_id: str
    element: str


@operation("argument.element", cli="argument element", route=("POST", "/api/argument/element"),
           step="formalise.definitions", mutates=True, output=ArgumentElementSet,
           examples=[{"target": "Rota is fair", "element": "claim"}])
def element(inp: ArgumentElementInput, ctx: OpContext) -> Done[ArgumentElementSet]:
    """Make a factor the conclusion (what is argued for), a claim (a premise, objection or answer) or the
    question the conclusion answers. A claim's grounds are its citations: `latris evidence add <claim>
    description <key>`."""
    from latris.operations import argument_map as am

    target_id, sha = am.set_element(inp.target, inp.element, root=ctx.root)
    return Done(ArgumentElementSet(target_id=target_id, element=inp.element), sha)


class ArgumentLinkInput(BaseModel):
    link: str = Arg(help="'Premise -> Claim' (add the link first: `latris edge add`).", metavar="LINK")
    relation: Relation | None = Opt(None, "--relation", "-r", help="supports (default) | attacks: an objection.")
    reason: str | None = Opt(None, "--reason", help="A name shared by premises that only work together (a linked "
                                                   "reason); leave out for a reason that stands alone.")
    warrant: str | None = Opt(None, "--warrant", help="Why the premise bears on the claim.")
    qualifier: Qualifier | None = Opt(None, "--qualifier", help="certainly | probably | possibly.")
    notes: str | None = Opt(None, "--notes")
    source_id: str | None = Opt(None, "--source", help="Source ID for the inference.")
    origin: ProvenanceOrigin | None = Opt(None, "--origin", help=ORIGIN_HELP)
    checked: bool | None = Opt(None, "--checked/--unchecked", "--verified/--unverified",
                               help="A person has reviewed this link.")


@operation("argument.link", cli="argument link", route=("POST", "/api/argument/link"),
           step="formalise.definitions", mutates=True, output=ArgumentLinkEntry,
           examples=[{"link": "Volunteers can cope -> Keep the rota", "relation": "supports",
                      "warrant": "A rota people can keep is one they stay on."}])
def link(inp: ArgumentLinkInput, ctx: OpContext) -> Done[ArgumentLinkEntry]:
    """Say how a premise bears on a claim: supports it or attacks it, which reason it belongs to, and why.
    Only what you give changes.

    Premises in one reason only work together ("it works *and* we can afford it"); give them the same
    --reason. An objection to an objection is a rebuttal: it attacks the objection. To object to the
    inference itself rather than a premise, open a challenge on the link
    (`latris challenge add "..." --target "Premise -> Claim"`).
    """
    from latris.operations import argument_map as am

    entry, sha = am.set_link(inp.link, root=ctx.root, **inp.model_dump(exclude={"link"}, exclude_none=True))
    return Done(entry, sha)


class ArgumentClaimInput(BaseModel):
    target: str = Arg(help="A claim.")
    assessment: str | None = Arg(None, help="accepted | rejected | none (clear it).")
    rationale: str | None = Opt(None, "--rationale", help="Why.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    source_id: str | None = Opt(None, "--source")
    checked: bool = Opt(False, "--checked", "--verified", help="A person has reviewed this assessment.")

    @field_validator("assessment", mode="before")
    @classmethod
    def _none(cls, value: Any) -> Any:
        if value in (None, "none"):  # the CLI's way to clear it
            return None
        if value not in get_args(Assessment):
            raise ValueError(f"{value!r} isn't an assessment: accepted | rejected | none")
        return value


@operation("argument.claim", cli="argument claim", route=("POST", "/api/argument/claim"),
           step="formalise.values", mutates=True, output=ArgumentClaimEntry,
           examples=[{"target": "Volunteers can cope", "assessment": "accepted", "rationale": "The survey says so."}])
def claim(inp: ArgumentClaimInput, ctx: OpContext) -> Done[ArgumentClaimEntry]:
    """A person's assessment of a claim the map takes as given: accepted, or rejected (it then counts as
    defeated)."""
    from latris.operations import argument_map as am

    entry, sha = am.set_claim(inp.target, root=ctx.root, **inp.model_dump(exclude={"target"}))
    return Done(entry, sha)


ClaimStatus = Literal["in", "out", "undecided"]  # stands, is defeated, is undecided
Basis = Literal["accepted", "rejected", "checked", "cited", "contested", "none"]  # an assessment, else its sources


class ArgumentClaimRow(BaseModel):
    claim: str
    role: ArgumentElement
    status: ClaimStatus | None  # none while the map has problems
    supports: list[str]  # each reason, its premises joined with " + "
    attacks: list[str]


class ArgumentMap(BaseModel):
    """Everything the map is made of (``elements``; ``links`` and ``claims`` as stored, by ID), and each claim
    as shown (``rows``), with the map's ``problems``."""

    elements: dict[str, ArgumentElement]
    links: list[ArgumentLinkEntry]
    claims: list[ArgumentClaimEntry]
    rows: list[ArgumentClaimRow]
    problems: list[str]


@operation("argument.show", cli="argument show", route=("GET", "/api/argument/map"), step="formalise",
           output=ArgumentMap, examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> ArgumentMap:
    """The map: each claim with what supports and attacks it, and its status."""
    from latris.operations import argument_map as am

    m = am.load(root=ctx.root)
    status = am.label(m) if not m.problems else {}
    rows = [ArgumentClaimRow(claim=m.labels[c], role=m.kind[c], status=status.get(c),
                     supports=[" + ".join(m.labels[ln.premise] for ln in g) for g in m.reasons(c).values()],
                     attacks=[m.labels[ln.premise] for ln in m.attacks(c)]) for c in m.claims]
    return ArgumentMap(elements=am.get_elements(root=ctx.root), links=am.get_links(root=ctx.root).entries,
                       claims=am.get_claims(root=ctx.root).entries, rows=rows,
                       problems=[p.message for p in m.problems])


class ArgumentClaimStatus(BaseModel):
    """A claim bearing on the conclusion: its role, whether it stands, whether the map takes it as given (no
    reason offered for it), and what it stands on."""

    claim: str
    role: ArgumentElement
    status: ClaimStatus
    given: bool
    basis: Basis


class ArgumentReason(BaseModel):
    """A reason for a claim: its name (none for an unnamed one), its premises, whether it holds, and the
    warrant and qualifier given for it."""

    claim: str
    reason: str | None
    premises: list[str]
    status: Literal["holds", "fails", "undecided", "challenged"]
    warrant: str | None
    qualifier: Qualifier | None


class ArgumentObjection(BaseModel):
    """An attack on a claim: whether it stands, whether its link is challenged, and whether it is answered
    (defeated by a claim that stands, or its inference under challenge) or only dismissed (out because a
    person rejected it, with nothing in the map defeating it; ``rationale`` is what they gave)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    objection: str
    against: str
    status: ClaimStatus
    challenged: bool
    answered: bool
    dismissed: bool = False
    rationale: str | None = None
    origin: str | None = None  # of the rejection: a person's, or proposed by AI


class ArgumentLinchpin(BaseModel):
    """A premise without which the conclusion would not stand, and what it stands on."""

    claim: str
    basis: Basis


class ArgumentAnalysis(AnalysePayload):
    """An argument map's analysis: whether the conclusion stands, each claim bearing on it, the reasons,
    objections (and answers to them), linchpins and the premises it rests on, by what they stand on. Everything
    after ``problems`` is absent while there are problems."""

    conclusion: str | None = None
    question: str | None = None
    status: ClaimStatus | None = None
    claims: list[ArgumentClaimStatus] | None = None
    reasons: list[ArgumentReason] | None = None
    objections: list[ArgumentObjection] | None = None
    answers: list[ArgumentObjection] | None = None  # attacks on objections and what supports them
    unanswered: list[ArgumentObjection] | None = None
    linchpins: list[ArgumentLinchpin] | None = None
    rests_on: dict[Basis, list[str]] | None = None
    no_warrant: list[str] | None = None  # "Claim ← Premise + Premise"
    challenged: list[str] | None = None  # "Premise → Claim"
    outside: list[str] | None = None  # claims that don't bear on the conclusion
    unverified_links: int | None = None
    ai_links: int | None = None


analyse_op("argument", "argument_map", model_type="argument_map", output=ArgumentAnalysis,
           doc="Does the conclusion stand? Its reasons, unanswered objections, linchpins, and what the premises "
               "rest on.")
