"""``latris finding …``: add, list, show, edit, remove and check-stale. A finding moves on the ladder with
`latris mature`. Built from the operations' specs (``operations/specs/finding.py``), as the routes are; this
module holds how a person reads them."""

from __future__ import annotations

import contextlib
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command
from latris.schema.ids import id_timestamp

app = typer.Typer(help="Model findings — analysis results and interpretations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "interpret.findings",
    "check_stale": "checks",
}
console = Console()

_MATURITY_STYLE = {"proposed": "yellow", "checked": "blue", "signed-off": "green"}


def _rung(f: Any) -> str:
    from latris.operations.maturity import RUNG_WORDS

    style = _MATURITY_STYLE.get(f.maturity, "")
    return f"[{style}]{RUNG_WORDS[f.maturity]}[/{style}]"


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _added(f: Any, sha: str | None) -> None:
    console.print(f"[green]recorded[/green] {f.category} finding [cyan]{f.id}[/cyan]{_sha(sha)}")


def _list(r: Any) -> None:
    if not r.findings:
        console.print("[dim](no findings match the filters)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("ID", style="dim", max_width=20)
    table.add_column("Category")
    table.add_column("Model")
    table.add_column("Rung")
    table.add_column("Statement", max_width=60)
    for f in r.findings:
        table.add_row(f.id[:20] + "…", f.category, f.model_type, _rung(f),
                      escape(f.statement[:60] + ("…" if len(f.statement) > 60 else "")))
    console.print(table)
    console.print(f"\n{r.count} finding(s).")


def _show(f: Any) -> None:
    console.print(f"[bold]ID:[/bold]        {f.id}")
    console.print(f"[bold]Category:[/bold]  {f.category}")
    console.print(f"[bold]Model:[/bold]     {f.model_type}")
    console.print(f"[bold]Rung:[/bold]      {_rung(f)}")
    console.print(f"[bold]Origin:[/bold]    {f.origin}")
    with contextlib.suppress(ValueError):  # an ID with no time in it
        console.print(f"[bold]Created:[/bold]   {id_timestamp(f.id).isoformat()}")
    if f.checked:
        console.print(f"[bold]Checked:[/bold]   {escape(f.checked.author.name)} ({f.checked.at.date().isoformat()})")
    if f.supersedes:
        console.print(f"[bold]Supersedes:[/bold] {', '.join(f.supersedes)}")
    console.print()
    console.print(f"[bold]Statement:[/bold] {escape(f.statement)}")
    if f.detail:
        console.print(f"\n[bold]Detail:[/bold]\n{escape(f.detail)}")
    if f.target_ids:
        console.print(f"\n[bold]Targets:[/bold]  {', '.join(f.target_ids[:10])}")
    if f.payload:
        console.print(f"\n[bold]Payload keys:[/bold] {', '.join(f.payload.keys())}")
    if f.stale:
        console.print("\n[yellow]May be stale: the model changed under it since it was recorded.[/yellow]")
    for line in f.failed_tests:
        console.print(f"\n[red]{escape(line)}[/red]")


def _edited(f: Any, sha: str | None) -> None:
    console.print(f"[green]edited[/green] finding [cyan]{f.id}[/cyan] (now {_rung(f)}){_sha(sha)}")


def _removed(f: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] finding [cyan]{f.id}[/cyan]{_sha(sha)}")


def _stale(r: Any) -> None:
    if not r.active:
        console.print("[dim](no active findings)[/dim]")
        return
    if not r.stale:
        console.print(f"[green]All {r.active} active finding(s) are current.[/green]")
        return
    console.print(f"[yellow]{len(r.stale)} finding(s) may be stale:[/yellow]\n")
    for f in r.stale:
        console.print(f"  • {escape(f.statement[:60])}…  ({f.id[:20]}…)")
    console.print("\nUse [bold]mature review <id>[/bold] to mark one checked, or `latris finding remove <id>` to "
                  "retract it.")


command(app, "finding.add", human=_added)
command(app, "finding.list", human=_list)
command(app, "finding.show", human=_show)
command(app, "finding.edit", human=_edited)
command(app, "finding.remove", human=_removed)
command(app, "finding.check-stale", human=_stale)
