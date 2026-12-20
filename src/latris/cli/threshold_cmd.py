"""``latris threshold …``: the numbers a decision turns on. Built from the operations' specs
(``operations/specs/threshold.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._spec import command

app = typer.Typer(help="Decision thresholds: the numbers the decision turns on. `add`, `list`, `show`, `remove`.",
                  no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "frame.question"
console = Console()

NOTHING_RECORDED = "no source or reasoning recorded"


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _rests_on(t: Any) -> str:
    parts = [f"{n} {word if n == 1 else plural}" for n, word, plural in (
        (t.evidence, "source", "sources"), (t.assumptions, "assumption", "assumptions"),
        (t.decisions, "decision", "decisions")) if n]
    return ", ".join(parts) if parts else NOTHING_RECORDED


def _list(rows: Any) -> None:
    if not rows:
        console.print("no decision thresholds (`latris threshold add <factor> above|below <value>`)")
    for t in rows:
        console.print(f"{t.id.partition('_')[2][:10]}  {escape(t.statement)}  ({t.rung}; {_rests_on(t)})")


def _show(t: Any) -> None:
    console.print(f"[bold]{escape(t.statement)}[/bold]")
    if t.description:
        console.print(f"  {escape(t.description)}")
    console.print(f"  ID: {t.id}")
    console.print(f"  Origin: {t.origin} · {t.rung}")
    console.print(f"  Rests on: {_rests_on(t)} (`latris provenance {t.id}`)")


def _added(t: Any, sha: str | None) -> None:
    console.print(f"[green]added[/green] decision threshold [bold]{escape(t.statement)}[/bold] ({t.id}){_sha(sha)}")
    console.print("  [dim]Say where the number comes from, naming it by that ID: `latris evidence add <id> value "
                  "<key>`, `latris assumption add \"…\" --target <id>` or `latris decision add \"…\" --target "
                  "<id>`.[/dim]")


def _removed(t: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] decision threshold {t.id}{_sha(sha)}")


command(app, "threshold.list", human=_list)
command(app, "threshold.show", human=_show)
command(app, "threshold.add", human=_added)
command(app, "threshold.remove", human=_removed)
