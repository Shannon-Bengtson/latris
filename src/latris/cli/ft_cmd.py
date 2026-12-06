"""``latris ft …``: fault trees. Built from the operations' specs (``operations/specs/ft.py``), as the routes
are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Fault tree operations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "event": "formalise.definitions",
    "gate": "formalise.definitions",
    "probability": "formalise.values",
    "show": "formalise",
    "analyse": "analyse.base_case",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _labels() -> dict[str, str]:
    from latris.operations import nodes as node_ops

    return {e.id: e.label for e in node_ops.list_nodes()}


def _event(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(_labels().get(r.target_id, r.target_id[:15]))} → {r.event_type}"
                  f"{_sha(sha)}")


def _gate(e: Any, sha: str | None) -> None:
    shown = f"vote {e.k}-of-n" if e.gate == "vote" else e.gate.upper()
    console.print(f"[green]set[/green] {escape(_labels().get(e.target_id, ''))} gate → {shown}{_sha(sha)}")


def _probability(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] P({escape(_labels().get(e.target_id, ''))}) = {e.probability:g}{_sha(sha)}")


def _walk(d: Any, depth: int) -> None:
    bits = []
    if d.gate:
        bits.append(f"[bold]{d.gate.upper()}[/bold]")
    if d.probability is not None:
        bits.append(f"p={d.probability:g}")
    if d.type == "undeveloped_event":
        bits.append("[dim]undeveloped[/dim]")
    if d.shared:
        bits.append("[dim]shared: feeds more than one gate[/dim]")
    tag = f"  ({', '.join(bits)})" if bits else ""
    console.print("  " * depth + ("└ " if depth else "") + escape(d.event) + tag)
    for c in d.inputs:
        _walk(c, depth + 1)


def _show(t: Any) -> None:
    if t.tree is None:
        console.print("[dim](no top event yet — `latris ft event <factor> top_event`)[/dim]")
    else:
        _walk(t.tree, 0)
    for p in t.problems:
        console.print(f"[yellow]![/yellow] {escape(t.labels.get(p.target_id or '', '(tree)'))}: {escape(p.message)}")


def _cut_sets(payload: dict[str, Any]) -> None:
    t = Table(show_header=True, header_style="bold", title="Minimal cut sets")
    t.add_column("Events")
    t.add_column("Order", justify="right")
    t.add_column("Probability", justify="right")
    for c in payload["cut_sets"][:20]:
        t.add_row(escape(" AND ".join(c["events"])), str(c["order"]),
                  f"{c['probability']:.3g}" if c["probability"] is not None else "—")
    console.print(t)
    if payload["cut_sets_total"] > 20:
        console.print(f"[dim]…and {payload['cut_sets_total'] - 20} more (--json lists up to 200)[/dim]")


def _importance(payload: dict[str, Any]) -> None:
    t = Table(show_header=True, header_style="bold", title="Importance (by Fussell–Vesely)")
    for col in ("Event", "p", "Fussell–Vesely", "Birnbaum", "RAW", "Provenance"):
        t.add_column(col, justify="left" if col in ("Event", "Provenance") else "right")
    for i in payload["importance"]:
        prov = f"{i['origin']}" + (f", {i['source']}" if i["source"] else "")
        prov += " · [yellow]weak[/yellow]" if i["weak"] else " · verified"
        t.add_row(escape(i["event"]), f"{i['probability']:.3g}", f"{i['fussell_vesely']:.3f}",
                  f"{i['birnbaum']:.3g}", f"{i['raw']:.3g}" if i["raw"] is not None else "—", prov)
    console.print(t)


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import fault_tree as ft

    for p in payload["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")
    for o in payload["outside_inputs"]:
        console.print(f"[dim]left out (not in the tree): {escape(o)}[/dim]")
    console.print(escape(ft.describe(payload)) + ".\n")
    if payload["quantified"]:
        pr = payload["probability"]
        console.print(f"Top-event probability: [bold]{pr['exact']:.4g}[/bold] (exact) · rare-event "
                      f"approximation {pr['rare_event']:.4g} · min-cut upper bound "
                      f"{pr['min_cut_upper_bound']:.4g}\n")
    if payload["cut_sets"]:
        _cut_sets(payload)
    if payload["importance"]:
        _importance(payload)
    if payload["missing_probabilities"]:
        console.print("No probability yet: " + escape(", ".join(payload["missing_probabilities"])))
    if sha:
        console.print(f"\nrecorded{_sha(sha)}")


command(app, "ft.event", human=_event)
command(app, "ft.gate", human=_gate)
command(app, "ft.probability", human=_probability)
command(app, "ft.show", human=_show)
command(app, "ft.analyse", human=_analysed)
