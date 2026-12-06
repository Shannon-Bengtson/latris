"""``latris mapping …``: which factors and links are in which model type's view. Built from the operations'
specs (``operations/specs/mapping.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Map model-map elements to formal views.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "build.structure",
    "mapping_approve": "ai",
}
console = Console()


def _short(s: str) -> str:
    return s[:25] + ("…" if len(s) > 25 else "")


def _added(m: Any, sha: str | None) -> None:
    console.print(f"Mapped [cyan]{_short(m.l2_id)}[/cyan] → {m.l3_view}")


def _left_out(x: Any, sha: str | None) -> None:
    note = f" ([cyan]{sha[:10]}[/cyan])" if sha else ""
    console.print(f"Left [cyan]{x.l2_id}[/cyan] out of {x.l3_view}{note}", highlight=False)


def _approved(m: Any, sha: str | None) -> None:
    console.print(f"Approved mapping [cyan]{_short(m.l2_id)}[/cyan] ↔ {m.l3_view}")


def _list(r: Any) -> None:
    for x in r.left_out:
        why = f" — {x.rationale}" if x.rationale else ""
        console.print(f"left out of {x.l3_view}: [cyan]{x.l2_id}[/cyan]{why}", highlight=False)
    if not r.mappings:
        console.print("[dim](no mappings)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    for column in ("L2 ID", "View", "L3 ID", "Origin", "Checked"):
        table.add_column(column, style="cyan" if column == "L2 ID" else None)
    for m in r.mappings:
        table.add_row(_short(m.l2_id), m.l3_view, _short(m.l3_id), m.origin,
                      m.checked.author.name if m.checked else "[dim]not yet[/dim]")
    console.print(table)


command(app, "mapping.add", human=_added)
command(app, "mapping.leave-out", human=_left_out)
command(app, "mapping.list", human=_list)
command(app, "mapping.approve", human=_approved)
