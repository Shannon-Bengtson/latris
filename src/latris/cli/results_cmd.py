"""``latris results …``: recorded results (what reports show from simulations, queries and sensitivity runs).
Built from the operations' specs (``operations/specs/results.py``), as the routes are; this module holds how a
person reads them."""

from __future__ import annotations

import json
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._entry_verbs import print_block
from latris.cli._spec import command
from latris.cli._errors import handle_cli_errors

app = typer.Typer(
    help="Recorded analysis results (simulations, scenarios, Monte Carlo, BN queries) and which ones reports show.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "analyse",
    "hide": "communicate.report",
    "unhide": "communicate.report",
}
console = Console()


def _list(r: Any) -> None:
    if not r.results:
        console.print("No recorded results yet. `sd simulate`, `bn query` and the sensitivity commands record them.")
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("Run", "Kind", "Date", "Status", "Summary"):
        table.add_column(col)
    for row in r.results:
        status = "hidden" if row.hidden else "in reports" if row.in_reports else "superseded"
        if row.out_of_date:
            status += ", [yellow]out of date[/yellow]"
        table.add_row(row.run.id.split("_", 1)[-1][:10], row.run.result_kind, row.date, status,
                      escape(row.run.output_summary[:140]))
    console.print(table)


def _show(r: Any) -> None:
    console.print(f"[bold]{r.run.result_kind}[/bold] · {r.run.id}\n{escape(r.run.output_summary)}\n")
    console.print(escape(json.dumps(r.result, indent=1)[:20000]))
    print_block(console, r.run.id)


def _show_for_reader(r: Any) -> None:
    """The reader's form: the summary and claims worded for someone who has to decide something."""
    console.print(f"[bold]{r.run.result_kind}[/bold] · {r.run.id}")
    if r.reader_summary is None and not r.reader_claims:
        console.print("This kind of result has no reader's form yet; without --reader, it is shown in full.")
        return
    if r.reader_summary:
        console.print(escape(r.reader_summary))
    for section, claims in r.reader_claims.items():
        console.print(f"\n[bold]{escape(section.replace('_', ' ').capitalize())}[/bold]")
        for claim in claims:
            console.print(f"- {escape(claim)}")


def _hidden(r: Any, sha: str | None) -> None:
    verb = "hidden from reports" if r.hidden else "shown in reports"
    tail = f" · commit [cyan]{sha[:10]}[/cyan]" if sha else " (no change)"
    console.print(f"[green]{verb}[/green] {r.result_kind} {r.run_id.split('_', 1)[-1][:10]}{tail}")


command(app, "results.list", human=_list)


def _register_show() -> None:
    """``results show``, built from its operation, plus ``--reader``: how the result is printed, so it is the
    command's own and not an input of the operation (``--json`` always carries both forms)."""
    import inspect

    from latris.cli._spec import OPERATIONS, build, invoke, load_group

    if "results.show" not in OPERATIONS:
        load_group("results")
    op = OPERATIONS["results.show"]
    base = build(op, human=_show, module=__name__)
    reader = inspect.Parameter("reader", inspect.Parameter.KEYWORD_ONLY, annotation=bool, default=typer.Option(
        False, "--reader", help="Print the reader's form: the summary and claims worded for someone who has to "
                                "decide something, in place of the result in full."))

    def show(**kwargs: Any) -> None:
        for_reader = bool(kwargs.pop("reader", False))
        kwargs.pop("confirmed_by_person", None)
        given = {k: v for k, v in kwargs.items() if v is not None}
        invoke(op, given, human=_show_for_reader if for_reader else _show)

    show.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        [*base.__signature__.parameters.values(), reader])  # type: ignore[attr-defined]
    for attr in ("__name__", "__qualname__", "__module__", "__doc__", "__latris_place__", "__latris_operation__"):
        setattr(show, attr, getattr(base, attr))
    app.command(op.cli[-1])(handle_cli_errors(show))


_register_show()
command(app, "results.hide", human=_hidden)
command(app, "results.unhide", human=_hidden)
