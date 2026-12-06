"""``latris scenario …``: saved scenarios of every model type. Built from the operations' specs
(``operations/specs/scenario.py``), as the routes are; this module holds how a person reads them.

A scenario is set and removed with its model type's own commands (``sd set-scenario``, ``bn set-scenario``,
``eq scenario``). What is the same for all of them is here.
"""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._spec import command

app = typer.Typer(help="Saved scenarios of every model type: `list`, and `rename` one.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "formalise.scenarios"
console = Console()


def _list(rows: Any) -> None:
    if not rows:
        console.print("no saved scenarios")
    for r in rows:
        console.print(f"{r.id.partition('_')[2][:10]}  {escape(r.name)}  ({escape(r.model_type_label)}, {r.rung})")


def _renamed(renamed: Any, sha: str | None) -> None:
    console.print(f"[green]renamed[/green] scenario to {escape(renamed['name'])}"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


command(app, "scenario.list", human=_list)
command(app, "scenario.rename", human=_renamed)
