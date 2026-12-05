"""``latris eq …``: equation models. Built from the operations' specs (``operations/specs/eq.py``), as the routes
are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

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
    "scenario": "formalise.scenarios",
    "remove_scenario": "formalise.scenarios",
    "scenarios": "formalise.scenarios",
    "evaluate": "analyse.base_case",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _g(x: Any) -> str:
    return "—" if x is None else f"{x:,.4g}"


def _v(x: Any, units: str | None) -> str:
    from latris.operations.equation_model import fmt

    return escape(fmt(x, units or "dimensionless"))


def _u(units: str) -> str:
    from latris.operations._units import display

    return escape(display(units))


def _value(role: str) -> Any:
    def human(e: Any, sha: str | None) -> None:
        console.print(f"[green]{role}[/green] {escape(e.label)} = {_v(e.value, e.units)}{_sha(sha)}")

    return human


def _formula(e: Any, sha: str | None) -> None:
    console.print(f"[green]formula[/green] {escape(e.label)} = {escape(e.expression)} "
                  f"(in {_u(e.units) or 'no units'}){_sha(sha)}")


def _role(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(r.label)} → {r.role}{_sha(sha)}")


def _removed(r: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] {escape(r.label)} from the equation model{_sha(sha)}")


def _show(data: dict[str, Any]) -> None:
    t = Table(show_header=True, header_style="bold")
    for c in ("Quantity", "Role", "Value", "Formula / valid range", "Source"):
        t.add_column(c)
    for r in data["quantities"]:
        bounded = r["valid_min"] is not None or r["valid_max"] is not None
        span = f"{_g(r['valid_min'])} – {_g(r['valid_max'])}" if bounded else ""
        t.add_row(escape(r["quantity"]), r["role"], _v(r["value"], r["units"]), escape(r["formula"] or span),
                  escape(r["source"] or "—"))
    console.print(t)
    for p in data["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")


def _scenario(s: Any, sha: str | None) -> None:
    console.print(f"[green]scenario[/green] {escape(s.name)}{_sha(sha)}")


def _scenario_removed(r: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] scenario {escape(r.removed)}{_sha(sha)}")


def _scenarios(data: list[dict[str, Any]]) -> None:
    if not data:
        console.print("No scenarios saved (`latris eq scenario <name> --set 'Quantity=value units'`).")
    for s in data:
        changes = ", ".join(f"{escape(c['quantity'])} = {_v(c['value'], c['units'])}" for c in s["changes"])
        console.print(f"[bold]{escape(s['name'])}[/bold]: {changes}"
                      + (f" — {escape(s['description'])}" if s["description"] else ""))


def _warn_outside(arms: list[dict[str, Any]]) -> None:
    for a in arms:
        for o in a["outside"]:
            console.print(f"[yellow]![/yellow] {escape(o['quantity'])} = {_v(o['value'], o['units'])} under "
                          f"{escape(a['name'])} is outside its valid range ({_g(o['valid_min'])} – "
                          f"{_g(o['valid_max'])}): an extrapolation.")


def _evaluated(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import equation_model as eq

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
        console.print(f"\nrecorded{_sha(sha)}")


command(app, "eq.input", human=_value("input"))
command(app, "eq.parameter", human=_value("parameter"))
command(app, "eq.formula", human=_formula)
command(app, "eq.role", human=_role)
command(app, "eq.remove", human=_removed)
command(app, "eq.show", human=_show)
command(app, "eq.scenario", human=_scenario)
command(app, "eq.remove-scenario", human=_scenario_removed)
command(app, "eq.scenarios", human=_scenarios)
command(app, "eq.evaluate", human=_evaluated)
