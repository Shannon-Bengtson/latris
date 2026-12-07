"""``latris argument …``: argument maps. Built from the operations' specs (``operations/specs/argument.py``),
as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Argument maps: does the conclusion stand, and what does it rest on?", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "element": "formalise.definitions",
    "link": "formalise.definitions",
    "claim": "formalise.values",
    "show": "formalise",
    "analyse": "analyse.base_case",
}
console = Console()

_STYLE = {"in": "green", "out": "red", "undecided": "yellow"}


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _status(st: str | None) -> str:
    return f"[{_STYLE[st]}]{st}[/{_STYLE[st]}]" if st else "—"


def _label(target_id: str) -> str:
    from latris.operations import nodes as node_ops

    return escape({e.id: e.label for e in node_ops.list_nodes()}.get(target_id, target_id[:15]))


def _element(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {_label(r.target_id)} → {r.element}{_sha(sha)}")


def _link(e: Any, sha: str | None) -> None:
    reason = f" (reason {escape(e.reason)})" if e.reason else ""
    console.print(f"[green]set[/green] {escape(e.target_id)}: {e.relation}{reason}{_sha(sha)}")


def _claim(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {_label(e.target_id)}: {e.assessment or 'not assessed'}{_sha(sha)}")


def _show(m: Any) -> None:
    t = Table(show_header=True, header_style="bold")
    for col in ("Claim", "Status", "Reasons", "Objections"):
        t.add_column(col)
    for r in m.rows:
        name = f"[bold]{escape(r.claim)}[/bold]" if r.role == "conclusion" else escape(r.claim)
        t.add_row(name, _status(r.status), escape("; ".join(r.supports)) or "—", escape("; ".join(r.attacks)) or "—")
    console.print(t)
    for p in m.problems:
        console.print(f"[yellow]![/yellow] {escape(p)}")


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import argument_map as am
    from latris.operations.formalisms.argument_map import BASIS

    for p in payload["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")
    console.print(escape(am.describe(payload)) + ".\n")
    if payload["problems"]:
        return
    t = Table(show_header=True, header_style="bold", title="Claims")
    for col in ("Claim", "Status", "Grounds"):
        t.add_column(col)
    for c in payload["claims"]:
        t.add_row(escape(c["claim"]), _status(c["status"]),
                  BASIS.get(c["basis"], c["basis"]) if c["given"] else "argued")
    console.print(t)
    for o in payload["objections"]:
        tag = ("[yellow]dismissed by a person's rejection, not answered[/yellow]" if o.get("dismissed")
               else "answered" if o["answered"] else "[red]unanswered[/red]")
        console.print(f"Objection: {escape(o['objection'])} → {escape(o['against'])} ({tag})")
    for x in payload["linchpins"]:
        console.print(f"[bold]Linchpin:[/bold] {escape(x['claim'])} — {BASIS.get(x['basis'], x['basis'])}")
    if sha:
        console.print(f"\nrecorded{_sha(sha)}")


command(app, "argument.element", human=_element)
command(app, "argument.link", human=_link)
command(app, "argument.claim", human=_claim)
command(app, "argument.show", human=_show)
command(app, "argument.analyse", human=_analysed)
