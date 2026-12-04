"""CLI wiring for the provenance entries, and for ``latris provenance``.

One command group per kind of entry (``assumption``, ``decision``, ``exclusion``, ``question``,
``signoff``; ``challenge`` and ``evidence`` have their own modules). Each writes its own ``add`` and
takes ``list``, ``show``, ``edit``, ``close`` and ``remove`` from ``cli/_entry_verbs.py``, so the verbs
and the options (``--target``, ``--attribute``, ``--rationale``) are the same for every kind. Sessions
and predictions are logs of another sort and keep their one verb.
"""

from __future__ import annotations

from datetime import date, datetime

import typer
from rich.console import Console

from latris.cli._agent import CONFIRMED_BY_PERSON, require_person
from latris.cli._entry_verbs import ATTRIBUTE, TARGET, add_shared_verbs, added, print_lines
from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit
from latris.operations import provenance as ops
from latris.operations import provenance_view as view

console = Console()


# ---- everything recorded about a thing ----


@handle_cli_errors
def provenance(
    target: str = typer.Argument(
        None, help="A factor's label or ID, a link as 'From -> To', or another thing's ID. Omit for the register."
    ),
    attribute: str = typer.Option(None, "--attribute", "-a", help="Narrow to one claim about it (e.g. polarity)."),
    model: bool = typer.Option(False, "--model", help="What is recorded about the model as a whole."),
    kind: str = typer.Option(None, "--kind", "-k", help="In the register, only this kind of entry."),
    open_only: bool = typer.Option(False, "--open", help="In the register, leave out closed entries."),
) -> None:
    """Everything recorded about one thing: where it came from, whether a person has checked it, the
    reason for it, and each entry about it. With no target, the register of every entry in the project."""
    if target is None and not model:
        entries = view.register(kind, standing_only=open_only)

        def human() -> None:
            if not entries:
                console.print("[dim](no entries recorded)[/dim]")
                return
            print_lines(console, view.register_lines(entries))

        emit(entries, human=human)
        return
    found = view.block(target, attribute=attribute)
    emit(found, human=lambda: print_lines(console, view.block_lines(found)))


# ---- assumption ----

assumption_app = typer.Typer(help="Assumptions: what is taken as true without being shown.", no_args_is_help=True)


@assumption_app.command("add")
@handle_cli_errors
def assumption_add(
    statement: str = typer.Argument(..., help="The assumption being made."),
    rationale: str = typer.Option(None, "--rationale", "-r", help="Why this assumption holds."),
    target: str = TARGET,
    attribute: str = ATTRIBUTE,
) -> None:
    """Log a modelling assumption."""
    entry, sha = ops.add_entry("assumption", statement, rationale=rationale, target=target, attribute=attribute)
    added(console, entry, sha)


add_shared_verbs(assumption_app, "assumption", console, __name__)

# ---- decision ----

decision_app = typer.Typer(
    help="Decisions: what was chosen where something else could have been.",
    no_args_is_help=True,
)


@decision_app.command("add")
@handle_cli_errors
def decision_add(
    statement: str = typer.Argument(..., help="The decision taken."),
    rationale: str = typer.Option(..., "--rationale", "-r", help="Why this decision was taken."),
    target: str = TARGET,
    attribute: str = ATTRIBUTE,
) -> None:
    """Log an unforced modelling decision."""
    entry, sha = ops.add_entry("decision", statement, rationale=rationale, target=target, attribute=attribute)
    added(console, entry, sha)


add_shared_verbs(decision_app, "decision", console, __name__)

# ---- signoff ----

signoff_app = typer.Typer(help="Sign-offs: a named person, in a role, accepts the model or a part of it.",
                          no_args_is_help=True)


@signoff_app.command("add")
@handle_cli_errors
def signoff_add(
    statement: str = typer.Argument(None, help="What the sign-off covers (default: the thing named, or the model)."),
    role: str = typer.Option(..., "--role", help="The signer's role (e.g. 'Senior reviewer')."),
    target: str = TARGET,
    rationale: str = typer.Option(None, "--rationale", "-r", help="The signer's notes."),
    confirmed_by_person: bool = CONFIRMED_BY_PERSON,
) -> None:
    """Record a sign-off about the model, or about one thing in it. It stands while that thing is as it
    was when signed."""
    require_person(confirmed_by_person, "A sign-off")
    entry, sha = ops.record_signoff(target_id=target, role=role, scope=statement, notes=rationale)
    added(console, entry, sha, verb="recorded")


