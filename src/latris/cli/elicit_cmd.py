"""``latris elicit …``: expert elicitation sessions. Built from the operations' specs
(``operations/specs/elicit.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Expert elicitation sessions.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "references",
    "finalise": "formalise.values",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _started(s: Any, sha: str | None) -> None:
    console.print(f"Started session [cyan]{s.id[:20]}…[/cyan] ({escape(s.protocol.name)}){_sha(sha)}")


def _round(s: Any, sha: str | None) -> None:
    r = s.raw_responses[-1]
    who = r.expert.name if r.expert else (r.anonymised_id or "an anonymous expert")
    console.print(f"Added round {r.round} from {escape(who)}{_sha(sha)}")


def _aggregated(s: Any, sha: str | None) -> None:
    console.print(f"Aggregated session [cyan]{s.id[:20]}…[/cyan]{_sha(sha)}")


def _finalised(s: Any, sha: str | None) -> None:
    console.print(f"Finalised session [cyan]{s.id[:20]}…[/cyan]{_sha(sha)}")


def _list(entries: Any) -> None:
    if not entries:
        console.print("[dim](no elicitation sessions)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("ID", style="cyan")
    table.add_column("File")
    for e in entries:
        table.add_row(e.id[:25] + "…", escape(e.file_path))
    console.print(table)


def _show(session: Any) -> None:
    console.print(f"[bold]id:[/bold] {session.id}")
    console.print(f"[bold]phase:[/bold] {session.phase}")
    console.print(f"[bold]held_at:[/bold] {session.held_at}")
    console.print(f"[bold]facilitator:[/bold] {escape(session.facilitator.name)}")
    console.print(f"[bold]protocol:[/bold] {session.protocol.name}")
    console.print(f"[bold]experts:[/bold] {escape(', '.join(e.name for e in session.experts))}")
    console.print("[bold]targets:[/bold]")
    for ta in session.target_attributes:
        console.print(f"  • {ta.target_id}/{escape(ta.attribute)}")
    console.print(f"[bold]responses:[/bold] {len(session.raw_responses)}")
    if session.aggregated_result:
        console.print(f"[bold]aggregated:[/bold] {escape(str(session.aggregated_result))}")
    if session.confidence_summary:
        console.print(f"[bold]confidence:[/bold] {escape(session.confidence_summary)}")


command(app, "elicit.start", human=_started)
command(app, "elicit.round", human=_round)
command(app, "elicit.aggregate", human=_aggregated)
command(app, "elicit.finalise", human=_finalised)
command(app, "elicit.list", human=_list)
command(app, "elicit.show", human=_show)
