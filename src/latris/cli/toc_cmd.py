"""``latris toc …``: theory of change and process tracing. Built from the operations' specs
(``operations/specs/toc.py``), as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Theory of Change (results chain) operations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "level": "formalise.definitions",
    "levels": "formalise.definitions",
    "analyse": "analyse.structural",
    "prior": "formalise.values",
    "test": "formalise.values",
    "remove_test": "formalise.values",
    "tests": "formalise.values",
    "trace": "analyse.base_case",
    "impact": "analyse.estimation",
}
console = Console()

_STATUS_STYLE = {"checked": "green", "cited": "yellow", "untested": "red", "contested": "magenta"}
_FOUND = {True: "found", False: "not found", None: "not yet looked for"}


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _recorded(sha: str | None) -> None:
    if sha:
        console.print(f"\nrecorded · commit [cyan]{sha[:10]}[/cyan]")


def _level(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(r.label)} → {r.level}{_sha(sha)}")


def _levels(r: Any) -> None:
    if not r.rows and not r.no_level:
        console.print("[dim](no factors)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Level")
    table.add_column("Factor")
    for row in r.rows:
        table.add_row(r.names[row.level], escape(row.node))
    for name in r.no_level:
        table.add_row("[red]no level[/red]", escape(name))
    console.print(table)


def _pathway_table(payload: dict[str, Any]) -> Table:
    table = Table(show_header=True, header_style="bold", title="Pathways (weakest first)")
    table.add_column("Pathway")
    table.add_column("Weakest link")
    table.add_column("Links below checked")
    order = {"contested": 0, "untested": 1, "cited": 2, "checked": 3}
    for p in sorted(payload["pathways"], key=lambda p: order[p["status"]]):
        style = _STATUS_STYLE[p["status"]]
        table.add_row(escape(" → ".join(p["path"])), f"[{style}]{p['status']}[/{style}]",
                      escape(", ".join(p["weak_links"])) or "—")
    return table


def _link_table(on: list[dict[str, Any]]) -> Table:
    table = Table(show_header=True, header_style="bold", title="Links on a pathway")
    table.add_column("Link")
    table.add_column("Evidence")
    table.add_column("For / checked / against", justify="right")
    table.add_column("Assumptions", justify="right")
    table.add_column("Note")
    for lk in on:
        style = _STATUS_STYLE[lk["status"]]
        note = "leap: skips levels — state the steps between" if lk["leap"] else ""
        table.add_row(escape(lk["label"]), f"[{style}]{lk['status']}[/{style}]",
                      f"{lk['sources_for']} / {lk['sources_for_checked']} / {lk['sources_against']}",
                      str(lk["assumptions"]) if lk["assumptions"] else "[red]0[/red]", note)
    return table


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import toc

    problems = payload["problems"]
    if problems:
        console.print(f"[yellow]{len(problems)} structure problem(s):[/yellow]")
        for p in problems:
            console.print(f"  - {escape(p['label'])}: {escape(p['message'])}")
        console.print()
    counts = ", ".join(f"{n} {toc.LEVEL_NAMES[lvl].lower()}" for lvl, n in payload["counts"].items() if n)
    if counts:
        console.print(f"Levels: {counts}")
    console.print(escape(toc.describe(payload)) + ".\n")
    if payload["pathways"]:
        console.print(_pathway_table(payload))
    on = [lk for lk in payload["links"] if lk["on_pathway"]]
    if on:
        console.print(_link_table(on))
    _recorded(sha)


def _prior(e: Any, sha: str | None) -> None:
    console.print(f"[green]prior[/green] {escape(e.label)} = {e.prior:g}{_sha(sha)}")


def _test(e: Any, sha: str | None) -> None:
    console.print(f"[green]test[/green] {escape(e.name)} on {escape(e.label)}: {e.type}, "
                  f"{_FOUND[e.found]}{_sha(sha)}")


def _removed(r: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] {escape(r.removed)} from {escape(r.link)}{_sha(sha)}")


def _judgements(r: Any) -> None:
    from latris.operations.targets import names

    if not r.priors and not r.tests:
        console.print("[dim](no priors or tests yet)[/dim]")
        return
    known = names()
    for p in r.priors:
        console.print(f"prior on {escape(known.get(p.target_id, p.target_id))}: {p.prior:g}")
    for t in r.tests:
        console.print(f"test {escape(t.name)} on {escape(known.get(t.target_id, t.target_id))}: "
                      f"if true {t.p_if_true:g}, "
                      f"if false {t.p_if_false:g}, {_FOUND[t.found]}")


def _pct(x: float) -> str:
    return f"{x:.0%}"


def _traced_links(payload: dict[str, Any]) -> None:
    table = Table(show_header=True, header_style="bold", title="Links")
    for col in ("Link", "Prior", "Tests carried out", "Posterior", "Verdict"):
        table.add_column(col)
    for lk in payload["links"]:
        done = [t for t in lk["tests"] if t["found"] is not None]
        tests = "; ".join(f"{t['test']} ({t['type']}, {'passed' if t['found'] else 'failed'})"
                          for t in done) or "[dim]none[/dim]"
        table.add_row(escape(lk["link"]), _pct(lk["prior"]), tests, _pct(lk["posterior"]), lk["verdict"])
    console.print(table)


def _pending(payload: dict[str, Any]) -> None:
    pending = [(lk["link"], t) for lk in payload["links"] for t in lk["pending"]]
    if not pending:
        return
    table = Table(show_header=True, header_style="bold", title="Tests to run (most informative first)")
    for col in ("Link", "Test", "Type", "If found", "If not found"):
        table.add_column(col)
    for name, t in sorted(pending, key=lambda c: -abs(c[1]["if_found"] - c[1]["if_not_found"])):
        table.add_row(escape(name), escape(t["test"]), t["type"], _pct(t["if_found"]), _pct(t["if_not_found"]))
    console.print(table)


def _traced(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import process_tracing as pt

    console.print(escape(pt.describe(payload)) + ".\n")
    if payload["links"]:
        _traced_links(payload)
    if payload["pathways"]:
        table = Table(show_header=True, header_style="bold", title="Pathways")
        for col in ("Pathway", "Confidence", "Weakest link"):
            table.add_column(col)
        for pw in payload["pathways"]:
            table.add_row(escape(" → ".join(pw["path"])), _pct(pw["confidence"]),
                          f"{escape(pw['weakest'])} ({_pct(pw['weakest_posterior'])})")
        console.print(table)
    _pending(payload)
    if payload["rests_on_unverified"]:
        console.print("[yellow]Judgements nobody has verified:[/yellow] "
                      + escape(", ".join(payload["rests_on_unverified"])))
    _recorded(sha)


def _g(x: float) -> str:
    return f"{x:.4g}"


def _impact(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import impact as ops

    console.print(escape(ops.describe(payload)) + ".\n")
    table = Table(show_header=True, header_style="bold")
    for col in ("", "Estimate", "95% CI", "p"):
        table.add_column(col)
    if payload["method"] == "its":
        parts = tuple(ops.its_rows(payload))
    else:
        parts = (("Difference-in-differences", payload["effect"]),)
        pt = payload["pre_trend_difference"]
        if pt.get("testable"):
            parts += (("Pre-period trend difference", pt),)
    for name, c in parts:
        table.add_row(name, _g(c["estimate"]), f"{_g(c['ci_low'])} to {_g(c['ci_high'])}", _g(c["p"]))
    console.print(table)
    if payload["method"] == "did":
        m = payload["means"]
        console.print(f"Means — treated {_g(m['treated_before'])} → {_g(m['treated_after'])}, comparison "
                      f"{_g(m['comparison_before'])} → {_g(m['comparison_after'])}.")
    console.print(f"Standard errors: {payload['se_type']}.")
    for w in payload["warnings"]:
        console.print(f"[yellow]caution:[/yellow] {escape(w)}")
    console.print("[dim]Assumes: " + escape(" ".join(payload["assumptions"])) + "[/dim]")
    _recorded(sha)


command(app, "toc.level", human=_level)
command(app, "toc.levels", human=_levels)
command(app, "toc.analyse", human=_analysed)
command(app, "toc.prior", human=_prior)
command(app, "toc.test", human=_test)
command(app, "toc.remove-test", human=_removed)
command(app, "toc.tests", human=_judgements)
command(app, "toc.trace", human=_traced)
command(app, "toc.impact", human=_impact)
