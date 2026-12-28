"""Bindings: which data measures which factor (``latris data bind``, ``latris data binding …``,
``/api/data/bindings``). Part of the ``data`` group: ``specs/data/__init__.py`` imports this module.

A binding is a target like any other: accepting it is a sign-off about it (``latris signoff add --role … --target
<id>``), and ``latris provenance <id>`` reads back what is recorded about it.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema.bindings import Binding
from latris.schema.maturity import Maturity

BINDINGS = "/api/data/bindings"
STEP = "data"
# The parity fixture's binding (of Burnout, to the fixture recipe's `capped` output), which the examples
# read and remove; and what the bind example binds.
EXAMPLE_BINDING = "binding_00000000000000000000000001"
EXAMPLE_OUTPUT = "tidy/sorted"
EXAMPLE_COLUMN = "hours"


class BindingUsed(BaseModel):
    """A binding an analysis read a factor's column from, in its answer and its record."""

    id: str  # the binding
    factor_id: str
    factor: str  # the factor's label
    column: str
    units: str  # the column's units as the binding gives them; empty when it gives none


class BindingView(Binding):
    """A binding as a reader is given it: with its factor's name and the data's, the sentence that states
    it, where it stands on the ladder, whether it is accepted and whether the data still has its column."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    factor: str | None = None  # the factor's label; none when the factor has since been removed
    dataset: str | None = None  # the dataset's name, or <recipe>/<output>; none when it is gone
    statement: str
    rung: Maturity
    accepted: bool = False  # a sign-off about it stands: nothing it covers has changed since
    column_present: bool | None = None  # whether the data has the column now; none when that can't be said


class BoundView(BindingView):
    """What ``data bind`` answers: the binding, and whether the factor had it already and this changed it."""

    changed: bool = False  # the factor was bound already: this is that binding, with what it reads changed


class BindInput(BaseModel):
    factor: str = Arg(help="The factor the data measures: its label or ID.")
    dataset: str = Arg(help="What measures it: a recipe's output as <recipe>/<output>, or a registered dataset "
                            "by its name or ID.")
    column: str = Opt(..., "--column", "-c", help="The column that holds the factor's values.")
    units: str | None = Opt(None, "--units", "-u", help="The column's units, e.g. 'kt' or '1/year'. They must "
                                                         "convert to the factor's own where the model gives it units.")
    attribute: str | None = Opt(None, "--attribute", help="Which of the factor's values the column measures, where "
                                                         "it holds several, named as its model type names it "
                                                         "(e.g. sd:constant). Left out: the factor itself.")


@operation("data.bind", cli="data bind", route=("POST", BINDINGS), step=STEP, mutates=True, output=BoundView,
           examples=[{"factor": "Workload", "dataset": EXAMPLE_OUTPUT, "column": EXAMPLE_COLUMN,
                      "units": "hours"}])
def bind(inp: BindInput, ctx: OpContext) -> Done[BoundView]:
    """Say which data measures a factor: a column of a recipe's output, or of a dataset.

    Effect estimation, SD calibration, BN learning and the tests against data then read that column for the
    factor when no column is named, and say in their record that they did. A factor has one binding: binding
    a bound factor changes its binding, which keeps its ID and what was recorded about it, and is no longer
    checked or accepted (the answer says `changed`). Accept the output for the factor with a
    sign-off about the binding (`latris signoff add … --role … --target <id>`): it lapses when the binding, the step
    that makes the output, or anything upstream of that step changes.
    """
    from latris.operations import bindings
    from latris.repo.project import require_project

    had = {b.id for b in bindings.load(require_project(ctx.root))}
    made, sha = bindings.bind(inp.factor, inp.dataset, inp.column, units=inp.units, attribute=inp.attribute,
                              root=ctx.root)
    described = bindings.get_binding(made.id, root=ctx.root)
    return Done(BoundView.model_validate({**described, "changed": made.id in had}), sha)


@operation("data.binding.list", cli="data binding list", route=("GET", BINDINGS), step=STEP,
           output=list[BindingView], examples=[{}])
def binding_list(inp: NoInput, ctx: OpContext) -> list[BindingView]:
    """Every binding of the project: the factor, the data and column that measure it, and whether it is
    accepted."""
    from latris.operations import bindings

    return [BindingView.model_validate(b) for b in bindings.list_bindings(root=ctx.root)]


class BindingInput(BaseModel):
    binding: str = Arg(help="The binding's ID or the start of it, or the factor it binds.")


@operation("data.binding.remove", cli="data binding remove", route=("DELETE", f"{BINDINGS}/{{binding}}"),
           step=STEP, mutates=True, output=Binding, examples=[{"binding": EXAMPLE_BINDING}])
def binding_remove(inp: BindingInput, ctx: OpContext) -> Done[Binding]:
    """Remove a binding. The sources cited for it go with it; the assumptions, decisions, questions,
    challenges and sign-offs about it stay on record, as about something since removed."""
    from latris.operations import bindings

    removed, sha = bindings.remove_binding(inp.binding, root=ctx.root)
    return Done(removed, sha)
