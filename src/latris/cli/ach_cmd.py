"""``latris ach …``: analysis of competing hypotheses. Built from the operations' specs
(``operations/specs/ach.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Analysis of competing hypotheses.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "element": "formalise.definitions",
    "item": "formalise.definitions",
    "rate": "formalise.values",
    "show": "formalise",
    "analyse": "analyse.base_case",
}
console = Console()

_STYLE = {"CC": "green", "C": "green", "N": "dim", "I": "red", "II": "bold red"}


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _element(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(r.target_id)} → {r.element}{_sha(sha)}")


def _item(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(e.target_id)}: credibility {e.credibility}, relevance "
                  f"{e.relevance}{_sha(sha)}")


def _rated(e: Any, sha: str | None) -> None:
    console.print(f"[green]rated[/green] {escape(e.target_id)} vs {escape(e.hypothesis)}: {e.rating}{_sha(sha)}")


def _show(m: Any) -> None:
    lab = m.labels
    rated = {(r.target_id, r.hypothesis): r.rating for r in m.ratings}
    t = Table(show_header=True, header_style="bold")
    t.add_column("Evidence")
    for h in m.hypotheses:
        t.add_column(lab[h], justify="center")
    for i in m.item_ids:
        cells = []
        for h in m.hypotheses:
            r = rated.get((i, h))
            cells.append(f"[{_STYLE[r]}]{r}[/{_STYLE[r]}]" if r else "[red]?[/red]")
        t.add_row(escape(lab[i]), *cells)
    console.print(t)
    for p in m.problems:
        console.print(f"[yellow]![/yellow] {escape(lab.get(p.target_id or '', '(matrix)'))}: {escape(p.message)}")


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import ach
    from latris.operations.formalisms.ach import _SOURCE_WORDS

    for p in payload["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")
    console.print(escape(ach.describe(payload)) + ".\n")
    if payload["problems"]:
        return
    t = Table(show_header=True, header_style="bold", title="Least evidence against, first")
    t.add_column("Hypothesis")
    t.add_column("Weighted inconsistency", justify="right")
    t.add_column("Evidence against it")
    for r in payload["ranking"]:
        t.add_row(escape(r["hypothesis"]), f"{r['inconsistency']:.2f}", escape(", ".join(r["against"])) or "—")
    console.print(t)
    for x in payload["linchpins"]:
        console.print(f"[bold]Linchpin:[/bold] {escape(x['item'])} — {_SOURCE_WORDS[x['sources']]}")
    if payload["non_diagnostic"]:
        console.print("Doesn't discriminate: " + escape(", ".join(payload["non_diagnostic"])))
    if sha:
        console.print(f"\nrecorded{_sha(sha)}")


command(app, "ach.element", human=_element)
command(app, "ach.item", human=_item)
command(app, "ach.rate", human=_rated)
command(app, "ach.show", human=_show)
command(app, "ach.analyse", human=_analysed)
