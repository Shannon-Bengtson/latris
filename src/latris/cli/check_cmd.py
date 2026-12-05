"""Checks: is the model well-formed? `structure` (each model type's structure), `coherence` (stores that
contradict each other) and `integrity` (references between files). Facts, with no stage: what a stage asks
before the model moves on is `latris gate`."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit, json_mode

app = typer.Typer(
    help="Checks: `structure`, `coherence` and `integrity`. What a stage asks is `latris gate`.", no_args_is_help=True
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "checks"
console = Console()


@app.command("coherence")
@handle_cli_errors
def coherence() -> None:
    """Flag edges where the description and polarity tell opposite causal stories."""
    from latris.operations.analysis import run_coherence_check

    findings = run_coherence_check()

    if json_mode():
        emit(findings, human=lambda: None)
        if any(f.severity == "likely" for f in findings):
            raise typer.Exit(code=1)
        return

    if not findings:
        console.print("[green]No polarity ↔ description contradictions found.[/green]")
        return

    table = Table(show_header=True, header_style="bold", title="Coherence findings")
    table.add_column("#", style="dim")
    table.add_column("Severity")
    table.add_column("Edge ID")
    table.add_column("Polarity")
    table.add_column("Reason")
    for i, f in enumerate(findings, 1):
        sev_style = "red" if f.severity == "likely" else "yellow"
        table.add_row(
            str(i),
            f"[{sev_style}]{f.severity}[/{sev_style}]",
            f.target_id[:18] + ("…" if len(f.target_id) > 18 else ""),
            f.polarity,
            f.reason,
        )
    console.print(table)
    console.print(f"\n{len(findings)} finding(s).")
    likely = sum(1 for f in findings if f.severity == "likely")
    if likely:
        raise typer.Exit(code=1)


@app.command("structure")
@handle_cli_errors
def structure(
    model_type: str = typer.Option(
        None, "--type", "-t", help="Model type to check (default: every model type the project is)."
    ),
) -> None:
    """Is each model type's structure complete? Lists its problems (gaps block; advisories never do) and its score.

    Exits 1 while a type checked isn't ready.
    """
    from dataclasses import asdict

    from rich.markup import escape

    from latris.operations.checks.structure import structures

    found = structures(model_type)

    def human() -> None:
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

    emit([asdict(s) for s in found] if model_type is None else asdict(found[0]), human=human)
    if not all(s.ready for s in found):
        raise typer.Exit(code=1)


_SEVERITY_STYLE = {"error": "red", "warning": "yellow", "info": "dim"}


@app.command("integrity")
@handle_cli_errors
def integrity(
    show_info: bool = typer.Option(
        False, "--all", help="Also list history (challenges, findings, signoffs) about removed elements."
    ),
    fix: bool = typer.Option(
        False, "--fix",
        help="First remove rows about nodes/links that no longer exist (history kept), and point records "
        "whose target was kept as text at the factor or link it names.",
    ),
) -> None:
    """Does every reference between the project's files resolve?

    Errors: a link to a missing node, a row about a missing node or link, a
    citation of a source not in the library, a dataset that isn't
    registered, two nodes with one label, duplicate links, malformed IDs, a
    record about something that was never in the model.
    Warnings: a source_id that doesn't match its origin or doesn't resolve,
    an over-long stored extract. Exits 1 if there are errors.
    """
    from dataclasses import asdict

    from latris.operations.checks.integrity import check_integrity, remove_dangling_rows, resolve_unknown_targets

    if fix:
        removed, sha = remove_dangling_rows()
        if removed and not json_mode():
            console.print(
                f"[green]removed[/green] {removed} row(s) about deleted nodes/links · commit [cyan]{sha[:10]}[/cyan]"
            )
        resolved, sha = resolve_unknown_targets()
        if resolved and not json_mode():
            console.print(
                f"[green]resolved[/green] the target of {resolved} record(s) kept as text · "
                f"commit [cyan]{sha[:10]}[/cyan]"
            )
    report = check_integrity()

    def human() -> None:
        shown = [p for p in report.problems if show_info or p.severity != "info"]
        hidden = len(report.problems) - len(shown)
        if not shown:
            console.print("[green]Every reference resolves.[/green]")
        for p in shown:
            style = _SEVERITY_STYLE[p.severity]
            console.print(f"[{style}]{p.severity}[/{style}] {p.where}: {p.message}", highlight=False)
            if p.ids and p.severity != "info":
                console.print(f"   [dim]{', '.join(p.ids[:5])}{' …' if len(p.ids) > 5 else ''}[/dim]")
        if hidden:
            console.print(f"[dim]{hidden} note(s) about history on removed elements — `--all` lists them.[/dim]")

    emit({"ok": report.ok, "problems": [asdict(p) for p in report.problems]}, human=human)
    if not report.ok:
        raise typer.Exit(code=1)
