"""Equation models: quantities joined by sourced formulas, with units and no clock — inputs, parameters,
formulas, roles, scenarios and evaluation (``latris eq …``, ``/api/eq``)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._formalism import AnalysePayload
from latris.schema.attributes import Distribution
from latris.schema.common import ProvenanceOrigin
from latris.schema.equation_model import EquationFormulaEntry, EquationScenario, EquationValueEntry

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, data-derived, literature, ai-proposed, …)."
DEFS = "formalise.definitions"
VALUES = "formalise.values"
SCENARIOS = "formalise.scenarios"
_MIN_HELP = "Bottom of the range the value is valid over (usually what its source covered)."
_MAX_HELP = "Top of the valid range."
Role = Literal["input", "parameter", "computed", "output"]


def _labelled(cls: type, entry: Any, ctx: OpContext, **extra: Any) -> Any:
    """``entry`` as ``cls``: the same fields, with what a reader calls its target (``label``)."""
    from latris.operations.targets import name_of

    return cls(**entry.model_dump(), label=name_of(entry.target_id, ctx.root), **extra)


class EqValue(EquationValueEntry):
    label: str  # the quantity, as a reader names it


class EqProvenance(BaseModel):
    source_id: str | None = Opt(None, "--source", help="Source ID it comes from.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked it against its source.")
    notes: str | None = Opt(None, "--notes")


class EqValueInput(EqProvenance):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    value: float = Arg(help="Its value.")
    units: str = Arg(help="Units, e.g. m, m/s, kg/m**3, s/m**(1/3), 1/year, dimensionless.")
    valid_min: float | None = Opt(None, "--min", help=_MIN_HELP)
    valid_max: float | None = Opt(None, "--max", help=_MAX_HELP)


def _set_value(role: str, inp: EqValueInput, ctx: OpContext) -> Done[EqValue]:
    from latris.operations import equation_model as eq

    entry, sha = eq.set_value(inp.target, inp.value, inp.units, role=role, valid_min=inp.valid_min,
                              valid_max=inp.valid_max, notes=inp.notes, origin=inp.origin, source_id=inp.source_id,
                              checked=inp.checked, root=ctx.root)
    return Done(_labelled(EqValue, entry, ctx), sha)


@operation("eq.input", cli="eq input", route=("POST", "/api/eq/input"), step=VALUES, mutates=True,
           output=EqValue, examples=[{"target": "Depth", "value": 1.2, "units": "m", "valid_max": 3}])
def input_(inp: EqValueInput, ctx: OpContext) -> Done[EqValue]:
    """Make a factor an input (something the model is given) and set its reference value."""
    return _set_value("input", inp, ctx)


@operation("eq.parameter", cli="eq parameter", route=("POST", "/api/eq/parameter"), step=VALUES, mutates=True,
           output=EqValue, examples=[{"target": "Width", "value": 8, "units": "m"}])
def parameter(inp: EqValueInput, ctx: OpContext) -> Done[EqValue]:
    """Make a factor a parameter (a coefficient of the method) and set its value."""
    return _set_value("parameter", inp, ctx)


class EqFormulaInput(EqProvenance):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    expression: str = Arg(help="The formula, e.g. \"velocity * width * depth\".")
    units: str = Arg(help="The units the formula gives, e.g. m**3/s.")
    role: Literal["computed", "output"] | None = Opt(None, "--role", help="computed | output (default: a computed "
                                                                          "quantity or output keeps its role, "
                                                                          "anything else becomes computed).")
    output: bool = Opt(False, "--output", help="This quantity is a result of the model (--role output).")
    link: bool = Opt(True, "--link/--no-link", help="Add the links the formula reads to the model map.")


class EqFormula(EquationFormulaEntry):
    reads: dict[str, str]  # each name the formula reads → the quantity's label
    label: str


@operation("eq.formula", cli="eq formula", route=("POST", "/api/eq/formula"), step=VALUES, mutates=True,
           output=EqFormula, examples=[{"target": "Area", "expression": "width * depth", "units": "m**2"}])
def formula(inp: EqFormulaInput, ctx: OpContext) -> Done[EqFormula]:
    """Make a factor a computed quantity (or, with --output, a result) and set its formula.

    Other quantities are named by slugified label (Hydraulic radius → hydraulic_radius) and must be in the
    model already, so work from the inputs up. Arithmetic, ** and MIN, MAX, ABS, IF_THEN_ELSE, EXP, LN, LOG10,
    SQRT, SIN, COS, TAN, MODULO. The units are checked when the model is: a formula that adds metres to
    seconds is refused.
    """
    from latris.operations import equation_model as eq
    from latris.operations import nodes

    role = "output" if inp.output else inp.role
    if role is None:  # a computed quantity or an output keeps its role; anything else becomes computed
        current = eq.get_roles(root=ctx.root).get(nodes.get_node(inp.target, root=ctx.root).id)
        role = None if current in ("computed", "output") else "computed"
    entry, sha = eq.set_formula(inp.target, inp.expression, inp.units, role=role,
                                notes=inp.notes, origin=inp.origin, source_id=inp.source_id, checked=inp.checked,
                                link=inp.link, root=ctx.root)
    return Done(_labelled(EqFormula, entry, ctx, reads=eq.formula_reads(entry.expression, root=ctx.root)), sha)


class EqRoleInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")
    role: Role = Arg(help="input | parameter | computed | output")


class EqRole(BaseModel):
    target_id: str
    label: str
    role: Role


@operation("eq.role", cli="eq role", route=("POST", "/api/eq/role"), step=DEFS, mutates=True, output=EqRole,
           examples=[{"target": "Area", "role": "output"}])
def role(inp: EqRoleInput, ctx: OpContext) -> Done[EqRole]:
    """Change a quantity's role (e.g. make a computed quantity an output)."""
    from latris.operations import equation_model as eq
    from latris.operations.targets import name_of

    target_id, sha = eq.set_role(inp.target, inp.role, root=ctx.root)
    return Done(EqRole(target_id=target_id, label=name_of(target_id, ctx.root), role=inp.role), sha)


