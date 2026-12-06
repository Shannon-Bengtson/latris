"""``latris bowtie …``: bow-ties. Built from the operations' specs (``operations/specs/bowtie.py``), as the
routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Bow-tie (threats, barriers, consequences) operations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "element": "formalise.definitions",
    "barrier": "formalise.definitions",
    "frequency": "formalise.values",
    "show": "formalise",
    "analyse": "analyse.base_case",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _labels() -> dict[str, str]:
    from latris.operations import nodes as node_ops

    return {e.id: e.label for e in node_ops.list_nodes()}


def _element(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(_labels().get(r.target_id, r.target_id[:15]))} → {r.element}"
                  f"{_sha(sha)}")


def _barrier(e: Any, sha: str | None) -> None:
    bits = [b for b in (e.barrier_type, e.status, f"pfd {e.pfd:g}" if e.pfd is not None else None,
                        e.owner and f"owner {e.owner}") if b]
    console.print(f"[green]set[/green] barrier {escape(_labels().get(e.target_id, ''))}: "
                  f"{escape(', '.join(bits)) or 'provenance'}{_sha(sha)}")


def _frequency(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(_labels().get(e.target_id, ''))}: {e.frequency:g}/year{_sha(sha)}")


def _problems(payload: dict[str, Any]) -> bool:
    for p in payload["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")
    return bool(payload["problems"])


def _barrier_text(name: str, by: dict[str, Any]) -> str:
    b = by.get(name, {})
    bits = []
    if b.get("status") and b["status"] != "in_place":
        bits.append(b["status"].replace("_", " "))
    if b.get("pfd") is not None:
        bits.append(f"pfd {b['pfd']:g}")
    return f"[{name}{' — ' + ', '.join(bits) if bits else ''}]"


def _show(bt: Any) -> None:
    payload = bt.lines.model_dump(mode="json", exclude_unset=True)
    if _problems(payload):
        return
    by = {b["barrier"]: b for b in payload["barriers"]}
    if payload["hazard"]:
        console.print(f"Hazard: {escape(payload['hazard'])}")
    console.print(f"Top event: [bold]{escape(payload['top'])}[/bold]\n")
    for side, title in (("prevention", "Prevention (threat → top event)"),
                        ("mitigation", "Mitigation (top event → consequence)")):
        console.print(f"[bold]{title}[/bold]")
        for ln in payload["lines"]:
            if ln["side"] == side:
                mid = " → ".join(_barrier_text(b, by) for b in ln["barriers"]) or "[red](no barrier)[/red]"
                console.print(f"  {escape(ln['from'])} → {escape(mid) if ln['barriers'] else mid} → "
                              f"{escape(ln['to'])}")
        console.print()
    if payload["escalation"]:
        console.print("[bold]Escalation factors[/bold]")
        for e in payload["escalation"]:
            ctrl = escape(" → ".join(f"[{c}]" for c in e["controls"])) or "[red](no control)[/red]"
            console.print(f"  {escape(e['factor'])} → {ctrl} → degrades {escape(e['degrades'])}")


_FLAGS = (("unprotected", "No effective barrier"), ("single_barrier", "Resting on one barrier"),
          ("shared", "Barriers on more than one line (one failure takes them all)"),
          ("uncontrolled_escalation", "Escalation factors with no control"),
          ("not_in_place", "Barriers degraded or not in place"), ("no_owner", "Barriers with no owner"))


def _barrier_table(payload: dict[str, Any]) -> Table:
    t = Table(show_header=True, header_style="bold", title="Barriers (most buy first)")
    for col in ("Barrier", "Side", "PFD", "Lines", "RAW", "Owner", "Value"):
        t.add_column(col, justify="right" if col in ("PFD", "Lines", "RAW") else "left")
    for b in payload["barriers"]:
        value = "[yellow]weak[/yellow]" if b["weak"] else "verified"
        value += f" ({escape(b['source'])})" if b["source"] else ""
        t.add_row(escape(b["barrier"]), {"prevention": "prev", "mitigation": "mitig"}.get(b["side"], "control"),
                  f"{b['pfd']:g}" if b["pfd"] is not None else "—", str(b["lines"]),
                  f"{b['raw']:.3g}" if b["raw"] is not None else "—", escape(b["owner"] or "—"), value)
    return t


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import bow_tie as bt

    problems = _problems(payload)
    for o in payload["outside_inputs"]:
        console.print(f"[dim]left out (not in the bow-tie): {escape(o)}[/dim]")
    console.print(escape(bt.describe(payload)) + ".\n")
    if problems:
        return
    f = bt.flags(payload)
    for key, title in _FLAGS:
        if f[key]:
            console.print(f"[bold]{title}:[/bold] {escape(', '.join(f[key]))}")
    if payload["quantified"]:
        fr = payload["frequency"]
        console.print(f"\nTop-event frequency: [bold]{fr['top']:.3g}[/bold] per year")
        for c, v in fr["consequences"].items():
            console.print(f"  {escape(c)}: {v:.3g} per year")
    console.print()
    console.print(_barrier_table(payload))
    if payload["missing"]:
        console.print("Not quantified — missing: " + escape(", ".join(payload["missing"])))
    if sha:
        console.print(f"\nrecorded{_sha(sha)}")


command(app, "bowtie.element", human=_element)
command(app, "bowtie.barrier", human=_barrier)
command(app, "bowtie.frequency", human=_frequency)
command(app, "bowtie.show", human=_show)
command(app, "bowtie.analyse", human=_analysed)
