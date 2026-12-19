"""Tests against outcomes: claims about the world written down before the outcome is known, and what happened
(``latris prediction …``, ``/api/provenance/predictions``)."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._entries import example_id
from latris.schema.provenance import Prediction

BASE = "/api/provenance/predictions"
STEP = "test.outcomes"


class PredictionAddInput(BaseModel):
    statement: str = Arg(help="The claim: what will be true of the world.")
    horizon: str = Opt(..., "--horizon", help="When the outcome will be known (free-form, e.g. '6 months', "
                                              "'by 2027-Q1').")
    observe: str | None = Opt(None, "--observe", help="The model output the claim concerns: a factor's label or ID.")
    cell: str | None = Opt(None, "--cell", help="Which of the factor's results, when it has several.")
    metric: str | None = Opt(None, "--metric", help="What number of a time series: final (default), peak, at:T…")
    state: str | None = Opt(None, "--state", help="Which state's probability, when the output is a distribution.")
    value: float | None = Opt(None, "--value", help="The value claimed.")
    low: float | None = Opt(None, "--low", help="The lower end of the interval claimed.")
    high: float | None = Opt(None, "--high", help="The upper end of the interval claimed.")
    units: str | None = Opt(None, "--units", help="Units of the value or interval (with --observe, the output's).")
    probability: float | None = Opt(None, "--probability", help="How likely the statement is to come true, 0 to 1.")
    due: str | None = Opt(None, "--due", help="The date the outcome should be known by, YYYY-MM-DD.")
    model_type: str | None = Opt(None, "--model-type", "-m", help="The model type --observe names an output of.")


@operation("prediction.add", cli="prediction add", route=("POST", BASE), step=STEP, mutates=True,
           output=Prediction,
           examples=[{"statement": "Half the volunteers stay.", "horizon": "6 months", "probability": 0.6}])
def add(inp: PredictionAddInput, ctx: OpContext) -> Done[Prediction]:
    """Write a claim down before the outcome is known. Said in numbers (a value, an interval or a probability),
    it is scored when the outcome is recorded (`latris prediction resolve`)."""
    from latris.operations import outcomes

    named = ({"target": inp.observe, "cell": inp.cell, "metric": inp.metric, "state": inp.state}
             if inp.observe else None)
    entry, sha = outcomes.add_prediction(inp.statement, inp.horizon, observe=named, value=inp.value, low=inp.low,
                                         high=inp.high, units=inp.units, probability=inp.probability, due=inp.due,
                                         model_type=inp.model_type, root=ctx.root)
    return Done(entry, sha)


class PredictionView(Prediction):
    """A claim as a surface shows it: its record, when it was written, what it says in numbers (``claim``), what
    happened against it (``found``), whether it is overdue, how far off it was (``error``, ``brier``) and what the
    model said when it was written (``said_then``)."""

    written: str  # the date, YYYY-MM-DD
    claim: str
    found: str
    overdue: bool
    error: float | None
    brier: float | None
    said_then: str


class Register(BaseModel):
    """The register in a line (``summary``) and every claim with what it says and how it stands."""

    summary: str
    predictions: list[PredictionView]


@operation("prediction.list", cli="prediction list", route=("GET", BASE), step=STEP, output=Register,
           examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> Register:
    """Every claim: what it says, when it is due, and what happened."""
    from latris.operations import outcomes

    found = outcomes.scored(root=ctx.root)
    views = [PredictionView.model_validate(outcomes.describe(s)) for s in found]
    return Register(summary=outcomes.summary(found), predictions=views)


class PredictionResolveInput(BaseModel):
    prediction: str = Arg(help="The claim's ID, or the start of it.", metavar="ID")
    observed: float | None = Opt(None, "--observed", help="What the claimed quantity turned out to be. Against a "
                                                          "claimed interval, this decides the outcome.")
    confirmed: bool = Opt(False, "--confirmed", help="The claim held (a probability claim: it came true).")
    refuted: bool = Opt(False, "--refuted", help="The claim did not hold.")
    superseded: bool = Opt(False, "--superseded", help="The claim no longer applies (say why in --notes).")
    notes: str | None = Opt(None, "--notes", help="Where the outcome comes from, or why the claim was superseded.")
    again: bool = Opt(False, "--again", help="Replace an outcome already recorded.")


@operation("prediction.resolve", cli="prediction resolve", route=("POST", f"{BASE}/{{prediction}}/resolve"),
           step=STEP, mutates=True, output=PredictionView,
           examples=lambda: [{"prediction": example_id("prediction"), "confirmed": True, "notes": "Exit survey."}])
def resolve(inp: PredictionResolveInput, ctx: OpContext) -> Done[PredictionView]:
    """Record what happened to a claim. Gives the claim as `prediction list` shows it."""
    from latris.operations import outcomes

    said = [n for n, on in (("confirmed", inp.confirmed), ("refuted", inp.refuted), ("superseded", inp.superseded))
            if on]
    if len(said) > 1:
        raise ValueError("an outcome is one of --confirmed, --refuted and --superseded")
    entry, sha = outcomes.resolve_prediction(inp.prediction, resolution=said[0] if said else None,
                                             observed=inp.observed, notes=inp.notes, again=inp.again, root=ctx.root)
    found = next(s for s in outcomes.scored(root=ctx.root) if s.prediction.id == entry.id)
    return Done(PredictionView.model_validate(outcomes.describe(found)), sha)