class EqTargetInput(BaseModel):
    target: str = Arg(help="Node ID, ID prefix, or label.")


class EqRemovedQuantity(BaseModel):
    target_id: str
    label: str
    rows_removed: int


@operation("eq.remove", cli="eq remove", route=("POST", "/api/eq/remove"), step=DEFS, mutates=True,
           output=EqRemovedQuantity, examples=[{"target": "Area"}])
def remove(inp: EqTargetInput, ctx: OpContext) -> Done[EqRemovedQuantity]:
    """Take a factor out of the equation model (its role, value or formula and range); the factor itself stays."""
    from latris.operations import equation_model as eq
    from latris.operations.targets import name_of

    target_id, removed, sha = eq.remove(inp.target, root=ctx.root)
    return Done(EqRemovedQuantity(target_id=target_id, label=name_of(target_id, ctx.root), rows_removed=removed), sha)


class EqUncertainty(BaseModel):
    """The range on a value: its distribution, the distribution's parameters, and why."""

    distribution: Distribution
    params: dict[str, float]
    rationale: str


class EqQuantityRow(BaseModel):
    """A quantity: its role, value (computed, once the model is complete) or formula, units (and as a reader
    sees them), what its formula reads, its valid range, its provenance and its range."""

    id: str
    quantity: str
    name: str  # what formulas call it
    role: Role
    value: float | None
    units: str | None
    units_display: str
    formula: str | None
    reads: list[str]
    valid_min: float | None
    valid_max: float | None
    notes: str | None
    source: str | None
    origin: ProvenanceOrigin | None
    checked: bool | None
    uncertainty: EqUncertainty | None


class EqChange(BaseModel):
    """A value a scenario gives a quantity, in its units."""

    quantity: str
    value: float
    units: str
    units_display: str


class EqScenarioRow(BaseModel):
    """A saved scenario and the values it changes."""

    name: str
    description: str
    rationale: str
    source: str | None
    changes: list[EqChange]


class EqProblem(BaseModel):
    """A problem with the model: what it is about (ID and label), its kind and what is wrong."""

    id: str | None
    label: str
    kind: str
    message: str


class EqModel(BaseModel):
    """The equation model as a surface shows it: every quantity, the saved scenarios and the problems."""

    quantities: list[EqQuantityRow]
    scenarios: list[EqScenarioRow]
    problems: list[EqProblem]


