"""``latris analyse …``: loops, propagation, d-separation, blanket, paths, adjustment sets, effect estimates and
their hand-off (a brief out, an external estimate back), and each type's uncertainty and sensitivity analysis.
Built from the operations' specs (``operations/specs/analyse.py``), as the routes are; this module holds how a
person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Graph analysis operations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "analyse.structural",
    "estimate": "analyse.estimation",
    "brief": "analyse.estimation",
    "record_estimate": "analyse.estimation",
    "uncertainty": "analyse.uncertainty",
    "sensitivity": "analyse.sensitivity",
}
console = Console()


def _recorded(sha: str | None, run_id: str | None = None) -> None:
    if sha:
        run = f" · run [cyan]{run_id}[/cyan]" if run_id else ""
        console.print(f"\nrecorded{run} · commit [cyan]{sha[:10]}[/cyan]")


def _read(r: Any) -> None:
    """A graph analysis runs inside one model type: say which it read."""
    console.print(f"[dim]Model type read: {escape(r.model_type)}[/dim]")


def _loops(r: Any) -> None:
    _read(r)
    if not r.loops:
        console.print("[dim](no feedback loops found)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("#", "Type", "Length", "Variables"):
        table.add_column(col, style="dim" if col == "#" else None)
    for i, loop in enumerate(r.loops, 1):
        kind = {"R": "[green]R[/green]", "B": "[red]B[/red]", "unknown": "[dim]?[/dim]"}[loop.classification]
        table.add_row(str(i), kind, str(len(loop.node_ids)), escape(" → ".join(loop.labels)))
    console.print(table)
    if r.complete:
        console.print(f"\n{r.count} loop(s) found.")
    else:
        console.print(f"\nMore than {r.count} loops: the list stopped at {r.count}. A map this densely linked has "
                      "too many loops to list them all; the mechanisms above are among them.")


def _propagate(r: Any) -> None:
    _read(r)
    if not r.effects:
        console.print("[dim](no reachable nodes with known polarity)[/dim]")
        return
    table = Table(title=f"Qualitative effects from [bold]{escape(r.source)}[/bold] ↑", show_header=True,
                  header_style="bold")
    for col in ("Variable", "Effect", "+ paths", "− paths"):
        table.add_column(col)
    style = {"+": "[green]+[/green]", "-": "[red]−[/red]", "ambiguous": "[yellow]ambiguous[/yellow]"}
    for e in r.effects:
        table.add_row(escape(e.label), style[e.effect], str(e.paths_positive), str(e.paths_negative))
    console.print(table)
    if r.note:
        console.print(f"\n[dim]{escape(r.note)}[/dim]")


def _d_sep(r: Any) -> None:
    _read(r)
    given = ", ".join(r.given) or "(nothing)"
    if r.d_separated:
        console.print(f"[green]d-separated[/green]: {escape(r.x)} ⊥ {escape(r.y)} | {{{escape(given)}}}\n"
                      "These variables are conditionally independent given the conditioning set.")
    else:
        console.print(f"[red]NOT d-separated[/red]: {escape(r.x)} ⫫̸ {escape(r.y)} | {{{escape(given)}}}\n"
                      "There is an active path between these variables given the conditioning set.")


def _blanket(r: Any) -> None:
    _read(r)
    if not r.blanket:
        console.print(f"[dim]Markov blanket of {escape(r.label)} is empty (isolated node).[/dim]")
        return
    console.print(f"Markov blanket of [bold]{escape(r.label)}[/bold]:")
    for label in r.blanket:
        console.print(f"  • {escape(label)}")


_ROLE = {"endpoint": "[bold]{}[/bold]", "collider": "[red]{}[/red] (collider)", "fork": "[yellow]{}[/yellow] (fork)",
         "chain": "{} (chain)"}


def _paths(r: Any) -> None:
    _read(r)
    if not r.paths:
        console.print("[dim]No paths found between them.[/dim]")
        return
    first = r.paths[0].nodes
    console.print(f"Paths from [bold]{escape(first[0].label)}[/bold] to [bold]{escape(first[-1].label)}[/bold]:\n")
    for i, p in enumerate(r.paths, 1):
        parts = " → ".join(_ROLE[n.role].format(escape(n.label)) for n in p.nodes)
        console.print(f"  {i}. {parts}{' [green](directed)[/green]' if p.directed else ''}")
    console.print(f"\n{r.count} path(s) found.")


def _adjustment_sets(r: Any) -> None:
    _read(r)
    limit = (f"[dim]The search stopped after sets of {r.searched_to} factors (its limit is {r.max_size} factors or "
             f"{r.max_checks:,} checks); a larger minimal set may exist.[/dim]")
    if not r.labels:
        console.print("[dim]No valid adjustment sets found.[/dim]")
    else:
        console.print("Adjustment sets:\n")
        for i, s in enumerate(r.labels, 1):
            console.print(f"  {i}. " + ("{" + escape(", ".join(s)) + "}" if s else
                                        "(empty set — no adjustment needed)"))
    if not r.complete:
        console.print(f"\n{limit}")


def _estimate(p: dict[str, Any], sha: str | None) -> None:
    from latris.operations import estimation

    e, u = p["effect"], p["unadjusted"]
    console.print(escape(estimation.describe(p)) + ".\n")
    console.print(f"Adjusted for: {escape(', '.join(p['adjustment']) or 'nothing')} ({escape(p['adjustment_how'])})")
    from latris.cli._data_bindings import read_line

    if read_line(p.get("bindings")):
        console.print(read_line(p.get("bindings")))
    if p["minimal_sets"]:
        sets = "; ".join("{" + ", ".join(s) + "}" if s else "{}" for s in p["minimal_sets"])
        console.print(f"[dim]Minimal valid sets in the DAG: {escape(sets)}[/dim]")
    t = Table(show_header=True, header_style="bold")
    logistic = p["model"] == "logistic"
    for col in ("", "Odds ratio" if logistic else "Estimate", "95% CI", "p"):
        t.add_column(col, justify="left" if not col else "right")
    for name, r in (("Adjusted", e), ("Unadjusted", u)):
        if logistic:
            t.add_row(name, f"{r['odds_ratio']:.4g}", f"{r['or_ci_low']:.4g} – {r['or_ci_high']:.4g}", f"{r['p']:.3g}")
        else:
            t.add_row(name, f"{r['estimate']:.4g}", f"{r['ci_low']:.4g} – {r['ci_high']:.4g}", f"{r['p']:.3g}")
    console.print(t)
    console.print(f"{p['model']} regression, {p['se_type']} standard errors, n = {p['n']}"
                  + (f" ({p['dropped']} dropped)" if p["dropped"] else ""))
    for w in p["warnings"]:
        console.print(f"[yellow]caution:[/yellow] {escape(w)}")
    console.print("\n[dim]Causal only if: " + escape(" ".join(p["assumptions"])) + "[/dim]")
    _recorded(sha)


def _brief(b: dict[str, Any]) -> None:
    from latris.operations import estimation_brief

    console.print(estimation_brief.render_markdown(b), markup=False, highlight=False)


def _record_estimate(p: dict[str, Any], sha: str | None) -> None:
    from latris.operations import estimation_brief

    console.print(escape(estimation_brief.describe(p)) + ".")
    own = p["latris_estimate"]
    if own:
        console.print(f"Latris's own estimate ({own['model']} regression, {own['se_type']} errors): "
                      f"{own['estimate']:.4g} (95% CI {own['ci_low']:.4g} to {own['ci_high']:.4g})")
    for w in p["warnings"]:
        console.print(f"[yellow]caution:[/yellow] {escape(w)}")
    console.print(f"recorded, not yet checked · run {p['run_id']} · commit [cyan]{(sha or '')[:10]}[/cyan]\n"
                  f"[dim]Once you have checked how it was made: latris mature review {p['run_id']}[/dim]")


def _step(out: Any, sha: str | None) -> None:
    from rich.markdown import Markdown

    from latris.operations import analyse_step

    console.print(f"[bold]{escape(out.result_kind)}[/bold]\n")
    console.print(Markdown("\n".join(analyse_step.render(out.model_dump()))))
    if sha and out.run_id:
        console.print(f"\nrecorded · run [cyan]{out.run_id[:18]}…[/cyan] · commit [cyan]{sha[:10]}[/cyan]")


command(app, "analyse.loops", human=_loops)
command(app, "analyse.propagate", human=_propagate)
command(app, "analyse.d-sep", human=_d_sep)
command(app, "analyse.blanket", human=_blanket)
command(app, "analyse.paths", human=_paths)
command(app, "analyse.adjustment-sets", human=_adjustment_sets)
command(app, "analyse.estimate", human=_estimate)
command(app, "analyse.uncertainty", human=_step)
command(app, "analyse.sensitivity", human=_step)


def _influence(r: Any, sha: str | None) -> None:
    table = Table(show_header=True, header_style="bold")
    for col in ("Factor", "Out", "In", "Influence", "Dependence", "Class"):
        table.add_column(col, justify="right" if col in ("Out", "In", "Influence", "Dependence") else "left")
    for f in r.by_factor:
        was = f" [yellow](direct: {f.direct_class})[/yellow]" if f.moved else ""
        table.add_row(escape(f.variable), str(f.direct_influence), str(f.direct_dependence),
                      f"{f.influence:.1%}", f"{f.dependence:.1%}", f.factor_class + was)
    console.print(table)
    counts = ", ".join(f"{n} {c}" for c, n in r.classes.items())
    if r.longest_chain is not None:
        how = f"every chain of links, of any length: the map has no feedback (its longest chain has {r.longest_chain})"
    elif r.settled:
        how = f"chains of {r.power} links, where the ranking was stable"
    elif r.settled is False:
        how = (f"chains of {r.power} links; the ranking had not settled by power {r.cap} (a map with feedback "
               "may never), so the classes can differ at another power")
    else:
        how = f"chains of {r.power} link(s): power {r.power}, as asked"
    console.print(f"\n{counts}.\nOut and In: the factors it acts on and is acted on by. Influence and Dependence: "
                  f"its share of {how}.", soft_wrap=True)
    _recorded(sha, r.run_id)


command(app, "analyse.influence", human=_influence)
command(app, "analyse.brief", human=_brief)
command(app, "analyse.record-estimate", human=_record_estimate)


def _network(r: Any, sha: str | None) -> None:
    table = Table(show_header=True, header_style="bold")
    cols = ["Factor", "In", "Out"] + (["W in", "W out"] if r.weighted else []) + [
        "Betw.", "Close.", "Eigen.", "Reach"] + (["Outc."] if r.outcomes else [])
    for col in cols:
        table.add_column(col, justify="left" if col == "Factor" else "right", min_width=14 if col == "Factor" else None)
    for f in r.by_factor:
        row = [escape(f.variable), str(f.in_degree), str(f.out_degree)]
        if r.weighted:
            row += [f"{f.weighted_in:.2f}", f"{f.weighted_out:.2f}"]
        row += [f"{f.betweenness:.3f}", f"{f.closeness:.3f}", f"{f.eigenvector:.3f}", str(f.reach)]
        table.add_row(*row, *([str(f.outcomes_reached)] if r.outcomes else []))
    console.print(table)
    console.print(f"\n{r.factors} factors, {r.links} links, {r.parts} connected part(s), {r.communities} "
                  f"communities (modularity {r.modularity:.2f}):", soft_wrap=True)
    for n in range(1, r.communities + 1):
        names = ", ".join(f.variable for f in r.by_factor if f.community == n)
        console.print(f"  {n}. {escape(names)}", soft_wrap=True)
    console.print()
    if not r.eigenvector_settled:
        from latris.operations.network_measures import NOT_SETTLED
        console.print(f"[yellow]{escape(NOT_SETTLED)}[/yellow]", soft_wrap=True)
        console.print()
    for name, text in r.definitions.items():
        console.print(f"[dim]{escape(name)}: {escape(text)}[/dim]", soft_wrap=True)
    _recorded(sha, r.run_id)


def _drivers(r: Any) -> None:
    _read(r)
    within = f" within {r.steps} link(s)" if r.steps else ""
    if not r.drivers:
        console.print(f"[dim](nothing drives {escape(r.target)}{within}: no factor has a chain of links to it)[/dim]")
        return
    table = Table(title=f"What drives [bold]{escape(r.target)}[/bold]{within}", show_header=True,
                  header_style="bold")
    for col in ("Factor", "Links away", "Through", "Shortest chains"):
        table.add_column(col)
    for d in r.drivers:
        table.add_row(escape(d.label), str(d.steps), "(directly)" if d.steps == 1 else escape(d.next_label),
                      str(d.shortest_chains))
    console.print(table)
    console.print(f"\n{r.count} factor(s).")


def _shortest_path(r: Any) -> None:
    if not r.found:
        console.print("[dim](no chain of directed links from the first to the second)[/dim]")
        return
    console.print(escape(" → ".join(r.labels)))
    more = f"; {r.shortest_chains} chains are this short" if r.shortest_chains > 1 else ""
    console.print(f"\n{r.steps} link(s){more}.")


command(app, "analyse.network", human=_network)
command(app, "analyse.drivers", human=_drivers)
command(app, "analyse.shortest-path", human=_shortest_path)

