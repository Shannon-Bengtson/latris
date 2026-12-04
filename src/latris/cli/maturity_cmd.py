"""The ladder, from the command line: put a thing back to proposed, mark it checked, sign it off.

One ladder for everything (``operations/maturity.py``; docs/engineering/PROVENANCE.md → "One ladder"):
``review`` records your check, ``approve`` writes a sign-off, ``propose`` clears the check and
withdraws a sign-off that stands.
"""

from __future__ import annotations

import typer
from rich.console import Console

from latris.cli._agent import CONFIRMED_BY_PERSON, require_person
from latris.cli._errors import handle_cli_errors
from latris.operations import maturity as ops

app = typer.Typer(
    help="Move a thing on the ladder: proposed, checked (review), signed off (approve).", no_args_is_help=True
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "review"
console = Console()


@app.command("propose")
@handle_cli_errors
def propose_cmd(
    target: str = typer.Argument(..., help="Entity/edge/finding/mapping/milestone/lineage-node ID or label."),
) -> None:
    """Put the target back to proposed: clear its check, and withdraw a sign-off about it that stands."""
    new_level, sha = ops.propose(target)
    console.print(f"[dim]proposed[/dim] [cyan]{target}[/cyan] · commit [cyan]{sha[:10]}[/cyan]")


@app.command("review")
@handle_cli_errors
def review_cmd(
    target: str = typer.Argument(..., help="Entity/edge/finding/mapping/milestone/lineage-node ID or label."),
    confirmed_by_person: bool = CONFIRMED_BY_PERSON,
) -> None:
    """Mark the target checked: you have looked at it and it is right as recorded."""
    require_person(confirmed_by_person, "Marking something checked")
    new_level, sha = ops.mark_checked(target)
    console.print(f"[blue]checked[/blue] [cyan]{target}[/cyan] · commit [cyan]{sha[:10]}[/cyan]")


@app.command("approve")
@handle_cli_errors
def approve_cmd(
    target: str = typer.Argument(..., help="Entity/edge/finding/mapping/milestone/lineage-node ID or label."),
    role: str = typer.Option("Reviewer", "--role", "-r", help="Your role in signing it off (defaults to 'Reviewer')."),
    scope: str = typer.Option("Model", "--statement", "-s", help="What the sign-off covers (defaults to 'Model')."),
    notes: str = typer.Option(None, "--rationale", help="The signer's notes."),
    confirmed_by_person: bool = CONFIRMED_BY_PERSON,
) -> None:
    """Sign the target off: a sign-off with your name and role. It stands until the target changes."""
    require_person(confirmed_by_person, "Signing something off")
    new_level, sha = ops.approve(target, role=role, scope=scope, notes=notes)
    console.print(f"[green]signed off[/green] [cyan]{target}[/cyan] · commit [cyan]{sha[:10]}[/cyan]")
