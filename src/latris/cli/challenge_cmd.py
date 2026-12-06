"""``latris challenge …``: built from the operations' specs (``operations/specs/challenge.py``), as the routes
are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console

from latris.cli._entry_verbs import add_shared_verbs, added
from latris.cli._spec import command

app = typer.Typer(
    help="Challenges: someone disputes a thing, or one claim about it. Add one, discuss it, close it.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "review"
console = Console()


def _turn(ch: Any, sha: str | None) -> None:
    console.print(f"[green]added turn[/green] to {ch.id} (now {len(ch.conversation)} turn(s))"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


command(app, "challenge.add", human=added(console, "opened"))
command(app, "challenge.turn", human=_turn)
add_shared_verbs(app, "challenge", console)