@operation("eq.show", cli="eq show", route=("GET", "/api/eq/model"), step="formalise", output=EqModel,
           examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> dict[str, Any]:
    """Every quantity: its role, value or formula, units, valid range and source (with the scenarios and the
    problems)."""
    from latris.operations import equation_model as eq

    return eq.snapshot(root=ctx.root)


class EqScenarioInput(BaseModel):
    name: str = Arg(help="The scenario's name, e.g. 'Design flood'.")
    set: list[str] = Opt(..., "--set", "-s", help="'Quantity=value [units]' (repeatable).", min_length=1)
    description: str = Opt("", "--description", "-d", help="What the scenario represents.")
    rationale: str = Opt("", "--rationale", help="Why these values.")
    source_id: str | None = Opt(None, "--source", help="Source ID the values come from.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    checked: bool = Opt(False, "--checked", "--verified", help="A person has checked it.")


@operation("eq.scenario", cli="eq scenario", route=("POST", "/api/eq/scenario"), step=SCENARIOS, mutates=True,
           output=EquationScenario, examples=[{"name": "Deep", "set": ["Depth=2.5 m"]}])
def scenario(inp: EqScenarioInput, ctx: OpContext) -> Done[EquationScenario]:
    """Save a named set of input values to evaluate. `eq remove-scenario` deletes one."""
    from latris.operations import equation_model as eq

    saved, sha = eq.set_scenario(inp.name, inp.set, description=inp.description, rationale=inp.rationale,
                                 source_id=inp.source_id, origin=inp.origin, checked=inp.checked, root=ctx.root)
    return Done(saved, sha)


class EqNameInput(BaseModel):
    name: str = Arg(help="The scenario's name.")


class EqRemovedScenario(BaseModel):
    removed: str


@operation("eq.remove-scenario", cli="eq remove-scenario", route=("DELETE", "/api/eq/scenario/{name}"),
           step=SCENARIOS, mutates=True, output=EqRemovedScenario, examples=[{"name": "Shallow"}])
def remove_scenario(inp: EqNameInput, ctx: OpContext) -> Done[EqRemovedScenario]:
    """Delete a saved scenario."""
    from latris.operations import equation_model as eq

    return Done(EqRemovedScenario(removed=inp.name), eq.remove_scenario(inp.name, root=ctx.root))


@operation("eq.scenarios", cli="eq scenarios", route=("GET", "/api/eq/scenarios"), step=SCENARIOS,
           output=list[EqScenarioRow], examples=[{}])
def scenarios(inp: NoInput, ctx: OpContext) -> list[dict[str, Any]]:
    """The saved scenarios and what each changes."""
    from latris.operations import equation_model as eq

    return eq.snapshot(root=ctx.root)["scenarios"]


class EqEvaluateInput(BaseModel):
    scenarios: list[str] | None = Opt(None, "--scenario", help="A saved scenario to include (repeatable; "
                                                                "default: all of them).")
    set: list[str] = Opt([], "--set", "-s", help="Unsaved values to try: 'Quantity=value [units]'.")
    record: bool = Opt(True, "--record/--no-record", help="Record the result for reports.")


class EqEvaluatedQuantity(BaseModel):
    """A quantity as the evaluation lists it: its role, units, formula and what it reads, valid range and
    provenance (``weak``: unverified)."""

    quantity: str
    name: str
    role: Role
    units: str
    formula: str | None
    reads: list[str]
    valid_min: float | None
    valid_max: float | None
    notes: str | None
    source: str | None
    origin: ProvenanceOrigin
    weak: bool


class EqArmChange(BaseModel):
    """A value an arm changes, in the quantity's units, and the model's own value it replaces."""

    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True)

    quantity: str
    value: float
    units: str
    from_: float = Field(alias="from")


class EqOutside(BaseModel):
    """An input or parameter whose value is outside its stated valid range."""

    quantity: str
    value: float
    units: str
    valid_min: float | None
    valid_max: float | None


class EqArm(BaseModel):
    """One way of evaluating the model (the reference values, a scenario, or the values tried): what it
    changes, every quantity's value, and the values outside their valid range."""

    name: str
    description: str
    changes: list[EqArmChange]
    values: dict[str, float]
    outside: list[EqOutside]


class EqEvaluation(AnalysePayload):
    """An equation model worked out: every quantity at the reference values and under each scenario (``arms``),
    each quantity's units, and the quantities unverified or unsourced. Everything after ``outputs`` is absent
    while there are problems."""

    outputs: list[str]
    quantities: list[EqEvaluatedQuantity] | None = None
    arms: list[EqArm] | None = None
    scenarios: list[str] | None = None
    set: list[str] | None = None
    units: dict[str, str] | None = None
    unverified: list[str] | None = None
    unsourced: list[str] | None = None


@operation("eq.evaluate", cli="eq evaluate", route=("POST", "/api/eq/evaluate"), step="analyse.base_case",
           mutates=True, output=EqEvaluation,
           examples=[{"record": False}, {"set": ["Depth=2 m"], "record": False}])
def evaluate(inp: EqEvaluateInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Work the model out: every quantity at the reference values and under each scenario."""
    from latris.operations import equation_model as eq

    payload = eq.evaluate(scenarios=inp.scenarios or None, set=inp.set or None, root=ctx.root)
    sha = None
    if inp.record and not payload["problems"]:
        sha, payload["run_id"] = eq.record(payload, root=ctx.root)
    return Done(payload, sha)
