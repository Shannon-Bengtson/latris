"""Markov CLI — states, strategies, transitions, costs and utilities, start, settings, show, check, analyse."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._options import ORIGIN_HELP, verification
from latris.cli._output import emit

app = typer.Typer(help="Markov cohort models: costs and outcomes over time, and cost-effectiveness.",
                  no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "element": "formalise.definitions",
    "transition": "formalise.values",
    "hazard": "formalise.values",
    "reward": "formalise.values",
    "start": "formalise.values",
    "settings": "formalise.definitions",
    "show": "formalise",
    "check": "validation",
    "analyse": "analyse.options",
    "fit_survival": "analyse.estimation",
}
console = Console()


def _sha(sha: str) -> str:
    return f"commit [cyan]{sha[:10]}[/cyan]"


@app.command("element")
@handle_cli_errors
def element(
    target: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
    kind: str = typer.Argument(..., help="state | strategy"),
) -> None:
    """Make a factor a state the cohort can be in (Healthy, Sick, Dead) or a strategy being compared
    (Standard care, New drug). Transitions are ordinary links between states."""
    from latris.operations import markov

    target_id, sha = markov.set_element(target, kind)
    emit({"target_id": target_id, "element": kind},
         human=lambda: console.print(f"[green]set[/green] {escape(target)} → {kind} · {_sha(sha)}"), commit_sha=sha)


@app.command("transition")
@handle_cli_errors
def transition(
    link: str = typer.Argument(..., help="'From state -> To state' (an existing link)."),
    probability: float = typer.Argument(None, help="Probability of moving along it in one cycle."),
    strategy: str = typer.Option(None, "--strategy", help="Only under this strategy (default: every strategy)."),
    from_cycle: int = typer.Option(None, "--from-cycle", help="Only from this cycle (1 is the first)."),
    to_cycle: int = typer.Option(None, "--to-cycle", help="Only up to this cycle (default: every cycle)."),
    clock: str = typer.Option("model", "--clock",
                              help="Count the cycles from the start (model) or from entering the state (state)."),
    remove: bool = typer.Option(False, "--remove", help="Take the value away (for the same strategy and cycles)."),
    source: str = typer.Option(None, "--source"),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(False, "--verified"),
    notes: str = typer.Option(None, "--notes"),
) -> None:
    """Set a per-cycle transition probability. Whatever doesn't leave a state stays in it. With --from-cycle /
    --to-cycle it holds only in those cycles (a treatment effect for the first two years: --to-cycle 2); in the
    rest the value for every cycle holds. --remove takes a value away: the one for every cycle, or with the same
    --from-cycle / --to-cycle the one for those cycles."""
    from latris.operations import markov

    if remove:
        sha = markov.remove_transition(link, strategy=strategy, from_cycle=from_cycle, to_cycle=to_cycle, clock=clock)
        emit({"link": link, "removed": True}, human=lambda: console.print(
            f"[green]removed[/green] the transition probability on {escape(link)} · {_sha(sha)}"), commit_sha=sha)
        return
    if probability is None:
        raise typer.BadParameter("give the probability (or --remove to take the value away)")
    entry, sha = markov.set_transition(link, probability, strategy=strategy, origin=origin,  # type: ignore[arg-type]
                                       source_id=source, notes=notes, from_cycle=from_cycle, to_cycle=to_cycle,
                                       clock=clock, verification=verification(verified))
    emit(entry, human=lambda: console.print(f"[green]set[/green] {escape(link)} = {probability:g}"
                                            + (f" under {escape(strategy)}" if strategy else "")
                                            + (f", {entry.cycles_text()}" if entry.timed else "") + f" · {_sha(sha)}"),
         commit_sha=sha)


@app.command("hazard")
@handle_cli_errors
def hazard(
    link: str = typer.Argument(..., help="'From state -> To state' (an existing link)."),
    distribution: str = typer.Argument(None, help="exponential | weibull | gompertz (omit for a ratio alone)."),
    rate: float = typer.Option(None, "--rate", help="The rate λ (per unit of time)."),
    shape: float = typer.Option(None, "--shape", help="The shape γ (Weibull: > 0; Gompertz: not 0)."),
    hazard_ratio: float = typer.Option(
        None, "--hazard-ratio",
        help="Times the hazard; with --strategy and no distribution, times the hazard every strategy shares."),
    clock: str = typer.Option("model", "--clock",
                              help="Time since the start (model) or since entering the from-state (state)."),
    strategy: str = typer.Option(None, "--strategy", help="Only under this strategy (default: every strategy)."),
    remove: bool = typer.Option(False, "--remove", help="Take the link's hazard away."),
    source: str = typer.Option(None, "--source"),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(False, "--verified"),
    notes: str = typer.Option(None, "--notes"),
) -> None:
    """Give a transition a probability from a survival distribution: each cycle's is 1 − exp(−(H(t) − H(t − 1)))
    for the cumulative hazard H — λt (exponential), λt^γ (Weibull), (λ/γ)(e^(γt) − 1) (Gompertz) — with t the
    time since the start, or with --clock state the time since entering the from-state (a tunnel state). It
    replaces the link's value for every cycle; a value for some cycles only still holds in those. A strategy can
    give only --hazard-ratio: its hazard is the shared one times the ratio (proportional hazards)."""
    from latris.operations import markov

    if remove:
        sha = markov.remove_hazard(link, strategy=strategy)
        emit({"link": link, "removed": True}, human=lambda: console.print(
            f"[green]removed[/green] the hazard on {escape(link)} · {_sha(sha)}"), commit_sha=sha)
        return
    entry, sha = markov.set_hazard(link, distribution, rate, shape=shape, hazard_ratio=hazard_ratio, clock=clock,
                                   strategy=strategy,
                                   origin=origin, source_id=source, notes=notes,  # type: ignore[arg-type]
                                   verification=verification(verified))
    emit(entry, human=lambda: console.print(f"[green]set[/green] {escape(link)}: {escape(entry.describe())}"
                                            + (f" under {escape(strategy)}" if strategy else "") + f" · {_sha(sha)}"),
         commit_sha=sha)


@app.command("reward")
@handle_cli_errors
def reward(
    state: str = typer.Argument(..., help="A state."),
    cost: float = typer.Option(None, "--cost", help="Cost per cycle in this state."),
    utility: float = typer.Option(None, "--utility", help="Utility weight per year (1 = full health, 0 = dead)."),
    strategy: str = typer.Option(None, "--strategy", help="Only under this strategy (default: every strategy)."),
    from_cycle: int = typer.Option(None, "--from-cycle", help="Only from this cycle (1 is the first)."),
    to_cycle: int = typer.Option(None, "--to-cycle", help="Only up to this cycle (default: every cycle)."),
    clock: str = typer.Option("model", "--clock",
                              help="Count the cycles from the start (model) or from entering the state (state)."),
    remove: bool = typer.Option(False, "--remove",
                                help="Take the cost and utility away (for the same strategy and cycles)."),
    source: str = typer.Option(None, "--source"),
    origin: str = typer.Option(None, "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(None, "--verified/--unverified"),
    notes: str = typer.Option(None, "--notes"),
) -> None:
    """Set a state's cost per cycle and/or utility (only what you give changes). With --from-cycle / --to-cycle
    it holds only in those cycles (a drug paid for in the first two years: --to-cycle 2). --remove takes the
    state's cost and utility away: those for every cycle, or with the same --from-cycle / --to-cycle those for
    these cycles."""
    from latris.operations import markov

    if remove:
        sha = markov.remove_reward(state, strategy=strategy, from_cycle=from_cycle, to_cycle=to_cycle, clock=clock)
        emit({"state": state, "removed": True}, human=lambda: console.print(
            f"[green]removed[/green] the cost and utility of {escape(state)} · {_sha(sha)}"), commit_sha=sha)
        return
    given = {"cost": cost, "utility": utility, "source_id": source, "origin": origin, "notes": notes}
    kwargs = {k: v for k, v in given.items() if v is not None}
    if verified is not None:
        kwargs["verification"] = verification(verified)
    entry, sha = markov.set_reward(state, strategy=strategy, from_cycle=from_cycle, to_cycle=to_cycle, clock=clock,
                                   **kwargs)
    emit(entry, human=lambda: console.print(f"[green]set[/green] {escape(state)}: {', '.join(kwargs)}"
                                            + (f" under {escape(strategy)}" if strategy else "")
                                            + (f", {entry.cycles_text()}" if entry.timed else "") + f" · {_sha(sha)}"),
         commit_sha=sha)


@app.command("start")
@handle_cli_errors
def start(
    state: str = typer.Argument(..., help="A state."),
    proportion: float = typer.Argument(..., help="Share of the cohort starting here (all shares sum to 1)."),
) -> None:
    """Set where the cohort starts."""
    from latris.operations import markov

    entry, sha = markov.set_start(state, proportion)
    emit(entry, human=lambda: console.print(f"[green]set[/green] {proportion:g} of the cohort starts in "
                                            f"{escape(state)} · {_sha(sha)}"), commit_sha=sha)


@app.command("settings")
@handle_cli_errors
def settings(
    cycles: int = typer.Option(None, "--cycles", help="Number of cycles (the time horizon)."),
    cycle_length: float = typer.Option(None, "--cycle-length", help="Length of a cycle, in time units."),
    time_units: str = typer.Option(None, "--time-units", help="days | weeks | months | years"),
    discount: float = typer.Option(None, "--discount", help="Annual discount rate for costs, e.g. 0.035."),
    outcome_discount: float = typer.Option(None, "--outcome-discount", help="For outcomes (default: as costs)."),
    half_cycle: bool = typer.Option(None, "--half-cycle/--no-half-cycle", help="Half-cycle correction."),
    count_at: str = typer.Option(None, "--count-at",
                                 help="Without half-cycle correction: count each cycle at its start or end."),
    state_time_limit: int = typer.Option(None, "--state-time-limit",
                                         help="Tunnel states: cycles in a state told apart (default: all)."),
    wtp: float = typer.Option(None, "--wtp", help="Willingness to pay per unit of outcome, e.g. 20000 per QALY."),
    cost_units: str = typer.Option(None, "--cost-units", help="e.g. '£'"),
    outcome_units: str = typer.Option(None, "--outcome-units", help="e.g. 'QALY'"),
) -> None:
    """Set the horizon, discounting, how cycles are counted (half-cycle correction, or --no-half-cycle with
    --count-at start | end), willingness to pay and units."""
    from latris.operations import markov

    given = {"num_cycles": cycles, "cycle_length": cycle_length, "time_units": time_units, "discount_rate": discount,
             "outcome_discount_rate": outcome_discount, "half_cycle_correction": half_cycle, "count_at": count_at,
             "state_time_limit": state_time_limit, "wtp": wtp,
             "cost_units": cost_units, "outcome_units": outcome_units}
    fields = {k: v for k, v in given.items() if v is not None}
    s, sha = markov.set_settings(**fields)
    emit(s, human=lambda: console.print(f"[green]set[/green] {', '.join(fields) or 'nothing'} · {_sha(sha)}"),
         commit_sha=sha)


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


@app.command("show")
@handle_cli_errors
def show() -> None:
    """Print the states, transitions (by strategy), costs and utilities, and the start."""
    from latris.operations import markov

    m = markov.load()
    lab = m.labels
    strategies = m.strategy_names()

    def name(s: str | None) -> str:
        return lab[s] if s else "all"

    data = {"states": [lab[s] for s in m.states], "strategies": [lab[s] for s in m.strategies],
            "start": {lab[k]: v for k, v in m.start.items()},
            "transitions": [{"from": lab[a], "to": lab[b], "strategy": name(st), "probability": t.probability,
                             "cycles": t.cycles_text() or "all"}
                            for (e, st), ts in [*((k, [v]) for k, v in m.transitions.items()),
                                                *m.timed_transitions.items()]
                            for t in ts for a, b in [m.edges[e]]],
            "hazards": [{"from": lab[m.edges[e][0]], "to": lab[m.edges[e][1]], "strategy": name(st),
                         "distribution": h.distribution, "rate": h.rate, "shape": h.shape,
                         "hazard_ratio": h.hazard_ratio, "clock": h.clock, "description": h.describe()}
                        for (e, st), h in m.hazards.items()]}

    def human() -> None:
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
        console.print(t)
        for p in m.problems:
            console.print(f"[yellow]![/yellow] {escape(lab.get(p.target_id or '', '(model)'))}: {escape(p.message)}")

    emit(data, human=human)


@app.command("check")
@handle_cli_errors
def check() -> None:
    """Check the model: two states or more, a start summing to 1, transitions between states that don't
    exceed 1 out of any state. Exits 1 until so."""
    from latris.operations.readiness import assess_readiness

    r = assess_readiness("markov")
    gaps = [{"element": g.element_label, "gap_type": g.gap_type, "message": g.message} for g in r.gaps]

    def human() -> None:
        if r.can_switch:
            console.print("[green]The Markov model is complete.[/green]")
        for g in gaps:
            console.print(f"  - {escape(g['element'])}: {escape(g['message'])}")

    emit({"ready": r.can_switch, "gaps": gaps}, human=human)
    if not r.can_switch:
        raise typer.Exit(1)


@app.command("analyse")
@handle_cli_errors
def analyse(
    no_record: bool = typer.Option(False, "--no-record", help="Show the result without recording it for reports."),
) -> None:
    """Run the cohort: each strategy's discounted costs and outcomes, the incremental analysis (ICERs,
    dominance, extended dominance) and — with a willingness to pay — the strategy to choose."""
    from latris.operations import markov
    from latris.operations.markov import _money

    payload = markov.analyse()
    sha = None
    if not no_record and not payload["problems"]:
        sha, payload["run_id"] = markov.record(payload)

    def human() -> None:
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
            t.add_row(escape(r["strategy"]), _money(r["cost"], cu), f"{r['outcome']:.3f}",
                      i.get("status", "—"), escape(icer))
        console.print(t)
        if payload["missing_cost"] or payload["missing_utility"]:
            console.print("[dim]No value recorded (counted as 0): "
                          + escape(", ".join(sorted(set(payload["missing_cost"]) | set(payload["missing_utility"]))))
                          + "[/dim]")
        if sha:
            console.print(f"\nrecorded · {_sha(sha)}")

    emit(payload, human=human, commit_sha=sha)


from latris.cli import _psa as _psa_cmds  # noqa: E402

_psa_cmds.register(app, "markov")
_psa_cmds.register_correlate(app, "markov")


@app.command("fit-survival")
@handle_cli_errors
def fit_survival(
    dataset: str = typer.Argument(..., help="Registered dataset (`latris data add`): one row per person."),
    time: str = typer.Option(..., "--time", help="Time to the event or to censoring, in the model's time units."),
    event: str = typer.Option(..., "--event", help="1 if the event happened, 0 if censored."),
    group: str | None = typer.Option(None, "--group", help="A group column: each group gets a hazard ratio."),
    reference: str | None = typer.Option(None, "--reference", help="The group the others are compared with."),
    distribution: list[str] = typer.Option(
        [], "--distribution", help="exponential | weibull | gompertz (repeatable; default all three)."),
    link: str | None = typer.Option(None, "--link", help="'From -> To': write the fit onto this transition."),
    use: str | None = typer.Option(None, "--use", help="The distribution to write (default: the best by AIC)."),
    strategy: list[str] = typer.Option(
        [], "--strategy", help="'Group=Strategy': the strategy that takes a group's hazard ratio (repeatable)."),
    ranges: bool = typer.Option(False, "--ranges", help="Also give the hazard PSA ranges from the fit."),
    clock: str = typer.Option("model", "--clock",
                              help="With --link: the hazard's time counts from the start (model) or from "
                                   "entering the from-state (state)."),
    no_record: bool = typer.Option(False, "--no-record", help="Show the fits without recording them."),
) -> None:
    """Fit survival distributions to time-to-event data (exponential, Weibull, Gompertz, by maximum likelihood
    with censoring), ranked by AIC, with each fit's gap from the Kaplan-Meier curve and the survival it implies
    past the data. --link writes the chosen fit onto a transition as its hazard, data-derived and citing the
    recorded fit; --strategy gives a group's hazard ratio to a strategy; --ranges adds PSA ranges from the fit;
    --clock state counts the hazard's time from entering the from-state, for data timed from that event."""
    from latris.operations import survival as ops

    strategies: dict[str, str] = {}
    for x in strategy:
        if "=" not in x:
            raise typer.BadParameter(f"--strategy {x!r}: write 'Group=Strategy'")
        k, v = x.split("=", 1)
        strategies[k.strip()] = v.strip()
    if link and no_record:
        raise typer.BadParameter("--link cites the recorded fit, so it can't go with --no-record")
    if (strategies or ranges or use or clock != "model") and not link:
        raise typer.BadParameter("--use, --strategy, --ranges and --clock say how to write the fit; give --link too")
    payload, sha = ops.run(dataset, time=time, event=event, group=group, reference=reference,
                           distributions=distribution or None, record_it=not no_record, link=link, distribution=use,
                           strategies=strategies, ranges=ranges, clock=clock)

    def g(x: float | None) -> str:
        return "—" if x is None else f"{x:.4g}"

    def human() -> None:
        console.print(escape(ops.describe(payload)) + ".\n")
        groups = payload["groups"][1:]
        t = Table(show_header=True, header_style="bold")
        for col in ("Distribution", "Rate", "Shape", *[f"HR {x}" for x in groups], "Log-lik", "AIC", "ΔAIC"):
            t.add_column(escape(col))
        for f in payload["fits"]:
            t.add_row(f["distribution"], g(f["rate"]), g(f["shape"]),
                      *[g(f["hazard_ratios"][x]["estimate"]) for x in groups],
                      f"{f['loglik']:.2f}", f"{f['aic']:.2f}", f"{f['delta_aic']:.2f}")
        console.print(t)
        fu = payload["follow_up"]
        cps = [c for c in payload["checkpoints"] if c >= fu * (1 - 1e-9)]  # the end of follow-up and past it
        s = Table(show_header=True, header_style="bold",
                  title=f"Survival implied (follow-up ends at {g(fu)})")
        for col in ("Group", "Fit", "Gap from KM", "Median", *[f"S({g(c)})" for c in cps]):
            s.add_column(escape(col), overflow="fold")
        for row in payload["by_group"]:
            for f in payload["fits"]:
                fit = row["fits"][f["distribution"]]
                s.add_row(escape(row["group"]), f["distribution"], f"{fit['max_gap']:.3f}", g(fit["median"]),
                          *[f"{fit['survival'][str(c)]:.3f}" for c in cps])
        console.print(s)
        for w in payload["warnings"]:
            console.print(f"[yellow]caution:[/yellow] {escape(w)}")
        if sha:
            console.print(f"Recorded as run {payload['run_id']}, {_sha(sha)}")
        if payload.get("applied"):
            console.print(f"Wrote the fit onto {escape(link or '')}: {len(payload['applied'])} commit(s)")

    emit(payload, human=human, commit_sha=sha)
