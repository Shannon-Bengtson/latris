from __future__ import annotations

import sys
from dataclasses import asdict
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._agent import CONFIRMED_BY_PERSON, default_by, require_person
from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit
from latris.operations import build as build_ops

console = Console()


@handle_cli_errors
def build(
    spec: str = typer.Option(..., "--spec", help="YAML or JSON file describing the model; '-' reads stdin."),
    verified_by: str = typer.Option(
        None,
        "--verified-by",
        help="human | ai — who verified the citations in the spec apply (default: human; ai when an AI "
        "agent runs this).",
    ),
    confirmed_by_person: bool = CONFIRMED_BY_PERSON,
    reuse: bool = typer.Option(
        False, "--reuse",
        help="Use factors, links and sources the project already has as they are (the spec fills only what "
        "they lack) instead of refusing the spec.",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Say what the build would add, reuse and change, or why it can't; change nothing.",
    ),
) -> None:
    """Add a whole model from one spec, as one commit.

    The spec is checked in full first; if anything doesn't resolve, nothing
    is changed. `latris docs` has a worked example. Keys:

    - ``context``: background, audience, boundary, intuition (what the
      person expects the answer to be) — the top of the report
    - ``factors``: label, kind, description, sources, contradicts
    - ``links``: from, to, polarity (+ or -), reason, confidence
      (low | medium | high | quantitative-pending | by-definition),
      sources, contradicts
    - ``sources``: key, title, authors, year, container, doi, url, notes,
      extract (the text you read), extract_url, extract_kind, cited_via (the source it was read in)
    - ``assumptions``: text, or text + target + rationale
    - ``questions``: text
    - ``findings``: statement, category (structure | dynamics |
      sensitivity | inference | diagnostics | recommendations), detail,
      targets — recorded as proposed; a person approves them
    - ``challenges``: argument, target
    - ``decisions``: statement, rationale, target
    - ``tests``: kind, statement, observe (target, cell, metric, state),
      changes (target, to | by, mode), sweep (target, low, high), expect,
      min, max, equals, tolerance, rank + than, rationale — recorded, then
      run on the model as built (`latris test kinds` lists the kinds)
    - ``interpretation``: section, prose, by (ai | human)
    - ``outcome``: the factor the model explains (in a theory of change, the
      impact; in a fault tree or bow-tie, the top event)
    - ``sd``: roles, stocks, constants, equations, tables, uncertainty
      (node, distribution, params, reason), scenarios (name, set:
      ["Variable=value units"], extends, description, reason)
    - ``bn``: states, tables (node, parents, probabilities), noisy_or,
      learn (dataset, estimator: bayesian | mle, prior: BDeu | K2,
      equivalent_sample_size, nodes; the dataset registered first),
      uncertainty, scenarios (name, extends, observe / set: {node: state},
      soft / likelihood: {node: {state: value}}, tables:
      ["Node[Parent=state]=p1,p2"], description, reason)
    - ``toc``: levels (node, level: input | activity | output |
      short_term_outcome | long_term_outcome | impact)
    - ``ft``: events (node, type: top_event | intermediate_event |
      basic_event | undeveloped_event), gates (node, gate: and | or | vote,
      k), probabilities (node, probability, source, origin, verified, notes)
    - ``bowtie``: elements (node, type: hazard | top_event | threat |
      consequence | barrier | escalation_factor), barriers (node, type,
      status, owner, pfd, source, origin, verified, notes), frequencies
      (node, frequency per year, source, origin, verified, notes)
    - ``event_tree``: elements (node, type: initiating_event |
      functional_event | end_state), order (heading labels, left to right),
      sequences (answers: {heading: yes|no}, end_state), probabilities
      (node, p_yes, given: {heading: yes|no}, source, origin, verified),
      frequency (node, frequency per year, …)
    - ``mcda``: elements (node, type: option | criterion), criteria (node,
      weight, direction: higher | lower, worst, best, units, source, …),
      scores (option, criterion, value, source, origin, verified, notes)
    - ``ach``: elements (node, type: hypothesis | evidence_item), items
      (node, credibility, relevance: high | medium | low, source, …),
      ratings (item, hypothesis, rating: CC | C | N | I | II, rationale)
    - ``decision_tree``: objective (maximise | minimise), units, nodes (node,
      type: decision | chance | terminal), branches (link "Parent -> Child",
      label, probability, value, source, …), payoffs (node, value, source,
      …), uncertainties (node, uncertainty), ranges (target, quantity,
      distribution, params, reason, …), correlations (target, other, rho, …)
    - ``markov``: elements (node, type: state | strategy), settings
      (cycle_length, num_cycles, time_units, discount_rate,
      outcome_discount_rate, half_cycle_correction, count_at: start | end,
      state_time_limit, wtp, cost_units, outcome_units), transitions (link
      "From -> To", probability, strategy, from_cycle, to_cycle, clock:
      model | state, source, …), hazards (link, distribution: exponential |
      weibull | gompertz, rate, shape, clock, strategy, source, …), rewards
      (state, strategy, from_cycle, to_cycle, clock, cost, utility, source,
      …), start
      (state, proportion), ranges (target, quantity, strategy, distribution,
      params, …), correlations (target, other, rho, quantity, strategy, …)
    - ``argument_map``: elements (node, type: conclusion | claim | question),
      links (link "Premise -> Claim", relation: supports | attacks, reason,
      warrant, qualifier: certainly | probably | possibly, source, …), claims
      (node, assessment: accepted | rejected, rationale)
    - ``equation_model``: values (node, role: input | parameter, value,
      units, valid_min, valid_max, source, origin, verified, notes), formulas
      (node, role: computed | output, expression, units, source, …),
      uncertainty (node, distribution, params, reason), scenarios (name, set:
      ["Quantity=value units"], description, reason)
    - ``analyses``: kind (simulate | monte_carlo | sensitivity | loops |
      bn_query | bn_explain | bn_monte_carlo | bn_compare | bn_sensitivity | toc_check |
      ft_analyse | bowtie_analyse | et_analyse | dag_estimate: treatment,
      outcome, dataset, adjust, columns, estimator | mcda_analyse |
      ach_analyse | dt_analyse | markov_analyse | dt_psa | markov_psa |
      argument_analyse | ft_gsa | bt_gsa | et_gsa | dt_gsa | markov_gsa |
      sd_gsa | bn_gsa | eq_evaluate | eq_sweep: input, target, low, high,
      steps | eq_monte_carlo)
      + its options — run and recorded after building, so the report shows them

    Targets are factor labels or links written "From -> To". Quote YAML
    values that contain a colon.
    """
    existing = "reuse" if reuse else "refuse"
    if dry_run:
        text = sys.stdin.read() if spec == "-" else Path(spec).read_text(encoding="utf-8")
        preview = build_ops.preview_build(build_ops.load_spec(text), existing=existing)
        emit(asdict(preview), human=lambda: console.print(_describe_preview(preview)))
        if not preview.ok:
            raise typer.Exit(code=1)
        return
    verified_by = default_by(verified_by)
    if verified_by not in {"human", "ai"}:
        raise ValueError("--verified-by must be 'human' or 'ai'.")
    if verified_by == "human":
        require_person(confirmed_by_person, "--verified-by human")
    text = sys.stdin.read() if spec == "-" else Path(spec).read_text(encoding="utf-8")
    result = build_ops.build_from_spec(build_ops.load_spec(text), verified_by=verified_by, existing=existing)
    from latris.cli.checkpoint_cmd import checkpoint_text, open_checkpoint_for_agent

    checkpoint = open_checkpoint_for_agent()  # an agent built this: what to ask the person next
    emit(
        {**asdict(result), "checkpoint": asdict(checkpoint)} if checkpoint else asdict(result),
        commit_sha=result.commit_sha,
        human=lambda: console.print(
            f"[green]built[/green] {result.factors} factors, {len(result.links)} links, "
            + (f"(reused {result.reused_factors} factors, {result.reused_links} links, {result.reused_sources} "
               "sources already here), " if reuse else "")
            + f"{result.sources} sources, {result.citations} citations, {result.assumptions} assumptions, "
            f"{result.questions} questions"
            + (f", {result.parameters} parameters" if result.parameters else "")
            + (f", {len(result.analyses)} analyses run" if result.analyses else "")
            + (f", {len(result.tests)} tests recorded" if result.tests else "")
            + (f", {len(result.carried)} result(s) carried as the sender's" if result.carried else "")
            + f" · commit [cyan]{result.commit_sha[:10]}[/cyan]"
            + (f"\n{escape(result.tests_summary)}" if result.tests_summary else "")
            + "".join(f"\n{escape(n)}" for n in result.info)
            + "".join(f"\n[yellow]note:[/yellow] {escape(n)}" for n in result.notes)
            + (f"\n\n{checkpoint_text(checkpoint)}" if checkpoint else "")
        ),
    )
    if result.missing_extras:
        # The model is built, but analyses it asked for didn't run: that must not look like success.
        raise typer.Exit(code=1)


def _describe_preview(p) -> str:  # noqa: ANN001 — a BuildPreview
    if not p.ok:
        return "[red]can't build:[/red]\n" + "\n".join(f"- {escape(x)}" for x in p.problems)
    r = p.result
    head = (f"[green]would build[/green] {r.factors} factors, {len(r.links)} links, {r.sources} sources, "
            f"{r.citations} citations; reuse {r.reused_factors} factors, {r.reused_links} links, "
            f"{r.reused_sources} sources")
    runs = f"\nwould run: {', '.join(p.analyses)}" if p.analyses else ""
    changes = "".join(f"\n  {escape(c['summary'])}" for c in p.changes) or "\nnothing in the model would change"
    return head + runs + changes


# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "composite"
# What a spec can carry out (operations/places.py, composite_places).
CARRIES = ("frame.question", "frame.model_type", "build.structure", "formalise", "analyse", "evidence")
