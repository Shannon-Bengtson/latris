"""Bayesian Network CLI — state spaces, CPTs, readiness check, inference."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._options import ORIGIN_HELP
from latris.cli._output import emit, json_mode

app = typer.Typer(help="Bayesian Network operations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "set_state_space": "formalise.definitions",
    "remove_states": "formalise.definitions",
    "state_spaces": "formalise.definitions",
    "set_cpt": "formalise.values",
    "set_weighted": "formalise.values",
    "set_noisy_or": "formalise.values",
    "learn": "formalise.values",
    "cpts": "formalise.values",
    "check": "checks",
    "marginals": "analyse.base_case",
    "query": "analyse.base_case",
    "explain": "analyse.base_case",
    "set_scenario": "formalise.scenarios",
    "scenarios": "formalise.scenarios",
    "remove_scenario": "formalise.scenarios",
    "compare": "analyse.options",
}
console = Console()


def _labels() -> dict[str, str]:
    from latris.operations import nodes as node_ops

    return {e.id: e.label for e in node_ops.list_nodes()}


def _split(csv: str) -> list[str]:
    return [s.strip() for s in csv.split(",") if s.strip()]


@app.command("set-state-space")
@handle_cli_errors
def set_state_space(
    node: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
    states: str = typer.Argument(..., help="Comma-separated states, e.g. 'low,med,high'."),
    ordered: bool = typer.Option(False, "--ordered", help="Mark as an ordinal (ordered) state space."),
) -> None:
    """Set the discrete state space of a chance node."""
    from latris.operations import bn as bn_ops

    entry, sha = bn_ops.set_state_space(node, _split(states), ordered=ordered)
    if json_mode():
        emit(entry, human=lambda: None, commit_sha=sha)
        return
    console.print(
        f"[green]set[/green] state space on {entry.target_id[:15]}… = "
        f"{', '.join(entry.states)} · commit [cyan]{sha[:10]}[/cyan]"
    )


@app.command("remove-states")
@handle_cli_errors
def remove_states(
    node: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
) -> None:
    """Take a factor out of the network (its states and table go; it stays in the model map)."""
    from latris.operations import bn as bn_ops

    node_id, removed, sha = bn_ops.remove_states(node)
    if json_mode():
        emit({"target_id": node_id, "rows_removed": removed}, human=lambda: None, commit_sha=sha)
        return
    console.print(f"[green]removed[/green] {node_id[:15]}… from the network ({removed} row(s)) · "
                  f"commit [cyan]{sha[:10]}[/cyan]")


@app.command("set-cpt")
@handle_cli_errors
def set_cpt(
    node: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
    parents: str | None = typer.Option(None, "--parents", "-p", help="Comma-separated parent nodes."),
    probs: str = typer.Option(..., "--probs", help="Comma-separated probabilities, row-major (first parent slowest)."),
    origin: str = typer.Option("human-direct", "--origin", help="Provenance origin stamped on every row."),
    source: str | None = typer.Option(None, "--source", help="Source ID stamped on every row."),
) -> None:
    """Set a node's conditional probability table from a flat probability list.

    Probabilities are read in blocks of (number of node states), one block per
    parent-state combination, with the first parent varying slowest. Each block
    should sum to 1.
    """
    from latris.operations import bn as bn_ops

    parent_list = _split(parents) if parents else []
    try:
        prob_list = [float(x) for x in _split(probs)]
    except ValueError as exc:
        raise typer.BadParameter(f"--probs must be comma-separated numbers: {exc}") from exc

    cpt, sha = bn_ops.set_cpt(node, parent_list, prob_list, origin=origin, source_id=source)
    if json_mode():
        emit(cpt, human=lambda: None, commit_sha=sha)
        return
    parent_desc = ", ".join(p[:12] for p in cpt.parents) or "—"
    console.print(
        f"[green]set[/green] CPT on {cpt.target_id[:15]}… "
        f"({len(cpt.rows)} row(s), parents: {parent_desc}) · commit [cyan]{sha[:10]}[/cyan]"
    )


@app.command("set-weighted")
@handle_cli_errors
def set_weighted(
    node: str = typer.Argument(..., help="Node ID, ID prefix, or label."),
    base: str = typer.Option(..., "--base", help="The node's distribution when every weight is 0, e.g. '0.1,0.9'."),
    weight: list[str] = typer.Option(
        ..., "--weight", "-w", help="'<parent>=<state>:<weight>' in logits (±1 moderate, ±3 strong); repeatable."),
    toward: str | None = typer.Option(None, "--toward", help="The node's state positive weights push toward "
                                                             "(its first or last; default the first)."),
    origin: str = typer.Option("human-elicited", "--origin", help=ORIGIN_HELP),
    source: str | None = typer.Option(None, "--source", help="Source ID."),
) -> None:
    """Set a table from a base distribution and a weight per parent state (ordinal logistic).

    For a node with several many-state parents, where a full table is dozens of numbers and Noisy-OR
    (yes/no causes) doesn't fit. Example:
    `bn set-weighted "Exceedance" --base 0.02,0.98 -w "Bloom=severe:3" -w "Bloom=moderate:1.5" -w "Barrier=failed:2.5"`
    """
    from latris.operations import bn as bn_ops

    weights: dict[str, dict[str, float]] = {}
    for raw in weight:
        if ":" not in raw or "=" not in raw.rsplit(":", 1)[0]:
            raise typer.BadParameter(f"--weight must be '<parent>=<state>:<weight>', got {raw!r}")
        head, w = raw.rsplit(":", 1)
        parent, state = head.split("=", 1)
        try:
            weights.setdefault(parent.strip(), {})[state.strip()] = float(w)
        except ValueError as exc:
            raise typer.BadParameter(f"weight in {raw!r} is not a number") from exc
    try:
        base_probs = [float(x) for x in base.split(",")]
    except ValueError as exc:
        raise typer.BadParameter(f"--base must be comma-separated numbers, got {base!r}") from exc
    entry, sha = bn_ops.set_weighted_table(node, base_probs, weights, toward=toward, origin=origin, source_id=source)
    if json_mode():
        emit(entry, human=lambda: None, commit_sha=sha)
        return
    console.print(f"[green]set[/green] weighted table on {entry.target_id[:15]}… ({len(entry.rows)} rows) · "
                  f"commit [cyan]{sha[:10]}[/cyan]")


@app.command("set-noisy-or")
@handle_cli_errors
def set_noisy_or(
    node: str = typer.Argument(..., help="Binary node ID, ID prefix, or label."),
    cause: list[str] = typer.Option(
        ..., "--cause", "-c",
        help="A cause as '<parent>=<active_state>:<prob>' (repeatable).",
    ),
    leak: float = typer.Option(0.0, "--leak", help="P(node active | all causes inactive)."),
    active: str | None = typer.Option(
        None, "--active", help="The node's state the causes push toward (the effect happening), e.g. yes."),
    origin: str = typer.Option("human-elicited", "--origin", help="Provenance origin for the spec."),
    source: str | None = typer.Option(None, "--source", help="Source ID for the spec."),
) -> None:
    """Set a node's Noisy-OR parameterisation (binary node + binary causes).

    A compact alternative to a full CPT for high-fan-in nodes: each cause
    contributes independently. Stored as a spec and expanded to a full CPT at
    compute time. Example:
    `bn set-noisy-or "Outage" -c "Storm=yes:0.6" -c "Maintenance=yes:0.3" --leak 0.02 --active yes`
    """
    from latris.operations import bn as bn_ops

    causes: list[tuple[str, str, float]] = []
    for raw in cause:
        if ":" not in raw or "=" not in raw.rsplit(":", 1)[0]:
            raise typer.BadParameter(f"--cause must be '<parent>=<active_state>:<prob>', got {raw!r}")
        head, prob_str = raw.rsplit(":", 1)
        parent, active_state = head.split("=", 1)
        try:
            prob = float(prob_str)
        except ValueError as exc:
            raise typer.BadParameter(f"probability in {raw!r} is not a number: {exc}") from exc
        causes.append((parent.strip(), active_state.strip(), prob))

    entry, sha = bn_ops.set_noisy_or(node, leak, causes, active=active, origin=origin, source_id=source)
    if json_mode():
        emit(entry, human=lambda: None, commit_sha=sha)
        return
    console.print(
        f"[green]set[/green] Noisy-OR on {entry.target_id[:15]}… "
        f"({len(entry.links)} cause(s), leak {entry.leak}, effect = {entry.active_state}) · "
        f"commit [cyan]{sha[:10]}[/cyan]"
    )


@app.command("learn")
@handle_cli_errors
def learn(
    dataset: str = typer.Argument(..., help="Dataset ID or name."),
    node: list[str] = typer.Option(None, "--node", "-n", help="Restrict to these nodes (repeatable)."),
    estimator: str = typer.Option("bayesian", "--estimator", help="Estimator: 'bayesian' or 'mle'."),
    prior: str = typer.Option("BDeu", "--prior", help="Bayesian prior: BDeu | K2 | dirichlet."),
    ess: int = typer.Option(5, "--ess", help="Equivalent sample size (Bayesian prior strength)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Apply without confirmation."),
) -> None:
    """Fit CPTs from a dataset, protecting expert-entered rows.

    Shows a preview, then (on confirm or --yes) writes the merged CPTs and
    records an AnalysisRun. Learned rows are stamped data-derived; rows a human
    elicited or verified are kept.
    """
    from latris.operations import bn_learn

    proposal = bn_learn.learn_cpts(
        dataset, nodes=node or None, estimator=estimator, prior=prior, equivalent_sample_size=ess,
    )
    labels = _labels()
    console.print(
        f"[bold]Parameter learning preview[/bold] — dataset {proposal.dataset_id[:18]}…, "
        f"{proposal.rows_used} row(s) used, {proposal.rows_dropped_na} dropped (NA)\n"
    )
    table = Table(show_header=True, header_style="bold")
    table.add_column("Node")
    table.add_column("Action")
    table.add_column("Learned")
    table.add_column("Kept")
    table.add_column("Zero-support")
    for d in proposal.diffs:
        name = labels.get(d.node_id, d.node_id[:12])
        if d.skipped_reason:
            table.add_row(name, f"[dim]skip: {d.skipped_reason}[/dim]", "—", "—", "—")
            continue
        origin = "mixed" if (d.rows_kept and d.rows_learned) else "data-derived"
        table.add_row(
            name, origin, str(d.rows_learned), str(d.rows_kept),
            str(d.zero_support_combos) if d.zero_support_combos else "",
        )
    console.print(table)

    if not proposal.affected_ids:
        console.print("\n[yellow]Nothing to apply[/yellow] — every targeted node was skipped.")
        return
    if not yes and not typer.confirm("\nApply learned CPTs?", default=False):
        console.print("[dim]aborted[/dim]")
        return

    sha, run_id = bn_learn.apply_learned(proposal)
    console.print(
        f"[green]applied[/green] · run [cyan]{run_id[:18]}…[/cyan] · commit [cyan]{sha[:10]}[/cyan]"
    )


@app.command("state-spaces")
@handle_cli_errors
def state_spaces() -> None:
    """List all node state spaces."""
    from latris.operations import bn as bn_ops

    store = bn_ops.get_state_spaces()
    if json_mode():
        labels = _labels()
        emit([{"node": labels.get(e.target_id, e.target_id), "states": e.states, "ordered": e.ordered}
              for e in store.entries], human=lambda: None)
        return
    if not store.entries:
        console.print("[dim](no state spaces defined)[/dim]")
        return
    labels = _labels()
    table = Table(show_header=True, header_style="bold")
    table.add_column("Node")
    table.add_column("States")
    table.add_column("Ordered")
    for e in store.entries:
        table.add_row(labels.get(e.target_id, e.target_id[:12]), ", ".join(e.states), "✓" if e.ordered else "")
    console.print(table)


@app.command("cpts")
@handle_cli_errors
def cpts() -> None:
    """List all CPTs (one row per conditional distribution).

    Canonical (Noisy-OR) nodes are shown expanded, marked in the Kind column.
    """
    from latris.operations import bn as bn_ops

    cpt_map = bn_ops.effective_cpts()
    if json_mode():
        canonical = {e.target_id for e in bn_ops.get_noisy_or().entries}
        labels = _labels()
        emit([
            {"node": labels.get(nid, nid), "kind": "noisy-or" if nid in canonical else "table",
             "states": cpt.states, "parents": [labels.get(p, p) for p in cpt.parents],
             "rows": [{"given": {labels.get(k, k): v for k, v in row.parent_states.items()},
                       "p": dict(zip(cpt.states, row.p, strict=True)), "origin": row.origin}
                      for row in cpt.rows]}
            for nid, cpt in cpt_map.items()
        ], human=lambda: None)
        return
    if not cpt_map:
        console.print("[dim](no CPTs defined)[/dim]")
        return
    canonical = {e.target_id for e in bn_ops.get_noisy_or().entries}
    labels = _labels()
    table = Table(show_header=True, header_style="bold")
    table.add_column("Node")
    table.add_column("Kind")
    table.add_column("Parent states")
    table.add_column("P(node)")
    table.add_column("Origin")
    for nid, cpt in cpt_map.items():
        node_label = labels.get(nid, nid[:12])
        kind = "Noisy-OR" if nid in canonical else "table"
        for row in cpt.rows:
            cond = ", ".join(f"{labels.get(k, k[:8])}={v}" for k, v in row.parent_states.items()) or "—"
            dist = ", ".join(f"{s}:{p:.3f}" for s, p in zip(cpt.states, row.p, strict=True))
            table.add_row(node_label, kind, cond, dist, row.origin)
    console.print(table)


@app.command("check")
@handle_cli_errors
def check() -> None:
    """Check BN readiness: state spaces defined, CPTs complete + normalised."""
    from latris.operations import bn as bn_ops

    gaps = bn_ops.check()
    if json_mode():
        labels = _labels()
        emit({"ready": not gaps, "gaps": [
            {"node": labels.get(g.element_id, g.element_label or g.element_id), "gap": g.gap_type, "detail": g.message}
            for g in gaps
        ]}, human=lambda: None)
        return
    if not gaps:
        console.print("[green]✓[/green] BN is fully quantified and ready to compute.")
        return
    labels = _labels()
    table = Table(show_header=True, header_style="bold")
    table.add_column("Node")
    table.add_column("Gap")
    table.add_column("Detail")
    for g in gaps:
        node = labels.get(g.element_id, g.element_label or g.element_id[:12])
        table.add_row(node, g.gap_type, g.message)
    console.print(table)
    raise typer.Exit(code=1)


@app.command("marginals")
@handle_cli_errors
def marginals(
    record: bool = typer.Option(True, "--record/--no-record", help="Save the result for reports + log a run."),
) -> None:
    """Show prior marginal distributions for every node."""
    from latris.operations import bn as bn_ops

    result = bn_ops.infer()
    recorded = bn_ops.record_query(result) if record and result.marginals else None
    _print_marginals(result, header="Prior marginals", recorded=recorded)


@app.command("query")
@handle_cli_errors
def query(
    evidence: list[str] | None = typer.Option(None, "--evidence", "-e", help="Observed node=state (repeatable)."),
    query_nodes: list[str] | None = typer.Option(None, "--query", "-q", help="Node to compute (repeatable)."),
    soft: list[str] | None = typer.Option(
        None, "--soft", "-s", help="Soft evidence 'Node=state:0.8' (80% sure) or 'Node=a:0.6,b:0.4' (repeatable)."),
    likelihood: list[str] | None = typer.Option(
        None, "--likelihood", help="Likelihood evidence 'Node=yes:4,no:1' (the observation favours yes 4:1)."),
    set_: list[str] | None = typer.Option(
        None, "--set", help="An intervention 'Node=state': SET it (what if we make it so?), not observe it."),
    scenario: str | None = typer.Option(
        None, "--scenario", "-S", help="Apply a saved BN scenario (its observations, settings and table "
        "overrides); evidence given here about a factor replaces the scenario's."),
    record: bool = typer.Option(True, "--record/--no-record", help="Save the result for reports + log a run."),
) -> None:
    """Compute posterior marginals given evidence (recorded, so reports can show the posteriors).

    --set makes a factor so (the do-operator): what follows from it changes, its own causes don't —
    'what if the barrier is upgraded?' rather than 'what does seeing it working tell us?'.

    Hard evidence (-e Wet=yes) says a node is observed. Soft evidence (-s Wet=yes:0.8)
    says how sure you are: afterwards P(Wet = yes) is 0.8, and the other states share
    the rest. --likelihood gives how much an observation favours each state instead.
    """
    from latris.operations import bn as bn_ops

    ev = _evidence(evidence)
    result = bn_ops.infer(query=query_nodes or None, evidence=ev or None, soft=_dists(soft) or None,
                          likelihood=_dists(likelihood) or None, interventions=_evidence(set_) or None,
                          scenario=scenario)
    # result.evidence is keyed by resolved node ID, so labels resolve cleanly
    # in the header (the raw ``ev`` keys are user input — IDs, prefixes, or
    # labels — and wouldn't match the node-ID-keyed label map).
    recorded = bn_ops.record_query(result) if record and result.marginals else None
    header = f"Posterior marginals — scenario {result.scenario}" if result.scenario else "Posterior marginals"
    _print_marginals(result, header=header, evidence=result.evidence, recorded=recorded)


def _evidence(items: list[str] | None) -> dict[str, str]:
    ev: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise typer.BadParameter(f"Evidence must be 'node=state', got {item!r}")
        name, state = item.rsplit("=", 1)
        ev[name.strip()] = state.strip()
    return ev


def _dists(items: list[str] | None) -> dict[str, dict[str, float]]:
    from latris.operations import bn as bn_ops

    out: dict[str, dict[str, float]] = {}
    for item in items or []:
        try:
            node, dist = bn_ops.parse_distribution(item)
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        out[node] = dist
    return out


@app.command("explain")
@handle_cli_errors
def explain(
    evidence: list[str] | None = typer.Option(None, "--evidence", "-e", help="Observed node=state (repeatable)."),
    soft: list[str] | None = typer.Option(None, "--soft", "-s", help="Soft evidence 'Node=state:0.8' (repeatable)."),
    likelihood: list[str] | None = typer.Option(None, "--likelihood", help="Likelihood evidence 'Node=yes:4,no:1'."),
    over: list[str] | None = typer.Option(
        None, "--over", help="Explain only these nodes (MAP); default every unobserved node (MPE)."),
    set_: list[str] | None = typer.Option(
        None, "--set", help="An intervention 'Node=state': SET it (do-operator) before asking (repeatable)."),
    record: bool = typer.Option(True, "--record/--no-record", help="Save the result for reports + log a run."),
) -> None:
    """The single most likely combination of states, given the evidence.

    "Given the flood, what's the likeliest combination of causes?" Shows the
    combination, how probable it is, how many times likelier each state is than
    its runner-up, and where a node's own favourite differs from the combination.
    --set makes a factor so: it leaves the explanation, and its causes are explained as if unset.
    """
    from latris.operations import bn as bn_ops

    out = bn_ops.explain(over=over or None, evidence=_evidence(evidence) or None, soft=_dists(soft) or None,
                         likelihood=_dists(likelihood) or None, interventions=_evidence(set_) or None)
    recorded = bn_ops.record_explanation(out) if record else None
    labels = out["labels"]
    if json_mode():
        emit({
            "summary": bn_ops.describe_explanation(out), "kind": out["kind"], "probability": out["probability"],
            "explanation": [{
                "node": labels.get(r["node"], r["node"]), "state": r["state"], "own_probability": r["marginal"],
                "runner_up": r["runner_up"], "times_likelier": r["times_likelier"],
                "alternatives_impossible": r["alternatives_impossible"],
                "differs_from_own_favourite": r["differs_from_marginal"], "own_favourite": r["favourite"],
            } for r in out["rows"]],
            "note": out["note"], "run_id": recorded[1] if recorded else None,
        }, human=lambda: None, commit_sha=recorded[0] if recorded else None)
        return
    console.print(f"[bold]{escape(bn_ops.describe_explanation(out))}[/bold]\n")
    table = Table(show_header=True, header_style="bold")
    for col in ("Node", "Most likely", "Its own probability", "vs runner-up"):
        table.add_column(col)
    for r in out["rows"]:
        if r["alternatives_impossible"]:
            vs = "the alternatives are impossible"
        elif r["times_likelier"] is not None:
            vs = f"{r['times_likelier']:.3g}× likelier than {r['runner_up']}"
        else:
            vs = ""
        own = f"{r['marginal']:.1%}" if r["marginal"] is not None else ""
        if r["differs_from_marginal"]:
            own += f" [yellow](on its own, {r['favourite']} is likelier)[/yellow]"
        table.add_row(escape(labels.get(r["node"], r["node"])), escape(r["state"]), own, vs)
    console.print(table)
    if out["note"]:
        console.print(f"[dim]{escape(out['note'])}[/dim]")
    if recorded:
        sha, run_id = recorded
        console.print(f"\n[green]recorded[/green] · run [cyan]{run_id[:18]}…[/cyan] · commit [cyan]{sha[:10]}[/cyan]")


def _print_marginals(
    result, *, header: str, evidence: dict[str, str] | None = None, recorded: tuple[str, str] | None = None
) -> None:
    labels = _labels()
    if json_mode():
        emit({
            "given": {labels.get(k, k): v for k, v in (evidence or {}).items()},
            "soft": {labels.get(k, k): v for k, v in result.soft.items()},
            "likelihood": {labels.get(k, k): v for k, v in result.likelihood.items()},
            "set": {labels.get(k, k): v for k, v in getattr(result, "interventions", {}).items()},
            **({"scenario": result.scenario, "scenario_changes": result.scenario_changes}
               if getattr(result, "scenario", None) else {}),
            "marginals": {labels.get(nid, nid): {s: round(p, 4) for s, p in dist.items()}
                          for nid, dist in result.marginals.items()},
            "run_id": recorded[1] if recorded else None,
        }, human=lambda: None, commit_sha=recorded[0] if recorded else None)
        return
    if evidence:
        cond = ", ".join(f"{labels.get(k, k[:8])}={v}" for k, v in evidence.items())
        console.print(f"[bold]{header}[/bold]  (given {cond})\n")
    else:
        console.print(f"[bold]{header}[/bold]\n")

    if not result.marginals:
        console.print("[dim](nothing to compute)[/dim]")
        return

    table = Table(show_header=True, header_style="bold")
    table.add_column("Node")
    table.add_column("Distribution")
    for node_id, dist in result.marginals.items():
        cells = "   ".join(f"{state} {prob:.3f}" for state, prob in dist.items())
        table.add_row(labels.get(node_id, node_id[:12]), cells)
    console.print(table)
    if recorded:
        sha, run_id = recorded
        console.print(f"\n[green]recorded[/green] · run [cyan]{run_id[:18]}…[/cyan] · commit [cyan]{sha[:10]}[/cyan]")


# ── scenarios ────────────────────────────────────────────────────────


@app.command("set-scenario")
@handle_cli_errors
def set_scenario(
    name: str = typer.Argument(..., help="Scenario name, e.g. 'Barrier upgraded' or 'Hot week'."),
    observe: list[str] | None = typer.Option(None, "--observe", "-e", help="Observed 'Node=state' (repeatable)."),
    soft: list[str] | None = typer.Option(None, "--soft", "-s", help="Soft evidence 'Node=state:0.8' (repeatable)."),
    likelihood: list[str] | None = typer.Option(None, "--likelihood", help="Likelihood evidence 'Node=yes:4,no:1'."),
    set_: list[str] | None = typer.Option(None, "--set", help="An intervention 'Node=state': SET it (do-operator)."),
    table: list[str] | None = typer.Option(
        None, "--table", "-t", help="New probabilities for some rows: 'Node[Parent=state]=0.1,0.9' (rows with "
        "those parent states) or 'Node=0.1,0.9' (every row). The model's own table is unchanged."),
    extends: str | None = typer.Option(
        None, "--extends", help="Build on another saved BN scenario: its changes apply first, these on top."),
    description: str = typer.Option("", "--description", "-d", help="What the scenario represents."),
    reason: str = typer.Option("", "--rationale", help="Why these values (assumption, policy, source)."),
    source: str | None = typer.Option(None, "--source", help="Source ID backing the values."),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
) -> None:
    """Save a named BN what-if: observations, settings and table overrides, without changing the model.

    Use it to test a barrier upgrade or a policy (--table, --set) or to define a situation (--observe):
    `bn query --scenario NAME`, `latris analyse uncertainty --scenario NAME`, and `bn compare` to compare options.
    """
    from latris.operations import bn_scenarios

    scenario, sha = bn_scenarios.set_scenario(
        name, observe=observe, soft=soft, likelihood=likelihood, set_=set_, tables=table, extends=extends,
        description=description, rationale=reason, source_id=source, origin=origin,  # type: ignore[arg-type]
    )
    changes = bn_scenarios.describe_changes(scenario, _labels())
    if json_mode():
        emit({"name": scenario.name, "extends": scenario.extends, "description": scenario.description,
              "origin": scenario.origin, "changes": changes}, human=lambda: None, commit_sha=sha)
        return
    on = f" (extends {escape(scenario.extends)})" if scenario.extends else ""
    console.print(f"[green]scenario[/green] {escape(scenario.name)}{on}: {escape('; '.join(changes))} "
                  f"· commit [cyan]{sha[:10]}[/cyan]")


@app.command("scenarios")
@handle_cli_errors
def scenarios() -> None:
    """List saved BN scenarios and what each one changes."""
    from latris.operations import bn_scenarios

    items = bn_scenarios.list_scenarios()
    labels = _labels()
    if json_mode():
        emit([{"name": s.name, "extends": s.extends, "description": s.description, "reason": s.rationale,
               "origin": s.origin, "checked": s.checked is not None, "source_id": s.source_id,
               "changes": bn_scenarios.describe_changes(s, labels)} for s in items], human=lambda: None)
        return
    if not items:
        console.print("No BN scenarios yet. Add one with `latris bn set-scenario NAME --table 'Node=0.1,0.9'`.")
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("Scenario", "Changes", "Description", "Origin"):
        table.add_column(col)
    for s in items:
        changes = "; ".join(bn_scenarios.describe_changes(s, labels))
        if s.extends:
            changes = f"{s.extends}, plus: {changes}"
        table.add_row(escape(s.name), escape(changes), escape(s.description), s.origin)
    console.print(table)


@app.command("remove-scenario")
@handle_cli_errors
def remove_scenario(name: str = typer.Argument(..., help="Scenario name.")) -> None:
    """Remove a saved BN scenario (not one another scenario extends)."""
    from latris.operations import bn_scenarios

    sha = bn_scenarios.remove_scenario(name)
    if json_mode():
        emit({"removed": name}, human=lambda: None, commit_sha=sha)
        return
    console.print(f"[green]removed[/green] scenario {escape(name)} · commit [cyan]{sha[:10]}[/cyan]")


@app.command("compare")
@handle_cli_errors
def compare(
    target: str = typer.Argument(..., help="The node whose probability the options are compared on."),
    scenario: list[str] = typer.Option(..., "--scenario", "-S", help="A saved BN scenario (an option); repeat."),
    state: str | None = typer.Option(None, "--state", help="The state to compare (default: the first state)."),
    reference: str | None = typer.Option(
        None, "--reference", "-r", help="What every option is measured against: 'baseline' or a compared "
        "scenario. Default: the scenario an option extends, if compared; otherwise the baseline."),
    evidence: list[str] | None = typer.Option(
        None, "--evidence", "-e", help="Observed 'Node=state' that holds for every option, the baseline included."),
    soft: list[str] | None = typer.Option(None, "--soft", "-s", help="Soft evidence for every option."),
    likelihood: list[str] | None = typer.Option(None, "--likelihood", help="Likelihood evidence for every option."),
    runs: int = typer.Option(500, "--runs", "-n", help="Draws of the uncertain tables (0: point values only)."),
    seed: int = typer.Option(1234, "--seed", help="Random seed; the same seed gives the same draws."),
    max_seconds: float = typer.Option(60.0, "--max-seconds", help="Refuse a run that would take longer."),
    record: bool = typer.Option(True, "--record/--no-record", help="Save the result for reports + log a run."),
) -> None:
    """Compare options: P(target = state) under the baseline network and each saved BN scenario.

    With table uncertainty (`latris range set`), every option is asked on the same draws of the
    tables, so each difference is measured draw by draw. Each row names its reference: an option
    that extends a compared scenario is measured against it, the rest against the baseline (the
    network with no scenario changes).
    """
    from latris.operations import bn as bn_ops
    from latris.operations.bn_compare import describe_option

    out = bn_ops.run_compare(target, scenario, state=state, evidence=_evidence(evidence) or None,
                             soft=_dists(soft) or None, likelihood=_dists(likelihood) or None, reference=reference,
                             runs=runs, seed=seed, max_seconds=max_seconds)
    recorded = bn_ops.record_compare(out) if record else None
    if json_mode():
        emit({"target": out["label"], "state": out["focus_state"], "draws": out["runs"],
              "uncertain": out["uncertain"], "options": out["options"],
              "summary": [describe_option(out, r) for r in out["options"]], "warnings": out["warnings"],
              "run_id": recorded[1] if recorded else None},
             human=lambda: None, commit_sha=recorded[0] if recorded else None)
        return
    draws = f"{out['runs']} paired draws of the tables" if out["runs"] else "point probabilities (no table uncertainty)"
    console.print(f"[bold]P({escape(out['label'])} = {escape(out['focus_state'])})[/bold] — {draws}\n")
    for r in out["options"]:
        console.print(f"  {escape(describe_option(out, r))}")
    for w in out["warnings"]:
        console.print(f"[yellow]⚠ {escape(w)}[/yellow]")
    if recorded:
        sha, run_id = recorded
        console.print(f"\n[green]recorded[/green] · run [cyan]{run_id[:18]}…[/cyan] · commit [cyan]{sha[:10]}[/cyan]")
