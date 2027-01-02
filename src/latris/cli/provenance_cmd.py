"""CLI wiring for the provenance entries, and for ``latris provenance``.

One command group per kind of entry (``assumption``, ``decision``, ``exclusion``, ``question``,
``signoff``; ``challenge`` and ``evidence`` have their own modules). Each is built from the operations' specs
(``operations/specs/<kind>.py``), as the routes are: the kind's own ``add``, and ``list``, ``show``, ``edit``,
``close`` and ``remove`` from ``operations/specs/_entries.py``, so the verbs and the options (``--target``,
``--attribute``, ``--rationale``) are the same for every kind. Sessions and predictions are logs of another
sort and keep their own verbs. This module holds how a person reads them.
"""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._entry_verbs import add_shared_verbs, added, print_lines
from latris.cli._spec import command
from latris.operations import provenance_view as view

console = Console()

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
# Each command's spec carries its own step; this says the same for a reader of this module.
PLACE = {
    "*": "references",
    # A claim to check against an outcome that has not arrived yet, and the outcome when it does.
    **{f"prediction_{verb}": "test.outcomes" for verb in ("add", "list", "resolve")},
    **{f"signoff_{verb}": "review" for verb in ("add", "list", "show", "close", "remove")},
}


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


# ---- everything recorded about a thing ----


def show_provenance(found: Any) -> None:
    """``latris provenance``: a thing's block, or the register."""
    if isinstance(found, list):
        if not found:
            console.print("[dim](no entries recorded)[/dim]")
            return
        print_lines(console, view.register_lines(found))
        return
    print_lines(console, view.block_lines(found))


# ---- the kinds of entry ----


def _group(kind: str, help: str, verb: str = "logged") -> typer.Typer:  # noqa: A002
    app = typer.Typer(help=help, no_args_is_help=True)
    command(app, f"{kind}.add", human=added(console, verb))
    add_shared_verbs(app, kind, console)
    return app


assumption_app = _group("assumption", "Assumptions: what is taken as true without being shown.")
decision_app = _group("decision", "Decisions: what was chosen where something else could have been.")
signoff_app = _group("signoff", "Sign-offs: a named person, in a role, accepts the model or a part of it.",
                     "recorded")
question_app = _group("question", "Questions: what isn't settled, open until answered or abandoned.")
exclusion_app = _group("exclusion", "Exclusions: what was left out on purpose (scope boundaries, validity limits).")

# ---- contribution ----

# What was said in a session (`latris session answer` records one): listed, shown and closed here, never
# added, edited or removed (schema/provenance.VERBS_NOT_FOR).
contribution_app = typer.Typer(help="Contributions: what was said in a session's activities.", no_args_is_help=True)
add_shared_verbs(contribution_app, "contribution", console)

# ---- prediction ----

prediction_app = typer.Typer(
    help="Tests against outcomes: claims about the world written down before the outcome is known, and "
         "what happened.",
    no_args_is_help=True,
)


def _claim_line(d: dict) -> str:
    said = f"  [dim]{escape(d['claim'])}[/dim]" if d["claim"] else ""
    due = f" · due {d['due']}" if d["due"] else ""
    state = d["resolution"] + (" · [yellow]past its due date[/yellow]" if d["overdue"] else "")
    found = f"\n    {escape(d['found'])}" if d["found"] else ""
    return (f"[bold]{state}[/bold]  {escape(d['statement'])}{said}  [cyan]{d['id']}[/cyan]\n"
            f"    {escape(d['horizon'])}{due}{found}")


def _listed(register: Any) -> None:
    for d in register.predictions:
        console.print(_claim_line(d.model_dump(mode="json")))
    console.print(register.summary)


def _resolved(d: Any, sha: str | None) -> None:
    console.print(_claim_line(d.model_dump(mode="json")))
    console.print(f"[green]recorded[/green]{_sha(sha)}")


command(prediction_app, "prediction.add",
        human=lambda p, sha: console.print(f"[green]logged prediction[/green] [cyan]{p.id}[/cyan]{_sha(sha)}"))
command(prediction_app, "prediction.list", human=_listed)
command(prediction_app, "prediction.resolve", human=_resolved)
