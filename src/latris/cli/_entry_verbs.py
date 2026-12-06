"""How the verbs every kind of provenance entry shares read to a person: ``list``, ``show``, ``edit``,
``close``, ``remove``.

The commands are built from the operations' specs (``operations/specs/_entries.py`` declares the verbs once,
each kind's spec module its ``add``); ``add_shared_verbs`` registers them on a kind's command group with the
renderers here, so they are spelled and read the same for every kind. A kind that doesn't have a verb says why
in ``schema/provenance.VERBS_NOT_FOR``; ``tests/cli/test_entry_verbs.py`` checks every other pair exists.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._spec import command
from latris.operations import provenance_view as view
from latris.operations.spec import OPERATIONS, load_group
from latris.schema.provenance import ENTRY_VERBS, entry_kind_named


def print_lines(console: Console, lines: list[str]) -> None:
    for line in lines:
        console.print(line, markup=False, highlight=False, soft_wrap=True)


def print_block(console: Console, target_id: str) -> None:
    """A thing's provenance block, where the thing is shown: how it came to be, whether a person has
    checked it, and what has been said about it (the words ``latris provenance`` prints)."""
    console.print()
    print_lines(console, view.block_lines(view.block(target_id)))


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def added(console: Console, verb: str = "logged") -> Callable[[Any, str | None], None]:
    """How a new entry reads: its kind, its ID and the commit."""

    def human(entry: Any, sha: str | None) -> None:
        kind = entry.id.partition("_")[0]
        console.print(f"[green]{verb} {kind}[/green] [cyan]{entry.id}[/cyan]{_sha(sha)}")

    return human


def add_shared_verbs(app: typer.Typer, kind: str, console: Console) -> None:
    """Register ``list``, ``show``, ``edit``, ``close`` and ``remove`` (those ``kind`` has) on its command
    group."""
    k = entry_kind_named(kind)
    load_group(kind)

    def listed(entries: list[Any]) -> None:
        if not entries:
            console.print(f"[dim](no {k.heading.lower()} recorded)[/dim]")
            return
        print_lines(console, view.register_lines(view.views(entries)))

    def done(word: str) -> Callable[[Any, str | None], None]:
        def human(entry: Any, sha: str | None) -> None:
            outcome = f" → [bold]{entry.closed.outcome}[/bold]" if word == "closed" and entry.closed else ""
            console.print(f"[green]{word}[/green] {escape(entry.id)}{outcome}{_sha(sha)}")

        return human

    humans: dict[str, Callable[..., None]] = {
        "list": listed,
        "show": lambda v: print_lines(console, view.entry_lines(v)),
        "edit": done("edited"),
        "close": done("closed"),
        "remove": done("removed"),
    }
    for verb in ENTRY_VERBS:
        if verb != "add" and f"{kind}.{verb}" in OPERATIONS:
            command(app, f"{kind}.{verb}", human=humans[verb])
