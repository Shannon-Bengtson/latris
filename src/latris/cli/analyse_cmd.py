"""Analysis CLI commands — loops, propagation, d-separation, blanket, paths, adjustment sets, effect estimates,
and the hand-off of an estimate to another tool (brief out, external estimate back)."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit, json_mode

app = typer.Typer(help="Graph analysis operations.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "analyse.structural",
    "estimate_cmd": "analyse.estimation",
    "brief_cmd": "analyse.estimation",
    "record_estimate_cmd": "analyse.estimation",
    "review_estimate_cmd": "analyse.estimation",
    "uncertainty_cmd": "analyse.uncertainty",
    "sensitivity_cmd": "analyse.sensitivity",
}
console = Console()


def _labels() -> dict[str, str]:
    from latris.operations import nodes as node_ops

    return {e.id: e.label for e in node_ops.list_nodes()}


def _resolve(query: str) -> str:
    from latris.operations._resolve import resolve_target
    from latris.repo.project import require_project
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    paths = require_project(None)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    return resolve_target(query, substrate)


@app.command("loops")
@handle_cli_errors
def loops() -> None:
    """List all feedback loops with R/B classification."""
    from latris.operations.analysis import analyse_loops, loop_model_types

    classified = analyse_loops()
    if json_mode():
        labels = _labels()
        tags = loop_model_types(classified)
        emit([
            {"type": loop.classification, "length": len(loop.node_ids),
             "variables": [labels.get(n, n) for n in loop.node_ids], "ids": list(loop.node_ids),
             "model_types": tag}
            for loop, tag in zip(classified, tags, strict=True)
        ], human=lambda: None)
        return
    if not classified:
        console.print("[dim](no feedback loops found)[/dim]")
        return

    labels = _labels()
    table = Table(show_header=True, header_style="bold")
    table.add_column("#", style="dim")
    table.add_column("Type")
    table.add_column("Length")
    table.add_column("Variables")
    for i, loop in enumerate(classified, 1):
        type_str = {"R": "[green]R[/green]", "B": "[red]B[/red]", "unknown": "[dim]?[/dim]"}[loop.classification]
        node_labels = " → ".join(labels.get(nid, nid[:12]) for nid in loop.node_ids)
        table.add_row(str(i), type_str, str(len(loop.node_ids)), node_labels)
    console.print(table)
    console.print(f"\n{len(classified)} loop(s) found.")


@app.command("propagate")
@handle_cli_errors
def propagate(
    variable: str = typer.Argument(..., help="Variable to trace from (ID, label, or prefix)."),
) -> None:
    """Trace qualitative impact from a variable through the graph."""
    from latris.operations.analysis import analyse_propagation

    target_id = _resolve(variable)
    effects = analyse_propagation(target_id)
    if json_mode():
        labels = _labels()
        ambiguous = sum(e.effect == "ambiguous" for e in effects)
        emit({"from": labels.get(target_id, target_id), "effects": [
            {"variable": labels.get(e.entity_id, e.entity_id), "effect": e.effect,
             "positive_paths": e.paths_positive, "negative_paths": e.paths_negative,
             "direct_effect": e.direct_effect, "direct_steps": e.direct_steps}
            for e in effects
        ], **({"note": (
            f"{ambiguous} of {len(effects)} effects are ambiguous: routes of both signs reach them, usually "
            "because feedback loops carry the change back round. direct_effect is the sign along the shortest "
            "route — what happens first, before the loops respond; which wins later depends on strengths and "
            "delays, which only a quantified model (a simulation) can say."
        )} if ambiguous else {})}, human=lambda: None)
        return
    if not effects:
        console.print("[dim](no reachable nodes with known polarity)[/dim]")
        return

    labels = _labels()
    source_label = labels.get(target_id, target_id[:12])

    table = Table(
        title=f"Qualitative effects from [bold]{source_label}[/bold] ↑",
        show_header=True,
        header_style="bold",
    )
    table.add_column("Variable")
    table.add_column("Effect")
    table.add_column("+ paths")
    table.add_column("− paths")
    for eff in effects:
        effect_str = {
            "+": "[green]+[/green]",
            "-": "[red]−[/red]",
            "ambiguous": "[yellow]ambiguous[/yellow]",
        }[eff.effect]
        table.add_row(
            labels.get(eff.entity_id, eff.entity_id[:12]),
            effect_str,
            str(eff.paths_positive),
            str(eff.paths_negative),
        )
    console.print(table)


@app.command("d-sep")
@handle_cli_errors
def d_sep(
    x: str = typer.Argument(..., help="Source variable (ID, label, or prefix)."),
    y: str = typer.Argument(..., help="Target variable (ID, label, or prefix)."),
    given: list[str] | None = typer.Option(None, "--given", "-g", help="Conditioning variable(s)."),
) -> None:
    """Test d-separation between two variables given a conditioning set."""
    from latris.operations.analysis import analyse_d_separation

    x_id = _resolve(x)
    y_id = _resolve(y)
    z_ids = {_resolve(g) for g in given} if given else set()

    result = analyse_d_separation({x_id}, {y_id}, z_ids)

    labels = _labels()
    if json_mode():
        emit({"x": labels.get(x_id, x_id), "y": labels.get(y_id, y_id),
              "given": sorted(labels.get(z, z) for z in z_ids), "d_separated": bool(result)}, human=lambda: None)
        return
    x_label = labels.get(x_id, x_id[:12])
    y_label = labels.get(y_id, y_id[:12])
    z_labels = ", ".join(labels.get(zid, zid[:12]) for zid in z_ids) if z_ids else "(nothing)"

    if result:
        console.print(
            f"[green]d-separated[/green]: {x_label} ⊥ {y_label} | {{{z_labels}}}\n"
            f"These variables are conditionally independent given the conditioning set."
        )
    else:
        console.print(
            f"[red]NOT d-separated[/red]: {x_label} ⫫̸ {y_label} | {{{z_labels}}}\n"
            f"There is an active path between these variables given the conditioning set."
        )


@app.command("blanket")
@handle_cli_errors
def blanket(
    variable: str = typer.Argument(..., help="Variable to compute Markov blanket for."),
) -> None:
    """Show the Markov blanket of a variable."""
    from latris.operations.analysis import analyse_blanket

    target_id = _resolve(variable)
    mb = analyse_blanket(target_id)
    labels = _labels()
    target_label = labels.get(target_id, target_id[:12])
    if json_mode():
        emit({"variable": labels.get(target_id, target_id), "blanket": sorted(labels.get(n, n) for n in mb)},
             human=lambda: None)
        return

    if not mb:
        console.print(f"[dim]Markov blanket of {target_label} is empty (isolated node).[/dim]")
        return

    console.print(f"Markov blanket of [bold]{target_label}[/bold]:")
    for nid in sorted(mb):
        console.print(f"  • {labels.get(nid, nid[:12])}")


@app.command("paths")
@handle_cli_errors
def paths_cmd(
    from_var: str = typer.Argument(..., help="Source variable."),
    to_var: str = typer.Argument(..., help="Target variable."),
) -> None:
    """Enumerate all paths between two variables with classification."""
    from latris.operations.analysis import analyse_paths

    from_id = _resolve(from_var)
    to_id = _resolve(to_var)

    found = analyse_paths(from_id, to_id)
    labels = _labels()
    from_label = labels.get(from_id, from_id[:12])
    to_label = labels.get(to_id, to_id[:12])
    if json_mode():
        emit({"from": labels.get(from_id, from_id), "to": labels.get(to_id, to_id), "paths": [
            {"directed": p.is_directed,
             "nodes": [{"variable": labels.get(n.entity_id, n.entity_id), "role": n.classification} for n in p.nodes]}
            for p in found
        ]}, human=lambda: None)
        return

    if not found:
        console.print(f"[dim]No paths found between {from_label} and {to_label}.[/dim]")
        return

    console.print(f"Paths from [bold]{from_label}[/bold] to [bold]{to_label}[/bold]:\n")
    for i, path in enumerate(found, 1):
        directed_str = " [green](directed)[/green]" if path.is_directed else ""
        parts = []
        for pn in path.nodes:
            label = labels.get(pn.entity_id, pn.entity_id[:12])
            if pn.classification == "endpoint":
                parts.append(f"[bold]{label}[/bold]")
            elif pn.classification == "collider":
                parts.append(f"[red]{label}[/red] (collider)")
            elif pn.classification == "fork":
                parts.append(f"[yellow]{label}[/yellow] (fork)")
            else:
                parts.append(f"{label} (chain)")
        console.print(f"  {i}. {' → '.join(parts)}{directed_str}")

    console.print(f"\n{len(found)} path(s) found.")


@app.command("adjustment-sets")
@handle_cli_errors
def adjustment_sets_cmd(
    treatment: str = typer.Argument(..., help="Treatment/exposure variable."),
    outcome: str = typer.Argument(..., help="Outcome variable."),
) -> None:
    """Find valid adjustment sets via the backdoor criterion."""
    from latris.operations.analysis import analyse_adjustment_search

    treatment_id = _resolve(treatment)
    outcome_id = _resolve(outcome)

    search = analyse_adjustment_search(treatment_id, outcome_id)
    sets = search.sets
    labels = _labels()
    treatment_label = labels.get(treatment_id, treatment_id[:12])
    outcome_label = labels.get(outcome_id, outcome_id[:12])
    if json_mode():
        emit({"treatment": labels.get(treatment_id, treatment_id), "outcome": labels.get(outcome_id, outcome_id),
              "adjustment_sets": [sorted(labels.get(n, n) for n in st) for st in sets],
              "complete": search.complete, "searched_to": search.searched_to}, human=lambda: None)
        return

    limit = (f"[dim]The search stopped after sets of {search.searched_to} factors (its limit is "
             f"{search.max_size} factors or {search.max_checks:,} checks); a larger minimal set may exist.[/dim]")
    if not sets:
        console.print(f"[dim]No valid adjustment sets found for {treatment_label} → {outcome_label}.[/dim]")
        if not search.complete:
            console.print(limit)
        return

    console.print(f"Adjustment sets for [bold]{treatment_label}[/bold] → [bold]{outcome_label}[/bold]:\n")
    for i, s in enumerate(sets, 1):
        if not s:
            console.print(f"  {i}. (empty set — no adjustment needed)")
        else:
            members = ", ".join(sorted(labels.get(nid, nid[:12]) for nid in s))
            console.print(f"  {i}. {{{members}}}")
    if not search.complete:
        console.print(f"\n{limit}")


@app.command("estimate")
@handle_cli_errors
def estimate_cmd(
    treatment: str = typer.Argument(..., help="The factor whose effect you want (the treatment / exposure)."),
    outcome: str = typer.Argument(..., help="The factor it affects."),
    dataset: str = typer.Option(..., "--dataset", "-d", help="A registered dataset (`latris data` / the app)."),
    adjust: list[str] = typer.Option(None, "--adjust", help="Adjust for exactly these (checked against the DAG); "
                                                            "repeatable. Default: the smallest valid measured set."),
    column: list[str] = typer.Option(None, "--column", help="'Factor=column' where the names differ; repeatable."),
    estimator: str = typer.Option("auto", "--model", help="auto | linear | logistic (auto: logistic for a "
                                                         "two-valued outcome)."),
    se: str = typer.Option("hc3", "--se", help="A linear model's standard errors: hc3 (robust, default) or model "
                                                "(classical, model-based, as most textbooks report)."),
    no_adjust: bool = typer.Option(False, "--no-adjust", help="Adjust for nothing (checked: only valid when no "
                                                              "backdoor path is open)."),
    no_record: bool = typer.Option(False, "--no-record", help="Show the estimate without recording it."),
) -> None:
    """Estimate how big the effect of TREATMENT on OUTCOME is, from a dataset, adjusting as the DAG requires.

    Factors map to dataset columns by name (label or id, any case), or with
    --column. The adjustment set is the smallest valid backdoor set the
    dataset measures, unless you give one; if every valid set needs
    something the dataset lacks, it says what to measure instead of
    estimating something biased. Linear regression (HC3 robust standard
    errors, or model-based ones with --se model) for a numeric outcome, logistic for a yes/no one; the unadjusted
    association is shown beside it. The estimate is causal only under the
    DAG's assumptions, which the output repeats.
    """
    from latris.operations import estimation

    columns = {}
    for c in column or []:
        if "=" not in c:
            raise typer.BadParameter(f"--column takes 'Factor=column', not {c!r}")
        k, v = c.split("=", 1)
        columns[k.strip()] = v.strip()
    payload = estimation.estimate(treatment, outcome, dataset, adjust=[] if no_adjust else (adjust or None),
                                  columns=columns or None, estimator=estimator,  # type: ignore[arg-type]
                                  se=se)  # type: ignore[arg-type]
    sha = None
    if not no_record:
        sha, payload["run_id"] = estimation.record(payload)

    def human() -> None:
        e, u = payload["effect"], payload["unadjusted"]
        console.print(estimation.describe(payload) + ".\n")
        adj = ", ".join(payload["adjustment"]) or "nothing"
        console.print(f"Adjusted for: {adj} ({payload['adjustment_how']})")
        if payload["minimal_sets"]:
            sets = "; ".join("{" + ", ".join(s) + "}" if s else "{}" for s in payload["minimal_sets"])
            console.print(f"[dim]Minimal valid sets in the DAG: {sets}[/dim]")
        t = Table(show_header=True, header_style="bold")
        logistic = payload["model"] == "logistic"
        for col in ("", "Odds ratio" if logistic else "Estimate", "95% CI", "p"):
            t.add_column(col, justify="left" if not col else "right")
        for name, r in (("Adjusted", e), ("Unadjusted", u)):
            if logistic:
                t.add_row(name, f"{r['odds_ratio']:.4g}", f"{r['or_ci_low']:.4g} – {r['or_ci_high']:.4g}",
                          f"{r['p']:.3g}")
            else:
                t.add_row(name, f"{r['estimate']:.4g}", f"{r['ci_low']:.4g} – {r['ci_high']:.4g}", f"{r['p']:.3g}")
        console.print(t)
        console.print(f"{payload['model']} regression, {payload['se_type']} standard errors, n = {payload['n']}"
                      + (f" ({payload['dropped']} dropped)" if payload["dropped"] else ""))
        for w in payload["warnings"]:
            console.print(f"[yellow]caution:[/yellow] {w}")
        console.print("\n[dim]Causal only if: " + " ".join(payload["assumptions"]) + "[/dim]")
        if sha:
            console.print(f"\nrecorded · commit [cyan]{sha[:10]}[/cyan]")

    emit(payload, human=human, commit_sha=sha)


def _pairs(items: list[str], flag: str) -> dict[str, str]:
    out = {}
    for item in items:
        if "=" not in item:
            raise typer.BadParameter(f"{flag} takes 'Name=value', not {item!r}")
        k, v = item.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _option_values(items: list[str]) -> dict[str, object]:
    """``--option name=value``: an option this command has no flag for, its value read as JSON where it parses
    (``soft={"Rain": {"yes": 0.7, "no": 0.3}}``) and as text otherwise."""
    import json

    out: dict[str, object] = {}
    for k, v in _pairs(items, "--option").items():
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def _settings(items: list[str]) -> dict[str, float | str]:
    out: dict[str, float | str] = {}
    for k, v in _pairs(items, "--set").items():
        try:
            out[k] = float(v)
        except ValueError:
            out[k] = v
    return out


def _run_step(step: str, model_type: str | None, method: str | None, given: dict, no_record: bool) -> None:
    from rich.markdown import Markdown
    from rich.markup import escape

    from latris.operations import analyse_step

    out = analyse_step.analyse(step, model_type=model_type, method=method, options_given=given,
                               record=not no_record)

    def human() -> None:
        console.print(f"[bold]{escape(out['result_kind'])}[/bold]\n")
        console.print(Markdown("\n".join(analyse_step.render(out))))
        if out["commit_sha"]:
            console.print(f"\nrecorded · run [cyan]{out['run_id'][:18]}…[/cyan] · commit "
                          f"[cyan]{out['commit_sha'][:10]}[/cyan]")

    emit(out, human=human, commit_sha=out["commit_sha"])


TYPE_HELP = "The model type (default: the project's first)."
TARGET_HELP = ("What to analyse, where the type asks: a fault tree's, bow-tie's or event tree's result, a "
               "Bayesian network's factor, an equation model's output.")
EVIDENCE_HELP = "Bayesian network: an observed state, 'Factor=state' (repeatable)."
OPTION_HELP = "Any other option of the type's analysis, 'name=value' (JSON where it parses; repeatable)."
SET_HELP = "System dynamics: a setting for the run, 'Name=value' (repeatable)."


@app.command("uncertainty")
@handle_cli_errors
def uncertainty_cmd(
    model_type: str | None = typer.Option(None, "--type", "-t", help=TYPE_HELP),
    runs: int | None = typer.Option(None, "--runs", "-n", help="Number of sampled runs (default: the type's)."),
    seed: int | None = typer.Option(None, "--seed", help="The same seed gives the same runs."),
    sampling: str | None = typer.Option(None, "--sampling", help="lhs (Latin hypercube, the default) | random."),
    target: str | None = typer.Option(None, "--target", help=TARGET_HELP),
    state: str | None = typer.Option(None, "--state", help="Bayesian network: the state of --target."),
    evidence: list[str] = typer.Option([], "--evidence", "-e", help=EVIDENCE_HELP),
    variables: list[str] = typer.Option([], "--variable", help="System dynamics: a variable to follow "
                                                                "(repeatable; default every stock)."),
    scenario: str | None = typer.Option(None, "--scenario", help="A saved scenario to run under."),
    settings: list[str] = typer.Option([], "--set", help=SET_HELP),
    option: list[str] = typer.Option([], "--option", help=OPTION_HELP),
    no_record: bool = typer.Option(False, "--no-record", help="Show the result without recording it."),
) -> None:
    """How sure is the result, given how sure its inputs are?

    Samples every value with a range (`latris range set`) together, many
    times, and runs the model each time: a Monte Carlo for every type, which
    for a decision tree or Markov model is a probabilistic sensitivity
    analysis (PSA: the chance each option is best, the expected value of
    perfect information, and for a Markov model the cost-effectiveness
    acceptability curve). A value with no range is held at its value.
    """
    given = {"runs": runs, "seed": seed, "sampling": sampling, "target": target, "state": state,
             "evidence": _pairs(evidence, "--evidence"), "variables": variables, "scenario": scenario,
             "settings": _settings(settings), **_option_values(option)}
    _run_step("uncertainty", model_type, None, given, no_record)


@app.command("sensitivity")
@handle_cli_errors
def sensitivity_cmd(
    model_type: str | None = typer.Option(None, "--type", "-t", help=TYPE_HELP),
    method: str | None = typer.Option(None, "--method", "-m", help="sobol (variance shares) | morris (a cheaper "
                                                                  "screen) | tornado (one input at a time) | "
                                                                  "sweep (equation models: one input across a "
                                                                  "range). Required where the type offers "
                                                                  "several."),
    n: int | None = typer.Option(None, "-n", help="Sobol: base samples, a power of two (default 512; SD 128). "
                                                   "Morris: trajectories (default 20; SD 10)."),
    seed: int | None = typer.Option(None, "--seed", help="The same seed gives the same runs."),
    output: str | None = typer.Option(None, "--output", help="The result to headline (default: the model's main "
                                                             "one: the top event, the best option's advantage, "
                                                             "the net benefit at the willingness to pay)."),
    target: str | None = typer.Option(None, "--target", help=TARGET_HELP),
    variable: str | None = typer.Option(None, "--variable", help="System dynamics: the variable (default: the "
                                                                  "first stock)."),
    metric: str | None = typer.Option(None, "--metric",
                                      help="System dynamics: final | peak | peak-time | min | mean | total | at:T."),
    state: str | None = typer.Option(None, "--state", help="Bayesian network: the state (default: its first)."),
    evidence: list[str] = typer.Option([], "--evidence", "-e", help=EVIDENCE_HELP),
    swing_input: str | None = typer.Option(None, "--input", help="Equation model sweep: the input to vary."),
    low: float | None = typer.Option(None, "--low", help="Equation model sweep: the low end."),
    high: float | None = typer.Option(None, "--high", help="Equation model sweep: the high end."),
    steps: int | None = typer.Option(None, "--steps", help="Equation model sweep: how many points."),
    pct: float | None = typer.Option(None, "--pct", help="System dynamics tornado: swing each value ±pct% where "
                                                         "it has no range."),
    scenario: str | None = typer.Option(None, "--scenario", help="A saved scenario to run under."),
    settings: list[str] = typer.Option([], "--set", help=SET_HELP),
    option: list[str] = typer.Option([], "--option", help=OPTION_HELP),
    no_record: bool = typer.Option(False, "--no-record", help="Show the result without recording it."),
) -> None:
    """Which uncertain inputs does the result depend on?

    A tornado swings each input with a range from its 5th to its 95th
    percentile, the rest at their values, and ranks the inputs by how far the
    result moves: two runs per input, and the easiest to read. Sobol indices
    (global sensitivity) vary every input together and give the share of the
    result's variance each explains alone (S1) and with its interactions
    (ST); Morris screening ranks them in far fewer runs. A set of
    probabilities moves as a whole: the tornado holds it, Sobol and Morris
    count it as one input.
    """
    given = {"n": n, "seed": seed, "output": output, "target": target, "variable": variable, "metric": metric,
             "state": state, "evidence": _pairs(evidence, "--evidence"), "input": swing_input, "low": low,
             "high": high, "steps": steps, "pct": pct, "scenario": scenario, "settings": _settings(settings),
             **_option_values(option)}
    _run_step("sensitivity", model_type, method, given, no_record)


def _column_map(column: list[str] | None) -> dict[str, str]:
    columns = {}
    for c in column or []:
        if "=" not in c:
            raise typer.BadParameter(f"--column takes 'Factor=column', not {c!r}")
        k, v = c.split("=", 1)
        columns[k.strip()] = v.strip()
    return columns


@app.command("brief")
@handle_cli_errors
def brief_cmd(
    treatment: str = typer.Argument(..., help="The factor whose effect is to be estimated."),
    outcome: str = typer.Argument(..., help="The factor it affects."),
    dataset: str = typer.Option(None, "--dataset", "-d", help="A registered dataset: the brief then recommends a "
                                                             "set it measures and maps factors to columns."),
    column: list[str] = typer.Option(None, "--column", help="'Factor=column' where the names differ; repeatable."),
    contrast: str = typer.Option(None, "--contrast", help="The contrast to estimate, in words (default: the "
                                                         "average causal effect)."),
    fmt: str = typer.Option("markdown", "--format", help="markdown (for a person) or json (for an agent)."),
    out: str = typer.Option(None, "--out", "-o", help="Write the brief to this file instead of printing it."),
) -> None:
    """Write a brief for estimating TREATMENT → OUTCOME outside Latris (IPW, g-formula, …).

    The brief is self-contained: the estimand; the adjustment set the DAG
    identifies, the alternatives, and which backdoor path each member blocks;
    the factors not to adjust for and why (mediators, other descendants of
    the treatment, colliders); the column mapping with --dataset; the links
    it rests on with their sources; and the model's commit and fingerprint.
    Record the result with `latris analyse record-estimate --brief`.
    """
    import json
    from pathlib import Path

    from latris.operations import estimation_brief

    if fmt not in ("markdown", "json"):
        raise typer.BadParameter("--format is markdown or json")
    b = estimation_brief.brief(treatment, outcome, dataset=dataset, columns=_column_map(column) or None,
                               contrast=contrast)
    text = json.dumps(b, indent=1, ensure_ascii=False) + "\n" if fmt == "json" else estimation_brief.render_markdown(b)
    if out:
        Path(out).write_text(text, encoding="utf-8")

    def human() -> None:
        if out:
            rec = b["adjustment"]["recommended"]["set"]
            console.print(f"Brief written to {out}: adjust for {', '.join(rec) or 'nothing'}.")
        else:
            console.print(text, markup=False, highlight=False)

    emit(b, human=human)


@app.command("record-estimate")
@handle_cli_errors
def record_estimate_cmd(
    treatment: str = typer.Argument(..., help="The treatment the estimate is of."),
    outcome: str = typer.Argument(..., help="The outcome."),
    estimate: float = typer.Option(..., "--estimate", help="The estimated effect."),
    estimator: str = typer.Option(..., "--estimator", help="The method, e.g. IPW, g-formula, g-estimation, AIPW."),
    ci_low: float = typer.Option(None, "--ci-low", help="Lower end of the 95% interval."),
    ci_high: float = typer.Option(None, "--ci-high", help="Upper end of the 95% interval."),
    software: str = typer.Option(None, "--software", help="The software, e.g. 'R 4.4, WeightIt 1.3'."),
    measure: str = typer.Option(None, "--measure", help="What the number is, e.g. 'mean difference (kg)'."),
    n: int = typer.Option(None, "--n", help="The number of units it was made from."),
    data_source: str = typer.Option(None, "--data", help="The data it was made from (a name, file or citation)."),
    adjust: list[str] = typer.Option(None, "--adjust", help="What it adjusted for (default: the brief's set); "
                                                            "checked against the DAG. Repeatable."),
    brief: str = typer.Option(None, "--brief", help="The JSON brief it answers (`latris analyse brief --format "
                                                    "json`): it then reads as out of date once the DAG changes."),
    code_ref: str = typer.Option(None, "--code", help="Where its code or run record is (a URL, commit or path)."),
    note: str = typer.Option(None, "--note", help="Anything a reader needs to know about how it was made."),
) -> None:
    """Record an estimate of TREATMENT → OUTCOME made outside Latris.

    It is recorded as external and unverified (until a person runs
    `latris analyse review-estimate`), and the report shows it beside
    Latris's own regression estimate of the same effect, never in its place.
    """
    from latris.operations import estimation_brief

    sha, run_id, payload = estimation_brief.record_external(
        treatment, outcome, estimate, estimator=estimator, ci_low=ci_low, ci_high=ci_high, software=software,
        measure=measure, n=n, data_source=data_source, adjust=adjust or None, brief=brief, code_ref=code_ref,
        notes=note)
    payload["run_id"] = run_id

    def human() -> None:
        console.print(estimation_brief.describe(payload) + ".")
        own = payload["latris_estimate"]
        if own:
            console.print(f"Latris's own estimate ({own['model']} regression, {own['se_type']} errors): "
                          f"{own['estimate']:.4g} (95% CI {own['ci_low']:.4g} to {own['ci_high']:.4g})")
        for w in payload["warnings"]:
            console.print(f"[yellow]caution:[/yellow] {w}")
        console.print(f"recorded as unverified · run {run_id} · commit [cyan]{sha[:10]}[/cyan]")

    emit(payload, human=human, commit_sha=sha)


@app.command("review-estimate")
@handle_cli_errors
def review_estimate_cmd(
    run_id: str = typer.Argument(..., help="The external estimate's run id (or its start)."),
) -> None:
    """Mark an external estimate reviewed by you: you have checked how it was made.

    The run log is append-only, so this records the estimate again, marked
    checked and naming you. An AI-driven session can't review.
    """
    from latris.operations import estimation_brief

    sha, new_id, payload = estimation_brief.review_external(run_id)
    payload["run_id"] = new_id

    def human() -> None:
        console.print(estimation_brief.describe(payload) + f".\nrun {new_id} · commit [cyan]{sha[:10]}[/cyan]")

    emit(payload, human=human, commit_sha=sha)
