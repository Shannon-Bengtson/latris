"""``latris node …``: the model map's factors. Built from the operations' specs (``operations/specs/node.py``),
as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Create, list, rename, remove nodes.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "build.structure"
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _node(verb: str) -> Any:
    def human(e: Any, sha: str | None) -> None:
        console.print(f"[green]{verb}[/green] {e.kind} [bold]{escape(e.label)}[/bold] ([cyan]{e.id}[/cyan]){_sha(sha)}")

    return human


def _list(entities: list[Any]) -> None:
    if not entities:
        console.print("[dim](no nodes yet — add one with `latris node add ...`)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("ID", "Kind", "Label"):
        table.add_column(col)
    for e in entities:
        table.add_row(e.id, e.kind, escape(e.label))
    console.print(table)


def _show(e: Any) -> None:
    from latris.schema.ids import id_timestamp

    console.print(f"[bold]id:[/bold] {e.id}")
    console.print(f"[bold]kind:[/bold] {e.kind}")
    console.print(f"[bold]label:[/bold] {escape(e.label)}")
    console.print(f"[bold]created:[/bold] {id_timestamp(e.id).isoformat()}")


def removed(r: Any, sha: str | None) -> None:
    """What a removal took (shared with ``edge remove``)."""
    parts = [f"{len(r.node_ids)} node(s)"] if r.node_ids else []
    parts.append(f"{len(r.edge_ids)} edge(s)")
    console.print(f"[green]removed[/green] {' + '.join(parts)}{_sha(sha)}")
    for line in r.records_left:
        console.print(f"  [yellow]kept as history, now about nothing:[/yellow] {escape(line)}")


command(app, "node.add", human=_node("added"))
command(app, "node.list", human=_list)
command(app, "node.show", human=_show)
command(app, "node.rename", human=_node("renamed"))
command(app, "node.retype", human=_node("retyped"))
command(app, "node.remove", human=removed)
command(app, "node.remove-many", human=removed)
