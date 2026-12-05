"""``latris attr set``: a node's or link's description or confidence. Built from the operation's spec
(``operations/specs/attr.py``), as its route is."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console

from latris.cli._spec import command

app = typer.Typer(help="Set attribute values on a target.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "build.structure"
console = Console()


def _set(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {r.attribute} on [cyan]{r.target_id}[/cyan]"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


command(app, "attr.set", human=_set)
