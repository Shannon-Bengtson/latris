"""Saved scenarios of every model type: list them, rename one.

A scenario is set and removed with its model type's own commands (``sd set-scenario``, ``bn set-scenario``,
``eq scenario``). What is the same for all of them is here.
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit
from latris.operations import scenarios as ops

app = typer.Typer(help="Saved scenarios of every model type: `list`, and `rename` one.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "formalise.scenarios"
console = Console()


@app.command("list")
@handle_cli_errors
def list_() -> None:
    """Every saved scenario, with the model type that holds it and whether a person has checked it."""
    rows = ops.list_scenarios()

    def human() -> None:
        if not rows:
            console.print("no saved scenarios")
        for r in rows:
            console.print(f"{r['id'].partition('_')[2][:10]}  {escape(r['name'])}  "
                          f"({escape(r['model_type_label'])}, {r['rung']})")

    emit(rows, human=human)


@app.command("rename")
@handle_cli_errors
def rename(
    scenario: str = typer.Argument(..., help="The scenario's name or ID."),
    new_name: str = typer.Argument(..., help="What to call it."),
) -> None:
    """Rename a saved scenario. What is recorded about it and the results that ran it stay with it."""
    renamed, sha = ops.rename_scenario(scenario, new_name)
    emit(renamed, commit_sha=sha, human=lambda: console.print(
        f"[green]renamed[/green] scenario to {escape(renamed.name)} · commit [cyan]{sha[:10]}[/cyan]"))
