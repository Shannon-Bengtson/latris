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
    if not s.needed:
        console.print("[dim]the current commit refers to no stored objects[/dim]")
        return
    console.print(f"the current commit refers to {len(s.needed)} object{'' if len(s.needed) == 1 else 's'}; "
                  + (f"[yellow]{len(s.missing)} missing here[/yellow] (`latris data pull`)" if s.missing
                     else "all are here"))
    missing = set(s.missing)
    for fp in s.needed:
        console.print(f"  {escape(fp)}  " + ("[yellow]missing[/yellow]" if fp in missing else "here"))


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


# ---------- the store's remote ----------

remote_app = typer.Typer(help="The data store's remote: where objects are pushed to and pulled from.",
                         no_args_is_help=True)
app.add_typer(remote_app, name="remote")


def _remote_show(r: Any) -> None:
    if r.location is None:
        console.print("[dim](no remote — `latris data remote set <url-or-path>`)[/dim]")
        return
    console.print(f"[bold]{escape(r.location)}[/bold] ({r.kind})")


def _remote_set(r: Any, sha: str | None) -> None:
    console.print(f"[green]remote[/green] {escape(r.location)} ({r.kind})"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else " · unchanged"))


def _transferred(verb: str, there: str, source: str) -> Any:
    def show(t: Any) -> None:
        n = len(t.copied)
        console.print(f"[green]{verb}[/green] {n} object{'' if n == 1 else 's'} · {t.already_there} already "
                      f"{there} · the commit refers to {t.needed} · remote {escape(t.remote)}")
        for fp in t.missing:
            console.print(f"  [yellow]missing[/yellow] {escape(fp)}: not {source} either")
        for r in t.refused:
            console.print(f"  [red]refused[/red] {escape(r.fingerprint)}: {escape(r.message)}")

    return show


command(remote_app, "data.remote.show", human=_remote_show)
command(remote_app, "data.remote.set", human=_remote_set)
command(app, "data.push", human=_transferred("pushed", "on the remote", "here"))
command(app, "data.pull", human=_transferred("pulled", "here", "on the remote"))
