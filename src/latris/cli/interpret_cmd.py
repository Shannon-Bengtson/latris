"""Interpret phase CLI — sections, claims, AI prose.

Each command is built from its operation's spec (``operations/specs/interpret.py``), as its route is; this
module only says how a result reads to a person. ``interpret generate-prose`` writes the AI's prose into
``interpretation.yaml`` (a bare ``ai call run InterpretXxx`` only prints it).
"""

from __future__ import annotations

import typer
from rich.console import Console

from latris.cli._spec import command

app = typer.Typer(help="Interpret phase: sections, claims, AI prose.", no_args_is_help=True)
console = Console()


def _sha(sha: str | None) -> str:
    return f"commit [cyan]{sha[:10]}[/cyan]" if sha else "nothing to commit"


def _list(result) -> None:
    if not result.sections:
        console.print("[dim](no sections — run `interpret initialise` first)[/dim]")
        return
    for s in result.sections:
        console.print(
            f"[cyan]{s.id[:20]}[/cyan]  {s.section_type} ({s.model_type})  "
            f"state=[bold]{s.generation_state}[/bold]{' [yellow](out of date)[/yellow]' if s.stale else ''}  "
            f"claims={len(s.claims or [])}  prose={len(s.prose or '')}c"
        )


def _show(s) -> None:
    console.print(f"[bold]{s.section_type}[/bold] ({s.model_type}) · {s.id} · state={s.generation_state}")
    if s.stale:
        console.print(
            "[yellow]The prose is out of date: the claims below changed after it was written. "
            "Rewrite it with `latris interpret set-prose`.[/yellow]"
        )
    console.print("\n[bold]Claims[/bold]")
    for i, claim in enumerate(s.claims, 1):
        console.print(f"  {i}. {claim}", markup=False, highlight=False)
    if not s.claims:
        console.print("  (none — run `latris interpret refresh-claims` after changing the model)")
    console.print("\n[bold]Prose[/bold]")
    console.print(s.prose or "(empty)", markup=False, highlight=False)
    earlier = s.prose_versions[:-1]
    if earlier:
        console.print("\n[bold]Earlier versions[/bold] (bring one back with `latris interpret restore-prose`)")
        for v in reversed(earlier):
            # One line each, however narrow the terminal: Rich would otherwise break it at the
            # console's width, splitting the version's ID or its text.
            console.print(f"  {_version_line(v)}", markup=False, highlight=False, soft_wrap=True)


def _version_line(v) -> str:
    """One earlier version: its ID, when, who wrote the words (and who restored them), and how it begins."""
    from latris.schema.ids import id_timestamp

    when = id_timestamp(v.version_id).strftime("%Y-%m-%d %H:%M")
    by = "AI" if v.source == "ai" else "a person"
    if v.restored_from:
        by += f", restored by {v.restored_by.name if v.restored_by else 'a person'}"
    text = " ".join(v.text.split())
    return f"{v.version_id}  {when}  ({by})  {text[:60] + '…' if len(text) > 60 else text}"


def _initialised(result, sha) -> None:
    console.print(f"[green]initialised[/green] {len(result.sections)} section(s) · {_sha(sha)}")
    for s in result.sections:
        console.print(f"  · [cyan]{s.id[:20]}[/cyan]  {s.section_type} ({s.model_type})  state={s.generation_state}")
    for skipped in result.skipped:
        console.print(f"[yellow]skipped[/yellow] {skipped.model_type.upper()}: {skipped.reason}",
                      markup=False, highlight=False)


def _wrote(s, sha) -> None:
    console.print(f"[green]wrote[/green] {s.section_type} ({s.model_type}) · {_sha(sha)}")


def _restored(s, sha) -> None:
    v = s.prose_versions[-1]
    console.print(f"[green]restored[/green] {s.section_type} ({s.model_type}) to version {v.restored_from} · "
                  f"{_sha(sha)}")


def _refreshed(result, sha) -> None:
    if len(result.sections) == 1:
        s = result.sections[0]
        console.print(f"[green]refreshed[/green] {s.section_type} (claims={len(s.claims)}) · {_sha(sha)}"
                      + (" · [yellow]prose out of date[/yellow]" if s.stale else ""))
        return
    console.print(f"[green]refreshed[/green] {len(result.sections)} section(s) · {_sha(sha)}")
    stale = [s.section_type for s in result.sections if s.stale]
    if stale:
        console.print(f"[yellow]out of date (rewrite the prose):[/yellow] {', '.join(stale)}")


def _cost(cost: float | None) -> str:
    return f"${cost:.4f}" if cost is not None else "—"


def _generated(result) -> None:
    console.print(f"[green]generated[/green] {result.section.section_type} · interaction "
                  f"[cyan]{(result.interaction_id or '')[:20]}…[/cyan] · cost {_cost(result.cost_usd)}")


def _generated_all(result) -> None:
    total = len(result.generated) + len(result.failed)
    if not total:
        console.print("[dim]no sections to generate — run `interpret initialise` first, or check that at least "
                      "one selected model type's structure is complete (`latris check structure`).[/dim]")
        return
    for g in result.generated:
        console.print(f"  · {g.section.section_type}: ok ({_cost(g.cost_usd) if g.cost_usd else '—'})")
    for f in result.failed:
        console.print(f"  · [red]{f.section_type}: {f.error}[/red]")
    console.print(f"\n[green]done[/green] · {len(result.generated)}/{total} sections · total cost "
                  f"${result.total_cost_usd:.4f}")


def _sections(result) -> None:
    for s in result.specs:
        console.print(f"[cyan]{s.section_type}[/cyan]  {s.display_name} ({s.audience}) — {s.description}",
                      highlight=False)


command(app, "interpret.initialise", human=_initialised)
command(app, "interpret.list", human=_list)
command(app, "interpret.show", human=_show)
command(app, "interpret.set-prose", human=_wrote)
command(app, "interpret.restore-prose", human=_restored)
command(app, "interpret.refresh-claims", human=_refreshed)
command(app, "interpret.generate-prose", human=_generated)
command(app, "interpret.generate-all", human=_generated_all)
command(app, "interpret.sections", human=_sections)
