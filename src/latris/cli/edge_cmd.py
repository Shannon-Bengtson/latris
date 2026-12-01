from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit, json_mode
from latris.operations import edges as ops
from latris.operations import nodes as node_ops

app = typer.Typer(help="Create, list, remove edges.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "build.structure"
console = Console()


@app.command("add")
@handle_cli_errors
def add(
    from_node: str = typer.Argument(..., help="Source: node ID, prefix, or label."),
    to_node: str = typer.Argument(..., help="Target: node ID, prefix, or label."),
    kind: str | None = typer.Option(
        None,
        "--kind",
        "-k",
        help="relation (a general link) | causal | dependency | temporal | decomposition | conditional | "
        "informational | flow | support | logical | association. Default: a general link, until the project "
        "has a model type; then that type's own (causal in the causal types, dependency in an equation model, "
        "logical in a fault tree, support in an argument map).",
    ),
) -> None:
    """Add an edge between two existing nodes."""
    edge, sha = ops.add_edge(from_node, to_node, kind=kind)  # type: ignore[arg-type]
    emit(
        edge,
        commit_sha=sha,
        human=lambda: console.print(
            f"[green]added[/green] edge [cyan]{edge.id}[/cyan] ({edge.kind}) · commit [cyan]{sha[:10]}[/cyan]"
        ),
    )


@app.command("list")
@handle_cli_errors
def list_() -> None:
    """List all edges."""
    edges = ops.list_edges()
    if json_mode():
        emit(edges, human=lambda: None)
        return
    if not edges:
        console.print("[dim](no edges yet)[/dim]")
        return
    labels = {e.id: e.label for e in node_ops.list_nodes()}
    table = Table(show_header=True, header_style="bold")
    table.add_column("ID")
    table.add_column("Kind")
    table.add_column("From")
    table.add_column("→")
    table.add_column("To")
    for e in edges:
        table.add_row(
            e.id,
            e.kind,
            f"{labels.get(e.from_id, '?')} ({e.from_id[:12]}…)",
            "→",
            f"{labels.get(e.to_id, '?')} ({e.to_id[:12]}…)",
        )
    console.print(table)


@app.command("remove")
@handle_cli_errors
def remove(
    query: str = typer.Argument(..., help="Edge ID or prefix, or 'From -> To' (labels)."),
) -> None:
    """Remove an edge."""
    from latris.operations._cascade import records_about
    from latris.repo.project import require_project

    edge, sha = ops.remove_edge(query)
    left = records_about(require_project(None), [edge.id])
    emit(
        {**edge.model_dump(mode="json"), "records_left": left} if left else edge,
        commit_sha=sha,
        human=lambda: console.print(f"[green]removed[/green] edge {edge.id} · commit [cyan]{sha[:10]}[/cyan]"),
    )
