"""End-to-end AI call orchestrator.

Flow:
1. Resolve project, config, model.
2. Build context via ``context.build_context``.
3. Stage API keys from keyring into env for the duration of the call.
4. Call the adapter (mock or litellm).
5. Render the proposal for the human (for read-only results, show + log, done).
6. Prompt ``[y/N]``.
7. Yes → ``proposal.apply(paths)`` + record_interaction(adoption=approved).
   No → record_interaction(adoption=rejected). No substrate mutation.

The orchestrator never commits directly — it always delegates to
``proposals.*.apply()`` which goes through ``operations/*`` which goes
through ``auto_commit``. One code path for mutation, many callers.

The interaction's adoption state is named ``adoption`` (not ``approval``)
so the word "approved" stays reserved for the unified Maturity ladder
on modelling artifacts; see docs/engineering/SCHEMA_NOTES.md → "The ladder".
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel

from latris.ai import config as ai_config
from latris.ai import credentials as creds
from latris.ai import interactions as inter_ops
from latris.ai import prompts as prompt_lib
from latris.ai.adapters import get_adapter
from latris.ai.adapters.base import ChatResult, LLMCallError
from latris.ai.context import ContextPack, build_context
from latris.operations import write_lock
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.schema.events import Surface
from latris.schema.ids import new_id
from latris.telemetry import emit as telemetry_emit

logger = logging.getLogger(__name__)


@dataclass
class CallOutcome:
    """What the orchestrator returns so the CLI can print a clean summary."""

    prompt_name: str
    model: str
    interaction_id: str
    # Whether the human adopted the AI proposal: "approved" | "rejected"
    # | "pending". Distinct from artifact maturity (see
    # docs/engineering/SCHEMA_NOTES.md → "The ladder").
    adoption: str
    applied_ids: list[str]  # empty for rejected, read-only, or pending results
    cost_usd: float | None
    token_usage: dict[str, Any]
    rendered: str = ""  # human-readable rendering of the response (prose for
    # read-only prompts; proposal preview otherwise)
    proposal_json: dict[str, Any] | None = None  # serialised proposal for preview mode


# Map prompt_name → expected response pydantic class. The source of truth is
# now ``PromptSpec.response_model`` (see prompts/); this is a derived alias
# kept for backwards compatibility with importers (server/routes/ai.py,
# cli/ai_cmd.py). Do not hand-edit — add the response model on the spec.
RESPONSE_MODELS: dict[str, type[BaseModel]] = {
    name: spec.response_model
    for name, spec in prompt_lib.PROMPT_LIBRARY.items()
    if spec.response_model is not None
}


# Each prompt's behaviour is its spec's ``mode`` (see ``prompts._MODES``);
# these name sets are derived views kept for importers.
_SERVER_TRANSFORMED_PROMPTS = {n for n, s in prompt_lib.PROMPT_LIBRARY.items() if s.mode == "server_transformed"}
HYBRID_PROMPTS = {n for n, s in prompt_lib.PROMPT_LIBRARY.items() if s.mode == "hybrid"}
READ_ONLY_PROMPTS = {n for n, s in prompt_lib.PROMPT_LIBRARY.items() if s.mode == "read_only"}


def _surface_from_env() -> Surface:
    """Resolve the driving surface from LATRIS_SURFACE, defaulting to cli."""
    raw = os.environ.get("LATRIS_SURFACE")
    if raw in ("cli", "gui", "mcp", "server", "broker", "ci"):
        return cast(Surface, raw)
    return "cli"


def _emit_completed(
    record: Any,  # AIInteraction — avoid schema import cycles
    *,
    paths: ProjectPaths,
    adoption: str,
    rejection_reason: str | None = None,
) -> None:
    """Mirror a terminal interaction as an ``ai.call.completed`` telemetry event.

    The AIInteraction record stays the audit source of truth; the event is
    the analytics-ready mirror (docs/engineering/TELEMETRY.md). Emission is
    best-effort and never raises.
    """
    telemetry_emit(
        "ai.call.completed",
        {
            "interaction_id": record.id,
            "prompt_name": record.prompt_name,
            "model_id": record.model_id,
            "adoption": adoption,
            "latency_ms": record.latency_ms,
            "token_usage": record.token_usage,
            "cost_usd": record.cost_usd,
            "rejection_reason": rejection_reason,
            "error_class": record.error_class,
        },
        surface=cast(Surface, record.surface or "cli"),
        session_id=record.session_id,
        root=paths.root,
    )


def _provider_for(model: str) -> str:
    """Guess the credential provider from a model name.

    litellm supports `provider/model` prefixes; if absent, infer from common
    substrings. Callers can override via ``LATRIS_AI_PROVIDER`` env.
    """
    import os

    override = os.environ.get("LATRIS_AI_PROVIDER")
    if override:
        return override.lower()
    if "/" in model:
        return model.split("/", 1)[0].lower()
    lowered = model.lower()
    if "claude" in lowered or "anthropic" in lowered:
        return "anthropic"
    if "gpt" in lowered or "o1" in lowered or "openai" in lowered:
        return "openai"
    if "gemini" in lowered:
        return "gemini"
    if "groq" in lowered or "llama" in lowered:
        return "groq"
    if "mistral" in lowered:
        return "mistral"
    if "deepseek" in lowered:
        return "deepseek"
    return "anthropic"  # last-resort default matches our default_model


def run_call(
    *,
    prompt_name: str,
    inputs: dict[str, Any],
    model_override: str | None = None,
    approver: Any,  # HumanActor — avoid schema import cycles
    confirm: Callable[..., bool],  # def confirm(proposal_rendered: str, parsed: BaseModel) -> bool
    render: Callable[..., str],  # def render(parsed: BaseModel) -> str
    dry_run: bool = False,
    preview_only: bool = False,
    root: Path | None = None,
    surface: Surface | None = None,
    session_id: str | None = None,
    reject_reason: Callable[[], str | None] | None = None,
) -> CallOutcome:
    """Run a single AI call end-to-end.

    ``surface`` names where the call is driven from (cli / gui / mcp /
    server); defaults to the LATRIS_SURFACE env var, then "cli".
    ``reject_reason`` is an optional callable invoked on the reject path to
    capture the human's reason (CLI prompts; tests and the server pass None).
    Both feed the interaction record and the ai.call.completed telemetry
    event (docs/engineering/TELEMETRY.md).

    ``confirm`` is injected so the CLI can prompt interactively while tests
    pass a lambda that returns True/False directly.

    ``root`` pins the project directory explicitly. Pass it from any
    threaded context (the server) so the call does not depend on process
    cwd; CLI callers may omit it and rely on cwd discovery.
    """
    if prompt_name not in prompt_lib.PROMPT_LIBRARY:
        known = ", ".join(sorted(prompt_lib.PROMPT_LIBRARY.keys()))
        raise ValueError(f"unknown prompt {prompt_name!r}. Known: {known}")
    if prompt_name not in RESPONSE_MODELS:
        raise NotImplementedError(
            f"prompt {prompt_name!r} has a spec but no response model wired; "
            "only the M10 initial-cut prompts are runnable so far."
        )

    spec = prompt_lib.PROMPT_LIBRARY[prompt_name]
    # Check the inputs against the prompt's input schema before anything else,
    # so a bad value is refused (ValueError: 422 / exit 2), never sent to a
    # model. Keys starting "_" are internal routing hints for context
    # builders (e.g. ``_prompt_name``), not prompt inputs.
    spec.inputs.model_validate({k: v for k, v in inputs.items() if not k.startswith("_")})
    paths = require_project(root)
    cfg = ai_config.load(paths)
    model = ai_config.resolve_model(paths, override=model_override)
    provider = _provider_for(model)
    response_cls = spec.response_model or RESPONSE_MODELS[prompt_name]
    # Per-operation temperature beats the project/config default (extraction ops
    # run cool for consistent granularity); falls back to the config default.
    # Provider-mandated params (e.g. Moonshot temperature=1) override both
    # so those models never 400 at call time.
    temperature = spec.temperature if spec.temperature is not None else cfg.temperature
    temperature = ai_config.resolve_temperature(model, temperature)
    context: ContextPack = build_context(prompt_name, inputs, paths)

    if dry_run:
        # Assemble + return without calling the adapter or writing anything.
        import json

        # Stuff the assembled prompt into a fake CallOutcome so callers can
        # print it for inspection.
        payload = json.dumps(
            {
                "system": context.system,
                "user": context.user,
                "response_model": response_cls.__name__,
                "model": model,
                "provider": provider,
            },
            indent=2,
        )
        return CallOutcome(
            prompt_name=prompt_name,
            model=model,
            interaction_id="(dry-run)",
            adoption="dry-run",
            applied_ids=[payload],
            cost_usd=None,
            token_usage={},
        )

    resolved_surface = surface or _surface_from_env()

    adapter = get_adapter()
    t0 = time.monotonic()
    try:
        with creds.key_in_env([provider]), write_lock.released():
            # Real adapter will actually need the key; mock ignores.
            result: ChatResult = adapter.chat(
                model=model,
                system=context.system,
                user=context.user,
                response_model=response_cls,
                temperature=temperature,
                max_tokens=cfg.max_tokens,
            )
        latency_ms = int((time.monotonic() - t0) * 1000)
    except LLMCallError as exc:
        latency_ms = int((time.monotonic() - t0) * 1000)
        # Record the failure so it survives in the audit trail rather than
        # vanishing with the exception. Re-raise so CLI error handling
        # surfaces the message exactly as before.
        raw_response = getattr(exc, "raw_response", None)
        try:  # noqa: SIM105
            record, _ = inter_ops.record_interaction(
                prompt_name=prompt_name,
                prompt_inputs=inputs,
                model_id=model,
                response_summary=f"FAILED: {type(exc).__name__}",
                response_full=None,
                target_ids=context.target_ids,
                related_attributes=context.related_attributes,
                adoption="failed",
                error_class=type(exc).__name__,
                error_message=str(exc),
                raw_response_excerpt=raw_response,
                surface=resolved_surface,
                session_id=session_id,
                latency_ms=latency_ms,
                root=paths.root,
            )
            _emit_completed(record, paths=paths, adoption="failed")
        except Exception:  # noqa: BLE001 — recording is best-effort; the original error must surface
            # If recording the failure itself fails we still want the
            # original error to surface — don't mask the real problem
            # with a logging hiccup.
            logger.warning("couldn't record the failed AI call %s", prompt_name, exc_info=True)
        raise

    parsed = result.parsed
    return _finalize_call(
        prompt_name=prompt_name,
        inputs=inputs,
        context=context,
        parsed=parsed,
        raw=result.raw,
        model_id=result.model_id,
        token_usage=result.token_usage,
        cost_usd=result.cost_usd,
        approver=approver,
        confirm=confirm,
        render=render,
        preview_only=preview_only,
        paths=paths,
        surface=resolved_surface,
        session_id=session_id,
        latency_ms=latency_ms,
        reject_reason=reject_reason,
    )


def _finalize_call(
    *,
    prompt_name: str,
    inputs: dict[str, Any],
    context: ContextPack,
    parsed: BaseModel,
    raw: str | None,
    model_id: str,
    token_usage: dict[str, Any],
    cost_usd: float | None,
    approver: Any,  # HumanActor — avoid schema import cycles
    confirm: Callable[..., bool],  # def confirm(proposal_rendered: str, parsed: BaseModel) -> bool
    render: Callable[..., str],  # def render(parsed: BaseModel) -> str
    preview_only: bool,
    paths: ProjectPaths,
    surface: Surface | None = None,
    session_id: str | None = None,
    latency_ms: int | None = None,
    reject_reason: Callable[[], str | None] | None = None,
) -> CallOutcome:
    """Shared post-parse pipeline: render → preview/read-only/mutating branch
    → record_interaction → set_adoption.

    Called by ``run_call`` for adapter responses and by
    ``delegated.finalize_delegated`` for external-agent responses. It never
    touches the adapter, credentials, or model config — the caller owns that
    phase and passes the parse outcome plus attribution fields.
    """
    rendered = render(parsed)

    # Preview mode: for mutation prompts, log as pending and return proposal
    # without applying. Read-only prompts are unaffected (nothing to approve).
    if (
        preview_only
        and prompt_name not in READ_ONLY_PROMPTS
        and (hasattr(parsed, "apply") or prompt_name in _SERVER_TRANSFORMED_PROMPTS)
    ):
        proposal_json = parsed.model_dump(mode="json")
        record, _ = inter_ops.record_interaction(
            prompt_name=prompt_name,
            prompt_inputs=inputs,
            model_id=model_id,
            response_summary=_summarise(parsed, rendered),
            response_full=parsed.model_dump_json(),
            target_ids=context.target_ids,
            related_attributes=context.related_attributes,
            token_usage=token_usage,
            cost_usd=cost_usd,
            surface=surface or _surface_from_env(),
            session_id=session_id,
            latency_ms=latency_ms,
            root=paths.root,
        )
        # Leave adoption as "pending" — no set_adoption call.
        _emit_completed(record, paths=paths, adoption="pending")
        return CallOutcome(
            prompt_name=prompt_name,
            model=model_id,
            interaction_id=record.id,
            adoption="pending",
            applied_ids=[],
            cost_usd=cost_usd,
            token_usage=token_usage,
            rendered=rendered,
            proposal_json=proposal_json,
        )

    # Branch: read-only prompt or mutating proposal
    if prompt_name in READ_ONLY_PROMPTS or not hasattr(parsed, "apply"):
        # Just log and return — no approval gate because there's nothing to approve.
        record, _ = inter_ops.record_interaction(
            prompt_name=prompt_name,
            prompt_inputs=inputs,
            model_id=model_id,
            response_summary=_summarise(parsed, rendered),
            response_full=raw or rendered,
            target_ids=context.target_ids,
            related_attributes=context.related_attributes,
            token_usage=token_usage,
            cost_usd=cost_usd,
            surface=surface or _surface_from_env(),
            session_id=session_id,
            latency_ms=latency_ms,
            root=paths.root,
        )
        # Read-only results land as "approved" (the content of the log entry
        # IS the deliverable — no proposal was pending).
        inter_ops.set_adoption(
            record.id,
            adoption="approved",
            approved_by=approver,
            root=paths.root,
        )
        _emit_completed(record, paths=paths, adoption="approved")
        return CallOutcome(
            prompt_name=prompt_name,
            model=model_id,
            interaction_id=record.id,
            adoption="approved",
            applied_ids=[],
            cost_usd=cost_usd,
            token_usage=token_usage,
            rendered=rendered,
            proposal_json=parsed.model_dump(mode="json"),
        )

    # Mutating proposal — confirm, then apply or reject.
    ok = confirm(rendered, parsed)
    if ok:
        # The call's ID is allotted before its record is written, so what the proposal creates can
        # point at it.
        call_id = new_id("interaction")
        try:
            applied_ids = inter_ops.apply_proposal(parsed, paths, interaction_id=call_id, model_id=model_id)
        except ValueError as exc:
            # Safety rail fired (e.g. citation fabrication). Log as rejected
            # and surface the error upward.
            record, _ = inter_ops.record_interaction(
                prompt_name=prompt_name,
                prompt_inputs=inputs,
                model_id=model_id,
                response_summary=f"refused by safety rail: {exc}",
                response_full=raw or rendered,
                target_ids=context.target_ids,
                related_attributes=context.related_attributes,
                surface=surface or _surface_from_env(),
                session_id=session_id,
                latency_ms=latency_ms,
                root=paths.root,
            )
            inter_ops.set_adoption(
                record.id,
                adoption="rejected",
                approved_by=approver,
                root=paths.root,
            )
            _emit_completed(record, paths=paths, adoption="rejected")
            raise
        record, _ = inter_ops.record_interaction(
            prompt_name=prompt_name,
            prompt_inputs=inputs,
            model_id=model_id,
            response_summary=_summarise(parsed, rendered),
            response_full=raw or rendered,
            target_ids=context.target_ids,
            related_attributes=context.related_attributes,
            proposal_ids=applied_ids,
            token_usage=token_usage,
            cost_usd=cost_usd,
            surface=surface or _surface_from_env(),
            session_id=session_id,
            latency_ms=latency_ms,
            interaction_id=call_id,
            root=paths.root,
        )
        inter_ops.set_adoption(
            record.id,
            adoption="approved",
            approved_by=approver,
            root=paths.root,
        )
        _emit_completed(record, paths=paths, adoption="approved")
        return CallOutcome(
            prompt_name=prompt_name,
            model=model_id,
            interaction_id=record.id,
            adoption="approved",
            applied_ids=applied_ids,
            cost_usd=cost_usd,
            token_usage=token_usage,
            rendered=rendered,
        )

    # Rejected by user — log only, no mutation. The reason is the useful
    # part (rejections are signal): capture it when a reject_reason callable
    # is wired (CLI prompts; tests and the server pass None).
    reason = reject_reason() if reject_reason is not None else None
    record, _ = inter_ops.record_interaction(
        prompt_name=prompt_name,
        prompt_inputs=inputs,
        model_id=model_id,
        response_summary=_summarise(parsed, rendered),
        response_full=raw or rendered,
        target_ids=context.target_ids,
        related_attributes=context.related_attributes,
        surface=surface or _surface_from_env(),
        session_id=session_id,
        latency_ms=latency_ms,
        root=paths.root,
    )
    inter_ops.set_adoption(
        record.id,
        adoption="rejected",
        approved_by=approver,
        rejection_reason=reason,
        root=paths.root,
    )
    _emit_completed(record, paths=paths, adoption="rejected", rejection_reason=reason)
    return CallOutcome(
        prompt_name=prompt_name,
        model=model_id,
        interaction_id=record.id,
        adoption="rejected",
        applied_ids=[],
        cost_usd=cost_usd,
        token_usage=token_usage,
        rendered=rendered,
    )


def _summarise(parsed: BaseModel, rendered: str) -> str:
    """One-line summary for the interaction log."""
    if hasattr(parsed, "explanation"):
        text = getattr(parsed, "explanation", "")
        return (text[:117] + "…") if len(text) > 120 else text
    if hasattr(parsed, "argument"):
        text = getattr(parsed, "argument", "")
        return (text[:117] + "…") if len(text) > 120 else text
    # For CitationsProposal and anything else, fall back to a rendered preview.
    first_line = rendered.splitlines()[0] if rendered else parsed.__class__.__name__
    return (first_line[:117] + "…") if len(first_line) > 120 else first_line