add_shared_verbs(signoff_app, "signoff", console, __name__)

# ---- session ----

session_app = typer.Typer(help="Record working/workshop sessions.", no_args_is_help=True)


@session_app.command("record")
@handle_cli_errors
def session_record(
    held_at: str = typer.Option(..., "--date", help="Date the session was held (YYYY-MM-DD)."),
    attendee: list[str] = typer.Option(
        None,
        "--attendee",
        "-a",
        help="Attendee name. Repeat for multiple attendees.",
    ),
    notes: str = typer.Option(None, "--notes", help="Short notes."),
    notes_file: str = typer.Option(
        None,
        "--notes-file",
        help="Path to a separate notes/transcript file (relative to project).",
    ),
) -> None:
    """Record a working or workshop session."""
    try:
        parsed_date: date = datetime.strptime(held_at, "%Y-%m-%d").date()
    except ValueError as exc:
        raise typer.BadParameter(f"--date must be YYYY-MM-DD, got {held_at!r}") from exc
    attendees = list(attendee or [])
    entry, sha = ops.record_session(
        parsed_date,
        attendees,
        notes=notes,
        notes_file=notes_file,
    )
    console.print(f"[green]recorded session[/green] [cyan]{entry.id}[/cyan] · commit [cyan]{sha[:10]}[/cyan]")


# ---- question ----

question_app = typer.Typer(help="Questions: what isn't settled, open until answered or abandoned.",
                           no_args_is_help=True)


@question_app.command("add")
@handle_cli_errors
def question_add(
    statement: str = typer.Argument(..., help="The open question."),
    rationale: str = typer.Option(None, "--rationale", "-r", help="Why it matters."),
    target: str = TARGET,
    attribute: str = ATTRIBUTE,
) -> None:
    """Log an unresolved question."""
    entry, sha = ops.add_entry("question", statement, rationale=rationale, target=target, attribute=attribute)
    added(console, entry, sha)


add_shared_verbs(question_app, "question", console, __name__)

# ---- exclusion ----

exclusion_app = typer.Typer(
    help="Exclusions: what was left out on purpose (scope boundaries, validity limits).",
    no_args_is_help=True,
)


@exclusion_app.command("add")
@handle_cli_errors
def exclusion_add(
    statement: str = typer.Argument(..., help="What is being excluded."),
    rationale: str = typer.Option(..., "--rationale", "-r", help="Why it's excluded."),
    target: str = TARGET,
    attribute: str = ATTRIBUTE,
) -> None:
    """Log a scope boundary, negative claim, or validity limit."""
    entry, sha = ops.add_entry("exclusion", statement, rationale=rationale, target=target, attribute=attribute)
    added(console, entry, sha)


add_shared_verbs(exclusion_app, "exclusion", console, __name__)

# ---- prediction ----

prediction_app = typer.Typer(
    help="Record predictions for future outcome-tracking.",
    no_args_is_help=True,
)


@prediction_app.command("add")
@handle_cli_errors
def prediction_add(
    statement: str = typer.Argument(..., help="The prediction."),
    horizon: str = typer.Option(
        ...,
        "--horizon",
        help="Time horizon (free-form, e.g. '6 months', 'by 2027-Q1').",
    ),
) -> None:
    """Record a prediction for future outcome-tracking."""
    entry, sha = ops.add_prediction(statement, horizon)
    console.print(f"[green]logged prediction[/green] [cyan]{entry.id}[/cyan] · commit [cyan]{sha[:10]}[/cyan]")


# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "evidence",
    "prediction_add": "test.outcomes",  # a claim to check against an outcome that has not arrived yet
    **{f"signoff_{verb}": "review" for verb in ("add", "list", "show", "close", "remove")},
}
