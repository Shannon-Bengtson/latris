"""``latris checkpoint`` — where an AI building a model stops and asks the person.

``show`` lists the six checkpoints (framing, structure, values, surprise, testing, audience) and the one open now,
with questions built from the model. ``record`` keeps the person's answers, ``skip`` carries on without
them (with a reason the report shows), ``pace just-build`` stops asking for the rest of the model. Built
from the operations' specs (``operations/specs/checkpoint.py``), as the routes are; this module holds how a
person reads them, and the open checkpoint other commands show an agent.
"""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._spec import command
from latris.operations import checkpoints as ops

app = typer.Typer(
    help="Checkpoints: what to ask the person at each phase (`show`), and their answers (`record`, `skip`, `pace`).",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "ai"
console = Console()

_STATE_TEXT = {
    "open": "[yellow]open — ask now[/yellow]",
    "answered": "[green]answered[/green]",
    "skipped": "[red]skipped[/red]",
    "not_reached": "[dim]not reached yet[/dim]",
    "not_needed": "[dim]not needed[/dim]",
    "not_asked": "[dim]not asked (just building)[/dim]",
}


def checkpoint_text(c: ops.Checkpoint) -> str:
    """An open checkpoint as rich text: what to ask, and how to record the answer."""
    lines = [f"[bold yellow]Checkpoint: {c.id}[/bold yellow] ({c.phase}) — {escape(c.why)}"]
    if c.before_asking:
        lines.append(f"  first: {escape(c.before_asking)}")
    lines += [f"  {i}. {escape(q)}" for i, q in enumerate(c.questions, 1)]
    lines.append(f"  [dim]{escape(c.how)}{' ' + escape(c.then) if c.then else ''}[/dim]")
    return "\n".join(lines)


def open_checkpoint_for_agent() -> ops.Checkpoint | None:
    """The open checkpoint when an AI agent is driving the CLI (people at a terminal aren't nagged)."""
    from latris.cli._agent import detected_agent

    if detected_agent() is None:
        return None
    try:
        return ops.open_checkpoint()
    except (OSError, ValueError, LookupError):
        return None


def _show(report: ops.CheckpointReport) -> None:
    console.print(f"pace: {'just build (no checkpoints)' if report.pace == 'just_build' else 'ask the person'}")
    for s in report.checkpoints:
        console.print(f"  {s.id:<10} {s.phase:<24} {_STATE_TEXT[s.state]}")
    if report.open:
        console.print("\n" + checkpoint_text(report.open))
    else:
        console.print("\n[green]Nothing to ask the person right now.[/green]")


def _done(word: str) -> Any:
    def human(entry: Any, sha: str | None) -> None:
        console.print(f"{word} {entry.checkpoint} [cyan]{entry.id}[/cyan] · commit [cyan]{(sha or '')[:10]}[/cyan]")

    return human


def _paced(r: Any, sha: str | None) -> None:
    console.print(f"[green]pace:[/green] {r.pace.replace('_', '-')} · commit [cyan]{(sha or '')[:10]}[/cyan]")


command(app, "checkpoint.show", human=_show)
command(app, "checkpoint.record", human=_done("[green]recorded[/green]"))
command(app, "checkpoint.skip", human=_done("[yellow]skipped[/yellow]"))
command(app, "checkpoint.pace", human=_paced)
