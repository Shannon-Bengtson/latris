"""``latris completeness …``: the AI completeness gate and its missing-variable records. Built from the
operations' specs (``operations/specs/completeness.py``), as the routes are; this module holds how a person
reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(
    help="Run the AI completeness gate and manage missing-variable records.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "ai"
console = Console()

_SEVERITY_COLOR = {"required": "red", "recommended": "yellow", "optional": "dim"}
_DISPOSITION_COLOR = {"open": "yellow", "added_to_model": "green", "excluded": "dim", "dismissed": "dim"}


def _report(report: Any) -> None:
    if not report.entries:
        console.print(f"[dim](no missing-variable records for {report.model_type})[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    for c in ("ID", "Name", "Severity", "Confidence", "Disposition"):
        table.add_column(c)
    for mv in report.entries:
        sev = _SEVERITY_COLOR.get(mv.severity, "white")
        disp = _DISPOSITION_COLOR.get(mv.disposition, "white")
        table.add_row(mv.id, escape(mv.name), f"[{sev}]{mv.severity}[/{sev}]", mv.confidence,
                      f"[{disp}]{mv.disposition}[/{disp}]")
    console.print(table)
    n = len(report.entries)
    console.print(f"[dim]coverage_ratio={report.coverage_ratio:.2f} · {n} entr{'y' if n == 1 else 'ies'}[/dim]")


def _checked(report: Any, sha: str | None) -> None:
    _report(report)


def _listed(report: Any) -> None:
    if not report.entries:
        console.print("[dim](no records match)[/dim]")
        return
    _report(report)


def _changed(word: str) -> Any:
    def human(mv: Any, sha: str | None) -> None:
        extra = (f" (linked Exclusion {mv.excluded_via_id})" if mv.excluded_via_id else "") + (
            f" (entity {mv.added_entity_id})" if mv.added_entity_id else "")
        done = f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""
        console.print(f"[green]{word}[/green] [bold]{escape(mv.name)}[/bold]{extra}{done}")

    return human


command(app, "completeness.check", human=_checked)
command(app, "completeness.list", human=_listed)
command(app, "completeness.override", human=_changed("overrode"))
command(app, "completeness.dismiss", human=_changed("dismissed"))
command(app, "completeness.mark-added", human=_changed("marked added"))
