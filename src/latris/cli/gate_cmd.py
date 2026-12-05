"""`latris gate`: can the model move on to the next stage, and what is left?"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "checks"
console = Console()

_LIGHT = {"green": "[green]●[/green]", "yellow": "[yellow]●[/yellow]", "red": "[red]●[/red]"}


@handle_cli_errors
def gate(
    stage: str = typer.Argument(
        None, help="The stage the gate leads into (build, formalise, analyse, test, interpret, communicate). "
        "Default: every gate, in order."
    ),
    model_type: str = typer.Option(
        None, "--model-type", "-m", help="Model type to check (default: every model type the project is)."
    ),
) -> None:
    """Can the model move on? Each gate's light (green: nothing left; yellow: items left, none blocking; red: one
    blocks, or an earlier gate is red) and what is left, each with how to fix it.

    `latris gate communicate` is the handover check: is the model ready to hand to a board? A gate named
    exits 1 while anything is left; with no stage, every gate, exiting 1 while one is red.
    """
    from dataclasses import asdict

    from latris.cli.checkpoint_cmd import checkpoint_text, open_checkpoint_for_agent
    from latris.operations import gates

    found = gates.gates() if stage is None else [gates.gate(stage, model_type=model_type)]
    checkpoint = open_checkpoint_for_agent() if stage is not None else None  # the person may still have a say

    def human() -> None:
        for g in found:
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
        if checkpoint:
            console.print("\n" + checkpoint_text(checkpoint), highlight=False)

    payload = [asdict(g) for g in found] if stage is None else asdict(found[0])
    if checkpoint:
        payload = {**payload, "checkpoint": asdict(checkpoint)}
    emit(payload, human=human)
    if stage is None and any(g.light == "red" for g in found):
        raise typer.Exit(code=1)
    if stage is not None and found[0].items:
        raise typer.Exit(code=1)
