"""``latris project …``: the project foundation. Built from the operations' specs
(``operations/specs/project.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._spec import command

app = typer.Typer(help="Inspect and update the project foundation.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "frame"
console = Console()

_FIELDS = ("name", "background", "boundary", "exclusions", "predictions", "coverage_dimensions",
           "granularity_level", "audience")


def _show(f: Any) -> None:
    console.print(f"[bold]modelling question:[/bold] {escape(f.statement)}")
    for field in _FIELDS:
        if getattr(f, field):
            console.print(f"[bold]{field.replace('_', ' ')}:[/bold] {escape(getattr(f, field))}")
    models = ", ".join(f.selected_model_types) if f.selected_model_types else "(none)"
    console.print(f"[bold]selected models:[/bold] {models}")
    console.print(f"[bold]schema version:[/bold] {f.schema_version}")
    if f.created:
        console.print(f"[bold]created:[/bold] {f.created}")
        console.print(f"[bold]updated:[/bold] {f.updated}")


def _changed(what: str) -> Any:
    def human(f: Any, sha: str | None) -> None:
        note = f" ([cyan]{sha[:10]}[/cyan])" if sha else " (nothing changed)"
        models = ", ".join(f.selected_model_types) or "(none)"
        console.print(f"[green]{what}[/green]{note} · model types: {models}")

    return human


command(app, "project.show", human=_show)
command(app, "project.set-question", human=_changed("updated question"))
command(app, "project.set", human=_changed("set"))
command(app, "project.update", human=_changed("updated"))
command(app, "project.select-models", human=_changed("selected"))
command(app, "project.choose", human=_changed("chose"))
command(app, "project.revise", human=_changed("revised the reason for"))
command(app, "project.retire", human=_changed("retired"))
