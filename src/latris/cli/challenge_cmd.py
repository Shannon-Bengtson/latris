from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from latris.cli._agent import CONFIRMED_BY_PERSON, require_person
from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit, json_mode
from latris.operations import challenges as ops
from latris.schema.ids import id_timestamp

app = typer.Typer(
    help="Open, discuss, and resolve challenges against model elements.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "review"
console = Console()


@app.command("open")
@handle_cli_errors
def open_(
    target: str = typer.Argument(
        ..., help="What to challenge: a factor (label or ID) or a link ('From -> To' or its edge ID)."
    ),
    argument: str = typer.Argument(..., help="The argument against the target."),
    attribute: str = typer.Option(
        None,
        "--attribute",
        "-a",
        help="Specific attribute under challenge (e.g. 'polarity'). "
        "If set and the attribute exists, its maturity flips to 'challenged'.",
    ),
) -> None:
    """Open a challenge against a model element."""
    ch, sha = ops.open_challenge(target, argument, attribute=attribute)
    console.print(f"[green]opened[/green] challenge [cyan]{ch.id}[/cyan] · commit [cyan]{sha[:10]}[/cyan]")


@app.command("resolve")
@handle_cli_errors
def resolve(
    challenge: str = typer.Argument(..., help="Challenge ID or prefix."),
    state: str = typer.Option(
        ...,
        "--state",
        "-s",
        help="Terminal state: " + " | ".join(ops.TERMINAL_STATES),
    ),
    rationale: str = typer.Option(
        None,
        "--rationale",
        "-r",
        help="Why this outcome was reached.",
    ),
    confirmed_by_person: bool = CONFIRMED_BY_PERSON,
) -> None:
    """Close a challenge with a terminal state."""
    require_person(confirmed_by_person, "Resolving a challenge")
    ch, sha = ops.resolve_challenge(challenge, state, rationale=rationale)  # type: ignore[arg-type]
    console.print(f"[green]resolved[/green] {ch.id} → [bold]{state}[/bold] · commit [cyan]{sha[:10]}[/cyan]")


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


@app.command("list")
@handle_cli_errors
def list_() -> None:
    """List all challenges."""
    entries = ops.list_challenges()
    if json_mode():
        emit(entries, human=lambda: None)
        return
    if not entries:
        console.print("[dim](no challenges yet)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("ID")
    table.add_column("State")
    table.add_column("Target")
    table.add_column("Attribute")
    table.add_column("Argument")
    for c in entries:
        state_style = "green" if c.state == "open" else "dim"
        table.add_row(
            c.id,
            f"[{state_style}]{c.state}[/{state_style}]",
            c.target_id[:20] + "…",
            c.attribute or "—",
            (c.statement[:60] + "…") if len(c.statement) > 60 else c.statement,
        )
    console.print(table)


@app.command("show")
@handle_cli_errors
def show(
    challenge: str = typer.Argument(..., help="Challenge ID or prefix."),
) -> None:
    """Show a single challenge with its full conversation."""
    ch = ops.get_challenge(challenge)
    console.print(f"[bold]id:[/bold] {ch.id}")
    console.print(f"[bold]state:[/bold] {ch.state}")
    console.print(f"[bold]target:[/bold] {ch.target_id}")
    if ch.attribute:
        console.print(f"[bold]attribute:[/bold] {ch.attribute}")
    console.print(f"[bold]argument:[/bold] {ch.statement}")
    by = ch.author.name + (f" (proposed by {ch.agent or 'AI'})" if ch.origin == "ai-proposed" else "")
    console.print(f"[bold]opened:[/bold] {id_timestamp(ch.id).isoformat()} by {by}")
    if ch.closed:
        console.print(f"[bold]resolved:[/bold] {ch.closed.at.isoformat()} by {ch.closed.author.name}")
        if ch.closed.rationale:
            console.print(f"[bold]rationale:[/bold] {ch.closed.rationale}")
    if ch.conversation:
        console.print("[bold]conversation:[/bold]")
        for i, t in enumerate(ch.conversation, 1):
            speaker = getattr(t.speaker, "name", None) or getattr(t.speaker, "model_id", "?")
            console.print(f"  {i}. [{t.at.isoformat()}] {speaker}: {t.message}")
