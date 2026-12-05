"""Equation model CLI — inputs, parameters, formulas, scenarios, ranges, check, evaluate, sweep, Monte Carlo."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._options import ORIGIN_HELP
from latris.cli._output import emit

app = typer.Typer(help="Equation model: quantities joined by sourced formulas, with units and no clock.",
                  no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "input_": "formalise.values",
    "parameter": "formalise.values",
    "formula": "formalise.values",
    "role": "formalise.definitions",
    "remove": "formalise.definitions",
    "show": "formalise",
    "check": "checks",
    "scenario": "formalise.scenarios",
    "scenarios": "formalise.scenarios",
    "evaluate": "analyse.base_case",
}
console = Console()

_MIN_HELP = "Bottom of the range the value is valid over (usually what its source covered)."
_MAX_HELP = "Top of the valid range."


def _sha(sha: str) -> str:
    return f"commit [cyan]{sha[:10]}[/cyan]"


def _g(x) -> str:
    return "—" if x is None else f"{x:,.4g}"


def _v(x, units: str | None) -> str:
    from latris.operations.equation_model import fmt

    return escape(fmt(x, units or "dimensionless"))


def _u(units: str) -> str:
    from latris.operations._units import display

    return escape(display(units))


def _set_value(role: str, target: str, value: float, units: str, valid_min, valid_max, source, origin, verified,
               notes) -> None:
    from latris.operations import equation_model as eq

    entry, sha = eq.set_value(target, value, units, role=role, valid_min=valid_min, valid_max=valid_max, notes=notes,
                              origin=origin, source_id=source, checked=verified)
    emit(entry, human=lambda: console.print(f"[green]{role}[/green] {escape(target)} = {_v(value, entry.units)} · "
                                            f"{_sha(sha)}"), commit_sha=sha)


@app.command("input")
@handle_cli_errors
def input_(
    target: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
    value: float = typer.Argument(..., help="Its reference value."),
    units: str = typer.Argument(..., help="Units, e.g. m, m/s, kg/m**3, dimensionless."),
    valid_min: float = typer.Option(None, "--min", help=_MIN_HELP),
    valid_max: float = typer.Option(None, "--max", help=_MAX_HELP),
    source: str = typer.Option(None, "--source", help="Source ID the value comes from."),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(False, "--verified", help="A person has checked it against its source."),
    notes: str = typer.Option(None, "--notes"),
) -> None:
    """Make a factor an input (something the model is given) and set its reference value."""
    _set_value("input", target, value, units, valid_min, valid_max, source, origin, verified, notes)


@app.command("parameter")
@handle_cli_errors
def parameter(
    target: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
    value: float = typer.Argument(..., help="Its value."),
    units: str = typer.Argument(..., help="Units, e.g. s/m**(1/3), 1/year, dimensionless."),
    valid_min: float = typer.Option(None, "--min", help=_MIN_HELP),
    valid_max: float = typer.Option(None, "--max", help=_MAX_HELP),
    source: str = typer.Option(None, "--source", help="Source ID the value comes from."),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(False, "--verified", help="A person has checked it against its source."),
    notes: str = typer.Option(None, "--notes"),
) -> None:
    """Make a factor a parameter (a coefficient of the method) and set its value."""
    _set_value("parameter", target, value, units, valid_min, valid_max, source, origin, verified, notes)


@app.command("formula")
@handle_cli_errors
def formula(
    target: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
    expression: str = typer.Argument(..., help="The formula, e.g. \"velocity * width * depth\"."),
    units: str = typer.Argument(..., help="The units the formula gives, e.g. m**3/s."),
    output: bool = typer.Option(False, "--output", help="This quantity is a result of the model."),
    source: str = typer.Option(None, "--source", help="Source ID the formula comes from."),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(False, "--verified", help="A person has checked it against its source."),
    notes: str = typer.Option(None, "--notes", help="The conditions the formula holds under."),
    no_link: bool = typer.Option(False, "--no-link", help="Don't add the links the formula reads to the model map."),
) -> None:
    """Make a factor a computed quantity (or, with --output, a result) and set its formula.

    Other quantities are named by slugified label (Hydraulic radius →
    hydraulic_radius) and must be in the model already, so work from the
    inputs up. Arithmetic, ** and MIN, MAX, ABS, IF_THEN_ELSE, EXP, LN,
    LOG10, SQRT, SIN, COS, TAN, MODULO. The units are checked when the
    model is: a formula that adds metres to seconds is refused.
    """
    from latris.operations import equation_model as eq

    entry, sha = eq.set_formula(target, expression, units, role="output" if output else "computed", notes=notes,
                                origin=origin, source_id=source,  # type: ignore[arg-type]
                                checked=verified, link=not no_link)
    emit(entry, human=lambda: console.print(f"[green]formula[/green] {escape(target)} = {escape(entry.expression)} "
                                            f"(in {_u(entry.units) or 'no units'}) · {_sha(sha)}"),
         commit_sha=sha)


@app.command("role")
@handle_cli_errors
def role(
    target: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
    kind: str = typer.Argument(..., help="input | parameter | computed | output"),
) -> None:
    """Change a quantity's role (e.g. make a computed quantity an output)."""
    from latris.operations import equation_model as eq

    target_id, sha = eq.set_role(target, kind)
    emit({"target_id": target_id, "role": kind},
         human=lambda: console.print(f"[green]set[/green] {escape(target)} → {kind} · {_sha(sha)}"), commit_sha=sha)


@app.command("remove")
@handle_cli_errors
def remove(target: str = typer.Argument(..., help="Node ID, ID prefix, or label.")) -> None:
    """Take a factor out of the equation model (its role, value or formula and range); the factor itself stays."""
    from latris.operations import equation_model as eq

    target_id, removed, sha = eq.remove(target)
    emit({"target_id": target_id, "rows_removed": removed},
         human=lambda: console.print(f"[green]removed[/green] {escape(target)} from the equation model · {_sha(sha)}"),
         commit_sha=sha)


