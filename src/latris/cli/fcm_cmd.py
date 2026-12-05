"""``latris fcm …``: an FCM link's weight and inference. Built from the operations' specs
(``operations/specs/fcm.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Fuzzy Cognitive Map operations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "set_weight": "formalise.values",
    "weights": "formalise.values",
    "infer": "analyse.base_case",
}
console = Console()


def _set(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] FCM weight on {r.target_id[:15]}… = {r.weight}"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


def _weights(rows: Any) -> None:
    if not rows:
        console.print("[dim](no edges)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    for column in ("Edge", "Weight", "Link"):
        table.add_column(column)
    for r in rows:
        table.add_row(r.link.replace(" -> ", " → "), f"{r.weight:+.2f}" if r.weight is not None else "[dim]—[/dim]",
                      r.rung)
    console.print(table)


def _shade(value: float) -> str:
    colour = "green" if value > 0.7 else "red" if value < 0.3 else None
    return f"[{colour}]{value:.3f}[/{colour}]" if colour else f"{value:.3f}"


def _inferred(r: Any, sha: str | None) -> None:
    status = "[green]converged[/green]" if r.converged else "[yellow]did not converge[/yellow]"
    console.print(f"FCM inference: {status} in {r.iterations} iteration(s)\n")
    table = Table(show_header=True, header_style="bold")
    table.add_column("Variable")
    table.add_column("Activation", justify="right")
    table.add_column("Status")
    for a in r.activations:
        table.add_row(a.variable, _shade(a.activation), "[bold]clamped[/bold]" if a.clamped else "")
    console.print(table)
    if sha:
        console.print(f"\nrecorded · {sha[:8]}")


command(app, "fcm.set-weight", human=_set)
command(app, "fcm.weights", human=_weights)
command(app, "fcm.infer", human=_inferred)
