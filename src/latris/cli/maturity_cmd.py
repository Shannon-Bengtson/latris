"""``latris mature …``: the ladder, from the command line. Built from the operations' specs
(``operations/specs/mature.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._spec import command

app = typer.Typer(
    help="Move a thing on the ladder: proposed, checked (review), signed off (approve).", no_args_is_help=True
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "review"
console = Console()

_WORDS = {"proposed": "[dim]proposed[/dim]", "checked": "[blue]checked[/blue]",
          "signed-off": "[green]signed off[/green]"}


def _moved(r: Any, sha: str | None) -> None:
    done = f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""
    value = f" ({escape(r.attribute)})" if getattr(r, "attribute", None) else ""
    console.print(f"{_WORDS.get(r.level, r.level)} [cyan]{escape(r.target)}{value}[/cyan]{done}")


command(app, "mature.propose", human=_moved)
command(app, "mature.review", human=_moved)
command(app, "mature.approve", human=_moved)
