"""Running a model on inputs a caller gives (``latris predict``, ``POST /api/predict``). Nothing is recorded."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, field_validator
from pydantic.json_schema import SkipJsonSchema

from latris.operations.spec import OpContext, Opt, operation
from latris.operations.specs._formalism import AsGiven
from latris.operations.specs.contract import RunProvenance


class PredictInput(BaseModel):
    inputs: dict[str, Any] = Opt({}, "--set", "-s", help="An input: 'name=value', 'name=250 cm' or 'name=state' "
                                                         "(repeatable). Over the API: {name: value}.")
    model_type: str | None = Opt(None, "--model-type", "-m",
                                 help="Which model, when the project has contracts for several.")
    ref: str | None = Opt(None, "--ref", help="Run a pinned version: a commit, a milestone's name or a version's "
                                              "name (default: the project as it is now).")
    version: str | None = Opt(None, "--version", help="Pin exactly: the version's name (its latest save, or with "
                                                      "--milestone a milestone on it).")
    milestone: str | None = Opt(None, "--milestone", help="Pin exactly: the milestone's name (with --version, the "
                                                          "one on that version).")
    require: Literal["checked", "signed-off"] | None = Opt(None, "--require", help="Refuse a version that isn't "
                                                                                 "at least: checked | signed-off.")

    @field_validator("inputs", mode="before")
    @classmethod
    def _assignments(cls, value: Any) -> Any:
        """The CLI's ``name=value`` texts as {name: value}."""
        if isinstance(value, list):
            from latris.operations.predict import parse_assignment

            return dict(parse_assignment(str(v)) for v in value)
        return value


class PredictedSeries(BaseModel):
    """A run over time: the times, the values at them, and the clock's units."""

    times: list[float]
    values: list[float]
    time_units: str | None


class PredictedOutput(AsGiven):
    """An output, in the contract's units, under the field of its kind: ``value``, ``series``, ``distribution``
    (each state's probability) or ``choice``."""

    # Only the field of the output's kind is there: the others are left out, never null.
    value: float | SkipJsonSchema[None] = None
    series: PredictedSeries | SkipJsonSchema[None] = None
    distribution: dict[str, float] | SkipJsonSchema[None] = None
    choice: str | SkipJsonSchema[None] = None
    units: str | None
    label: str | None


class UsedInput(BaseModel):
    """The value an input ran with (in the contract's units, or the state), and where it came from."""

    value: float | str | None
    units: str | None
    source: Literal["given", "default", "model"]


class FailedTest(BaseModel):
    """A failing test nobody has accepted, of an output the call returns."""

    id: str
    statement: str
    found: str


class PredictTesting(BaseModel):
    """The state of the model's tests for this call: the line and counts, the failed tests of what it returns,
    and the inputs outside the range the tests exercised (``warnings``)."""

    summary: str
    counts: dict[str, int]
    failed: list[FailedTest]
    warnings: list[str]


class Predicted(BaseModel):
    """A run of the model: each output, the inputs it used, warnings (an extrapolation, an older latris,
    unsaved changes), the state of its tests, and exactly which version produced it."""

    outputs: dict[str, PredictedOutput]
    inputs: dict[str, UsedInput]
    warnings: list[str]
    testing: PredictTesting
    provenance: RunProvenance


@operation("predict", cli="predict", route=("POST", "/api/predict"), step="use.prediction",
           output=Predicted, examples=[{}, {"inputs": {"drain_rate": "0.2"}}])
def predict(inp: PredictInput, ctx: OpContext) -> dict[str, Any]:
    """Run the model on inputs you give and print its outputs. Nothing is recorded.

    Inputs are the names in the model's contract (`latris contract show`); one you leave out takes its
    default. The result says which commit produced it and which latris it was written with, and warns when an
    input is outside its valid range. Pin a version exactly with --version and --milestone, or loosely with
    --ref. With --json the whole result is one JSON object, for a pipeline; --inputs reads the inputs from a
    JSON file (or - for stdin).
    """
    from latris.operations import predict as ops

    return ops.predict(inp.inputs, model_type=inp.model_type, ref=inp.ref, version=inp.version,
                       milestone=inp.milestone, require=inp.require, root=ctx.root)
