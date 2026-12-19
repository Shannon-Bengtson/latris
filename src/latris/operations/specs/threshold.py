"""Decision thresholds: the numbers a decision turns on (``latris threshold …``, ``/api/thresholds``).

A threshold is a target like any other: its source, the assumptions behind it and the decision that set it
are added with the ordinary commands (``latris evidence add <id> value <key>``, ``latris assumption add
--target <id>``, ``latris decision add --target <id>``), and ``latris provenance <id>`` reads them back.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema.maturity import Maturity
from latris.schema.thresholds import DecisionThreshold, ThresholdDirection

BASE = "/api/thresholds"
STEP = "frame.question"
# The parity fixture's thresholds: one the examples read, one they remove.
EXAMPLE_THRESHOLD = "threshold_00000000000000000000000001"
EXAMPLE_REMOVED = "threshold_00000000000000000000000002"


class ThresholdView(DecisionThreshold):
    """A threshold as a reader is given it: with its factor's name, the sentence that states it, where it
    stands on the ladder, and how much is recorded about it."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    factor: str | None = None  # the factor's label; none when the factor has since been removed
    statement: str
    rung: Maturity
    evidence: int = 0  # citations about it
    assumptions: int = 0  # standing assumptions about it
    decisions: int = 0  # standing decisions about it
    supported: bool = False  # something on record says where the number comes from


@operation("threshold.list", cli="threshold list", route=("GET", BASE), step=STEP, output=list[ThresholdView],
           examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[ThresholdView]:
    """Every decision threshold of the project: the number, the factor it is about, and whether anything
    on record says where it comes from."""
    from latris.operations import thresholds

    return [ThresholdView.model_validate(t) for t in thresholds.list_thresholds(root=ctx.root)]


class ThresholdShowInput(BaseModel):
    threshold: str = Arg(help="The threshold's ID, or the start of it.")


@operation("threshold.show", cli="threshold show", route=("GET", f"{BASE}/{{threshold}}"), step=STEP,
           output=ThresholdView, examples=[{"threshold": EXAMPLE_THRESHOLD}])
def show(inp: ThresholdShowInput, ctx: OpContext) -> ThresholdView:
    """One decision threshold. What is recorded about it: `latris provenance <id>`."""
    from latris.operations import thresholds

    return ThresholdView.model_validate(thresholds.get_threshold(inp.threshold, root=ctx.root))


class ThresholdAddInput(BaseModel):
    factor: str = Arg(help="The factor the threshold is about: its label or ID.")
    direction: ThresholdDirection = Arg(help="Which side of the value is meant: above or below.")
    value: float = Arg(help="The number (put `--` before a negative one).")
    units: str | None = Opt(None, "--units", "-u", help="Its units, e.g. 'kt' or '1/year'. They must convert to "
                                                         "the factor's own where the model gives it units.")
    time: float | None = Opt(None, "--time", "-t", help="When the value is read, on the model's clock (e.g. 10 "
                                                         "for year 10).")
    description: str | None = Opt(None, "--description", "-d", help="What the threshold is, in the person's words.")


@operation("threshold.add", cli="threshold add", route=("POST", BASE), step=STEP, mutates=True,
           output=ThresholdView,
           examples=[{"factor": "Burnout", "direction": "below", "value": 4, "description": "The board's line."},
                     {"factor": "Workload", "direction": "above", "value": 50.5, "time": 10}])
def add(inp: ThresholdAddInput, ctx: OpContext) -> Done[ThresholdView]:
    """Record a number the decision turns on: a factor, above or below, a value.

    Say where the number comes from with the ordinary commands, naming the threshold by its ID: a source
    (`latris evidence add <id> value <key>`), an assumption (`latris assumption add … --target <id>`) or a
    decision (`latris decision add … --target <id>`). A threshold with none of these is accepted, and the
    report says no source or reasoning is recorded for it.
    """
    from latris.operations import thresholds

    made, sha = thresholds.add_threshold(inp.factor, inp.direction, inp.value, units=inp.units, time=inp.time,
                                         description=inp.description, root=ctx.root)
    return Done(ThresholdView.model_validate(thresholds.get_threshold(made.id, root=ctx.root)), sha)


class ThresholdRemoveInput(BaseModel):
    threshold: str = Arg(help="The threshold's ID, or the start of it.")


@operation("threshold.remove", cli="threshold remove", route=("POST", f"{BASE}/{{threshold}}/remove"), step=STEP,
           mutates=True, output=DecisionThreshold, examples=[{"threshold": EXAMPLE_REMOVED}])
def remove(inp: ThresholdRemoveInput, ctx: OpContext) -> Done[DecisionThreshold]:
    """Remove a decision threshold. The sources cited for it go with it; the assumptions, decisions,
    questions and challenges about it stay on record, as about something since removed."""
    from latris.operations import thresholds

    removed, sha = thresholds.remove_threshold(inp.threshold, root=ctx.root)
    return Done(removed, sha)
