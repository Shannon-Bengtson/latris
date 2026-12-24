"""System dynamics: roles, equations, values, tables, the clock, scenarios and runs (``latris sd …``,
``/api/sd``)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

from latris.operations.sd_inference import SDSimulationResult
from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.specs._data_bindings import BindingUsed
from latris.operations.specs._formalism import AsGiven, DatasetUsed
from latris.schema.common import ProvenanceOrigin
from latris.schema.roles import RoleEntry
from latris.schema.sd import (
    SDConstantEntry,
    SDEquationEntry,
    SDScenario,
    SDStockEntry,
    SDStoredSettings,
    SDTableEntry,
    TablePoint,
)
from latris.schema.settings import SDSettings

ORIGIN_HELP = "Where the value comes from (human-direct, human-elicited, data-derived, literature, ai-proposed, …)."
Method = Literal["euler", "rk2", "rk4", "adaptive"]


def _labels(ctx: OpContext) -> dict[str, str]:
    from latris.operations import nodes

    return {e.id: e.label for e in nodes.list_nodes(root=ctx.root)}


def _pairs(value: Any, what: str) -> Any:
    """'Name=value' strings (the CLI's repeated option) as a dict; a dict passes through."""
    from latris.operations.spec import name_equals

    return name_equals(value, what)


# ── roles ──────────────────────────────────────────────────────────────────────────────────────────────


class RoleView(RoleEntry):
    label: str
    equation_name: str | None  # what equations call it ("Sediment P pool" → sediment_p_pool); a cloud has none


class Roles(BaseModel):
    roles: list[RoleView]
    count: int


@operation("sd.roles", cli="sd roles", route=("GET", "/api/sd/roles"), step="formalise.definitions",
           examples=[{}])
def roles(inp: NoInput, ctx: OpContext) -> Roles:
    """The factors' system dynamics roles, and the name each goes by in equations."""
    from latris.operations import sd
    from latris.operations._sd_eval import slugify

    labels = _labels(ctx)
    entries = sd.get_roles(root=ctx.root).entries
    rows = [RoleView(**e.model_dump(), label=labels.get(e.target_id, e.target_id),
                     equation_name=slugify(labels.get(e.target_id, "")) if e.value != "source_sink" else None)
            for e in entries]
    return Roles(roles=rows, count=len(rows))


class SetRoleInput(BaseModel):
    node: str = Arg(help="Node ID, ID prefix, or label.")
    role: Literal["stock", "flow", "auxiliary", "constant", "source_sink"] = Arg(
        help="stock | flow | auxiliary | constant | source_sink")


class SdRoleSet(BaseModel):
    target_id: str
    label: str
    role: str


@operation("sd.set-role", cli="sd set-role", route=("POST", "/api/sd/role"), step="formalise.definitions",
           mutates=True, output=SdRoleSet, examples=[{"node": "Workload", "role": "auxiliary"}])
def set_role(inp: SetRoleInput, ctx: OpContext) -> Done[SdRoleSet]:
    """Classify a node for System Dynamics.

    Stocks accumulate; flows fill or drain stocks (connect them with flow edges, stock → flow → stock);
    auxiliaries and constants feed equations; a source_sink is a cloud outside the model boundary.
    """
    from latris.operations import sd

    target_id, sha = sd.set_role(inp.node, inp.role, root=ctx.root)
    return Done(SdRoleSet(target_id=target_id, label=_labels(ctx).get(target_id, target_id), role=inp.role), sha)


class UnsetRoleInput(BaseModel):
    node: str = Arg(help="Node ID, ID prefix, or label.")


class RoleUnset(BaseModel):
    target_id: str
    label: str
    removed: int  # rows of its system dynamics values that went with the role


@operation("sd.unset-role", cli="sd unset-role", route=("DELETE", "/api/sd/role/{node}"),
           step="formalise.definitions", mutates=True, output=RoleUnset, examples=[{"node": "Drain rate"}])
def unset_role(inp: UnsetRoleInput, ctx: OpContext) -> Done[RoleUnset]:
    """Take a factor out of the simulation (its role and SD values go; it stays in the model map)."""
    from latris.operations import sd

    target_id, removed, sha = sd.unset_role(inp.node, root=ctx.root)
    return Done(RoleUnset(target_id=target_id, label=_labels(ctx).get(target_id, target_id), removed=removed), sha)


# ── values ─────────────────────────────────────────────────────────────────────────────────────────────


class EquationView(SDEquationEntry):
    label: str
    role: str | None
    reads: dict[str, str]  # the names it reads → the factors they are


class Equations(BaseModel):
    equations: list[EquationView]
    count: int


def _equation_view(e: SDEquationEntry, labels: dict[str, str], roles: dict[str, str], ctx: OpContext) -> EquationView:
    from latris.operations import sd

    return EquationView(**e.model_dump(), label=labels.get(e.target_id, e.target_id), role=roles.get(e.target_id),
                        reads=sd.equation_reads(e.expression, root=ctx.root))


def _role_map(ctx: OpContext) -> dict[str, str]:
    from latris.operations import sd
    from latris.operations.sd_inference import role_map

    return role_map(sd.get_roles(root=ctx.root))


@operation("sd.equations", cli="sd equations", route=("GET", "/api/sd/equations"), step="formalise.values",
           examples=[{}])
def equations(inp: NoInput, ctx: OpContext) -> Equations:
    """The flows' and auxiliaries' equations."""
    from latris.operations import sd

    labels, rmap = _labels(ctx), _role_map(ctx)
    rows = [_equation_view(e, labels, rmap, ctx) for e in sd.get_equations(root=ctx.root).entries]
    return Equations(equations=rows, count=len(rows))


class SetEquationInput(BaseModel):
    node: str = Arg(help="Flow or auxiliary: ID, ID prefix, or label.")
    expression: str = Arg(help="e.g. 'water * drain_rate' (names are slugified labels).")
    units: str = Opt(..., "--units", "-u", help="Result units, e.g. 'liter/year' or 'dimensionless'.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    source_id: str | None = Opt(None, "--source", help="Source ID.")


@operation("sd.set-equation", cli="sd set-equation", route=("POST", "/api/sd/equation"), step="formalise.values",
           mutates=True, output=EquationView,
           examples=[{"node": "Drain", "expression": "water * drain_rate * 2", "units": "liter/year"}])
def set_equation(inp: SetEquationInput, ctx: OpContext) -> Done[EquationView]:
    """Set a flow's or auxiliary's equation.

    Reference other variables by slugified label ("Drain Rate" → drain_rate) and TIME for the current time (PI
    for 3.14159…). Functions: MIN, MAX, ABS, IF_THEN_ELSE, STEP, RAMP, PULSE, TABLE, EXP, LN, SQRT, SIN, COS,
    MODULO, SMOOTH/SMOOTH3, DELAY1/DELAY3. Units are checked: a flow's units must be its stock's units per time
    unit.
    """
    from latris.operations import sd

    entry, sha = sd.set_equation(inp.node, inp.expression, inp.units, origin=inp.origin,  # type: ignore[arg-type]
                                 source_id=inp.source_id, root=ctx.root)
    return Done(_equation_view(entry, _labels(ctx), _role_map(ctx), ctx), sha)


class StockView(SDStockEntry):
    label: str


class Stocks(BaseModel):
    stocks: list[StockView]
    count: int


@operation("sd.stocks", cli="sd stocks", route=("GET", "/api/sd/stocks"), step="formalise.values", examples=[{}])
def stocks(inp: NoInput, ctx: OpContext) -> Stocks:
    """The stocks' initial values."""
    from latris.operations import sd

    labels = _labels(ctx)
    rows = [StockView(**e.model_dump(), label=labels.get(e.target_id, e.target_id))
            for e in sd.get_stocks(root=ctx.root).entries]
    return Stocks(stocks=rows, count=len(rows))


class SetInitialValueInput(BaseModel):
    node: str = Arg(help="Stock: ID, ID prefix, or label.")
    value: float = Arg(help="Value at the initial time.")
    units: str = Opt(..., "--units", "-u", help="Stock units, e.g. 'liter' or 'person'.")
    non_negative: bool = Opt(False, "--non-negative", help="Warn if a run drives this stock below zero.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    source_id: str | None = Opt(None, "--source", help="Source ID.")


@operation("sd.set-initial-value", cli="sd set-initial-value", route=("POST", "/api/sd/stocks"),
           step="formalise.values", mutates=True, output=StockView,
           examples=[{"node": "Water", "value": 50, "units": "liter", "non_negative": True}])
def set_initial_value(inp: SetInitialValueInput, ctx: OpContext) -> Done[StockView]:
    """Set a stock's initial value."""
    from latris.operations import sd

    entry, sha = sd.set_initial_value(inp.node, inp.value, inp.units, non_negative=inp.non_negative,
                                      origin=inp.origin, source_id=inp.source_id, root=ctx.root)  # type: ignore[arg-type]
    return Done(StockView(**entry.model_dump(), label=_labels(ctx).get(entry.target_id, entry.target_id)), sha)


class ConstantView(SDConstantEntry):
    label: str


class Constants(BaseModel):
    constants: list[ConstantView]
    count: int


@operation("sd.constants", cli="sd constants", route=("GET", "/api/sd/constants"), step="formalise.values",
           examples=[{}])
def constants(inp: NoInput, ctx: OpContext) -> Constants:
    """The constants' values."""
    from latris.operations import sd

    labels = _labels(ctx)
    rows = [ConstantView(**e.model_dump(), label=labels.get(e.target_id, e.target_id))
            for e in sd.get_constants(root=ctx.root).entries]
    return Constants(constants=rows, count=len(rows))


class SetConstantInput(BaseModel):
    node: str = Arg(help="Constant: ID, ID prefix, or label.")
    value: float = Arg(help="The constant's value.")
    units: str = Opt(..., "--units", "-u", help="Units, e.g. '1/year' or 'dimensionless'.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)
    source_id: str | None = Opt(None, "--source", help="Source ID.")


@operation("sd.set-constant", cli="sd set-constant", route=("POST", "/api/sd/constants"), step="formalise.values",
           mutates=True, output=ConstantView, examples=[{"node": "Drain rate", "value": 0.2, "units": "1/year"}])
def set_constant(inp: SetConstantInput, ctx: OpContext) -> Done[ConstantView]:
    """Set a constant's value."""
    from latris.operations import sd

    entry, sha = sd.set_constant(inp.node, inp.value, inp.units, origin=inp.origin,  # type: ignore[arg-type]
                                 source_id=inp.source_id, root=ctx.root)
    return Done(ConstantView(**entry.model_dump(), label=_labels(ctx).get(entry.target_id, entry.target_id)), sha)


class TableView(SDTableEntry):
    label: str


class Tables(BaseModel):
    tables: list[TableView]
    count: int


@operation("sd.tables", cli="sd tables", route=("GET", "/api/sd/tables"), step="formalise.values", examples=[{}])
def tables(inp: NoInput, ctx: OpContext) -> Tables:
    """The graphical functions (lookup tables) flows and auxiliaries call as TABLE(x)."""
    from latris.operations import sd

    labels = _labels(ctx)
    rows = [TableView(**e.model_dump(), label=labels.get(e.target_id, e.target_id))
            for e in sd.get_tables(root=ctx.root).entries]
    return Tables(tables=rows, count=len(rows))


class SetTableInput(BaseModel):
    node: str = Arg(help="Flow or auxiliary that calls TABLE(): ID, ID prefix, or label.")
    points: list[TablePoint] = Opt(..., "--point", "-p", help="A point as 'x:y' (repeatable, ≥2, x increasing).")
    x_units: str = Opt(..., "--x-units", help="Units of the TABLE() input.")
    y_units: str = Opt(..., "--y-units", help="Units of the TABLE() output.")
    extrapolate: Literal["clamp", "linear"] = Opt("clamp", "--extrapolate", help="Outside the points: clamp or linear.")
    origin: ProvenanceOrigin = Opt("human-elicited", "--origin", help=ORIGIN_HELP)
    source_id: str | None = Opt(None, "--source", help="Source ID.")

    @field_validator("points", mode="before")
    @classmethod
    def _xy(cls, value: Any) -> Any:
        """A point may come as 'x:y' (the CLI's --point)."""
        out = []
        for p in value or []:
            if isinstance(p, str):
                if ":" not in p:
                    raise ValueError(f"a point must be 'x:y', got {p!r}")
                x, y = p.split(":", 1)
                try:
                    p = {"x": float(x), "y": float(y)}
                except ValueError as exc:
                    raise ValueError(f"point {p!r} is not two numbers") from exc
            out.append(p)
        return out


@operation("sd.set-table", cli="sd set-table", route=("POST", "/api/sd/tables"), step="formalise.values",
           mutates=True, output=TableView, examples=[{
               "node": "Drain", "points": ["0:1", "1:0"], "x_units": "liter", "y_units": "liter/year"}])
def set_table(inp: SetTableInput, ctx: OpContext) -> Done[TableView]:
    """Set the piecewise-linear lookup a flow/auxiliary calls as TABLE(x).

    Example: `sd set-table "Effect of Crowding" -p 0:1 -p 0.5:0.8 -p 1:0 --x-units dimensionless
    --y-units dimensionless`
    """
    from latris.operations import sd

    entry, sha = sd.set_table(inp.node, [(p.x, p.y) for p in inp.points], inp.x_units, inp.y_units,
                              extrapolate=inp.extrapolate, origin=inp.origin,  # type: ignore[arg-type]
                              source_id=inp.source_id, root=ctx.root)
    return Done(TableView(**entry.model_dump(), label=_labels(ctx).get(entry.target_id, entry.target_id)), sha)


# ── the clock ──────────────────────────────────────────────────────────────────────────────────────────


class Clock(BaseModel):
    time_units: str
    initial_time: float
    final_time: float
    dt: float
    saveper: float | None
    integration_method: str


class SdSettings(BaseModel):
    stored: SDStoredSettings  # what the model holds
    effective: Clock  # what a run uses: the stored settings, then the defaults for anything unset


def _settings(stored: SDStoredSettings) -> SdSettings:
    from latris.operations import sd

    eff = sd.build_settings(base=stored)
    return SdSettings(stored=stored, effective=Clock(**eff.model_dump(
        include={"time_units", "initial_time", "final_time", "dt", "saveper", "integration_method"})))


@operation("sd.settings", cli="sd settings", route=("GET", "/api/sd/settings"), step="formalise.definitions",
           examples=[{}])
def settings(inp: NoInput, ctx: OpContext) -> SdSettings:
    """The model's stored clock and run settings, and the defaults used for anything unset."""
    from latris.operations import sd

    return _settings(sd.get_settings(root=ctx.root))


class SetSettingsInput(BaseModel):
    time_units: str | None = Opt(None, "--time-units", help="The clock: month, year, week, day, ...")
    initial_time: float | None = Opt(None, "--initial-time", help="Start time.")
    final_time: float | None = Opt(None, "--final-time", help="End time, in the clock's units.")
    dt: float | None = Opt(None, "--dt", help="Time step.")
    saveper: float | None = Opt(None, "--saveper", help="Reporting interval.")
    method: Method | None = Opt(None, "--method", help="euler | rk2 | rk4 | adaptive.")


@operation("sd.set-settings", cli="sd set-settings", route=("POST", "/api/sd/settings"),
           step="formalise.definitions", mutates=True, output=SdSettings,
           examples=[{"time_units": "month", "final_time": 36}])
def set_settings(inp: SetSettingsInput, ctx: OpContext) -> Done[SdSettings]:
    """Store the model's clock and run settings, so every run (and anyone opening it) uses them.

    Example for a monthly model over three years: sd set-settings --time-units month --final-time 36
    Options given to a run still override these for that run.
    """
    from latris.operations import sd

    stored, sha = sd.set_settings(**inp.model_dump(), root=ctx.root)
    return Done(_settings(stored), sha)


# ── runs ───────────────────────────────────────────────────────────────────────────────────────────────


class RunClock(BaseModel):
    final_time: float | None = Opt(None, "--final-time", help="End time (default: the model's clock).")
    dt: float | None = Opt(None, "--dt", help="Time step (default: the model's clock).")
    method: Method | None = Opt(None, "--method", help="euler | rk2 | rk4 (default) | adaptive.")
    record: bool = Opt(True, "--record/--no-record", help="Save the result for reports + log a run.")

    def clock(self) -> dict[str, Any]:
        return {k: v for k, v in {"final_time": self.final_time, "dt": self.dt, "method": self.method}.items()
                if v is not None}


class SimulateInput(RunClock):
    scenarios: list[str] = Opt([], "--scenario", "-s",
                               help="Also run a saved scenario and compare it with the baseline (repeatable).")
    assignments: list[str] = Opt([], "--set", help="Ad-hoc what-if, not saved: 'Variable=value [units]' (repeatable).")
    apply_to_all: list[str] = Opt(
        [], "--apply-to-all", help="'Variable=value [units]' that holds in every run, the baseline included "
        "(repeatable), e.g. a high-load world.")
    initial_time: float | None = Opt(None, "--initial-time", help="Start time (default: the model's clock).")
    saveper: float | None = Opt(None, "--saveper", help="Reporting interval (default dt).")
    time_units: str | None = Opt(None, "--time-units", help="Time unit (default: the model's clock).")
    max_points: int | None = Opt(None, "--max-points",
                                 help="Thin each series to about this many points (e.g. 50 for a quick read).")


class SeriesSummary(AsGiven):
    """One variable's trajectory in one run. Nothing is given for a variable the run has no values for; a
    value that isn't finite (a run that overflowed) is sent as null."""

    start: float | None = None
    end: float | None = None
    peak: float | None = None
    peak_time: float | None = None
    min: float | None = None
    min_time: float | None = None


class ScenarioChange(BaseModel):
    """A value a scenario changes: the constant or stock, its new value and what the baseline has."""

    target_id: str
    label: str
    attribute: Literal["constant", "initial_value"]
    value: float
    units: str
    baseline: str  # the baseline's value with its units, as text


class EndChange(BaseModel):
    """A variable's end value in a scenario, less its end value in the baseline. A value that isn't finite
    (a run that overflowed) is sent as null."""

    end: float | None
    end_pct: float | None  # also null when the baseline ends at 0


class ComparedRun(AsGiven):
    """One run of a comparison: the baseline first, then each scenario. A scenario's run also says what the
    scenario is (its ``rationale``, grounding and ``overrides``) and its ``change_vs_baseline``; the
    baseline's leaves those out."""

    name: str
    success: bool
    message: str
    warnings: list[str]
    series: dict[str, list[float | None]]  # by variable ID, at the comparison's ``times``; null where not finite
    summary: dict[str, SeriesSummary]
    description: str = ""
    rationale: str = ""
    origin: ProvenanceOrigin | None = None
    checked: bool = False
    source_id: str | None = None
    overrides: list[ScenarioChange] = []
    change_vs_baseline: dict[str, EndChange] = {}


class SimulationComparison(BaseModel):
    """Every run of a simulation side by side, as the recorded result holds it: the series (thinned to the
    points in ``times``), each variable's summary, and each scenario's changes."""

    times: list[float]
    time_units: str
    labels: dict[str, str]
    units: dict[str, str]
    roles: dict[str, str]
    method: str
    algorithm: str
    library_version: str
    settings: SDSettings
    scenarios: list[ComparedRun]


class Simulation(BaseModel):
    """A run of the baseline and any scenarios: ``baseline`` is the baseline's full run (its series by
    variable ID, with labels, roles and units); ``comparison`` every run's end values and changes, as the
    report reads them."""

    success: bool
    baseline: SDSimulationResult
    comparison: SimulationComparison
    run_id: str | None


def _thin(run: SDSimulationResult, most: int | None) -> SDSimulationResult:
    if not most or len(run.times) <= most:
        return run
    step = max(1, len(run.times) // most)
    return replace(run, times=run.times[::step], series={k: v[::step] for k, v in run.series.items()})


@operation("sd.simulate", cli="sd simulate", route=("POST", "/api/sd/simulate"), step="analyse.base_case",
           mutates=True, output=Simulation, fails_when=lambda r: 0 if r.success else 1,
           examples=[{"record": False, "max_points": 5}, {"assignments": ["Drain rate=0.3"]}])
def simulate(inp: SimulateInput, ctx: OpContext) -> Done[Simulation]:
    """Run the model (baseline, plus any scenarios) and summarise each variable's trajectory.

    With --scenario or --set, every run is compared with the baseline: the end value of each variable and its
    change. Recorded results appear in reports.
    """
    from latris.operations import sd

    payload, runs = sd.simulate_scenarios(
        inp.scenarios, inp.assignments, initial_time=inp.initial_time, saveper=inp.saveper,
        time_units=inp.time_units, apply_to_all=inp.apply_to_all or None, root=ctx.root, **inp.clock(),
    )
    sha = run_id = None
    if inp.record:
        sha, run_id = sd.record_comparison(payload, runs, root=ctx.root)
    out = Simulation(success=all(r.result.success for r in runs),
                     baseline=_thin(runs[0].result, inp.max_points), comparison=payload, run_id=run_id)
    return Done(out, sha)


class SdCompareInput(RunClock):
    variable: str = Arg(help="The result to compare the options on: a stock, flow or auxiliary.")
    scenarios: list[str] = Opt(..., "--scenario", "-s", help="A saved scenario (an option); repeat.")
    reference: str | None = Opt(
        None, "--reference", "-r", help="What every option is measured against: 'baseline' or a compared "
        "scenario. Default: the scenario an option extends, if compared; otherwise the baseline.")
    metric: str = Opt("final", "--metric", "-m", help="final | peak | peak-time | min | mean | total | at:T")
    runs: int = Opt(200, "--runs", help="Sampled draws (each option runs on every draw).")
    seed: int = Opt(1234, "--seed", help="Random seed.")
    sampling: Literal["lhs", "random"] = Opt("lhs", "--sampling", help="lhs | random")
    max_seconds: float = Opt(60.0, "--max-seconds", help="Refuse a run that would take longer.")
    apply_to_all: list[str] = Opt(
        [], "--apply-to-all", help="'Variable=value [units]' that holds in every run, the baseline included "
        "(repeatable), e.g. a high-load world.")
    thresholds: list[str] = Opt(
        [], "--threshold", help="'Variable < value [units] [at T]' (or >, <=, >=): each option's share of the "
        "draws that meet it, and the paired difference from its reference's (repeatable).")


class Comparison(BaseModel):
    summary: list[str]  # one line per option
    result: dict[str, Any]  # the comparison as the report reads it
    run_id: str | None


@operation("sd.compare", cli="sd compare", route=("POST", "/api/sd/compare"), step="analyse.options", mutates=True,
           output=Comparison, examples=[{"variable": "Water", "scenarios": ["Slow"], "runs": 4}])
def compare(inp: SdCompareInput, ctx: OpContext) -> Done[Comparison]:
    """Compare options under uncertainty: the baseline and each scenario on the same sampled draws.

    Each option's result (median, 95% of draws, the central-value run) and its difference from its reference,
    measured draw by draw, with the share of draws where it is lower or higher. The baseline is the model with
    no scenario changes. With --threshold, also each option's chance of meeting it (the share of the draws,
    with its Monte Carlo error) and how much that chance differs from its reference's, draw by draw.
    """
    from latris.operations import sd
    from latris.operations.sd_montecarlo import describe_option

    payload = sd.run_compare(
        inp.scenarios, inp.variable, metric=inp.metric, runs=inp.runs, seed=inp.seed, sampling=inp.sampling,
        max_seconds=inp.max_seconds, settings=inp.clock(), apply_to_all=inp.apply_to_all or None,
        reference=inp.reference, thresholds=inp.thresholds or None, root=ctx.root,
    )
    sha = run_id = None
    if inp.record:
        sha, run_id = sd.record_compare(payload, root=ctx.root)
    return Done(Comparison(summary=[describe_option(payload, r) for r in payload["options"]], result=payload,
                           run_id=run_id), sha)


class LoopsInput(RunClock):
    scenario: str | None = Opt(None, "--scenario", "-s", help="Use a saved scenario, not the baseline.")
    start: float | None = Opt(None, "--from", help="Start of the window to analyse (default: run start).")
    end: float | None = Opt(None, "--to", help="End of the window to analyse (default: run end).")


class LoopDominance(BaseModel):
    summary: str
    result: dict[str, Any]  # every loop's score over the run, and when each dominates
    run_id: str | None


@operation("sd.loops", cli="sd loops", route=("POST", "/api/sd/loops"), step="analyse.base_case", mutates=True,
           output=LoopDominance, examples=[{"record": False}])
def loops(inp: LoopsInput, ctx: OpContext) -> Done[LoopDominance]:
    """Which feedback loop drives the behaviour, and when (Loops That Matter).

    Every loop through the stocks and equations is scored at each step; a loop (or the fewest loops) holding at
    least half the total score dominates. Loops built on unsourced or contested links are flagged.
    """
    from latris.operations import sd, sd_loops

    payload = sd.run_loops(scenario=inp.scenario, start=inp.start, end=inp.end, settings=inp.clock(),
                           root=ctx.root)
    sha = run_id = None
    if inp.record:
        sha, run_id = sd.record_loops(payload, root=ctx.root)
    return Done(LoopDominance(summary=sd_loops.describe(payload), result=payload, run_id=run_id), sha)


class CalibrateInput(BaseModel):
    dataset: str = Arg(help="Registered dataset (`latris data add`), or a recipe's output (<recipe>/<output>).")
    time: str = Opt(..., "--time", help="The dataset's time column, on the model's clock.")
    fit: list[str] = Opt(..., "--fit", help="A constant, or a stock's starting value, to fit (repeatable).")
    columns: dict[str, str] = Opt(
        {}, "--column", help="'Variable=column' where a column isn't named like its variable (repeatable).")
    log: bool = Opt(False, "--log", help="Fit relative errors on the log scale (for positive counts).")
    apply: bool = Opt(False, "--apply", help="Write the estimates into the model, as data-derived.")
    record: bool = Opt(True, "--record/--no-record", help="Record the fit (--apply cites it, so needs it).")

    @field_validator("columns", mode="before")
    @classmethod
    def _columns(cls, value: Any) -> Any:
        return _pairs(value, "--column")


class CalibrationParameter(BaseModel):
    """A value fitted: a constant or a stock's starting value, where the fit started, and its estimate with a
    standard error and 95% interval."""

    id: str
    name: str
    kind: Literal["constant", "initial"]
    start: float
    units: str
    estimate: float
    se: float | None  # none when the fit is singular, as are the interval's ends
    ci_low: float | None
    ci_high: float | None


class CalibrationPoint(BaseModel):
    """An observed value and the model's fitted value at the same time."""

    time: float
    observed: float
    fitted: float


class CalibrationSeries(BaseModel):
    """How well the model tracks one dataset column after the fit: RMSE on the fitting scale, R² (none for a
    flat column), and each point."""

    variable: str
    column: str
    n: int
    rmse: float
    r2: float | None
    points: list[CalibrationPoint]


class Calibration(BaseModel):
    """A least-squares fit of the model to data: the values fitted, each series' fit, the residuals' count and
    sum of squares, warnings and assumptions; ``run_id`` once recorded, and with --apply the commits that wrote
    the estimates (``applied``)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    dataset: DatasetUsed
    time: str
    scale: Literal["linear", "log"]
    parameters: list[CalibrationParameter]
    series: list[CalibrationSeries]
    bindings: list[BindingUsed]  # the variables whose column came from their binding (`latris data bind`)
    n: int
    dof: int
    sse: float
    converged: bool
    evaluations: int
    warnings: list[str]
    assumptions: list[str]
    library_version: str
    run_id: str | None = None
    applied: list[str] | None = None


@operation("sd.calibrate", cli="sd calibrate", route=("POST", "/api/sd/calibrate"), step="analyse.estimation",
           mutates=True, output=Calibration,
           examples=[{"dataset": "levels", "time": "year", "fit": ["Drain rate"], "record": False}])
def calibrate(inp: CalibrateInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Calibrate the model to data: least squares fits the --fit values so the model's series match the
    dataset's columns.

    Values a person elicited or verified are never fitted. Shows each estimate with a 95% interval, each series'
    fit, and a caution for each check that fails; --apply writes the estimates as data-derived, citing the
    recorded fit.
    """
    from latris.operations import sd_calibration

    payload, sha = sd_calibration.run(inp.dataset, time=inp.time, fit=inp.fit, columns=inp.columns or None,
                                      scale="log" if inp.log else "linear", record_it=inp.record, apply=inp.apply,
                                      root=ctx.root)
    return Done(payload, sha)


# ── scenarios ──────────────────────────────────────────────────────────────────────────────────────────


class SdChange(BaseModel):
    variable: str
    attribute: str
    value: float
    units: str


class SdScenarioView(SDScenario):
    changes: list[SdChange]  # its overrides, by factor label


class SdScenarios(BaseModel):
    scenarios: list[SdScenarioView]
    count: int


def _scenario_view(s: SDScenario, labels: dict[str, str]) -> SdScenarioView:
    return SdScenarioView(**s.model_dump(), changes=[
        SdChange(variable=labels.get(o.target_id, o.target_id), attribute=o.attribute, value=o.value, units=o.units)
        for o in s.overrides])


@operation("sd.scenarios", cli="sd scenarios", route=("GET", "/api/sd/scenarios"), step="formalise.scenarios",
           examples=[{}])
def scenarios(inp: NoInput, ctx: OpContext) -> SdScenarios:
    """The saved scenarios and what each one changes."""
    from latris.operations import sd_scenarios

    labels = _labels(ctx)
    rows = [_scenario_view(s, labels) for s in sd_scenarios.list_scenarios(root=ctx.root)]
    return SdScenarios(scenarios=rows, count=len(rows))


class SdSetScenarioInput(BaseModel):
    name: str = Arg(help="Scenario name, e.g. 'Congestion charge'.")
    assignments: list[str] = Opt(
        ..., "--set", help="'Variable=value [units]' for a constant or a stock's initial value (repeatable).")
    description: str = Opt("", "--description", "-d", help="What the scenario represents.")
    extends: str | None = Opt(
        None, "--extends", help="Build on another saved scenario: its values apply first, these on top. "
        "Comparisons measure this scenario against it (e.g. a delayed option extends the undelayed one).")
    rationale: str = Opt("", "--rationale", help="Why these values (assumption, policy, source).")
    source_id: str | None = Opt(None, "--source", help="Source ID backing the values.")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help=ORIGIN_HELP)


@operation("sd.set-scenario", cli="sd set-scenario", route=("POST", "/api/sd/scenario"), step="formalise.scenarios",
           mutates=True, output=SdScenarioView,
           examples=[{"name": "Fast", "assignments": ["Drain rate=0.5"], "description": "A faster drain"}])
def set_scenario(inp: SdSetScenarioInput, ctx: OpContext) -> Done[SdScenarioView]:
    """Save a named what-if: the model with some constants or initial values changed.

    Values are unit-checked: a delay declared in years can be set as '6 month', but not as '6 person'. Run it
    with `sd simulate --scenario NAME`.
    """
    from latris.operations import sd_scenarios

    scenario, sha = sd_scenarios.set_scenario(
        inp.name, inp.assignments, description=inp.description, extends=inp.extends, rationale=inp.rationale,
        source_id=inp.source_id, origin=inp.origin, root=ctx.root,  # type: ignore[arg-type]
    )
    return Done(_scenario_view(scenario, _labels(ctx)), sha)


class RemoveScenarioInput(BaseModel):
    name: str = Arg(help="Scenario name.")


class SdRemoved(BaseModel):
    removed: str


@operation("sd.remove-scenario", cli="sd remove-scenario", route=("DELETE", "/api/sd/scenario/{name}"),
           step="formalise.scenarios", mutates=True, output=SdRemoved, examples=[{"name": "Slow"}])
def remove_scenario(inp: RemoveScenarioInput, ctx: OpContext) -> Done[SdRemoved]:
    """Delete a saved scenario."""
    from latris.operations import sd_scenarios

    return Done(SdRemoved(removed=inp.name), sd_scenarios.remove_scenario(inp.name, root=ctx.root))
