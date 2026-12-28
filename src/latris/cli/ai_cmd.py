"""``latris ai …``: the AI layer. Every command but ``ai key`` (the keyring of this machine) and the per-prompt
shortcuts under ``ai call`` is built from its operation's spec (``operations/specs/ai.py``), as its route is.

A prompt that proposes a change records the proposal as pending: review it (``ai interactions show ID``),
then ``ai apply ID`` or ``ai reject ID``. ``--apply`` (``--yes``) applies it at once.
"""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.ai import credentials as creds
from latris.cli._errors import handle_cli_errors
from latris.cli._spec import command, invoke
from latris.operations.spec import OPERATIONS, load_group

app = typer.Typer(
    help="AI layer — canonical prompts, proposals to apply or reject, chains, the interaction log, keys, settings.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "ai"
console = Console()

prompts_app = typer.Typer(help="Canonical prompt library.", no_args_is_help=True)
interactions_app = typer.Typer(help="Project-local AI interaction log (bespoke memory).", no_args_is_help=True)
key_app = typer.Typer(help="Manage API keys (stored in OS keyring).", no_args_is_help=True)
config_app = typer.Typer(help="Project-level AI defaults.", no_args_is_help=True)
call_app = typer.Typer(help="Run an AI prompt against the current project.", no_args_is_help=True)
task_app = typer.Typer(
    help="Delegated AI tasks — answer Latris prompts with an external agent (no API key needed).",
    no_args_is_help=True,
)
chains_app = typer.Typer(help="Prompt chains: prompts run in order.", no_args_is_help=True)
chain_app = typer.Typer(help="A prompt chain in progress, one step at a time.", no_args_is_help=True)
app.add_typer(prompts_app, name="prompts")
app.add_typer(interactions_app, name="interactions")
app.add_typer(key_app, name="key")
app.add_typer(config_app, name="config")
app.add_typer(call_app, name="call")
app.add_typer(task_app, name="task")
app.add_typer(chains_app, name="chains")
app.add_typer(chain_app, name="chain")

_ADOPTION_STYLE = {"approved": "green", "rejected": "red", "pending": "yellow", "failed": "red", "dry-run": "yellow"}


# ---------- prompts ----------


def _prompts(r: Any) -> None:
    table = Table(show_header=True, header_style="bold")
    for col in ("Name", "Title", "Scope", "Intent", "Status"):
        table.add_column(col, style="cyan" if col == "Name" else None)
    for p in r.prompts:
        status = "[green]wired[/green]" if p.wired else "[yellow]spec only[/yellow]"
        table.add_row(p.name, escape(p.title), p.scope, p.intent, status)
    console.print(table)
    console.print(f"\n[dim]{r.count} prompts registered, {r.wired} wired.[/dim]")


def _prompt(p: Any) -> None:
    console.print(f"[bold]{p.name}[/bold] — {escape(p.title)}")
    console.print(f"[dim]{escape(p.description)}[/dim]\n")
    console.print("[bold]Inputs:[/bold]")
    for f in p.inputs:
        default = "" if f.required else f" (default: {f.default!r})"
        desc = f" — {f.description}" if f.description else ""
        console.print(f"  • [cyan]{f.name}[/cyan]: {escape(f.type)}{escape(default)}{escape(desc)}")
    console.print("\n[bold]Template:[/bold]")
    console.print(p.template, markup=False, highlight=False)
    console.print(f"\n[bold]Expected output:[/bold] [dim]{escape(p.output_hint)}[/dim]")


command(prompts_app, "ai.prompts.list", human=_prompts)
command(prompts_app, "ai.prompts.show", human=_prompt)


# ---------- a call, and what it proposes ----------


def _called(c: Any) -> None:
    """What a call (or an agent's answer) gave: the answer or proposal, then where it stands."""
    if c.adoption == "dry-run":
        console.print("[yellow]dry-run[/yellow] — no adapter call, no log write.")
        console.print(c.rendered or "(empty)", markup=False, highlight=False)
        return
    if c.rendered:
        console.print()
        console.print(c.rendered, markup=False, highlight=False)
        console.print()
    cost = f"${c.cost_usd:.4f}" if c.cost_usd else "—"
    style = _ADOPTION_STYLE.get(c.adoption, "white")
    console.print(f"[{style}]{c.adoption}[/{style}] · interaction [cyan]{c.interaction_id}[/cyan]"
                  f" · model [magenta]{escape(c.model)}[/magenta] · cost {cost}"
                  + (f" · tokens {c.token_usage}" if c.token_usage else ""))
    if c.applied_ids:
        console.print(f"[green]applied[/green]: {', '.join(c.applied_ids)}")
    if c.adoption == "pending":
        console.print(f"[dim]apply it: [bold]latris ai apply {c.interaction_id}[/bold] (--select N for a framing, "
                      f"--item N for some items) · or [bold]latris ai reject {c.interaction_id} --rationale "
                      f"…[/bold][/dim]")


def _skipped(r: Any) -> None:
    """What an applied proposal left out, and why: a line each."""
    for s in r.skipped:
        console.print(f"[yellow]skipped[/yellow]: {escape(s.statement)}: {escape(s.why)}", highlight=False)


def _applied(r: Any, sha: str | None) -> None:
    console.print(f"[green]applied[/green] interaction [cyan]{r.interaction_id}[/cyan]"
                  + (f": {', '.join(r.applied_ids)}" if r.applied_ids else " (nothing to write)")
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))
    _skipped(r)


