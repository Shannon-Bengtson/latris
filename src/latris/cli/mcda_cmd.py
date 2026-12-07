"""``latris mcda …``: multi-criteria decision analysis. Built from the operations' specs
(``operations/specs/mcda.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Multi-criteria decision analysis: options against weighted criteria.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "element": "formalise.definitions",
    "criterion": "formalise.values",
    "score": "formalise.values",
    "show": "formalise",
    "analyse": "analyse.options",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _element(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(r.target_id)} → {r.element}{_sha(sha)}")


def _criterion(e: Any, sha: str | None) -> None:
    bits = [f"weight {e.weight:g}" if e.weight is not None else None, e.direction,
            f"scale {e.worst:g}–{e.best:g}" if e.worst is not None and e.best is not None else None]
    console.print(f"[green]set[/green] criterion {escape(e.target_id)}: "
                  f"{escape(', '.join(b for b in bits if b) or 'updated')}{_sha(sha)}")


def _score(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(e.target_id)} on {escape(e.criterion)} = {e.value:g}{_sha(sha)}")


def _show(m: Any) -> None:
    lab = m.labels
    settings = {c.target_id: c for c in m.criteria}
    scores = {(s.target_id, s.criterion): s.value for s in m.scores}
    t = Table(show_header=True, header_style="bold")
    t.add_column("Option")
    for c in m.criterion_ids:
        s = settings.get(c)
        sub = []
        if s and s.weight is not None:
            sub.append(f"w {s.weight:g}")
        if s and s.direction:
            sub.append("↑" if s.direction == "higher" else "↓")
        t.add_column(f"{lab[c]}\n{' '.join(sub)}", justify="right")
    for o in m.options:
        t.add_row(escape(lab[o]), *(f"{scores[(o, c)]:g}" if (o, c) in scores else "[red]—[/red]"
                                    for c in m.criterion_ids))
    console.print(t)
    for p in m.problems:
        console.print(f"[yellow]![/yellow] {escape(lab.get(p.target_id or '', '(model)'))}: {escape(p.message)}")


def _notes(payload: dict[str, Any]) -> None:
    m = payload["margin"]
    if m and m["unverified_scores"]:
        console.print(f"[yellow]The margin rests on unverified scores:[/yellow] "
                      f"{escape(', '.join(m['unverified_scores']))}")
    if payload["flat"]:
        console.print("[yellow]Every option scores the same on:[/yellow] "
                      f"{escape(', '.join(payload['flat']))} — it can't separate them.")
    if payload["outside"]:
        console.print("[yellow]Scores outside the stated scale (clamped to its end):[/yellow] "
                      f"{escape(', '.join(payload['outside']))}")
    if payload.get("extended"):
        console.print("[dim]Scores beyond a scale whose ends are reference levels (below 0 or above 100): "
                      f"{escape(', '.join(payload['extended']))}[/dim]")
    if any(w["local_scale"] for w in payload["weights"]):
        console.print("[dim]Some criteria use the options' own range as their scale; adding an option shifts it "
                      "and the weights would need revisiting (set --worst/--best).[/dim]")


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import mcda
    from latris.operations.formalisms.mcda import reversal_lines

    for p in payload["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")
    console.print(escape(mcda.describe(payload)) + ".\n")
    if payload["problems"]:
        return
    t = Table(show_header=True, header_style="bold", title="Ranking (points of 100, by criterion)")
    t.add_column("Option")
    t.add_column("Total", justify="right")
    for c in payload["criteria"]:
        t.add_column(c, justify="right")
    for r in payload["ranking"]:
        t.add_row(escape(r["option"]), f"{r['total']:.1f}", *(f"{r['contributions'][c]:.1f}"
                                                                for c in payload["criteria"]))
    console.print(t)
    console.print("[bold]Weights, and how far each would have to move to change the top choice:[/bold]")
    for line in reversal_lines(payload):
        console.print(f"  {escape(line)}")
    if payload["dominated"]:
        console.print("Dominated: " + escape("; ".join(f"{d['option']} (by {', '.join(d['by_all'])})"
                                                       for d in payload["dominated"])))
    if payload["place_switches"]:
        console.print("[bold]Lower places, and the weight at which two neighbours swap:[/bold]")
        for s in payload["place_switches"]:
            at = s["up"] if s["up"] is not None else s["down"]
            console.print(escape(f"  {s['criterion']} (weight {s['weight']:.0%}): {s['above']} and {s['below']} "
                                 f"(places {s['place']} and {s['place'] + 1}) swap at {at:.1%}"))
    _notes(payload)
    if sha:
        console.print(f"\nrecorded{_sha(sha)}")


command(app, "mcda.element", human=_element)
command(app, "mcda.criterion", human=_criterion)
command(app, "mcda.score", human=_score)
command(app, "mcda.show", human=_show)
command(app, "mcda.analyse", human=_analysed)
