from __future__ import annotations

import typer
from rich.console import Console

from latris.cli._entry_verbs import ATTRIBUTE, TARGET, add_shared_verbs, added
from latris.cli._errors import handle_cli_errors
from latris.operations import challenges as ops
from latris.operations import provenance as entries

app = typer.Typer(
    help="Challenges: someone disputes a thing, or one claim about it. Add one, discuss it, close it.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "review"
console = Console()


@app.command("add")
@handle_cli_errors
def add(
    statement: str = typer.Argument(..., help="The argument against the target."),
    target: str = TARGET,
    attribute: str = ATTRIBUTE,
    rationale: str = typer.Option(None, "--rationale", "-r", help="Why it is worth raising."),
) -> None:
    """Open a challenge against the model, a thing in it, or one claim about that thing."""
    ch, sha = entries.add_entry("challenge", statement, rationale=rationale, target=target, attribute=attribute)
    added(console, ch, sha, verb="opened")


@app.command("turn")
@handle_cli_errors
def turn(
    challenge: str = typer.Argument(..., help="Challenge ID or prefix."),
    message: str = typer.Argument(..., help="Your turn in the conversation."),
) -> None:
    """Append a conversation turn to an open challenge."""
    ch, sha = ops.add_turn(challenge, message)
    console.print(
        f"[green]added turn[/green] to {ch.id} (now {len(ch.conversation)} turn(s)) · commit [cyan]{sha[:10]}[/cyan]"
    )


add_shared_verbs(app, "challenge", console, __name__)
