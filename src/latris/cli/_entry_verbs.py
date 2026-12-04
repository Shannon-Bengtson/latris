"""The verbs every kind of provenance entry shares: ``list``, ``show``, ``edit``, ``close``, ``remove``.

Each kind's command group (``latris assumption``, ``latris decision``, ...) writes its own ``add``, which
takes what that kind needs, and gets the rest from here, so they are spelled and behave the same for
every kind. A kind that doesn't have a verb says why in ``schema/provenance.VERBS_NOT_FOR``;
``tests/cli/test_entry_verbs.py`` checks every other pair exists.
"""

from __future__ import annotations

from collections.abc import Callable

import typer
from rich.console import Console

from latris.cli._agent import CONFIRMED_BY_PERSON, require_person
from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit
from latris.operations import provenance as ops
from latris.operations import provenance_view as view
from latris.schema.provenance import ENTRY_VERBS, VERBS_NOT_FOR, entry_kind_named

TARGET_HELP = (
    "What it's about: a factor's label or ID, a link as 'From -> To', a source's key, a dataset's or scenario's name, "
    "or another thing's ID (a result, a finding). Where a name is two things, say which: dataset:Survey. "
    "Omit for the model."
)
ATTRIBUTE_HELP = "The one claim about the target it concerns (e.g. polarity, description)."

TARGET = typer.Option(None, "--target", "-t", help=TARGET_HELP)
ATTRIBUTE = typer.Option(None, "--attribute", "-a", help=ATTRIBUTE_HELP)


def print_lines(console: Console, lines: list[str]) -> None:
    for line in lines:
        console.print(line, markup=False, highlight=False, soft_wrap=True)


def print_block(console: Console, target_id: str) -> None:
    """A thing's provenance block, where the thing is shown: how it came to be, whether a person has
    checked it, and what has been said about it (the words ``latris provenance`` prints)."""
    console.print()
    print_lines(console, view.block_lines(view.block(target_id)))


def added(console: Console, entry: object, sha: str, verb: str = "logged") -> None:
    """Report a new entry: its ID and the commit, or the stored entry as JSON."""
    kind = entry.id.partition("_")[0]  # type: ignore[attr-defined]
    emit(
        entry,
        commit_sha=sha,
        human=lambda: console.print(
            f"[green]{verb} {kind}[/green] [cyan]{entry.id}[/cyan] · commit [cyan]{sha[:10]}[/cyan]"  # type: ignore[attr-defined]
        ),
    )


def add_shared_verbs(app: typer.Typer, kind: str, console: Console, module: str) -> None:  # noqa: C901
    """Register ``list``, ``show``, ``edit``, ``close`` and ``remove`` for ``kind`` on its command group.
    ``module`` is the calling module's ``__name__``."""
    k = entry_kind_named(kind)

    def register(verb: str, fn: Callable[..., None], doc: str) -> None:
        # The command belongs to the kind's own module: that is where its place in the workflow is declared.
        fn.__module__, fn.__name__, fn.__doc__ = module, f"{kind}_{verb}", doc
        app.command(verb)(handle_cli_errors(fn))

    has = {verb for verb in ENTRY_VERBS if (kind, verb) not in VERBS_NOT_FOR}
    outcomes = k.model.OUTCOMES

    if "list" in has:

        def list_(
            target: str = TARGET,
            attribute: str = ATTRIBUTE,
            open_only: bool = typer.Option(False, "--open", help="Leave out the ones that have been closed."),
        ) -> None:
            entries = ops.list_entries(kind, target=target, attribute=attribute, standing_only=open_only)

            def human() -> None:
                if not entries:
                    console.print(f"[dim](no {k.heading.lower()} recorded)[/dim]")
                    return
                print_lines(console, view.register_lines(view.views(entries)))

            emit(entries, human=human)

        register("list", list_, f"List {k.heading.lower()}: every one, or those about one thing.")

    if "show" in has:

        def show(entry: str = typer.Argument(..., help="Its ID, or the start of it.")) -> None:
            found = ops.get_entry(entry, kind=kind)
            emit(found, human=lambda: print_lines(console, view.entry_lines(view.view(found))))

        register(
            "show", show, f"Show {k.words} in full: what it says and is about, who it is by, and what became of it."
        )

    if "edit" in has:

        def edit(
            entry: str = typer.Argument(..., help="Its ID, or the start of it."),
            statement: str = typer.Option(None, "--statement", "-s", help="What it says, replaced."),
            rationale: str = typer.Option(None, "--rationale", "-r", help="Why, replaced."),
            target: str = typer.Option(None, "--target", "-t", help=TARGET_HELP + " Pass '' for the model."),
            attribute: str = typer.Option(None, "--attribute", "-a", help=ATTRIBUTE_HELP + " Pass '' for none."),
        ) -> None:
            edited, sha = ops.edit_entry(
                entry, statement=statement, rationale=rationale, target=target, attribute=attribute, kind=kind
            )
            emit(
                edited,
                commit_sha=sha,
                human=lambda: console.print(f"[green]edited[/green] {edited.id} · commit [cyan]{sha[:10]}[/cyan]"),
            )

        register("edit", edit, (
            f"Change what {k.words} says, why, or what it is about. Only what you give changes; "
            "an edited entry is no longer checked."
        ))

    if "close" in has:
        which = (
            f"How it ended: {' | '.join(outcomes)}." if len(outcomes) > 1 else f"How it ended (always: {outcomes[0]})."
        )

        def close(
            entry: str = typer.Argument(..., help="Its ID, or the start of it."),
            outcome: str = typer.Option(None, "--outcome", "-o", help=which),
            rationale: str = typer.Option(..., "--rationale", "-r", help="Why: for a question, the answer."),
            confirmed_by_person: bool = CONFIRMED_BY_PERSON,
        ) -> None:
            require_person(confirmed_by_person, f"Closing {k.words}")
            closed, sha = ops.close_entry(entry, outcome=outcome, rationale=rationale, kind=kind)
            emit(
                closed,
                commit_sha=sha,
                human=lambda: console.print(
                    f"[green]closed[/green] {closed.id} → [bold]{closed.closed.outcome}[/bold] · "  # type: ignore[union-attr]
                    f"commit [cyan]{sha[:10]}[/cyan]"
                ),
            )

        register("close", close, (
            f"Close {k.words} ({', '.join(outcomes)}). It stays on record with the outcome, the reason, "
            "who closed it and when."
        ))

    if "remove" in has and kind != "evidence":  # a citation's remove also takes the claim and the source

        def remove(
            entry: str = typer.Argument(..., help="Its ID, or the start of it."),
            confirmed_by_person: bool = CONFIRMED_BY_PERSON,
        ) -> None:
            if confirmed_by_person:
                require_person(True, f"Removing {k.words}")
            removed, sha = ops.remove_entry(entry, kind=kind)
            emit(
                removed,
                commit_sha=sha,
                human=lambda: console.print(f"[green]removed[/green] {removed.id} · commit [cyan]{sha[:10]}[/cyan]"),
            )

        register("remove", remove, (
            f"Take {k.words} off the record: for a mistake, such as the wrong target. "
            "One that no longer applies is closed instead, so it stays in the audit."
        ))
