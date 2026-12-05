"""The AI completeness gate: what the modelling question needs that the model leaves out, and what a person
decided about each (``latris completeness …``, ``/api/completeness``)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.schema import CompletenessReport, MissingVariable

STEP = "ai"
TYPE_HELP = "Model type (default: the project's first)."
EXAMPLE_MISSING = "missing-var_00000000000000000000000001"  # the parity fixture's open record


def example_type() -> str:
    """The model type the examples use (the parity fixture keeps its record under it): the first stable one,
    from the registry, as no type is named in shared code."""
    from latris.schema.model_types import list_model_types

    return next(t.id for t in list_model_types() if t.availability == "stable")


def _examples(*given: dict[str, Any]) -> Any:
    return lambda: [{"model_type": example_type(), **g} for g in given]


class CompletenessCheckInput(BaseModel):
    model_type: str | None = Arg(None, help=TYPE_HELP)
    claims: list[str] = Opt([], "--claim", help="A claim the gate should treat as required-for context. Repeat.")


@operation("completeness.check", cli="completeness check", route=("POST", "/api/completeness/{model_type}/check"),
           step=STEP, mutates=True, output=CompletenessReport, examples=_examples({}))
def check(inp: CompletenessCheckInput, ctx: OpContext) -> Done[CompletenessReport]:
    """Run the AI completeness gate for a model type."""
    from latris.operations import completeness
    from latris.operations.project import active_model_type

    report, sha = completeness.run_completeness_gate(active_model_type(inp.model_type, root=ctx.root),
                                                     claims=inp.claims, root=ctx.root)
    return Done(report, sha or None)


class CompletenessListInput(BaseModel):
    model_type: str | None = Arg(None, help=TYPE_HELP)
    disposition: Literal["open", "added_to_model", "excluded", "dismissed"] | None = Opt(
        None, "--disposition", help="Only the records with this disposition.")


@operation("completeness.list", cli="completeness list", route=("GET", "/api/completeness/{model_type}"),
           step=STEP, output=CompletenessReport,
           examples=_examples({}, {"disposition": "open"}))
def list_(inp: CompletenessListInput, ctx: OpContext) -> CompletenessReport:
    """The missing-variable records for a model type (the gate's report), optionally of one disposition."""
    from latris.operations import completeness
    from latris.operations.project import active_model_type

    report = completeness.load_report(active_model_type(inp.model_type, root=ctx.root), root=ctx.root)
    if inp.disposition:
        report.entries = [mv for mv in report.entries if mv.disposition == inp.disposition]
    return report


class CompletenessRecordRef(BaseModel):
    model_type: str = Arg(help="Model type.")
    missing_var_id: str = Arg(help="The missing-variable record's ID.")


class CompletenessOverrideInput(CompletenessRecordRef):
    rationale: str = Opt(..., "--rationale", help="Why this variable is left out.")


@operation("completeness.override", cli="completeness override",
           route=("POST", "/api/completeness/{model_type}/{missing_var_id}/override"), step=STEP, mutates=True,
           output=MissingVariable,
           examples=_examples({"missing_var_id": EXAMPLE_MISSING, "rationale": "Out of scope."}))
def override(inp: CompletenessOverrideInput, ctx: OpContext) -> Done[MissingVariable]:
    """Leave the variable out on purpose: records an exclusion, linked from the record."""
    from latris.operations import completeness

    mv, sha = completeness.override_missing_variable(inp.model_type, inp.missing_var_id, inp.rationale,
                                                     root=ctx.root)
    return Done(mv, sha)


@operation("completeness.dismiss", cli="completeness dismiss",
           route=("POST", "/api/completeness/{model_type}/{missing_var_id}/dismiss"), step=STEP, mutates=True,
           output=MissingVariable, examples=_examples({"missing_var_id": EXAMPLE_MISSING}))
def dismiss(inp: CompletenessRecordRef, ctx: OpContext) -> Done[MissingVariable]:
    """Dismiss a missing-variable record without recording an exclusion."""
    from latris.operations import completeness

    mv, sha = completeness.dismiss_missing_variable(inp.model_type, inp.missing_var_id, root=ctx.root)
    return Done(mv, sha)


class CompletenessMarkAddedInput(CompletenessRecordRef):
    entity_id: str = Opt(..., "--entity-id", help="The factor that fills the gap.")


@operation("completeness.mark-added", cli="completeness mark-added",
           route=("POST", "/api/completeness/{model_type}/{missing_var_id}/mark-added"), step=STEP, mutates=True,
           output=MissingVariable,
           examples=_examples({"missing_var_id": EXAMPLE_MISSING, "entity_id": "Workload"}))
def mark_added(inp: CompletenessMarkAddedInput, ctx: OpContext) -> Done[MissingVariable]:
    """Mark a missing-variable record as added to the model, by the factor that fills it."""
    from latris.operations import completeness

    mv, sha = completeness.mark_added_to_model(inp.model_type, inp.missing_var_id, inp.entity_id, root=ctx.root)
    return Done(mv, sha)
