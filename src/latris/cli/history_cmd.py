"""``latris log``, ``status``, ``diff``: the project's history and what changed, semantically.

Built from the operations' specs (``operations/specs/log.py``, ``status.py``, ``diff.py``), as the routes are;
this module holds how a person reads them.
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.markup import escape

console = Console()

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "versions"


def show_log(entries: list[Any]) -> None:
    if not entries:
        console.print("[dim](no commits yet)[/dim]")
        return
    for c in entries:
        console.print(f"[cyan]{c.sha[:10]}[/cyan] [dim]{c.date[:10]}[/dim] [magenta]{escape(c.author)}[/magenta] · "
                      f"{escape(c.subject)}")


def show_status(changes: Any) -> None:
    if not changes.events:
        console.print("[green]clean[/green] — no uncommitted changes.")
        return
    show_changes(changes, header="uncommitted changes")


def show_changes(changes: Any, header: str | None = None) -> None:
    console.print(f"[bold]{escape(header or changes.of)}:[/bold]")
    if not changes.events:
        console.print("[dim](no changes)[/dim]")
        return
    for ev in changes.events:
        console.print(f"  • {escape(ev.summary)}")
