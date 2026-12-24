"""Bayesian Network CLI: state spaces, tables, learning, queries, explanations, scenarios and options.

Each command is built from its operation's spec (``operations/specs/bn.py``), as its route is; this module only
says how a result reads to a person.
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._spec import command

app = typer.Typer(help="Bayesian Network operations.", no_args_is_help=True)
console = Console()


def _sha(sha: str | None) -> str:
    return f"commit [cyan]{sha[:10]}[/cyan]" if sha else "nothing to commit"


def _recorded(run_id: str | None, sha: str | None) -> None:
    if run_id:
        console.print(f"\n[green]recorded[/green] · run [cyan]{run_id[:18]}…[/cyan] · {_sha(sha)}")


def _table(*columns: str) -> Table:
    t = Table(show_header=True, header_style="bold")
    for c in columns:
        t.add_column(c)
    return t


# ── state spaces and tables ────────────────────────────────────────────────────────────────────────────


def _state_spaces(r) -> None:
    if not r.state_spaces:
        console.print("[dim](no state spaces defined)[/dim]")
        return
    t = _table("Node", "States", "Ordered")
    for e in r.state_spaces:
        t.add_row(escape(e.label), escape(", ".join(e.states)), "✓" if e.ordered else "")
    console.print(t)


def _state_space_set(e, sha) -> None:
    console.print(f"[green]set[/green] state space on {escape(e.label)} = {escape(', '.join(e.states))} · {_sha(sha)}")


def _states_removed(r, sha) -> None:
    console.print(f"[green]removed[/green] {escape(r.label)} from the network ({r.removed} row(s)) · {_sha(sha)}")


def _cpts(r) -> None:
    if not r.cpts:
        console.print("[dim](no CPTs defined)[/dim]")
        return
    t = _table("Node", "Kind", "Parent states", "P(node)", "Origin")
    for c in r.cpts:
        names = dict(zip(c.parents, c.parent_labels, strict=True))
        for row in c.rows:
            cond = ", ".join(f"{names.get(k, k)}={v}" for k, v in row.parent_states.items()) or "—"
            dist = ", ".join(f"{s}:{p:.3f}" for s, p in zip(c.states, row.p, strict=True))
            t.add_row(escape(c.label), "Noisy-OR" if c.kind == "noisy-or" else "table", escape(cond), escape(dist),
                      row.origin)
    console.print(t)


def _cpt_set(c, sha) -> None:
    parents = ", ".join(c.parent_labels) or "—"
    console.print(f"[green]set[/green] CPT on {escape(c.label)} ({len(c.rows)} row(s), parents: {escape(parents)}) "
                  f"· {_sha(sha)}")


def _weighted_set(c, sha) -> None:
    console.print(f"[green]set[/green] weighted table on {escape(c.label)} ({len(c.rows)} rows) · {_sha(sha)}")


def _noisy_ors(r) -> None:
    if not r.noisy_or:
        console.print("[dim](no Noisy-OR factors)[/dim]")
        return
    t = _table("Node", "Causes", "Leak", "Effect")
    for e in r.noisy_or:
        t.add_row(escape(e.label), str(len(e.links)), f"{e.leak:g}", escape(e.active))
    console.print(t)


def _noisy_or_set(e, sha) -> None:
    console.print(f"[green]set[/green] Noisy-OR on {escape(e.label)} ({len(e.links)} cause(s), leak {e.leak}, "
                  f"effect = {escape(e.active)}) · {_sha(sha)}")


def _learned(r, sha) -> None:
    console.print(f"[bold]Parameter learning{'' if r.applied else ' preview'}[/bold] — dataset "
                  f"{r.dataset_id[:18]}…, {r.rows_used} row(s) used, {r.rows_dropped_na} dropped (NA)\n")
    t = _table("Node", "Action", "Learned", "Kept", "Zero-support")
    for d in r.preview:
        if d.skipped_reason:
            t.add_row(escape(d.label), f"[dim]skip: {escape(d.skipped_reason)}[/dim]", "—", "—", "—")
        else:
            t.add_row(escape(d.label), d.origin, str(d.rows_learned), str(d.rows_kept),
                      str(d.zero_support_combos) if d.zero_support_combos else "")
    console.print(t)
    from latris.cli._data_bindings import read_line

    if read_line(r.bindings):
        console.print(read_line(r.bindings))
    if r.applied:
        console.print(f"[green]applied[/green] · run [cyan]{r.run_id[:18]}…[/cyan] · {_sha(sha)}")
    elif all(d.skipped_reason for d in r.preview):
        console.print("\n[yellow]Nothing to apply[/yellow] — every targeted node was skipped.")
    else:
        console.print("\n[dim]A preview: add --apply to write the learned tables.[/dim]")


# ── asking the network ─────────────────────────────────────────────────────────────────────────────────


def _posterior(r, sha) -> None:
    given = ", ".join(f"{r.labels.get(k, k)}={v}" for k, v in r.evidence.items())
    head = f"Posterior marginals — scenario {r.scenario}" if r.scenario else (
        "Posterior marginals" if (r.evidence or r.soft or r.likelihood or r.interventions) else "Prior marginals")
    console.print(f"[bold]{escape(head)}[/bold]" + (f"  (given {escape(given)})" if given else "") + "\n")
    if not r.marginals:
        console.print("[dim](nothing to compute)[/dim]")
        return
    t = _table("Node", "Distribution")
    for nid, dist in r.marginals.items():
        t.add_row(escape(r.labels.get(nid, nid)), "   ".join(f"{s} {p:.3f}" for s, p in dist.items()))
    console.print(t)
    _recorded(r.run_id, sha)


def _explanation(r, sha) -> None:
    out = r.result
    labels = out["labels"]
    console.print(f"[bold]{escape(r.summary)}[/bold]\n")
    t = _table("Node", "Most likely", "Its own probability", "vs runner-up")
    for row in out["rows"]:
        if row["alternatives_impossible"]:
            vs = "the alternatives are impossible"
        elif row["times_likelier"] is not None:
            vs = f"{row['times_likelier']:.3g}× likelier than {row['runner_up']}"
        else:
            vs = ""
        own = f"{row['marginal']:.1%}" if row["marginal"] is not None else ""
        if row["differs_from_marginal"]:
            own += f" [yellow](on its own, {row['favourite']} is likelier)[/yellow]"
        t.add_row(escape(labels.get(row["node"], row["node"])), escape(row["state"]), own, vs)
    console.print(t)
    if out["note"]:
        console.print(f"[dim]{escape(out['note'])}[/dim]")
    _recorded(r.run_id, sha)


# ── scenarios and options ──────────────────────────────────────────────────────────────────────────────


def _scenarios(r) -> None:
    if not r.scenarios:
        console.print("No BN scenarios yet. Add one with `latris bn set-scenario NAME --table 'Node=0.1,0.9'`.")
        return
    t = _table("Scenario", "Changes", "Description", "Origin")
    for s in r.scenarios:
        changes = "; ".join(s.changes)
        t.add_row(escape(s.name), escape(f"{s.extends}, plus: {changes}" if s.extends else changes),
                  escape(s.description), s.origin)
    console.print(t)


def _scenario_set(s, sha) -> None:
    on = f" (extends {escape(s.extends)})" if s.extends else ""
    console.print(f"[green]scenario[/green] {escape(s.name)}{on}: {escape('; '.join(s.changes))} · {_sha(sha)}")


def _scenario_removed(r, sha) -> None:
    console.print(f"[green]removed[/green] scenario {escape(r.removed)} · {_sha(sha)}")


def _comparison(r, sha) -> None:
    out = r.result
    draws = f"{out['runs']} paired draws of the tables" if out["runs"] else "point probabilities (no table uncertainty)"
    console.print(f"[bold]P({escape(out['label'])} = {escape(out['focus_state'])})[/bold] — {draws}\n")
    for line in r.summary:
        console.print(f"  {escape(line)}")
    for w in out["warnings"]:
        console.print(f"[yellow]⚠ {escape(w)}[/yellow]")
    _recorded(r.run_id, sha)


command(app, "bn.set-state-space", human=_state_space_set)
command(app, "bn.remove-states", human=_states_removed)
command(app, "bn.state-spaces", human=_state_spaces)
command(app, "bn.set-cpt", human=_cpt_set)
command(app, "bn.set-weighted", human=_weighted_set)
command(app, "bn.set-noisy-or", human=_noisy_or_set)
command(app, "bn.noisy-or", human=_noisy_ors)
command(app, "bn.learn", human=_learned)
command(app, "bn.cpts", human=_cpts)
command(app, "bn.marginals", human=_posterior)
command(app, "bn.query", human=_posterior)
command(app, "bn.explain", human=_explanation)
command(app, "bn.set-scenario", human=_scenario_set)
command(app, "bn.scenarios", human=_scenarios)
command(app, "bn.remove-scenario", human=_scenario_removed)
command(app, "bn.compare", human=_comparison)
