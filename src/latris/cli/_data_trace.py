"""``latris data trace``: a factor traced back to its data. Built from the operation's spec
(``operations/specs/_data_trace.py``), as the route is; this module holds how a person reads it.
``cli/data_cmd.py`` registers it on the ``data`` group."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._spec import command

console = Console()


def _step(s: Any) -> None:
    said = f" — {escape(s.summary)}" if s.summary else ""
    console.print(f"  step [bold]{escape(s.recipe)}/{escape(s.name)}[/bold] (`{escape(s.run)}`){said}")
    reads = ", ".join(f"{escape(a)} ← {escape(src)}" for a, src in s.inputs.items())
    if reads:
        console.print(f"    reads {reads}")
    console.print(f"    code {escape(s.code_words)} · {escape(s.origin_words)}")
    console.print(f"    {escape(s.review) if s.reviewed else '[yellow]unreviewed[/yellow]'}")
    if s.checks:
        console.print("    checks " + ", ".join(
            f"{escape(c.check)} ({'held' if c.passed else 'failed' if c.passed is False else 'not run'})"
            for c in s.checks))
    console.print("    tests " + (", ".join(f"{escape(t.statement)} ({escape(t.words)})" for t in s.tests)
                                  if s.tests else "[yellow]none[/yellow]"))
    run = s.latest_run
    if run is None:
        console.print("    latest run [yellow]none[/yellow]")
    else:
        from latris.operations.data_trace import RECORDED_WORDS

        how = "succeeded" if run.succeeded else f"[red]failed[/red] ({escape(run.error or '')})"
        console.print(f"    latest run {how}, {run.started_at.date().isoformat()}: {RECORDED_WORDS[run.recorded]}")


def _traced(t: Any) -> None:
    from latris.operations.data_trace import CLAIMED_WORDS

    if t.rests_on == "judgement":
        console.print(f"[bold]{escape(t.factor)}[/bold] rests on judgement alone: no data is bound to it "
                      "(`latris data bind <factor> <recipe>/<output> --column NAME`)")
        return
    console.print(f"[bold]{escape(t.factor)}[/bold] rests on data")
    for b in t.bindings:
        accepted = (f"accepted by {escape(', '.join(b.accepted_by))}" if b.accepted
                    else "[yellow]not accepted[/yellow]")
        console.print(f"\n{escape(b.statement)} ({accepted})")
        for s in b.steps:
            _step(s)
        for d in b.datasets:
            if d.name is None:
                console.print(f"  dataset [red]{escape(d.id)}, no longer registered[/red]")
                continue
            console.print(f"  dataset [bold]{escape(d.name)}[/bold] from {escape(d.location)} · "
                          f"{escape(d.fingerprint or '')}")
            console.print(f"    {escape(d.origin_words)} · {'checked' if d.checked else 'unchecked'} · "
                          f"{CLAIMED_WORDS}")
    if t.concerns:
        console.print("\n[yellow]Needs a look:[/yellow]")
        for c in t.concerns:
            console.print(f"  - {escape(c)}")


def register(app: typer.Typer) -> None:
    """Add ``trace`` to the ``data`` app."""
    command(app, "data.trace", human=_traced)
