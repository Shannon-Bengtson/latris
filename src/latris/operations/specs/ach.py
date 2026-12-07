"""Analysis of competing hypotheses: hypotheses, evidence items, ratings, the matrix and its analysis
(``latris ach …``, ``/api/ach``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import AnalysePayload, analyse_op
from latris.schema.ach import ACHElement, ACHItemEntry, ACHRatingEntry, Level, Rating
from latris.schema.common import ProvenanceOrigin

ORIGIN_HELP = "Where the rating comes from (human-direct, human-elicited, literature, ai-proposed, …)."


class AchElementInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    element: ACHElement = Arg(help="hypothesis | evidence_item")


class AchElementSet(BaseModel):
    target_id: str
    element: ACHElement


@operation("ach.element", cli="ach element", route=("POST", "/api/ach/element"), step="formalise.definitions",
           mutates=True, output=AchElementSet, examples=[{"target": "Workload", "element": "hypothesis"}])
def element(inp: AchElementInput, ctx: OpContext) -> Done[AchElementSet]:
    """Make a factor a hypothesis (a possible explanation) or an evidence item (a fact, report, argument or
    absence). An evidence item can carry its own sources: `latris evidence add <item> description <key>`."""
    from latris.operations import ach

    target_id, sha = ach.set_element(inp.target, inp.element, root=ctx.root)
    return Done(AchElementSet(target_id=target_id, element=inp.element), sha)


class ItemInput(BaseModel):
    target: str = Arg(help="An evidence item.")
    credibility: Level | None = Opt(None, "--credibility", help="high | medium | low: how far it can be trusted.")
    relevance: Level | None = Opt(None, "--relevance", help="high | medium | low: how directly it bears.")
    notes: str | None = Opt(None, "--notes")


@operation("ach.item", cli="ach item", route=("POST", "/api/ach/item"), step="formalise.definitions",
           mutates=True, output=ACHItemEntry, examples=[{"target": "Logged hours", "credibility": "high"}])
def item(inp: ItemInput, ctx: OpContext) -> Done[ACHItemEntry]:
    """Set an evidence item's credibility and relevance (both default to medium). Only those given change."""
    from latris.operations import ach

    given = inp.model_dump(exclude={"target"}, exclude_none=True)
    entry, sha = ach.set_item(inp.target, root=ctx.root, **given)
    return Done(entry, sha)


class RateInput(BaseModel):
    item: str = Arg(help="An evidence item.")
    hypothesis: str = Arg(help="A hypothesis.")
    rating: str = Arg(help="CC | C | N | I | II (very consistent … very inconsistent).")
    rationale: str | None = Opt(None, "--rationale", help="Why: especially for I and II.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has reviewed this rating.")


@operation("ach.rate", cli="ach rate", route=("POST", "/api/ach/rating"), step="formalise.values", mutates=True,
           output=ACHRatingEntry,
           examples=[{"item": "Logged hours", "hypothesis": "Recruitment", "rating": "I", "rationale": "Hours fell."}])
def rate(inp: RateInput, ctx: OpContext) -> Done[ACHRatingEntry]:
    """Rate how an evidence item bears on a hypothesis.

    Ask: if this hypothesis were true, how likely would I be to see this evidence? Unlikely → I or II.
    Evidence consistent with every hypothesis rates the same everywhere and won't help choose.
    """
    from latris.operations import ach

    entry, sha = ach.set_rating(inp.item, inp.hypothesis, inp.rating, rationale=inp.rationale,
                                origin=inp.origin, checked=inp.checked, root=ctx.root)
    return Done(entry, sha)


class MatrixProblem(BaseModel):
    target_id: str | None
    message: str


class Matrix(BaseModel):
    """The matrix: ``elements`` (each factor's element), ``items`` and ``ratings`` as stored, the
    ``hypotheses`` and evidence item IDs in the order shown (by label), ``labels`` and the ``problems``."""

    elements: dict[str, ACHElement]
    items: list[ACHItemEntry]
    ratings: list[ACHRatingEntry]
    hypotheses: list[str]
    item_ids: list[str]
    labels: dict[str, str]
    problems: list[MatrixProblem]


@operation("ach.show", cli="ach show", route=("GET", "/api/ach/matrix"), step="formalise", output=Matrix,
           examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> Matrix:
    """The matrix: evidence items × hypotheses."""
    from latris.operations import ach

    m = ach.load(root=ctx.root)
    shown = set(m.hypotheses) | set(m.items)
    return Matrix(elements=ach.get_elements(root=ctx.root), items=ach.get_items(root=ctx.root).entries,
                  ratings=ach.get_ratings(root=ctx.root).entries, hypotheses=m.hypotheses, item_ids=m.items,
                  labels={k: v for k, v in m.labels.items() if k in shown},
                  problems=[MatrixProblem(target_id=p.target_id, message=p.message) for p in m.problems])


Sources = Literal["checked", "cited", "contested", "none"]


class AchRank(BaseModel):
    """A hypothesis, its weighted inconsistency, the items against it and how many are consistent with it."""

    hypothesis: str
    inconsistency: float
    against: list[str]
    consistent: int


class AchRow(BaseModel):
    """An evidence item's row: its weight (credibility × relevance), its own sources' status, how well it
    tells the hypotheses apart (``diagnosticity``: the most it counts against a hypothesis less the least, an
    inconsistency counting 1 and a strong one 2; 0 is an item listed in ``non_diagnostic``), and its rating
    against each hypothesis."""

    item: str
    weight: float
    credibility: Level
    relevance: Level
    sources: Sources
    diagnosticity: int
    ratings: dict[str, Rating]


class AchLinchpin(BaseModel):
    """An item without which the leading hypotheses would change, with its sources' status and credibility."""

    item: str
    sources: Sources
    credibility: Level


class AchAnalysis(AnalysePayload):
    """An ACH matrix's analysis: hypotheses ranked by the evidence against them, the leaders, the matrix,
    items that don't discriminate and the linchpins. Everything after ``problems`` is absent while there are
    problems."""

    hypotheses: list[str]
    items: list[str]
    ranking: list[AchRank] | None = None
    leading: list[str] | None = None
    matrix: list[AchRow] | None = None
    non_diagnostic: list[str] | None = None
    linchpins: list[AchLinchpin] | None = None
    unverified_ratings: int | None = None
    ai_ratings: int | None = None


analyse_op("ach", "ach", model_type="ach", output=AchAnalysis,
           doc="Rank hypotheses by the evidence against them, find the linchpins, and flag evidence that doesn't "
               "discriminate.")
