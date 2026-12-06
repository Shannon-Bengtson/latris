"""``latris range …``: give any model type's value a distribution, and say which ranges move together. Built
from the operations' specs (``operations/specs/range.py``), as the routes are; this module holds how a person
reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Say how uncertain a value is, for the uncertainty and sensitivity analyses.",
                  no_args_is_help=True)
console = Console()

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {"*": "formalise.ranges"}


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _set(entry: Any, sha: str | None) -> None:
    pretty = ", ".join(f"{k}={v:.4g}" for k, v in entry.params.items())
    console.print(f"[green]range[/green] {escape(entry.label)} ~ {entry.distribution}({pretty}){_sha(sha)}")


def _cleared(r: Any, sha: str | None) -> None:
    console.print(f"[green]cleared[/green] {escape(r.target)}{_sha(sha)}")


def _list(data: Any) -> None:
    if not data.ranges:
        console.print("No ranges yet. Add one with `latris range set`.")
        return
    t = Table(show_header=True, header_style="bold")
    for col in ("Value", "Which", "Distribution", "Origin", "Checked", "Reason"):
        t.add_column(col)
    for r in data.ranges:
        pretty = ", ".join(f"{k}={v:.4g}" for k, v in r.params.items())
        which = (r.parameter_cell_id or "").split(":", 1)[-1]
        t.add_row(escape(r.label), escape(which), f"{r.distribution}({pretty})", r.origin,
                  "yes" if r.checked else "—", escape(r.rationale))
    console.print(t)
    for c in data.correlations:
        console.print(f"correlated: {escape(c.a_label)} ~ {escape(c.b_label)} (rank {c.rho:+g})"
                      + (f" — {escape(c.rationale)}" if c.rationale else ""))


def _correlated(entry: Any, sha: str | None) -> None:
    console.print(f"[green]correlated[/green] {escape(entry.a_label)} ~ {escape(entry.b_label)} "
                  f"(rank {entry.rho:+g}){_sha(sha)}")


def _uncorrelated(r: Any, sha: str | None) -> None:
    console.print(f"[green]uncorrelated[/green] {escape(r.target)} ~ {escape(r.other)}{_sha(sha)}")


command(app, "range.set", human=_set)
command(app, "range.clear", human=_cleared)
command(app, "range.list", human=_list)
command(app, "range.correlate", human=_correlated)
command(app, "range.uncorrelate", human=_uncorrelated)