def _rejected(r: Any) -> None:
    console.print(f"[red]rejected[/red] interaction [cyan]{r.interaction_id}[/cyan]")


command(call_app, "ai.call.run", human=_called)
command(app, "ai.apply", human=_applied)
command(app, "ai.reject", human=_rejected)


def _alias(prompt_name: str, inputs: dict[str, Any], model: str | None, dry_run: bool, apply: bool) -> None:
    """A shortcut for ``ai call run PROMPT``: the same operation, its inputs from friendlier arguments."""
    load_group("ai")
    given = {"prompt_name": prompt_name, "inputs": {k: v for k, v in inputs.items() if v is not None},
             "model": model, "dry_run": dry_run, "apply": apply}
    invoke(OPERATIONS["ai.call.run"], {k: v for k, v in given.items() if v is not None}, human=_called)


def _ids(text: str) -> list[str]:
    return [t.strip() for t in text.split(",") if t.strip()]


MODEL = typer.Option(None, "--model", "-m", help="The AI model to use (default: the project's).")
DRY_RUN = typer.Option(False, "--dry-run", help="Assemble the prompt and show it; no call, nothing recorded.")
APPLY = typer.Option(False, "--apply", "--yes", "-y", help="Apply a proposal at once (the first framing, every item).")
SCOPE_NODES = typer.Option("", "--scope-nodes", "-s", help="Comma-separated node IDs to focus on.")


