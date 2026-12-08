"""Ranges: give any model type's value a distribution, and say which ranges move together (``latris range …``,
``/api/ranges``).

One group for every type (``operations/ranges.py``): what a target names, and which options name it further,
is the type's own (``Formalism.range_slot``, ``Formalism.range_options``).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, field_validator

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.schema.attributes import ParameterCorrelation, ParameterUncertainty
from latris.schema.common import ProvenanceOrigin

STEP = "formalise.ranges"

TYPE_HELP = "The model type (default: the project's first)."
TARGET_HELP = ("The value: a fault tree's event, a bow-tie's barrier or threat, an event tree's heading or "
               "initiating event, a decision tree's terminal node, branch 'Parent -> Child' or chance node, a "
               "Markov transition 'From -> To' or state, an SD constant or stock, a Bayesian network's node "
               "(its table), an equation model's input or parameter.")
QUANTITY_HELP = ("Which of its values, where the target leaves it open. Decision tree: payoff | value | "
                 "probability | probabilities. Markov: transition | rate | shape | hazard_ratio, or a state's "
                 "cost | utility | leaving.")
GIVEN_HELP = "Event tree: the condition of a heading's probability, 'Heading=yes|no' (repeatable)."
STRATEGY_HELP = "Markov: this strategy's own value only."
ROW_HELP = "Bayesian network: one row of the table, 'Parent=state,Other=state'."
FROM_CYCLE_HELP = "Markov: the value that holds from this cycle (with --to-cycle; as `markov transition` set it)."
TO_CYCLE_HELP = "Markov: the value that holds up to this cycle (with --from-cycle)."
CLOCK_HELP = "Markov: the cycles count time since the start (model, the default) or time in the state (state)."
Clock = Literal["model", "state"]
ORIGIN_HELP = "Where the range comes from (human-direct, human-elicited, literature, data-derived, ai-proposed, …)."


def _model_type(given: str | None, ctx: OpContext) -> str:
    from latris.operations.project import active_model_type

    return active_model_type(given, root=ctx.root)


def _correlating_type() -> str:
    """The first model type whose uncertainty analysis samples correlated ranges together, for the examples
    (no type is named in shared code). The parity fixture gives it a terminal node with a range."""
    from latris.operations import formalisms
    from latris.operations.ranges import correlates

    return next(f.model_type for f in formalisms.all_formalisms() if f.range_slot and correlates(f.model_type))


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
                raise ValueError(f"--given takes 'Heading=yes' or 'Heading=no', got {item!r}")
            heading, answer = item.rsplit("=", 1)
            item = {"heading": heading.strip(), "answer": answer.strip().lower()}
        out.append(item)
    return out


class RangeNames(BaseModel):
    """What names the value: its type, the target, and what else names it where the type asks."""

    target: str = Arg(help=TARGET_HELP)
    model_type: str | None = Opt(None, "--type", "-t", help=TYPE_HELP)
    quantity: str | None = Opt(None, "--quantity", "-q", help=QUANTITY_HELP)
    given: list[Answer] = Opt([], "--given", help=GIVEN_HELP)
    strategy: str | None = Opt(None, "--strategy", help=STRATEGY_HELP)
    row: str | None = Opt(None, "--row", help=ROW_HELP)
    from_cycle: int | None = Opt(None, "--from-cycle", help=FROM_CYCLE_HELP, ge=1)
    to_cycle: int | None = Opt(None, "--to-cycle", help=TO_CYCLE_HELP, ge=1)
    clock: Clock | None = Opt(None, "--clock", help=CLOCK_HELP)

    _text = field_validator("given", mode="before")(classmethod(lambda cls, v: _answers(v)))

    def names(self) -> dict[str, Any]:
        return {"quantity": self.quantity, "given": [(a.heading, a.answer) for a in self.given] or None,
                "strategy": self.strategy, "row": self.row, "from_cycle": self.from_cycle,
                "to_cycle": self.to_cycle, "clock": self.clock}


class RangeSetInput(RangeNames):
    distribution: str | None = Arg(
        None, help="beta (probabilities, utilities) | gamma (costs) | normal | lognormal | uniform | triangular | "
                   "dirichlet (a set of probabilities, or a Bayesian network's table). Optional with --n alone "
                   "(a Dirichlet) or --median and --error-factor (a lognormal).")
    median: float | None = Opt(None, "--median", help="Lognormal median (with --error-factor).")
    error_factor: float | None = Opt(None, "--error-factor", "--ef",
                                     help="Lognormal error factor: 95th percentile ÷ median (e.g. 3, 10).")
    mean: float | None = Opt(None, "--mean", help="Mean (with --sd): beta and gamma convert by the method of "
                                                  "moments.")
    sd: float | None = Opt(None, "--sd", help="Standard deviation (e.g. a study's standard error).")
    min: float | None = Opt(None, "--min", help="Lower bound (uniform, triangular; truncates others).")
    mode: float | None = Opt(None, "--mode", help="Most likely value (triangular).")
    max: float | None = Opt(None, "--max", help="Upper bound (uniform, triangular; truncates others).")
    alpha: float | None = Opt(None, "--alpha", help="Beta shape α.")
    beta: float | None = Opt(None, "--beta", help="Beta shape β.")
    shape: float | None = Opt(None, "--shape", help="Gamma shape.")
    scale: float | None = Opt(None, "--scale", help="Gamma scale.")
    n: float | None = Opt(None, "--n", help="Dirichlet: how many observations the probabilities are worth (5 a "
                                            "rough guess, 500 a table learned from plenty of data).")
    rationale: str = Opt("", "--rationale", help="Why this range (e.g. 'trial, 95% CI 0.04–0.08').")
    source_id: str | None = Opt(None, "--source", help="Source ID backing the range.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked the range.")


# The distribution's parameters: the fields `range set` adds to what names the value, but for its provenance.
_PARAMS = tuple(n for n in RangeSetInput.model_fields if n not in RangeNames.model_fields
                and n not in {"distribution", "rationale", "source_id", "origin", "checked"})


class RangeEntry(ParameterUncertainty):
    label: str  # what it is on, as a reader names it


class RangeCorrelation(ParameterCorrelation):
    a_label: str  # the two values it joins, as a reader names them
    b_label: str


def _name(key: str, ctx: OpContext) -> str:
    """What a range's key (``<target id>|<cell>``) is on, as a reader names it."""
    from latris.operations.targets import name_of

    return name_of(key.split("|", 1)[0], ctx.root)


