"""Multi-criteria decision analysis: options, criteria (weight, direction, scale), scores, the performance
matrix and its analysis (``latris mcda …``, ``/api/mcda``)."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import analyse_op
from latris.schema.common import ProvenanceOrigin
from latris.schema.mcda import Direction, MCDACriterionEntry, MCDAElement, MCDAScoreEntry

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, literature, data-derived, ai-proposed, …)."


class McdaElementInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    element: MCDAElement = Arg(help="option | criterion")


class Element(BaseModel):
    target_id: str
    element: str


@operation("mcda.element", cli="mcda element", route=("POST", "/api/mcda/element"), step="formalise.definitions",
           mutates=True, output=Element, examples=[{"target": "Option East", "element": "option"}])
def element(inp: McdaElementInput, ctx: OpContext) -> Done[Element]:
    """Make a factor an option (something you could choose) or a criterion (something options are judged on)."""
    from latris.operations import mcda

    target_id, sha = mcda.set_element(inp.target, inp.element, root=ctx.root)
    return Done(Element(target_id=target_id, element=inp.element), sha)


class CriterionInput(BaseModel):
    target: str = Arg(help="A criterion.")
    weight: float | None = Opt(None, "--weight", help="Swing weight (any positive number; normalised).")
    direction: Direction | None = Opt(None, "--direction", help="higher | lower: which is better.")
    worst: float | None = Opt(None, "--worst", help="The scale's worst value (give with --best).")
    best: float | None = Opt(None, "--best", help="The scale's best value (give with --worst).")
    extend: bool | None = Opt(None, "--extend/--hold", help="A score beyond the scale carries on along the line "
                              "(below 0, above 100), for a scale whose ends are reference levels; --hold (the "
                              "default) counts it as the end.")
    units: str | None = Opt(None, "--units")
    source_id: str | None = Opt(None, "--source", help="Whose judgement or which document the weight comes from.")
    origin: ProvenanceOrigin | None = Opt(None, "--origin", help=ORIGIN_HELP)
    checked: bool | None = Opt(None, "--checked/--unchecked", "--verified/--unverified",
                               help="A person has checked it.")
    notes: str | None = Opt(None, "--notes")


@operation("mcda.criterion", cli="mcda criterion", route=("POST", "/api/mcda/criterion"), step="formalise.values",
           mutates=True, output=MCDACriterionEntry,
           examples=[{"target": "Criterion cost", "weight": 3, "direction": "lower", "worst": 100, "best": 0}])
def criterion(inp: CriterionInput, ctx: OpContext) -> Done[MCDACriterionEntry]:
    """Set a criterion's swing weight, direction and scale (only what you give changes).

    A swing weight says how much moving from the worst to the best of this criterion's scale matters, compared
    with the other criteria's swings, so set the scale first. Without --worst/--best the options' own range is
    used, which shifts when an option is added.
    """
    from latris.operations import mcda

    entry, sha = mcda.set_criterion(inp.target, root=ctx.root,
                                    **inp.model_dump(exclude={"target"}, exclude_unset=True))
    return Done(entry, sha)


class ScoreInput(BaseModel):
    option: str = Arg(help="An option.")
    criterion: str = Arg(help="A criterion.")
    value: float = Arg(help="The option's performance, in the criterion's units.")
    source_id: str | None = Opt(None, "--source", help="Where it came from.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked it against its source.")
    notes: str | None = Opt(None, "--notes")


@operation("mcda.score", cli="mcda score", route=("POST", "/api/mcda/score"), step="formalise.values",
           mutates=True, output=MCDAScoreEntry,
           examples=[{"option": "Option North", "criterion": "Criterion cost", "value": 42, "checked": True}])
def score(inp: ScoreInput, ctx: OpContext) -> Done[MCDAScoreEntry]:
    """Set an option's score on a criterion, with where it came from."""
    from latris.operations import mcda

    entry, sha = mcda.set_score(inp.option, inp.criterion, inp.value, origin=inp.origin, source_id=inp.source_id,
                                checked=inp.checked, notes=inp.notes, root=ctx.root)
    return Done(entry, sha)


class McdaProblem(BaseModel):
    target_id: str | None
    message: str


class Model(BaseModel):
    """The performance matrix: ``elements`` (each factor's element), ``criteria`` and ``scores`` as stored, the
    ``options`` and ``criterion_ids`` in the order shown, ``labels`` and the ``problems``."""

    elements: dict[str, str]
    criteria: list[MCDACriterionEntry]
    scores: list[MCDAScoreEntry]
    options: list[str]
    criterion_ids: list[str]
    labels: dict[str, str]
    problems: list[McdaProblem]


@operation("mcda.show", cli="mcda show", route=("GET", "/api/mcda/model"), step="formalise", output=Model,
           examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> Model:
    """The performance matrix (options × criteria) and the weights."""
    from latris.operations import mcda

    m = mcda.load(root=ctx.root)
    shown = set(m.options) | set(m.criteria)
    return Model(elements=mcda.get_elements(root=ctx.root), criteria=mcda.get_criteria(root=ctx.root).entries,
                 scores=mcda.get_scores(root=ctx.root).entries, options=m.options, criterion_ids=m.criteria,
                 labels={k: v for k, v in m.labels.items() if k in shown},
                 problems=[McdaProblem(target_id=p.target_id, message=p.message) for p in m.problems])


analyse_op("mcda", "mcda", model_type="mcda", doc="Rank the options, show each criterion's contribution, dominated "
           "options, and how far each weight would have to move before the top choice changes.")
