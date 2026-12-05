"""Running a model on inputs a caller gives (``latris predict``, ``POST /api/predict``). Nothing is recorded."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, field_validator

from latris.operations.spec import OpContext, Opt, operation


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


@operation("predict", cli="predict", route=("POST", "/api/predict"), step="use.prediction",
           output=dict[str, Any], examples=[{}, {"inputs": {"drain_rate": "0.2"}}])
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
