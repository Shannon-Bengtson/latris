"""`latris gate`: can the model move on to the next stage, and what is left?

Built from the operation's spec (``operations/specs/gate.py``), as the route is; this module holds how a person
reads it.
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.markup import escape

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "checks"
console = Console()

_LIGHT = {"green": "[green]●[/green]", "yellow": "[yellow]●[/yellow]", "red": "[red]●[/red]"}


def show_gates(result: Any) -> None:
    from latris.cli.checkpoint_cmd import checkpoint_text

    for g in result if isinstance(result, list) else [result]:
        console.print(f"{_LIGHT[g.light]} [bold]{g.from_stage} → {g.to_stage}[/bold]: {escape(g.summary)}",
                      highlight=False)
        for i, item in enumerate(g.items, 1):
            console.print(f"   [yellow]{i}.[/yellow] {escape(item.message)}", highlight=False)
            for ex in item.examples:
                console.print(f"        · {ex}", markup=False, highlight=False)
            if item.count > len(item.examples) and item.examples:
                console.print(f"        · … and {item.count - len(item.examples)} more", highlight=False)
            if item.fix or item.command:
                console.print(f"      [dim]fix: {escape(item.fix)}"
                              + (f" — {escape(item.command)}" if item.command else "") + "[/dim]", highlight=False)
    checkpoint = getattr(result, "checkpoint", None)
    if checkpoint:
        console.print("\n" + checkpoint_text(checkpoint), highlight=False)
