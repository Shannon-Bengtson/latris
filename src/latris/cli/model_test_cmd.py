"""``latris test …``: record what the model must do, run it, and keep the record of what happened. Built from
the operations' specs (``operations/specs/test.py``), as the routes are; this module holds how a person reads
them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(
    help="Tests of the model: an expectation with a criterion that holds or doesn't, and the record of each run.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
# The commands work on tests of every kind, so they sit at the stage; a test's own step is its kind's.
PLACE = "test"
console = Console()

_STATE_STYLE = {"passed": "green", "failed": "red", "waived": "yellow", "inconclusive": "yellow", "not-run": "dim"}


def _sha(sha: str | None) -> str:
    return f"commit [cyan]{sha[:10]}[/cyan]" if sha else "no change"


def _state(d: dict[str, Any]) -> str:
    return f"[{_STATE_STYLE[d['state']]}]{escape(d['state_words'])}[/]"


def _print_one(d: dict[str, Any]) -> None:
    console.print(f"[bold]{escape(d['statement'])}[/bold]  [dim]{d['id']}[/dim]")
    console.print(f"  {d['kind']} test of {d['model_type']} · {_state(d)}"
                  + (" · retired" if d["retired"] else ""))
    if d["setup_words"]:
        console.print(f"  Setup      {escape(d['setup_words'])}")
    console.print(f"  Criterion  {escape(d['criterion_words'])}")
    console.print(f"  Why        {escape(d['rationale'])}")
    if d["edited_after_run"]:
        console.print("  [yellow]Edited after it had run[/yellow]: its earlier runs were of the test as it was.")
    run = d["last_run"]
    if run:
        console.print(f"  Last run   {run['outcome']}, {run['at'][:10]}: {escape(run['detail'])}")


def _kinds(rows: list[Any]) -> None:
    t = Table(show_header=True, header_style="bold")
    for c in ("Kind", "Step", "What it holds the model to"):
        t.add_column(c)
    for r in rows:
        t.add_row(r.kind, r.step_name, escape(r.holds))
    console.print(t)
    for why in sorted({r.unable for r in rows if r.unable}):
        console.print(f"[yellow]![/yellow] {escape(why)}")


def _implied(rows: list[dict[str, Any]]) -> None:
    if not rows:
        console.print("The structure implies no independences: every pair of linked factors is joined directly.")
        return
    for r in rows:
        mark = f"[dim]tested by {r['test_id']}[/dim]" if r["test_id"] else "[yellow]not tested[/yellow]"
        console.print(f"{escape(r['statement'])}  {mark}")
    console.print("[dim]Test one against a dataset: latris test add implied-independence --observe A "
                  "--independent-of B --given C --dataset D --max X --rationale \"...\"\n"
                  "Or every untested one: latris test add-implied --dataset D --max X --rationale \"...\"[/dim]")


def _list(r: Any) -> None:
    console.print(r.summary)
    if not r.tests:
        console.print("[dim]Record one with `latris test add` (`latris test kinds` lists the kinds).[/dim]")
        return
    t = Table(show_header=True, header_style="bold")
    for c in ("ID", "Kind", "Test", "Criterion", "State"):
        t.add_column(c)
    for d in r.tests:
        marks = (" [dim](retired)[/dim]" if d["retired"] else "") + (
            " [dim](AI-proposed, not confirmed)[/dim]" if d["confirmed"] == "never" else "")
        t.add_row(d["id"], d["kind"], escape(d["statement"]) + marks, escape(d["criterion_words"]), _state(d))
    console.print(t)


def _show(d: dict[str, Any]) -> None:
    from latris.operations import provenance_view as pv

    _print_one(d)
    if d["retired"]:
        console.print(f"  Retired    {d['retired']['at'][:10]} by {escape(d['retired']['author']['name'])}: "
                      f"{escape(d['retired']['rationale'])}")
    if d["runs_history"]:
        console.print("  Runs")
        for r in d["runs_history"]:
            at = f"commit {r['commit'][:10]}" if r["commit"] else "no commit"
            console.print(f"    {r['at'][:10]}  {r['outcome']:<12} {escape(r['detail'])} [dim]({at})[/dim]")
    console.print()
    for line in pv.block_lines(pv.Block.model_validate(d["provenance"])):
        console.print(escape(line))


def _added(d: dict[str, Any], sha: str | None) -> None:
    _print_one(d)
    console.print(f"added · {_sha(sha)} · run it with `latris test run {d['id']}`")


def _added_implied(r: Any, sha: str | None) -> None:
    for d in r.added:
        _print_one(d)
    for s in r.skipped:
        console.print(f"[yellow]![/yellow] not written: {escape(s['statement'])}: {escape(s['why'])}")
    console.print(f"{len(r.added)} added, {len(r.skipped)} skipped"
                  + (f" · {_sha(sha)} · run them with `latris test run`" if sha else ""))


def _edited(d: dict[str, Any], sha: str | None) -> None:
    _print_one(d)
    console.print(f"edited · {_sha(sha)}")


def _ran(r: Any, sha: str | None) -> None:
    if not r.ran:
        console.print("Nothing to run. Every test has run on the model as it is, or none is recorded "
                      "(`latris test add` records one).")
        return
    for d in r.ran:
        console.print(f"{_state(d)}  {escape(d['statement'])}  [dim]{d['id']}[/dim]")
        console.print(f"    {escape(d['last_run']['detail'])}")
    console.print(r.summary + (f" · {_sha(sha)}" if sha else ""))


def _said(word: str) -> Any:
    def human(d: dict[str, Any], sha: str | None) -> None:
        console.print(f"{word}: {escape(d['statement'])} · {_sha(sha)}")

    return human


def _waived(d: dict[str, Any], sha: str | None) -> None:
    console.print(f"accepted, as decision [cyan]{d['id']}[/cyan] · {_sha(sha)}")


command(app, "test.kinds", human=_kinds)
command(app, "test.implied", human=_implied)
command(app, "test.list", human=_list)
command(app, "test.show", human=_show)
command(app, "test.add", human=_added)
command(app, "test.add-implied", human=_added_implied)
command(app, "test.edit", human=_edited)
command(app, "test.run", human=_ran)
command(app, "test.confirm", human=_said("confirmed"))
command(app, "test.waive", human=_waived)
command(app, "test.retire", human=_said("retired"))
command(app, "test.remove", human=_said("removed"))