@operation("range.set", cli="range set", route=("POST", "/api/ranges"), step=STEP, mutates=True,
           output=RangeEntry,
           examples=lambda: [{"model_type": _correlating_type(), "target": "Tree win", "distribution": "triangular",
                              "min": 80, "mode": 100, "max": 130, "rationale": "Analysts' spread."}])
def set_(inp: RangeSetInput, ctx: OpContext) -> Done[RangeEntry]:
    """Say how uncertain a value is, as a distribution in its own units.

    The usual choices: a lognormal by its median and error factor for a failure probability or frequency
    (--median 1e-3 --error-factor 3); a beta for a probability or utility and a gamma for a cost, each by the
    mean and standard error a study reports (--mean 0.1 --sd 0.02); a triangular for a judged value (--min 90
    --mode 120 --max 140). A set of probabilities that must sum to 1 (a chance node's branches, a state's
    transitions out, a Bayesian network's table) takes a Dirichlet worth n observations (--n 20).
    Probabilities are kept within [0, 1], and the range must include the current value. Setting a range
    replaces any earlier one.
    """
    from latris.operations import ranges

    params = {k: float(v) for k in _PARAMS if (v := getattr(inp, k)) is not None}
    entry, sha = ranges.set_range(_model_type(inp.model_type, ctx), inp.target, inp.distribution, params,
                                  **inp.names(), rationale=inp.rationale, source_id=inp.source_id,
                                  origin=inp.origin, checked=inp.checked, root=ctx.root)
    return Done(RangeEntry(**entry.model_dump(), label=_name(entry.target_id, ctx)), sha)


class RangeCleared(BaseModel):
    target: str  # as it was given


@operation("range.clear", cli="range clear", route=("POST", "/api/ranges/clear"), step=STEP, mutates=True,
           output=RangeCleared, examples=lambda: [{"model_type": _correlating_type(), "target": "Tree lose"}])
def clear(inp: RangeNames, ctx: OpContext) -> Done[RangeCleared]:
    """Hold a value fixed again: remove its range, and any correlation it was in.

    Clearing a Bayesian network's table clears its rows' ranges too.
    """
    from latris.operations import ranges

    sha = ranges.clear_range(_model_type(inp.model_type, ctx), inp.target, **inp.names(), root=ctx.root)
    return Done(RangeCleared(target=inp.target), sha)


class RangeListInput(BaseModel):
    model_type: str | None = Opt(None, "--type", "-t", help=TYPE_HELP)


class RangeList(BaseModel):
    """A type's ranges and correlations; ``correlates`` says whether its uncertainty analysis samples correlated
    ranges together. A value not listed is held fixed."""

    model_type: str
    ranges: list[RangeEntry]
    correlations: list[RangeCorrelation]
    correlates: bool


@operation("range.list", cli="range list", route=("GET", "/api/ranges"), step=STEP, output=RangeList,
           examples=lambda: [{"model_type": _correlating_type()}])