@call_app.command("explain")
@handle_cli_errors
def call_explain(target: str = typer.Argument(..., help="Node or edge to explain (ID / prefix / label)."),
                 model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """ExplainThisElement — a prose explanation, recorded."""
    _alias("ExplainThisElement", {"target_id": target}, model, dry_run, apply)


@call_app.command("challenge")
@handle_cli_errors
def call_challenge(target: str = typer.Argument(..., help="Node or edge to challenge."),
                   attribute: str = typer.Option(None, "--attribute", "-a",
                                                 help="Specific attribute (e.g. 'polarity')."),
                   model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """ChallengeThisConnection — the AI drafts a challenge, to apply or reject."""
    _alias("ChallengeThisConnection", {"target_id": target, "target_attribute": attribute}, model, dry_run, apply)


@call_app.command("draft")
@handle_cli_errors
def call_draft(focus: str = typer.Argument(..., help="Phenomenon or question to draft a model around."),
               candidate_count: int = typer.Option(3, "--count", "-c", help="Number of framings (1-5)."),
               bibkeys: str = typer.Option("", "--bibkeys", "-b", help="Comma-separated bibkeys to ground in."),
               model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """DraftConceptualModel — candidate framings; pick one with `ai apply ID --select N`."""
    _alias("DraftConceptualModel", {"focus": focus, "candidate_count": candidate_count,
                                    "reference_bibkeys": _ids(bibkeys)}, model, dry_run, apply)


@call_app.command("attack")
@handle_cli_errors
def call_attack(scope_nodes: str = SCOPE_NODES,
                model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """AttackThisModel — the weakest assumption (an answer)."""
    _alias("AttackThisModel", {"scope_node_ids": _ids(scope_nodes)}, model, dry_run, apply)


@call_app.command("find-counter-pathway")
@handle_cli_errors
def call_find_counter_pathway(
    scope_nodes: str = SCOPE_NODES,
    model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY,
) -> None:
    """FindCounterPathway — the strongest missing counter-mechanism."""
    _alias("FindCounterPathway", {"scope_node_ids": _ids(scope_nodes)}, model, dry_run, apply)


@call_app.command("scope-check")
@handle_cli_errors
def call_scope_check(model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """ScopeCheck — does the model address the project foundation? (an answer)"""
    _alias("ScopeCheck", {}, model, dry_run, apply)


@call_app.command("find-connections")
@handle_cli_errors
def call_find_connections(focus_nodes: str = typer.Option("", "--focus-nodes", "-f", help="Comma-separated node IDs."),
                          model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """FindNewConnections — missing links; choose some with `ai apply ID --item N`."""
    _alias("FindNewConnections", {"focus_node_ids": _ids(focus_nodes)}, model, dry_run, apply)


@call_app.command("suggest-citations")
@handle_cli_errors
def call_suggest_citations(target: str = typer.Argument(..., help="Node or edge needing citation."),
                           attribute: str = typer.Argument(...,
                                                           help="Attribute needing citation (e.g. 'description')."),
                           model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """SuggestCitations — references and evidence links, to apply or reject."""
    _alias("SuggestCitations", {"target_id": target, "target_attribute": attribute}, model, dry_run, apply)


@call_app.command("peer-review")
@handle_cli_errors
def call_peer_review(reviewer_role: str = typer.Option("domain expert", "--role", "-r",
                                                       help="Persona the reviewer should adopt."),
                     model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """SyntheticPeerReview — a model-level structured review (an answer)."""
    _alias("SyntheticPeerReview", {"reviewer_role": reviewer_role}, model, dry_run, apply)


@call_app.command("research-gaps")
@handle_cli_errors
def call_research_gaps(model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """IdentifyResearchGaps — gaps that would strengthen the model (an answer)."""
    _alias("IdentifyResearchGaps", {}, model, dry_run, apply)


@call_app.command("steelman")
@handle_cli_errors
def call_steelman(target: str = typer.Argument(..., help="Node or edge to steelman against."),
                  model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """SteelmanOpposingView — the strongest counter-framing, added as a contested view."""
    _alias("SteelmanOpposingView", {"target_id": target}, model, dry_run, apply)


@call_app.command("project-view")
@handle_cli_errors
def call_project_view(view: str = typer.Argument(..., help="Target view: cld | dag."),
                      model: str = MODEL, dry_run: bool = DRY_RUN, apply: bool = APPLY) -> None:
    """ProjectToFormalView — view projection recommendations (an answer)."""
    _alias("ProjectToFormalView", {"view": view}, model, dry_run, apply)


# ---------- a task for an external agent ----------


def _task(package: Any) -> None:
    import json

    # typer.echo, not console.print: rich would wrap long JSON lines and read [...] as markup.
    typer.echo(json.dumps(package.model_dump(mode="json"), indent=2, ensure_ascii=False))


command(task_app, "ai.task.emit", human=_task)
command(task_app, "ai.task.apply", human=_called)


# ---------- prompt chains ----------


def _chains(r: Any) -> None:
    table = Table(show_header=True, header_style="bold")
    for col in ("Name", "Title", "Steps"):
        table.add_column(col, style="cyan" if col == "Name" else None)
    for c in r.chains:
        table.add_row(c.name, escape(c.title), " → ".join(c.steps))
    console.print(table)


def _chain(r: Any) -> None:
    console.print(f"chain [cyan]{r.session_id}[/cyan] · {r.chain_name} · {r.status}"
                  f" · step {min(r.step_index + 1, r.total_steps)} of {r.total_steps}")
    for i, s in enumerate(r.steps):
        style = _ADOPTION_STYLE.get(s.adoption, "white")
        console.print(f"  {i + 1}. {s.prompt_name} · [{style}]{s.adoption}[/{style}]"
                      f" · {s.interaction_id}" + (f" · applied {len(s.applied_ids)}" if s.applied_ids else ""))
    if r.call is not None:
        _called(r.call)
    if r.status == "active":
        console.print(f"[dim]next: [bold]latris ai chain advance {r.session_id}[/bold] (apply this step) · "
                      f"[bold]reject-step[/bold] · [bold]abort[/bold][/dim]")


command(chains_app, "ai.chains.list", human=_chains)
for _name in ("start", "show", "advance", "reject-step", "abort"):
    command(chain_app, f"ai.chain.{_name}", human=_chain)


# ---------- interactions ----------


def _interactions(r: Any) -> None:
    from latris.schema.ids import id_timestamp

    if not r.interactions:
        console.print("[dim](no interactions recorded yet)[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("ID", "When", "Prompt", "Model", "Adoption", "Summary"):
        table.add_column(col, style="cyan" if col == "ID" else None)
    for i in r.interactions:
        style = _ADOPTION_STYLE.get(i.adoption, "white")
        summary = i.response_summary
        summary = summary[:47] + "…" if len(summary) > 50 else summary
        table.add_row(i.id, id_timestamp(i.id).date().isoformat(), i.prompt_name, escape(i.model_id),
                      f"[{style}]{i.adoption}[/{style}]", escape(summary))
    console.print(table)


def _interaction(interaction: Any) -> None:
    from latris.schema.ids import id_timestamp

    r = interaction.model_dump(mode="json")
    console.print(f"[bold]id:[/bold] {r['id']}")
    console.print(f"[bold]timestamp:[/bold] {id_timestamp(r['id']).isoformat()}")
    for key in ("prompt_name", "model_id", "adoption", "rejection_reason", "surface", "latency_ms"):
        if r.get(key) is not None:
            console.print(f"[bold]{key}:[/bold] {escape(str(r[key]))}")
    for key in ("target_ids", "related_attributes", "proposal_ids"):
        if r.get(key):
            console.print(f"[bold]{key}:[/bold] {', '.join(r[key])}")
    if r.get("approved_by"):
        console.print(f"[bold]approved_by:[/bold] {escape(r['approved_by']['name'])}")
    console.print(f"[bold]summary:[/bold] {escape(r['response_summary'])}")
    for key in ("response_full", "built_proposal"):
        if r.get(key):
            console.print(f"[bold]{key}:[/bold]")
            console.print(r[key], markup=False, highlight=False)
    if r.get("prompt_inputs"):
        console.print(f"[bold]inputs:[/bold] {escape(str(r['prompt_inputs']))}")
    if r.get("token_usage"):
        console.print(f"[bold]token_usage:[/bold] {r['token_usage']}")
    if r.get("cost_usd") is not None:
        console.print(f"[bold]cost_usd:[/bold] ${r['cost_usd']:.6f}")
    if r["adoption"] == "pending":
        console.print(f"[dim]pending: [bold]latris ai apply {r['id']}[/bold] or "
                      f"[bold]latris ai reject {r['id']}[/bold][/dim]")


command(interactions_app, "ai.interactions.list", human=_interactions)
command(interactions_app, "ai.interactions.show", human=_interaction)


# ---------- key ----------


@key_app.command("set")
@handle_cli_errors
def key_set(
    provider: str = typer.Argument(
        ...,
        help=(
            "Provider name (anthropic | openai | gemini | groq | ...). "
            "See `latris ai key list` for known env-var mappings."
        ),
    ),
) -> None:
    """Store an API key for ``provider`` in the OS keyring.

    The value is prompted via stdin with input hidden — never read from argv,
    so it won't appear in shell history or process listings.
    """
    value = typer.prompt(f"API key for {provider}", hide_input=True, confirmation_prompt=False)
    value = value.strip()
    if not value:
        console.print("[red]refusing to store empty key[/red]")
        raise typer.Exit(code=2)
    creds.set_key(provider, value)
    env_var = creds.PROVIDER_ENV.get(provider.lower())
    hint = f" (picked up as {env_var} at call time)" if env_var else ""
    console.print(f"[green]stored[/green] key for [bold]{provider}[/bold]{hint}")


@key_app.command("list")
@handle_cli_errors
def key_list() -> None:
    """List providers with a configured key. Never prints key values."""
    providers = creds.list_providers()
    if not providers:
        console.print("[dim](no keys configured) — set one with `latris ai key set <provider>`.[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Provider", style="cyan")
    table.add_column("Source")
    table.add_column("Env var")
    for p in providers:
        source_style = "green" if p["source"] == "env" else "magenta"
        table.add_row(
            p["provider"],
            f"[{source_style}]{p['source']}[/{source_style}]",
            p.get("env_var") or "",
        )
    console.print(table)


@key_app.command("unset")
@handle_cli_errors
def key_unset(
    provider: str = typer.Argument(..., help="Provider to remove from the keyring."),
) -> None:
    removed = creds.unset_key(provider)
    if removed:
        console.print(f"[green]removed[/green] key for {provider}")
    else:
        console.print(f"[yellow]no keyring entry[/yellow] for {provider}")


# ---------- settings ----------


def _settings(r: Any) -> None:
    table = Table(show_header=True, header_style="bold")
    table.add_column("Key", style="cyan")
    table.add_column("Value")
    for key in ("default_model", "temperature", "max_tokens", "completeness_gate_blocking"):
        table.add_row(key, escape(str(getattr(r, key))))
    console.print(table)
    console.print("[dim]source: .graph-tooling/ai_config.yaml[/dim]" if r.stored
                  else "[dim](using built-in defaults — no ai_config.yaml yet)[/dim]")


command(config_app, "ai.config.show", human=_settings)
command(config_app, "ai.config.set", human=_settings)
