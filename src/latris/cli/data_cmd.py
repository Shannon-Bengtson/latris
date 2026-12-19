"""``latris data …``: register a dataset and look at what's registered.

The app's data workspace has the full set of cleaning and reshaping operations; these commands cover what an
analysis needs from the command line: bring a CSV/TSV in, see its columns, take one out. ``list``, ``show``
and ``remove`` are built from the operations' specs (``operations/specs/data.py``), as the routes are; ``add``
takes a file on this machine, which the app uploads instead.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._entry_verbs import print_block
from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit, json_mode
from latris.cli._spec import command

app = typer.Typer(help="Datasets: register a CSV/TSV, list what's registered, show or remove one.",
                  no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "data"
console = Console()


@app.command("add")
@handle_cli_errors
def add(
    file: Path = typer.Argument(..., help="A CSV or TSV file (copied into the project's data/files)."),
    name: str = typer.Option(None, "--name", help="Name to refer to it by; default: the file name."),
    description: str = typer.Option("", "--description"),
) -> None:
    """Register a dataset. Name columns like the factors they measure and analyses find them by name."""
    from latris.operations import datasets as data_ops

    ds, sha = data_ops.upload_dataset(file, name=name, description=description)
    if json_mode():
        emit(ds, human=lambda: None, commit_sha=sha)
        return
    console.print(f"[green]added[/green] dataset {escape(ds.name)}: {ds.rows} rows, {len(ds.columns)} columns · "
                  f"commit [cyan]{sha[:10]}[/cyan]")


def _list(items: list[Any]) -> None:
    if not items:
        console.print("[dim](no datasets — `latris data add <file>`)[/dim]")
        return
    t = Table(show_header=True, header_style="bold")
    for col in ("Name", "Rows", "Columns", "File"):
        t.add_column(col)
    for d in items:
        t.add_row(escape(d.name), str(d.rows or "—"), str(len(d.columns)), escape(d.location))
    console.print(t)


def _show(d: Any) -> None:
    console.print(f"[bold]{escape(d.name)}[/bold] — {d.rows} rows · {escape(d.location)}")
    if d.description:
        console.print(escape(d.description))
    t = Table(show_header=True, header_style="bold")
    t.add_column("Column")
    t.add_column("Type")
    for c in d.columns:
        t.add_row(escape(c.name), escape(str(c.dtype)))
    console.print(t)
    print_block(console, d.id)


def _removed(d: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] dataset {escape(d.name)}"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


command(app, "data.list", human=_list)
command(app, "data.show", human=_show)
command(app, "data.remove", human=_removed)


# ---------- the store ----------

store_app = typer.Typer(help="The data store: content-addressed objects beside the project, outside git.",
                        no_args_is_help=True)
app.add_typer(store_app, name="store")


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024  # type: ignore[assignment]
    return f"{n} bytes"  # pragma: no cover


def _store_status(s: Any) -> None:
    console.print(f"[bold]{escape(s.location)}[/bold]: {s.objects} object{'' if s.objects == 1 else 's'}, "
                  f"{_size(s.total_bytes)}")


def _store_verify(v: Any) -> None:
    if v.ok:
        console.print(f"[green]ok[/green] — {v.checked} object{'' if v.checked == 1 else 's'} match "
                      "their fingerprints")
        return
    console.print(f"[red]{len(v.problems)} of {v.checked} objects failed[/red]")
    for p in v.problems:
        console.print(f"  {escape(p.fingerprint)} ({p.kind}): {escape(p.message)}")


command(store_app, "data.store.status", human=_store_status)
command(store_app, "data.store.verify", human=_store_verify)


# ---------- recipes ----------

recipe_app = typer.Typer(help="Recipes: steps wired into a graph, run with `latris data run`.",
                         no_args_is_help=True)
app.add_typer(recipe_app, name="recipe")


def _recipes(items: list[Any]) -> None:
    if not items:
        console.print("[dim](no recipes)[/dim]")
        return
    t = Table(show_header=True, header_style="bold")
    for col in ("Recipe", "Steps", "Outputs"):
        t.add_column(col)
    for r in items:
        t.add_row(escape(r.name), str(r.steps), escape(", ".join(r.outputs)) or "—")
    console.print(t)


def _recipe(r: Any) -> None:
    console.print(f"[bold]{escape(r.name)}[/bold] — {len(r.steps)} step{'' if len(r.steps) == 1 else 's'}"
                  + ("" if r.in_order else " [red](the steps form a cycle: listed as written)[/red]"))
    for d in r.datasets:
        console.print(f"  dataset {escape(d.name)}: {escape(d.dataset or 'not registered')} [dim]{d.dataset_id}[/dim]")
    for i, s in enumerate(r.steps, 1):
        console.print(f"{i}. [bold]{escape(s.name)}[/bold]{' (output)' if s.output else ''} — {escape(s.run)}")
        for read in s.reads:
            console.print(f"     {escape(read.argument)} ← {read.kind} {escape(read.source)}")
        for name, value in s.params.items():
            console.print(f"     {escape(name)} = {escape(repr(value))}")
        if s.key:
            console.print(f"     key: {escape(', '.join(s.key))}")
        for c in s.checks:
            settings = ", ".join(f"{name}={value!r}" for name, value in c.params.items())
            console.print(f"     check: {escape(c.check)}" + (f" ({escape(settings)})" if settings else ""))
    console.print(f"[dim]outputs: {escape(', '.join(r.outputs)) or 'none'} · {r.id}[/dim]")


def _recipe_check(c: Any) -> None:
    if c.ok:
        console.print(f"[green]ok[/green] — {escape(c.recipe)}: {c.checked} step{'' if c.checked == 1 else 's'} "
                      "fit their functions")
        return
    console.print(f"[red]{escape(c.recipe)} can't run[/red] — {len(c.problems)} "
                  f"problem{'' if len(c.problems) == 1 else 's'}")
    for p in c.problems:
        console.print(f"  ({p.kind}) {escape(p.message)}")


def _seen(s: Any) -> str:
    return f"{s.kind} {s.what}" + (f" ({s.mode})" if s.mode else "")


def _ran(r: Any, sha: str | None) -> None:
    for s in r.steps:
        held = f" · {len(s.checks)} check{'' if len(s.checks) == 1 else 's'} held" if s.checks else ""
        if s.succeeded:
            console.print(f"[green]ran[/green] {escape(s.step)}: {s.rows} rows, {len(s.columns)} columns · "
                          f"{s.output[:19]}… · {s.duration_seconds}s{held}")
        else:
            console.print(f"[red]failed[/red] {escape(s.step)}: {escape(s.error or '')}")
            for c in s.checks:
                for problem in c.problems:
                    console.print(f"     [red]{escape(c.check)}[/red]: {escape(problem)}")
        if s.observed is not None and s.observed.seen:
            console.print("     [yellow]observed[/yellow] beyond what it was handed: "
                          + escape("; ".join(_seen(x) for x in s.observed.seen))
                          + (f"; and {s.observed.more} more" if s.observed.more else ""))
            console.print(f"     [dim]{escape(s.observed.note)}[/dim]")
    if r.succeeded:
        console.print(f"[green]done[/green] {escape(r.recipe)}: {escape(', '.join(r.outputs))} stored"
                      + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))
    else:
        console.print(f"[red]stopped[/red] {escape(r.recipe)}: the steps before it keep their records, and the "
                      "steps after it didn't run"
                      + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


command(recipe_app, "data.recipe.list", human=_recipes)
command(recipe_app, "data.recipe.show", human=_recipe)
command(recipe_app, "data.recipe.check", human=_recipe_check)
command(app, "data.run", human=_ran)
