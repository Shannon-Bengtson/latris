"""``latris data bind`` and ``latris data binding …``: which data measures which factor. Built from the
operations' specs (``operations/specs/_data_bindings.py``), as the routes are; this module holds how a
person reads them. ``cli/data_cmd.py`` registers it on the ``data`` group."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._spec import command

console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _standing(b: Any) -> str:
    """Where a binding stands, and what is wrong with it when something is."""
    said = "accepted" if b.accepted else b.rung
    if b.factor is None:
        said += "; [red]its factor is no longer in the model[/red]"
    if b.dataset is None:
        said += "; [red]its data is no longer there[/red]"
    elif b.column_present is False:
        said += f"; [red]{escape(b.dataset)} no longer has column {escape(b.column)}[/red]"
    return said


def _list(rows: Any) -> None:
    if not rows:
        console.print("no bindings (`latris data bind <factor> <recipe>/<output> --column NAME`)")
    for b in rows:
        console.print(f"{b.id.partition('_')[2][:10]}  {escape(b.statement)}  ({_standing(b)})")


def _bound(b: Any, sha: str | None) -> None:
    if getattr(b, "changed", False):
        console.print(f"[green]changed[/green] the binding to [bold]{escape(b.statement)}[/bold] ({b.id}){_sha(sha)}")
        console.print("  [dim]The factor was bound already: this is that binding, with what was recorded about it. "
                      "It is no longer checked, and a sign-off about it no longer stands.[/dim]")
    else:
        console.print(f"[green]bound[/green] [bold]{escape(b.statement)}[/bold] ({b.id}){_sha(sha)}")
    console.print("  [dim]Analyses and tests of this data now read that column for the factor. Accept it with a "
                  "sign-off naming it by that ID: `latris signoff add \"…\" --role \"…\" --target <id>`.[/dim]")


def _removed(b: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] binding {b.id}{_sha(sha)}")


def read_line(bindings: Any) -> str | None:
    """The line an analysis prints when it read columns from bindings: which factors, and their columns.
    ``bindings`` is the answer's list (dicts, or the declared model's rows). None when it read none."""
    rows = [b if isinstance(b, dict) else b.model_dump() for b in bindings or []]
    if not rows:
        return None
    said = ", ".join(f"{escape(b['factor'])} ({escape(b['column'])})" for b in rows)
    return f"[dim]Columns read from bindings (`latris data binding list`): {said}[/dim]"


def register(app: typer.Typer) -> None:
    """Add ``bind`` and the ``binding`` group to the ``data`` app."""
    binding_app = typer.Typer(help="Bindings: which data measures which factor. `list`, `remove`; make one with "
                                   "`latris data bind`.", no_args_is_help=True)
    app.add_typer(binding_app, name="binding")
    command(app, "data.bind", human=_bound)
    command(binding_app, "data.binding.list", human=_list)
    command(binding_app, "data.binding.remove", human=_removed)
