"""``latris et …``: event trees. Built from the operations' specs (``operations/specs/et.py``), as the routes
are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Event tree operations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "element": "formalise.definitions",
    "order": "formalise.definitions",
    "sequence": "formalise.definitions",
    "remove_sequence": "formalise.definitions",
    "probability": "formalise.values",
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


def _order(store: Any, sha: str | None) -> None:
    lab = _labels()
    console.print(f"[green]set[/green] heading order: {escape(' → '.join(lab[h] for h in store.headings))}"
                  f"{_sha(sha)}")


def _path(steps: Any) -> str:
    lab = _labels()
    return ", ".join(f"{lab.get(s.heading, s.heading)}={s.answer}" for s in steps)


def _sequence(seq: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(_path(seq.path) or '(start)')} → "
                  f"{escape(_labels().get(seq.end_state, ''))}{_sha(sha)}")


def _removed(r: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] sequence{_sha(sha)}")


def _probability(e: Any, sha: str | None) -> None:
    cond = f" given {_path(e.given)}" if e.given else ""
    console.print(f"[green]set[/green] P({escape(_labels().get(e.target_id, ''))}=yes{escape(cond)}) = "
                  f"{e.p_yes:g}{_sha(sha)}")


def _frequency(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(_labels().get(e.target_id, ''))}: {e.frequency:g}/year{_sha(sha)}")


def _problems(payload: dict[str, Any]) -> None:
    for p in payload["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")


def _sequence_table(payload: dict[str, Any], title: str) -> Table:
    t = Table(show_header=True, header_style="bold", title=title)
    t.add_column("#", justify="right")
    for h in payload["headings"]:
        t.add_column(h, justify="center")
    t.add_column("End state")
    t.add_column("Probability", justify="right")
    if payload.get("frequency"):
        t.add_column("Per year", justify="right")
    for r in payload["sequences"]:
        ans = {a["heading"]: a["answer"] for a in r["answers"]}
        cells = [str(r["n"])] + [ans.get(h, "·") for h in payload["headings"]]
        cells += [escape(r["end_state"]), f"{r['probability']:.3g}" if r["probability"] is not None else "—"]
        if payload.get("frequency"):
            cells.append(f"{r['frequency']:.3g}" if r["frequency"] is not None else "—")
        t.add_row(*cells)
    return t


def _show(t: Any) -> None:
    payload = t.analysis.model_dump(mode="json", exclude_unset=True)
    _problems(payload)
    if payload["sequences"]:
        console.print(_sequence_table(payload, f"From {payload['initiator']}"))


def _end_states(payload: dict[str, Any]) -> None:
    t = Table(show_header=True, header_style="bold", title="End states")
    t.add_column("End state")
    t.add_column("Probability", justify="right")
    if payload["frequency"]:
        t.add_column("Per year", justify="right")
    t.add_column("Dominant sequence")
    for d in payload["end_states"]:
        share = d["dominant"]["share"]
        dom = f"#{d['dominant']['n']} ({share:.0%})" if share is not None else "—"
        row = [escape(d["end_state"]), f"{d['probability']:.3g}"]
        if payload["frequency"]:
            row.append(f"{d['frequency']:.3g}")
        t.add_row(*row, dom)
    console.print(t)
    weak = sorted({v["heading"] for v in payload["values"] if v["weak"]})
    if weak:
        console.print(f"Values nobody has verified: {escape(', '.join(weak))}")


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import event_tree as et

    _problems(payload)
    console.print(escape(et.describe(payload)) + ".\n")
    if payload["problems"]:
        return
    console.print(_sequence_table(payload, "Sequences"))
    if payload["quantified"]:
        _end_states(payload)
    if payload["missing"]:
        console.print("Not quantified — missing: " + escape("; ".join(payload["missing"])))
    if sha:
        console.print(f"\nrecorded{_sha(sha)}")


command(app, "et.element", human=_element)
command(app, "et.order", human=_order)
command(app, "et.sequence", human=_sequence)
command(app, "et.remove-sequence", human=_removed)
command(app, "et.probability", human=_probability)
command(app, "et.frequency", human=_frequency)
command(app, "et.show", human=_show)
command(app, "et.analyse", human=_analysed)
