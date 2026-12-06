"""``latris check …``: is the model well-formed? `structure` (each model type's structure), `coherence`
(stores that contradict each other) and `integrity` (references between files; `fix` puts right what can
be). Facts, with no stage: what a stage asks before the model moves on is `latris gate`. Built from the
operations' specs (``operations/specs/check.py``), as the routes are; this module holds how a person reads
them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(
    help="Checks: `structure`, `coherence`, `integrity` and `fix`. What a stage asks is `latris gate`.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "checks"
console = Console()

_SEVERITY_STYLE = {"error": "red", "warning": "yellow", "info": "dim"}


def _summary(d: dict[str, Any]) -> None:
    scores = d["scores"]
    console.print(f"Workshop {scores['workshop']}/100 (factors described) · report {scores['report']}/100 "
                  "(elements cited)")
    for s in d["model_types"]:
        if s["availability"] == "stable":
            mark = "[green]✓[/green]" if s["ready"] else "[yellow]✗[/yellow]"
            console.print(f"{mark} {escape(s['display_name'])} — {s['score']}/100")
    for name, value in d["gaps"].items():
        count = len(value) if isinstance(value, list) else value
        if count:
            console.print(f"  - {name.replace('_', ' ')}: {count}")


def _structure(found: list[Any]) -> None:
    if not found:
        console.print("[dim]No model type chosen: the project is a model map, with no structure of a type to "
                      "check. `latris project choose <type>` chooses one.[/dim]")
    for s in found:
        mark = "[green]✓[/green]" if s.ready else "[yellow]✗[/yellow]"
        console.print(f"{mark} [bold]{escape(s.display_name)}[/bold] — {s.score}/100. {escape(s.summary)}")
        for p in s.problems:
            tag = "[dim]·[/dim]" if p.severity == "advisory" else "  -"
            who = f"{escape(p.label)}: " if p.label else ""
            console.print(f"  {tag} {who}{escape(p.message)} [dim]({p.kind})[/dim]", highlight=False)


def _problems(problems: list[Any]) -> None:
    for p in problems:
        style = _SEVERITY_STYLE[p.severity]
        console.print(f"[{style}]{p.severity}[/{style}] {p.where}: {escape(p.message)}", highlight=False)
        if p.ids and p.severity != "info":
            console.print(f"   [dim]{', '.join(p.ids[:5])}{' …' if len(p.ids) > 5 else ''}[/dim]")


def _integrity(r: Any) -> None:
    if not r.problems:
        console.print("[green]Every reference resolves.[/green]")
    _problems(r.problems)
    if r.hidden:
        console.print(f"[dim]{r.hidden} note(s) about history on removed elements — `--all` lists them.[/dim]")


def _fixed(r: Any, sha: str | None) -> None:
    done = f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""
    console.print(f"[green]removed[/green] {r.removed} row(s) about deleted nodes/links; [green]resolved[/green] "
                  f"the target of {r.resolved} record(s) kept as text{done}")
    if r.remaining:
        console.print("Still to put right (a person's call):")
        _problems(r.remaining)


def _coherence(found: list[Any]) -> None:
    if not found:
        console.print("[green]No polarity ↔ description contradictions found.[/green]")
        return
    table = Table(show_header=True, header_style="bold", title="Coherence findings")
    for c in ("#", "Severity", "Edge ID", "Polarity", "Reason"):
        table.add_column(c)
    for i, f in enumerate(found, 1):
        style = "red" if f.severity == "likely" else "yellow"
        table.add_row(str(i), f"[{style}]{f.severity}[/{style}]",
                      f.target_id[:18] + ("…" if len(f.target_id) > 18 else ""), f.polarity, escape(f.reason))
    console.print(table)
    console.print(f"\n{len(found)} finding(s).")


command(app, "check.summary", human=_summary)
command(app, "check.structure", human=_structure)
command(app, "check.integrity", human=_integrity)
command(app, "check.fix", human=_fixed)
command(app, "check.coherence", human=_coherence)
