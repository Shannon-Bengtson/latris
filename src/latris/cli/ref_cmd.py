"""``latris ref …``: the reference library. Built from the operations' specs (``operations/specs/ref.py``),
as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Manage the research-base reference library.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "references"
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _table(refs: list[Any], empty: str) -> None:
    if not refs:
        console.print(f"[dim]{empty}[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("Key", "Year", "Title", "Authors"):
        table.add_column(col)
    for r in refs:
        table.add_row(escape(r.bibkey), str(r.year) if r.year else "", escape(r.title),
                      escape("; ".join(r.authors)) if r.authors else "")
    console.print(table)


def _show(r: Any) -> None:
    console.print(f"[bold]{escape(r.bibkey)}[/bold]  {escape(r.title)}")
    for label, value in (("Type", r.type), ("Authors", "; ".join(r.authors)), ("Year", r.year), ("In", r.container),
                         ("DOI", r.doi),
                         ("URL", r.url), ("Read via", r.cited_via), ("Notes", r.notes)):
        if value:
            console.print(f"  {label}: {escape(str(value))}")
    snap = r.source_snapshot
    if snap:
        console.print(f"  Read: {snap.kind}, {len(snap.extract or '')} characters from {escape(snap.retrieval_url)}")


def _did(word: str) -> Any:
    def human(r: Any, sha: str | None) -> None:
        console.print(f"[green]{word}[/green] reference [bold]{escape(r.bibkey)}[/bold]{_sha(sha)}")

    return human


def _imported(refs: list[Any], sha: str | None) -> None:
    console.print(f"[green]imported[/green] {len(refs)} reference(s)"
                  + (f": {escape(', '.join(r.bibkey for r in refs))}" if refs else "") + _sha(sha))


def _snapshot(r: Any, sha: str | None) -> None:
    kind = r.source_snapshot.kind if r.source_snapshot else "none"
    console.print(f"[green]snapshot set[/green] for [bold]{escape(r.bibkey)}[/bold] ({kind}){_sha(sha)}")


def _fetched(r: Any, sha: str | None) -> None:
    snap = r.source_snapshot
    chars = len(snap.extract or "") if snap else 0
    console.print(f"[green]fetched[/green] [bold]{escape(r.bibkey)}[/bold] (extract={chars} chars, "
                  f"kind={snap.kind if snap else 'none'}){_sha(sha)}")


command(app, "ref.list", human=lambda refs: _table(refs, "(no references yet)"))
command(app, "ref.search", human=lambda refs: _table(refs, "(nothing found)"))
command(app, "ref.show", human=_show)
command(app, "ref.add", human=_did("added"))
command(app, "ref.edit", human=_did("updated"))
command(app, "ref.remove", human=_did("removed"))
command(app, "ref.import", human=_imported)
command(app, "ref.import-doi", human=_did("imported"))
command(app, "ref.snapshot", human=_snapshot)
command(app, "ref.fetch", human=_fetched)
