"""System Dynamics CLI: roles, equations, values, tables, the clock, scenarios and runs.

Each command is built from its operation's spec (``operations/specs/sd.py``), as its route is; this module only
says how a result reads to a person.
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="System Dynamics (stock-and-flow) operations.", no_args_is_help=True)
console = Console()

_ROLE_ORDER = {"stock": 0, "flow": 1, "auxiliary": 2, "constant": 3, "source_sink": 4}


def _sha(sha: str | None) -> str:
    return f"commit [cyan]{sha[:10]}[/cyan]" if sha else "nothing to commit"


def _table(*columns: str | tuple[str, str]) -> Table:
    t = Table(show_header=True, header_style="bold")
    for c in columns:
        name, justify = c if isinstance(c, tuple) else (c, "left")
        t.add_column(name, justify=justify)  # type: ignore[arg-type]
    return t


# ── roles ──────────────────────────────────────────────────────────────────────────────────────────────


def _roles(r) -> None:
    if not r.roles:
        console.print("[dim](no SD roles assigned)[/dim]")
        return
    t = _table("Node", "Role", "Name in equations")
    for e in sorted(r.roles, key=lambda e: (_ROLE_ORDER.get(e.value, 9), e.label)):
        t.add_row(escape(e.label), e.value, e.equation_name or "")
    console.print(t)


def _role_set(r, sha) -> None:
    console.print(f"[green]set[/green] {escape(r.label)} → {r.role} · {_sha(sha)}")


def _role_unset(r, sha) -> None:
    console.print(f"[green]removed[/green] {escape(r.label)} from the simulation ({r.removed} row(s)) · {_sha(sha)}")


# ── values ─────────────────────────────────────────────────────────────────────────────────────────────


def _equations(r) -> None:
    if not r.equations:
        console.print("[dim](no equations defined)[/dim]")
        return
    t = _table("Variable", "Role", "Equation", "Units", "Origin")
    for e in r.equations:
        t.add_row(escape(e.label), e.role or "?", escape(e.expression), escape(e.units), e.origin)
    console.print(t)


def _equation_set(e, sha) -> None:
    units = escape(f"[{e.units}]")
    console.print(f"[green]set[/green] {escape(e.label)} = {escape(e.expression)} {units} · {_sha(sha)}")


def _stocks(r) -> None:
    if not r.stocks:
        console.print("[dim](no initial values defined)[/dim]")
        return
    t = _table("Stock", ("Initial", "right"), "Units", "Non-negative", "Origin")
    for e in r.stocks:
        t.add_row(escape(e.label), f"{e.initial_value:g}", escape(e.units), "✓" if e.non_negative else "", e.origin)
    console.print(t)


def _stock_set(e, sha) -> None:
    console.print(f"[green]set[/green] {escape(e.label)} initial = {e.initial_value:g} {escape(e.units)} · {_sha(sha)}")


def _constants(r) -> None:
    if not r.constants:
        console.print("[dim](no constants defined)[/dim]")
        return
    t = _table("Constant", ("Value", "right"), "Units", "Origin")
    for e in r.constants:
        t.add_row(escape(e.label), f"{e.value:g}", escape(e.units), e.origin)
    console.print(t)


def _constant_set(e, sha) -> None:
    console.print(f"[green]set[/green] {escape(e.label)} = {e.value:g} {escape(e.units)} · {_sha(sha)}")


def _tables(r) -> None:
    if not r.tables:
        console.print("[dim](no tables defined)[/dim]")
        return
    t = _table("Variable", "Points", "x units", "y units", "Outside range")
    for e in r.tables:
        pts = ", ".join(f"({p.x:g}, {p.y:g})" for p in e.points)
        t.add_row(escape(e.label), pts, escape(e.x_units), escape(e.y_units), e.extrapolate)
    console.print(t)


def _table_set(e, sha) -> None:
    console.print(f"[green]set[/green] table on {escape(e.label)} ({len(e.points)} point(s), "
                  f"{escape(e.x_units)} → {escape(e.y_units)}) · {_sha(sha)}")


# ── the clock ──────────────────────────────────────────────────────────────────────────────────────────


def _settings(r) -> None:
    e = r.effective
    console.print(f"Clock: {e.initial_time:g}–{e.final_time:g} {e.time_units}, dt {e.dt:g}, "
                  f"{e.integration_method}" + ("" if r.stored.time_units else " [dim](time units: the default)[/dim]"))


def _settings_set(r, sha) -> None:
    shown = {k: v for k, v in r.stored.model_dump(exclude_none=True).items()
             if k in ("time_units", "initial_time", "final_time", "dt", "saveper", "integration_method")}
    console.print(f"[green]settings[/green] {escape(', '.join(f'{k}={v}' for k, v in shown.items()))} · {_sha(sha)}")


# ── runs ───────────────────────────────────────────────────────────────────────────────────────────────


def _change(c) -> str:
    if c is None:
        return ""
    if c.end is None:  # only in a comparison read back from JSON: computed here, a non-finite end is a float
        return "—"
    pct = f" ({c.end_pct:+.3g}%)" if c.end_pct is not None else ""
    return f"{c.end:+.6g}{pct}"


def _simulation(r, sha) -> None:
    base, runs = r.baseline, r.comparison.scenarios
    times, series, labels, roles, units = base.times, base.series, base.labels, base.roles, base.units
    span = f"{times[0]:g}–{times[-1]:g} {base.time_units}" if times else "(no output)"
    console.print(f"[bold]Simulation[/bold] {span} · {base.algorithm} · {len(times)} report point(s)\n")
    t = _table("Variable", "Role", ("Start", "right"), ("End", "right"), ("Min", "right"), ("Max", "right"), "Units")
    order = sorted(series, key=lambda i: (_ROLE_ORDER.get(roles[i], 9), labels[i]))
    for vid in order:
        vals = series[vid]
        if vals:
            t.add_row(escape(labels[vid]), roles[vid], f"{vals[0]:.6g}", f"{vals[-1]:.6g}", f"{min(vals):.6g}",
                      f"{max(vals):.6g}", escape(units[vid]))
    console.print(t)
    for sc in runs[1:]:
        title = f"\n[bold]Scenario {escape(sc.name)}[/bold]"
        console.print(title + (f" — {escape(sc.description)}" if sc.description else ""))
        for o in sc.overrides:
            console.print(f"  {escape(o.label)}: {escape(o.baseline)} → {o.value:g} {escape(o.units)}")
        ct = _table("Variable", ("Baseline end", "right"), ("Scenario end", "right"), ("Change", "right"), "Units")
        for vid in order:
            summary = sc.summary.get(vid)
            end = summary.end if summary else None
            if not series[vid] or end is None:
                continue
            ct.add_row(escape(labels[vid]), f"{series[vid][-1]:.6g}", f"{end:.6g}",
                       _change(sc.change_vs_baseline.get(vid)), escape(units[vid]))
        console.print(ct)
    for sc in runs:
        for w in sc.warnings:
            console.print(f"[yellow]⚠ {escape(sc.name)}: {escape(w)}[/yellow]")
        if not sc.success:
            console.print(f"[red]{escape(sc.name)} failed:[/red] {escape(sc.message)}")
    if r.run_id:
        console.print(f"\n[green]recorded[/green] · run [cyan]{r.run_id[:18]}…[/cyan] · {_sha(sha)}")


def _comparison(r, sha) -> None:
    p = r.result
    console.print(f"[bold]{escape(p['label'])}[/bold] — {p['metric_label']} ({escape(p['units'])}), "
                  f"{p['succeeded']} paired draws\n")
    for line in r.summary:
        console.print(f"  {escape(line)}")
    for w in p["warnings"]:
        console.print(f"[yellow]⚠ {escape(w)}[/yellow]")
    if r.run_id:
        console.print(f"\n[green]recorded[/green] · run [cyan]{r.run_id[:18]}…[/cyan] · {_sha(sha)}")


def _loops(r, sha) -> None:
    p = r.result
    if not p["loops"]:
        console.print("This model has no feedback loops: every effect runs one way.")
        return
    lo, hi = p["window"]
    on = f" · scenario {escape(p['scenario'])}" if p["scenario"] else ""
    console.print(f"[bold]Loop dominance[/bold] {lo:g}–{hi:g} {p['time_units']}{on}\n")
    t = _table("Loop", "Path", ("Avg share", "right"), "Weak links")
    for lp in p["loops"]:
        weak = "; ".join(f"{w['link']} ({w['why']})" for w in lp["weak_links"])
        path = " → ".join(lp["members"]) + f" → {lp['members'][0]}"
        t.add_row(lp["id"], escape(path), f"{lp['average_share'] * 100:.0f}%",
                  f"[yellow]{escape(weak)}[/yellow]" if weak else "")
    console.print(t)
    console.print(f"\n{escape(r.summary)}")
    if r.run_id:
        console.print(f"\n[green]recorded[/green] · run [cyan]{r.run_id[:18]}…[/cyan] · {_sha(sha)}")


def _calibration(p, sha) -> None:
    from latris.operations.sd_calibration import describe

    def g(x: float) -> str:
        return f"{x:.4g}"

    console.print(escape(describe(p)) + ".\n")
    from latris.cli._data_bindings import read_line

    if read_line(p.get("bindings")):
        console.print(read_line(p.get("bindings")))
    t = _table("Fitted", "Was", "Estimate", "95% CI", "Units")
    for q in p["parameters"]:
        name = q["name"] + (" (start)" if q["kind"] == "initial" else "")
        ci = f"{g(q['ci_low'])} to {g(q['ci_high'])}" if q["ci_low"] is not None else "none (singular fit)"
        t.add_row(escape(name), g(q["start"]), g(q["estimate"]), ci, escape(q["units"]))
    console.print(t)
    for s in p["series"]:
        r2 = f", R² {s['r2']:.3f}" if s["r2"] is not None else ""
        console.print(f"{escape(s['variable'])} vs {escape(s['column'])}: {s['n']} points, RMS error "
                      f"{g(s['rmse'])} ({p['scale']} scale){r2}")
    for w in p["warnings"]:
        console.print(f"[yellow]caution:[/yellow] {escape(w)}")
    console.print("[dim]Assumes: " + escape(" ".join(p["assumptions"])) + "[/dim]")
    if sha:
        console.print(f"\nrecorded · {_sha(sha)}")
    if p.get("applied"):
        console.print(f"[green]applied[/green] {len(p['applied'])} value(s) as data-derived")


# ── scenarios ──────────────────────────────────────────────────────────────────────────────────────────


def _changes(s) -> str:
    return "; ".join(f"{c.variable} = {c.value:g} {c.units}" for c in s.changes)


def _scenarios(r) -> None:
    if not r.scenarios:
        console.print("No scenarios yet. Add one with `latris sd set-scenario NAME --set 'Variable=value'`.")
        return
    t = _table("Scenario", "Changes", "Description", "Origin")
    for s in r.scenarios:
        changes = f"{s.extends}, plus: {_changes(s)}" if s.extends else _changes(s)
        t.add_row(escape(s.name), escape(changes), escape(s.description), s.origin)
    console.print(t)


def _scenario_set(s, sha) -> None:
    on = f" (extends {escape(s.extends)})" if s.extends else ""
    console.print(f"[green]scenario[/green] {escape(s.name)}{on}: {escape(_changes(s))} · {_sha(sha)}")


def _scenario_removed(r, sha) -> None:
    console.print(f"[green]removed[/green] scenario {escape(r.removed)} · {_sha(sha)}")


command(app, "sd.set-role", human=_role_set)
command(app, "sd.unset-role", human=_role_unset)
command(app, "sd.roles", human=_roles)
command(app, "sd.set-equation", human=_equation_set)
command(app, "sd.equations", human=_equations)
command(app, "sd.set-initial-value", human=_stock_set)
command(app, "sd.stocks", human=_stocks)
command(app, "sd.set-constant", human=_constant_set)
command(app, "sd.constants", human=_constants)
command(app, "sd.set-table", human=_table_set)
command(app, "sd.tables", human=_tables)
command(app, "sd.set-settings", human=_settings_set)
command(app, "sd.settings", human=_settings)
command(app, "sd.calibrate", human=_calibration)
command(app, "sd.simulate", human=_simulation)
command(app, "sd.set-scenario", human=_scenario_set)
command(app, "sd.scenarios", human=_scenarios)
command(app, "sd.remove-scenario", human=_scenario_removed)
command(app, "sd.compare", human=_comparison)
command(app, "sd.loops", human=_loops)
