"""``latris markov …``: Markov cohort models. Built from the operations' specs (``operations/specs/markov.py``),
as the routes are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Markov cohort models: costs and outcomes over time, and cost-effectiveness.",
                  no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "element": "formalise.definitions",
    "transition": "formalise.values",
    "remove_transition": "formalise.values",
    "hazard": "formalise.values",
    "remove_hazard": "formalise.values",
    "reward": "formalise.values",
    "remove_reward": "formalise.values",
    "start": "formalise.values",
    "settings": "formalise.definitions",
    "set_settings": "formalise.definitions",
    "show": "formalise",
    "analyse": "analyse.options",
    "fit_survival": "analyse.estimation",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _element(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(r.label)} → {r.element}{_sha(sha)}")


def _under(entry: Any) -> str:
    return (f" under {escape(entry.strategy)}" if entry.strategy else "") + (
        f", {entry.cycles_text()}" if getattr(entry, "timed", False) else "")


def _transition(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(e.label)} = {e.probability:g}{_under(e)}{_sha(sha)}")


def _hazard(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {escape(e.label)}: {escape(e.describe())}"
                  + (f" under {escape(e.strategy)}" if e.strategy else "") + _sha(sha))


def _reward(e: Any, sha: str | None) -> None:
    given = ", ".join(f"{q} {getattr(e, q):g}" for q in ("cost", "utility") if getattr(e, q) is not None)
    console.print(f"[green]set[/green] {escape(e.label)}: {given or 'nothing'}{_under(e)}{_sha(sha)}")


def _removed(what: str) -> Any:
    def human(r: Any, sha: str | None) -> None:
        console.print(f"[green]removed[/green] {what} {escape(r.of)}"
                      + (f" under {escape(r.strategy)}" if r.strategy else "") + _sha(sha))

    return human


def _start(e: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {e.proportion:g} of the cohort starts in {escape(e.label)}{_sha(sha)}")


def _settings(s: Any) -> None:
    for k, v in s.model_dump(exclude={"model_type", "origin", "source_id", "checked", "notes"}).items():
        console.print(f"[bold]{k.replace('_', ' ')}:[/bold] {escape(str(v))}")


def _set_settings(s: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] the settings{_sha(sha)}")


def _timed_table(m) -> Table:  # noqa: ANN001
    """The values that hold for some cycles only: of what, under which strategy, in which cycles."""
    lab = m.labels
    t = Table(show_header=True, header_style="bold", title="Values for some cycles only")
    for col in ("Of", "Strategy", "Cycles", "Value"):
        t.add_column(col)
    rows: list[tuple[str, str, int, str, str]] = []
    for (edge, sid), transitions in m.timed_transitions.items():
        a, b = m.edges[edge]
        rows += [(f"{lab[a]} → {lab[b]}", lab[sid] if sid else "all", tr.from_cycle or 1, tr.cycles_text(),
                  f"{tr.probability:g}") for tr in transitions]
    for (state, sid), rewards in m.timed_rewards.items():
        rows += [(lab[state], lab[sid] if sid else "all", rw.from_cycle or 1, rw.cycles_text(),
                  " / ".join(f"{q} {getattr(rw, q):g}" for q in ("cost", "utility") if getattr(rw, q) is not None))
                 for rw in rewards]
    for of, who, _, cycles, value in sorted(rows, key=lambda r: (r[0], r[1], r[2])):
        t.add_row(escape(of), escape(who), cycles, value)
    return t


def _cell(m, edge: str, strategy: str | None) -> str:  # noqa: ANN001
    """A transition's value for every cycle, or "hazard" where a survival distribution sets it."""
    if m.hazard(edge, strategy) or (m.hazard(edge, None) and (edge, strategy) not in m.transitions):
        return "hazard"
    entry = m.prob(edge, strategy)
    return f"{entry.probability:g}" if entry else "—"


def _hazard_table(m) -> Table:  # noqa: ANN001
    """The transitions whose probabilities come from a survival distribution."""
    lab = m.labels
    t = Table(show_header=True, header_style="bold", title="Hazards")
    for col in ("From → to", "Strategy", "Distribution"):
        t.add_column(col)
    for (edge, sid), h in sorted(m.hazards.items(), key=lambda kv: (lab[m.edges[kv[0][0]][0]], kv[0][1] or "")):
        a, b = m.edges[edge]
        t.add_row(escape(f"{lab[a]} → {lab[b]}"), escape(lab[sid] if sid else "all"), escape(h.describe()))
    return t


def _states_table(m, strategies: list[str | None]) -> Table:  # noqa: ANN001
    from latris.operations import markov

    lab = m.labels
    t = Table(show_header=True, header_style="bold", title="States")
    for col in ("State", "Starts", *(f"Cost / utility ({lab[st] if st else markov.BASE_CASE})"
                                      for st in strategies)):
        t.add_column(col)
    for s in m.states:
        cells = []
        for st in strategies:
            c, u = m.reward(s, st, "cost")[0], m.reward(s, st, "utility")[0]
            cells.append(f"{'—' if c is None else f'{c:g}'} / {'—' if u is None else f'{u:g}'}")
        t.add_row(escape(lab[s]), f"{m.start.get(s, 0):g}", *cells)
    return t


