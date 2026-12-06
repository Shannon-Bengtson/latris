"""``latris results …``: recorded results (what reports show from simulations, queries and sensitivity runs).
Built from the operations' specs (``operations/specs/results.py``), as the routes are; this module holds how a
person reads them."""

from __future__ import annotations

import json
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._entry_verbs import print_block
from latris.cli._spec import command

app = typer.Typer(
    help="Recorded analysis results (simulations, scenarios, Monte Carlo, BN queries) and which ones reports show.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "analyse",
    "hide": "communicate.report",
    "unhide": "communicate.report",
}
console = Console()


def _list(r: Any) -> None:
    if not r.results:
        console.print("No recorded results yet. `sd simulate`, `bn query` and the sensitivity commands record them.")
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("Run", "Kind", "Date", "Status", "Summary"):
        table.add_column(col)
    for row in r.results:
        status = "hidden" if row.hidden else "in reports" if row.in_reports else "superseded"
        if row.out_of_date:
            status += ", [yellow]out of date[/yellow]"
        table.add_row(row.run.id.split("_", 1)[-1][:10], row.run.result_kind, row.date, status,
                      escape(row.run.output_summary[:140]))
    console.print(table)


def _show(r: Any) -> None:
    console.print(f"[bold]{r.run.result_kind}[/bold] · {r.run.id}\n{escape(r.run.output_summary)}\n")
    console.print(escape(json.dumps(r.result, indent=1)[:20000]))
    print_block(console, r.run.id)


def _hidden(r: Any, sha: str | None) -> None:
    verb = "hidden from reports" if r.hidden else "shown in reports"
    tail = f" · commit [cyan]{sha[:10]}[/cyan]" if sha else " (no change)"
    console.print(f"[green]{verb}[/green] {r.result_kind} {r.run_id.split('_', 1)[-1][:10]}{tail}")


command(app, "results.list", human=_list)
command(app, "results.show", human=_show)
command(app, "results.hide", human=_hidden)
command(app, "results.unhide", human=_hidden)