def list_(inp: RangeListInput, ctx: OpContext) -> RangeList:
    """List the ranges (and correlations) on a model type's values; a value not listed is held fixed."""
    from latris.operations import ranges

    return RangeList.model_validate(ranges.list_ranges(_model_type(inp.model_type, ctx), root=ctx.root))


class RangePairInput(BaseModel):
    target: str = Arg(help="A value with a range (as `range set` names it).")
    other: str = Arg(help="Another value with a range.")
    model_type: str | None = Opt(None, "--type", "-t", help=TYPE_HELP)
    quantity: str | None = Opt(None, "--quantity", "-q", help="The first value's quantity.")
    other_quantity: str | None = Opt(None, "--other-quantity", help="The second value's quantity.")
    strategy: str | None = Opt(None, "--strategy", help="Markov: the first value's strategy.")
    other_strategy: str | None = Opt(None, "--other-strategy", help="Markov: the second's strategy.")
    from_cycle: int | None = Opt(None, "--from-cycle", help="Markov: the first value's cycles, from …", ge=1)
    to_cycle: int | None = Opt(None, "--to-cycle", help="… to (the value that holds for those cycles only).", ge=1)
    clock: Clock | None = Opt(None, "--clock", help="Markov: how the first value's cycles count (model | state).")
    other_from_cycle: int | None = Opt(None, "--other-from-cycle", help="Markov: the second's cycles, from …", ge=1)
    other_to_cycle: int | None = Opt(None, "--other-to-cycle", help="… to.", ge=1)
    other_clock: Clock | None = Opt(None, "--other-clock", help="Markov: how the second's cycles count.")

    def names(self) -> dict[str, Any]:
        cycles = ("from_cycle", "to_cycle", "clock")
        return {"quantity": self.quantity, "other_quantity": self.other_quantity, "strategy": self.strategy,
                "other_strategy": self.other_strategy,
                **{n: v for n in (*cycles, *(f"other_{c}" for c in cycles)) if (v := getattr(self, n)) is not None}}


class RangeCorrelateInput(RangePairInput):
    rho: float = Arg(help="Rank correlation, -0.99 to 0.99: positive when they rise together.", ge=-0.99,
                     le=0.99)
    rationale: str = Opt("", "--rationale", help="Why they move together (e.g. 'both from the ARC trial').")
    source_id: str | None = Opt(None, "--source", help="Source ID backing it.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked it.")


@operation("range.correlate", cli="range correlate", route=("POST", "/api/ranges/correlation"), step=STEP,
           mutates=True, output=RangeCorrelation,
           examples=lambda: [{"model_type": _correlating_type(), "target": "Tree win", "other": "Tree lose",
                              "rho": 0.5, "rationale": "Both from one market study."}])
def correlate(inp: RangeCorrelateInput, ctx: OpContext) -> Done[RangeCorrelation]:
    """Say two uncertain values move together, so the uncertainty analysis samples them together.

    Two estimates from the same study (a treatment's effect and its cost, two transition rates from one cohort)
    are rarely independent. The correlation is a rank correlation: each value keeps its own range, and only how
    their draws pair up changes. For the types whose uncertainty analysis honours it (decision trees and Markov
    models); global sensitivity analysis ignores it (its indices need independent inputs) and says so. Put
    ``--`` before a negative correlation so it isn't read as an option: ``latris range correlate A B -- -0.4``.
    """
    from latris.operations import ranges

    entry, sha = ranges.set_correlation(_model_type(inp.model_type, ctx), inp.target, inp.other, inp.rho,
                                        **inp.names(), rationale=inp.rationale, source_id=inp.source_id,
                                        origin=inp.origin, checked=inp.checked, root=ctx.root)
    labels = {"a_label": _name(entry.a, ctx), "b_label": _name(entry.b, ctx)}
    return Done(RangeCorrelation(**entry.model_dump(), **labels), sha)


class RangeUncorrelated(BaseModel):
    target: str
    other: str


@operation("range.uncorrelate", cli="range uncorrelate", route=("POST", "/api/ranges/correlation/remove"),
           step=STEP, mutates=True, output=RangeUncorrelated,
           examples=lambda: [{"model_type": _correlating_type(), "target": "Tree win", "other": "Tree lose"}])
def uncorrelate(inp: RangePairInput, ctx: OpContext) -> Done[RangeUncorrelated]:
    """Sample two values independently again: remove their correlation (their ranges stay)."""
    from latris.operations import ranges

    sha = ranges.clear_correlation(_model_type(inp.model_type, ctx), inp.target, inp.other, root=ctx.root,
                                   **inp.names())
    return Done(RangeUncorrelated(target=inp.target, other=inp.other), sha)