def _show(_r: Any) -> None:
    """The tables are worked out from the model itself (the same project the result came from)."""
    from latris.operations import markov

    m = markov.load()
    lab = m.labels
    strategies = m.strategy_names()
    t = Table(show_header=True, header_style="bold", title="Transitions per cycle")
    t.add_column("From → to")
    for st in strategies:
        t.add_column(lab[st] if st else markov.BASE_CASE, justify="right")
    for e, (a, b) in m.edges.items():
        t.add_row(escape(f"{lab[a]} → {lab[b]}"), *(_cell(m, e, st) for st in strategies))
    console.print(t)
    if m.timed_transitions or m.timed_rewards:
        console.print(_timed_table(m))
    if m.hazards:
        console.print(_hazard_table(m))
    console.print(_states_table(m, strategies))
    for p in m.problems:
        console.print(f"[yellow]![/yellow] {escape(lab.get(p.target_id or '', '(model)'))}: {escape(p.message)}")


def _analysed(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import markov
    from latris.operations.markov import _money

    for p in payload["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p['label'])}: {escape(p['message'])}")
    console.print(escape(markov.describe(payload)) + ".\n")
    if payload["problems"]:
        return
    s = payload["settings"]
    cu, ou = s["cost_units"], s["outcome_units"] or "outcome"
    t = Table(show_header=True, header_style="bold", title="Discounted per person")
    for col in ("Strategy", "Cost", ou, "Status", "ICER"):
        t.add_column(col, justify="left" if col in ("Strategy", "Status") else "right")
    inc = {r["strategy"]: r for r in payload.get("incremental", [])}
    for r in payload["results"]:
        i = inc.get(r["strategy"], {})
        icer = _money(i["icer"], cu) + f" vs {i['versus']}" if i.get("icer") is not None else "—"
        t.add_row(escape(r["strategy"]), _money(r["cost"], cu), f"{r['outcome']:.3f}", i.get("status", "—"),
                  escape(icer))
    console.print(t)
    if payload["missing_cost"] or payload["missing_utility"]:
        console.print("[dim]No value recorded (counted as 0): "
                      + escape(", ".join(sorted(set(payload["missing_cost"]) | set(payload["missing_utility"]))))
                      + "[/dim]")
    if sha:
        console.print(f"\nrecorded{_sha(sha)}")


def _g(x: float | None) -> str:
    return "—" if x is None else f"{x:.4g}"


def _fits_table(payload: dict[str, Any]) -> Table:
    groups = payload["groups"][1:]
    t = Table(show_header=True, header_style="bold")
    for col in ("Distribution", "Rate", "Shape", *[f"HR {x}" for x in groups], "Log-lik", "AIC", "ΔAIC"):
        t.add_column(escape(col))
    for f in payload["fits"]:
        t.add_row(f["distribution"], _g(f["rate"]), _g(f["shape"]),
                  *[_g(f["hazard_ratios"][x]["estimate"]) for x in groups],
                  f"{f['loglik']:.2f}", f"{f['aic']:.2f}", f"{f['delta_aic']:.2f}")
    return t


def _survival_table(payload: dict[str, Any]) -> Table:
    fu = payload["follow_up"]
    cps = [c for c in payload["checkpoints"] if c >= fu * (1 - 1e-9)]  # the end of follow-up and past it
    s = Table(show_header=True, header_style="bold", title=f"Survival implied (follow-up ends at {_g(fu)})")
    for col in ("Group", "Fit", "Gap from KM", "Median", *[f"S({_g(c)})" for c in cps]):
        s.add_column(escape(col), overflow="fold")
    for row in payload["by_group"]:
        for f in payload["fits"]:
            fit = row["fits"][f["distribution"]]
            s.add_row(escape(row["group"]), f["distribution"], f"{fit['max_gap']:.3f}", _g(fit["median"]),
                      *[f"{fit['survival'][str(c)]:.3f}" for c in cps])
    return s


def _fitted(payload: dict[str, Any], sha: str | None) -> None:
    from latris.operations import survival

    console.print(escape(survival.describe(payload)) + ".\n")
    console.print(_fits_table(payload))
    console.print(_survival_table(payload))
    for w in payload["warnings"]:
        console.print(f"[yellow]caution:[/yellow] {escape(w)}")
    if sha:
        console.print(f"Recorded as run {payload['run_id']}{_sha(sha)}")
    if payload.get("applied"):
        console.print(f"Wrote the fit onto the transition: {len(payload['applied'])} commit(s)")


command(app, "markov.element", human=_element)
command(app, "markov.transition", human=_transition)
command(app, "markov.remove-transition", human=_removed("the transition probability on"))
command(app, "markov.hazard", human=_hazard)
command(app, "markov.remove-hazard", human=_removed("the hazard on"))
command(app, "markov.reward", human=_reward)
command(app, "markov.remove-reward", human=_removed("the cost and utility of"))
command(app, "markov.start", human=_start)
command(app, "markov.settings", human=_settings)
command(app, "markov.set-settings", human=_set_settings)
command(app, "markov.show", human=_show)
command(app, "markov.analyse", human=_analysed)
command(app, "markov.fit-survival", human=_fitted)