@app.command("show")
@handle_cli_errors
def show() -> None:
    """Print every quantity: its role, value or formula, units, valid range and source."""
    from latris.operations import equation_model as eq

    data = eq.snapshot()
    rows, problems = data["quantities"], data["problems"]

    def human() -> None:
        t = Table(show_header=True, header_style="bold")
        for c in ("Quantity", "Role", "Value", "Formula / valid range", "Source"):
            t.add_column(c)
        for r in rows:
            bounded = r["valid_min"] is not None or r["valid_max"] is not None
            span = f"{_g(r['valid_min'])} – {_g(r['valid_max'])}" if bounded else ""
            t.add_row(escape(r["quantity"]), r["role"], _v(r["value"], r["units"]),
                      escape(r["formula"] or span), escape(r["source"] or "—"))
        console.print(t)
        for p in problems:
            console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")

    emit(data, human=human)


@app.command("check")
@handle_cli_errors
def check() -> None:
    """Check every quantity has a value or formula, the formulas resolve, and the units agree. Exits 1 until so."""
    from latris.operations.readiness import assess_readiness

    r = assess_readiness("equation_model")
    gaps = [{"element": g.element_label, "gap_type": g.gap_type, "message": g.message} for g in r.gaps]

    def human() -> None:
        if r.can_switch:
            console.print("[green]The equation model is complete and its units agree.[/green]")
        for g in gaps:
            console.print(f"  - {escape(g['element'])}: {escape(g['message'])}")

    emit({"ready": r.can_switch, "gaps": gaps}, human=human)
    if not r.can_switch:
        raise typer.Exit(1)


@app.command("scenario")
@handle_cli_errors
def scenario(
    name: str = typer.Argument(..., help="The scenario's name, e.g. 'Design flood'."),
    set_: list[str] = typer.Option([], "--set", "-s", help="'Quantity=value [units]' (repeatable)."),
    description: str = typer.Option("", "--description", "-d", help="What the scenario represents."),
    reason: str = typer.Option("", "--rationale", help="Why these values."),
    source: str = typer.Option(None, "--source", help="Source ID the values come from."),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(False, "--verified", help="A person has checked it."),
    remove_: bool = typer.Option(False, "--remove", help="Delete the scenario instead."),
) -> None:
    """Save a named set of input values to evaluate (or, with --remove, delete it)."""
    from latris.operations import equation_model as eq

    if remove_:
        sha = eq.remove_scenario(name)
        emit({"removed": name}, human=lambda: console.print(f"[green]removed[/green] scenario {escape(name)} · "
                                                            f"{_sha(sha)}"), commit_sha=sha)
        return
    saved, sha = eq.set_scenario(name, set_, description=description, rationale=reason, source_id=source,
                                 origin=origin, checked=verified)  # type: ignore[arg-type]
    emit(saved, human=lambda: console.print(f"[green]scenario[/green] {escape(saved.name)}: "
                                            f"{escape(', '.join(set_))} · {_sha(sha)}"), commit_sha=sha)


@app.command("scenarios")
@handle_cli_errors
def scenarios() -> None:
    """List the saved scenarios and what each changes."""
    from latris.operations import equation_model as eq

    data = eq.snapshot()["scenarios"]

    def human() -> None:
        if not data:
            console.print("No scenarios saved (`latris eq scenario <name> --set 'Quantity=value units'`).")
        for s in data:
            changes = ", ".join(f"{escape(c['quantity'])} = {_v(c['value'], c['units'])}" for c in s["changes"])
            console.print(f"[bold]{escape(s['name'])}[/bold]: {changes}"
                          + (f" — {escape(s['description'])}" if s["description"] else ""))

    emit(data, human=human)


def _warn_outside(arms: list[dict]) -> None:
    for a in arms:
        for o in a["outside"]:
            console.print(f"[yellow]![/yellow] {escape(o['quantity'])} = {_v(o['value'], o['units'])} under "
                          f"{escape(a['name'])} is outside its valid range ({_g(o['valid_min'])} – "
                          f"{_g(o['valid_max'])}): an extrapolation.")


@app.command("evaluate")
@handle_cli_errors
def evaluate(
    scenario_: list[str] = typer.Option([], "--scenario", help="A saved scenario to include (repeatable; default: "
                                                               "all of them)."),
    set_: list[str] = typer.Option([], "--set", "-s", help="Unsaved values to try: 'Quantity=value [units]'."),
    no_record: bool = typer.Option(False, "--no-record", help="Show the result without recording it for reports."),
) -> None:
    """Work the model out: every quantity at the reference values and under each scenario."""
    from latris.operations import equation_model as eq

    payload = eq.evaluate(scenarios=scenario_ or None, set=set_ or None)
    sha = None
    if not no_record and not payload["problems"]:
        sha, payload["run_id"] = eq.record(payload)

    def human() -> None:
        for p in payload["problems"]:
            console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")
        console.print(escape(eq.describe(payload)) + ".\n")
        if payload["problems"]:
            return
        arms = payload["arms"]
        t = Table(show_header=True, header_style="bold")
        t.add_column("Quantity")
        t.add_column("Role")
        for a in arms:
            t.add_column(a["name"], justify="right")
        for q in payload["quantities"]:
            t.add_row(escape(q["quantity"]), q["role"], *(_v(a["values"][q["quantity"]], q["units"]) for a in arms))
        console.print(t)
        _warn_outside(arms)
        if sha:
            console.print(f"\nrecorded · {_sha(sha)}")

    emit(payload, human=human, commit_sha=sha)


