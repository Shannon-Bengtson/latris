"""``latris edge …``: the model map's links. Built from the operations' specs (``operations/specs/edge.py``),
as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command
from latris.cli.node_cmd import removed

app = typer.Typer(help="Create, list, remove edges.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "build.structure"
console = Console()


def _edge(verb: str) -> Any:
    def human(e: Any, sha: str | None) -> None:
        console.print(f"[green]{verb}[/green] edge [cyan]{e.id}[/cyan] ({e.kind})"
                      + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))

    return human


def _list(edges: list[Any]) -> None:
    from latris.operations.nodes import list_nodes

    if not edges:
        console.print("[dim](no edges yet)[/dim]")
        return
    labels = {e.id: e.label for e in list_nodes()}
    table = Table(show_header=True, header_style="bold")
    for col in ("ID", "Kind", "From", "→", "To"):
        table.add_column(col)
    for e in edges:
        table.add_row(e.id, e.kind, f"{escape(labels.get(e.from_id, '?'))} ({e.from_id[:12]}…)", "→",
                      f"{escape(labels.get(e.to_id, '?'))} ({e.to_id[:12]}…)")
    console.print(table)


command(app, "edge.add", human=_edge("added"))
command(app, "edge.list", human=_list)
command(app, "edge.retype", human=_edge("retyped"))
command(app, "edge.remove", human=removed)
