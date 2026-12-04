"""``latris replicate`` — textbook models rebuilt in Latris, checked against their known results."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit, json_mode
from latris.operations import replications as ops

console = Console()

app = typer.Typer(
    help="Textbook models rebuilt in Latris, checked against the results they are known to give.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "project"


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:,.0f}" if abs(value) >= 10_000 else f"{value:.6g}"
    if isinstance(value, list):
        return "; ".join("{" + ", ".join(s) + "}" for s in value)
    return str(value)


def _checked_line(checked: list[str]) -> str:
    """Who has compared the expected values with the original."""
    by = {who: checked.count(who) for who in ("person", "ai", "no") if who in checked}
    words = {"person": "by a person", "ai": "by an AI", "no": "by nobody yet"}
    return "Expected values compared with the original: " + ", ".join(f"{n} {words[w]}" for w, n in by.items())


@app.command("list")
@handle_cli_errors
def list_cmd() -> None:
    """List the replications that ship with Latris. Works outside a project."""
    reps = ops.list_replications()

    def human() -> None:
        table = Table(title="Replications")
        table.add_column("ID")
        table.add_column("Model type")
        table.add_column("Title")
        table.add_column("Checks", justify="right")
        for r in reps:
            table.add_row(r.id, r.model_type, r.title, str(len(r.checks)))
        console.print(table)
        console.print(
            "Run them with `latris replicate check`; rebuild one with `latris replicate build <id> <folder>`.",
            markup=False,
            highlight=False,
        )

    emit(reps, human=human)


@app.command("check")
@handle_cli_errors
def check_cmd(
    ids: list[str] = typer.Argument(None, help="Replications to check (default: all)."),
    keep: Path = typer.Option(
        None, "--keep", help="Build into this folder (one project per replication) and keep the projects."
    ),
) -> None:
    """Build each replication, run its analyses and compare every result with its expected value.

    Exits 1 if any check fails. Works outside a project; builds commit to git, so a git identity must be set.
    """
    names = ids or [r.id for r in ops.list_replications()]
    reports = [ops.check_replication(n, root=(keep / n) if keep else None) for n in names]

    def human() -> None:
        for rep in reports:
            if rep.unavailable:
                console.print(f"[yellow]SKIP[/yellow]  {rep.title} ({rep.id}): ", end="")
                console.print(rep.unavailable, markup=False, highlight=False)
                console.print()
                continue
            mark = "[green]PASS[/green]" if rep.passed else "[red]FAIL[/red]"
            table = Table(title=f"{rep.title} ({rep.id}, {rep.model_type})", title_justify="left")
            table.add_column("Check")
            table.add_column("Expected", justify="right")
            table.add_column("Latris", justify="right")
            table.add_column("Basis")
            table.add_column("")
            for o in rep.outcomes:
                table.add_row(
                    o.claim, _value(o.expected), _value(o.actual), o.basis, "ok" if o.passed else "[red]differs[/red]"
                )
            console.print(table)
            console.print(f"{mark}  {rep.source}", highlight=False)
            console.print(_checked_line([o.checked for o in rep.outcomes]), markup=False, highlight=False)
            if rep.root:
                console.print(f"Built at {rep.root}", markup=False, highlight=False)
            console.print()
        passed = sum(r.passed for r in reports)
        skipped = sum(bool(r.unavailable) for r in reports)
        console.print(f"{passed} of {len(reports) - skipped} replications reproduce their expected results"
                      + (f"; {skipped} skipped, their data unavailable." if skipped else "."), highlight=False)

    emit(reports, human=human)
    if not all(r.passed for r in reports if not r.unavailable):
        raise typer.Exit(code=1)


@app.command("changed")
@handle_cli_errors
def changed_cmd(
    ask: bool = typer.Option(False, "--ask", help="Raise an open question about each change not yet asked about."),
) -> None:
    """What the library model this project started from says differently now (a corrected value, an erratum).

    Nothing in the project is changed. With --ask, each difference becomes an open question, raised by Latris:
    take the change or keep yours, and close the question with which.
    """
    from dataclasses import asdict

    from latris.operations import imports

    changes = imports.source_changes()
    raised, sha = imports.ask_about_changes() if ask else ([], None)

    def human() -> None:
        if not changes:
            console.print("Nothing has changed in a library model this project started from.")
            return
        for c in changes:
            console.print(f"{c.what:8} {c.item}  ({c.source})", markup=False, highlight=False)
        if ask:
            console.print(f"{len(raised)} question(s) raised (`latris question list --open`).", highlight=False)
        else:
            console.print("`latris replicate changed --ask` raises a question about each.", markup=False)

    emit({"changes": [{**asdict(c), "statement": c.statement} for c in changes],
          "questions": [q.id for q in raised], "commit_sha": sha}, human=human)


@app.command("build")
@handle_cli_errors
def build_cmd(
    rep_id: str = typer.Argument(..., help="The replication to build (see `latris replicate list`)."),
    folder: Path = typer.Argument(..., help="A new or empty folder for the project."),
) -> None:
    """Build a replication as a project of your own, analyses run, to inspect, report on or change."""
    ops.build_replication(rep_id, folder)
    rep = ops.get_replication(rep_id)
    if json_mode():
        emit({"id": rep.id, "root": str(folder)}, human=lambda: None)
        return
    console.print(f"[green]built[/green] {rep.title} at {folder}", highlight=False)
    console.print(
        f"Next: cd {folder} && latris results list, or latris export md for the report.",
        markup=False,
        highlight=False,
    )
