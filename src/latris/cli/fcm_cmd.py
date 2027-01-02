"""``latris fcm …``: an FCM link's weight, the inference settings and inference. Built from the operations' specs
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
    "settings": "formalise.definitions",
    "set_settings": "formalise.definitions",
    "infer": "analyse.base_case",
    "indices": "analyse.base_case",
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
    compared = r.baseline_converged is not None  # a scenario: read against the map with nothing held
    table = Table(show_header=True, header_style="bold")
    table.add_column("Variable")
    table.add_column("Activation", justify="right")
    if compared:
        table.add_column("Baseline", justify="right")
        table.add_column("Change", justify="right")
    table.add_column("Status")
    for a in r.activations:
        against = [f"{a.baseline:.3f}", f"{a.change:+.3f}" if round(a.change, 3) else "0.000"] if compared else []
        table.add_row(a.variable, _shade(a.activation), *against, "[bold]clamped[/bold]" if a.clamped else "")
    console.print(table)
    if compared:
        console.print("\nBaseline: the same run with nothing clamped; change is the activation less it."
                      + ("" if r.baseline_converged else
                         f" [yellow]The baseline did not converge[/yellow] in {r.baseline_iterations} "
                         "iteration(s): read the changes as a snapshot."))
    if sha:
        console.print(f"\nrecorded · {sha[:8]}")


def _indices(r: Any, sha: str | None) -> None:
    show = lambda v: "n/a" if v is None else f"{v:.3f}"  # noqa: E731
    console.print(f"{r.factors} factors, {r.connections} links · density {show(r.density)} · "
                  f"hierarchy {show(r.hierarchy)} · complexity (R/T) {show(r.complexity)}\n"
                  f"{r.transmitters} transmitter(s), {r.receivers} receiver(s), {r.ordinary} ordinary"
                  + (f", {r.unconnected} unconnected" if r.unconnected else "") + "\n")
    table = Table(show_header=True, header_style="bold")
    for column, justify in (("Factor", "left"), ("Outdegree", "right"), ("Indegree", "right"),
                            ("Centrality", "right"), ("Role", "left")):
        table.add_column(column, justify=justify)  # type: ignore[arg-type]
    for f in r.by_factor:
        table.add_row(f.variable, f"{f.outdegree:.2f}", f"{f.indegree:.2f}", f"{f.centrality:.2f}", f.role)
    console.print(table)
    if r.unweighted:
        console.print(f"[yellow]note:[/yellow] {len(r.unweighted)} link(s) have no weight; each is counted as a "
                      "link and adds nothing to a degree")
    if sha:
        console.print(f"\nrecorded · {sha[:8]}")


def _settings(s: Any) -> None:
    for k, v in s.model_dump(exclude={"model_type", "origin", "source_id", "checked", "notes", "rationale"}).items():
        console.print(f"[bold]{k.replace('_', ' ')}:[/bold] {v}")


def _set_settings(s: Any, sha: str | None) -> None:
    console.print("[green]set[/green] the settings" + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


command(app, "fcm.set-weight", human=_set)
command(app, "fcm.weights", human=_weights)
command(app, "fcm.settings", human=_settings)
command(app, "fcm.set-settings", human=_set_settings)
command(app, "fcm.infer", human=_inferred)
command(app, "fcm.indices", human=_indices)
