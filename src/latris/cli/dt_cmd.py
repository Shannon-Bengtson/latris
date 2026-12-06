"""``latris dt …``: decision trees. Built from the operations' specs (``operations/specs/dt.py``), as the
routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Decision trees: the best choice under uncertainty, and what information is worth.",
                  no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "element": "formalise.definitions",
    "branch": "formalise.values",
    "payoff": "formalise.values",
    "share_chance": "formalise.definitions",
    "settings": "formalise.definitions",
    "show": "formalise",
    "analyse": "analyse.options",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _element(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(r.target_id)} → {r.element}{_sha(sha)}")


def _branch(e: Any, sha: str | None) -> None:
    bits = [e.label, f"p {e.probability:g}" if e.probability is not None else None,
            f"value {e.value:+g}" if e.value else None]
    console.print(f"[green]set[/green] branch {escape(e.target_id)}: "
                  f"{escape(', '.join(b for b in bits if b) or 'updated')}{_sha(sha)}")


def _payoff(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] payoff {escape(e.target_id)} = {e.value:g}{_sha(sha)}")


def _chance(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(e.target_id)} resolves {escape(e.uncertainty)}{_sha(sha)}")


def _settings(s: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {s.objective}" + (f", {escape(s.units)}" if s.units else "") + _sha(sha))


def _print_tree(d: dict[str, Any], depth: int, units: str | None, via: str = "") -> None:
    from latris.operations.decision_tree import fmt

    tag = {"decision": "□", "chance": "○", "terminal": "◁"}[d["type"]]
    val = fmt(d["payoff"], units) if d["type"] == "terminal" else f"EV {fmt(d['ev'], units)}"
    console.print("  " * depth + escape(via) + f"{tag} {escape(d['node'])}  [dim]{val}[/dim]")
    for b in d.get("branches", []):
        bits = [b["label"]]
        if b["probability"] is not None:
            bits.append(f"p {b['probability']:.3g}")
        if b["value"]:
            bits.append(f"{b['value']:+g}")
        mark = "→ " if b["chosen"] else "  "
        _print_tree(b["to"], depth + 1, units, via=f"{mark}[{', '.join(bits)}] ")


def _problems(payload: dict[str, Any]) -> None:
    for p in payload["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")


def _show(t: Any) -> None:
    payload = t.analysis.model_dump(mode="json", exclude_unset=True)
    _problems(payload)
    if not payload["problems"]:
        _print_tree(payload["tree"], 0, payload["units"])


def _evpi(payload: dict[str, Any]) -> None:
    from latris.operations import decision_tree as dt

    u, ev = payload["units"], payload["evpi"]
    if ev["per_uncertainty"]:
        t = Table(show_header=True, header_style="bold", title="Value of perfect information")
        t.add_column("Uncertainty")
        t.add_column("EVPI", justify="right")
        t.add_column("Best choice if known")
        for x in sorted(ev["per_uncertainty"], key=lambda x: -x["evpi"]):
            t.add_row(escape(x["uncertainty"]), dt.fmt(x["evpi"], u),
                      escape("; ".join(f"{s}: {d['choice']}" for s, d in x["by_state"].items())))
        console.print(t)
        if ev["all"]:
            console.print(f"Knowing everything first: worth up to {dt.fmt(ev['all']['evpi'], u)}")
    for s in ev["skipped"]:
        console.print(f"[dim]not priced: {escape(s)}[/dim]")


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import decision_tree as dt
    from latris.operations.formalisms.decision_tree import threshold_lines

    _problems(payload)
    console.print(escape(dt.describe(payload)) + ".\n")
    if payload["problems"]:
        return
    if payload.get("options"):
        t = Table(show_header=True, header_style="bold", title=f"{payload['root']} ({payload['objective']})")
        t.add_column("Option")
        t.add_column("Expected value", justify="right")
        for o in payload["options"]:
            t.add_row(("[bold]" if o["best"] else "") + escape(o["option"]), dt.fmt(o["ev"], payload["units"]))
        console.print(t)
    _evpi(payload)
    for line in threshold_lines(payload):
        console.print(escape(line))
    if payload["unverified_on_path"]:
        console.print("[yellow]Unverified on the best path:[/yellow] "
                      + escape(", ".join(payload["unverified_on_path"])))
    if sha:
        console.print(f"\nrecorded{_sha(sha)}")


command(app, "dt.element", human=_element)
command(app, "dt.branch", human=_branch)
command(app, "dt.payoff", human=_payoff)
command(app, "dt.share-chance", human=_chance)
command(app, "dt.settings", human=_settings)
command(app, "dt.show", human=_show)
command(app, "dt.analyse", human=_analysed)
