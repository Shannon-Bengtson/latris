"""Running an AI prompt against the project, and adopting or rejecting what it proposes (#155).

The one home of what used to live in the CLI's interactive confirm and the server's ``/api/ai`` routes:

- ``call`` runs a prompt. A read-only prompt's answer is approved as it is read. A proposal (a change to the
  model) stays **pending** unless ``apply`` is given, for a person to apply or reject by its interaction ID,
  from any surface.
- A bibliography search (a prompt whose mode is ``server_transformed``) gets a search plan from the model;
  Latris runs the search and records the references found on the interaction
  (``AIInteraction.built_proposal``), so applying it later applies what the person was shown.
- ``apply`` applies a pending proposal, with the person's choices: which framing (``selected_index``) and
  which items (``approved_indices``). ``reject`` records a rejection and its reason.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _searches(prompt_name: str) -> bool:
    """A prompt whose answer Latris turns into the real proposal (a bibliography search plan)."""
    from latris.ai import prompts

    return prompts.get(prompt_name).mode == "server_transformed"


@dataclass
class Called:
    """What a call gave: the interaction it recorded, and the proposal or answer as a person reads it."""

    prompt_name: str
    model: str
    interaction_id: str
    adoption: str  # approved | pending | rejected | dry-run
    applied_ids: list[str]
    cost_usd: float | None
    token_usage: dict[str, Any]
    rendered: str
    proposal: dict[str, Any] | None
    commit_sha: str | None = None
    choices: dict[str, Any] = field(default_factory=dict)
    skipped: list[dict[str, str]] = field(default_factory=list)  # what an applied proposal left out: {statement, why}


def approver(root: Path | None):  # noqa: ANN201 — HumanActor
    """The person a call or an adoption is recorded against: the project's git identity."""
    from latris.repo import git
    from latris.repo.project import require_project
    from latris.schema import HumanActor

    name, email = git.ensure_identity(require_project(root).root)
    return HumanActor(name=name, email=email)


def _head(root: Path | None) -> str | None:
    from latris.repo import git
    from latris.repo.project import require_project

    return git.head_sha(require_project(root).root)


def _saying_what_was_skipped(rendered: str, skipped: list[dict[str, str]]) -> str:
    """A proposal applied at once, as a person reads it, with what it left out and why at the end (`ai apply`
    answers with the same as a list)."""
    if not skipped:
        return rendered
    lines = [f"  - {s['statement']}: {s['why']}" for s in skipped]
    return "\n".join([rendered, "", "Skipped, not written:", *lines]).lstrip("\n")


def _choose_defaults(parsed: Any) -> None:
    """Applying without asking: the first framing, every item."""
    if hasattr(parsed, "selected_index") and hasattr(parsed, "framings"):
        parsed.selected_index = 0
    if hasattr(parsed, "approved_indices") and hasattr(parsed, "proposals"):
        parsed.approved_indices = list(range(len(parsed.proposals)))


def call(
    prompt_name: str,
    inputs: dict[str, Any],
    *,
    model: str | None = None,
    apply: bool = False,
    dry_run: bool = False,
    surface: str | None = None,
    root: Path | None = None,
) -> Called:
    """Run ``prompt_name`` with ``inputs``. See the module docstring for what is applied when."""
    from latris.ai import call as call_module
    from latris.ai.render import render

    def confirm(_rendered: str, parsed: object) -> bool:
        _choose_defaults(parsed)
        return True

    before = _head(root)
    bibliography = _searches(prompt_name)
    outcome = call_module.run_call(
        prompt_name=prompt_name, inputs=inputs, model_override=model, approver=approver(root), confirm=confirm,
        render=lambda parsed: render(prompt_name, parsed), dry_run=dry_run,
        preview_only=bibliography or not apply, root=root, surface=surface,  # type: ignore[arg-type]
    )
    if dry_run:
        return Called(prompt_name=prompt_name, model=outcome.model, interaction_id=outcome.interaction_id,
                      adoption="dry-run", applied_ids=[], cost_usd=None, token_usage={},
                      rendered=outcome.applied_ids[0] if outcome.applied_ids else "", proposal=None)
    proposal, rendered = outcome.proposal_json, _saying_what_was_skipped(outcome.rendered, outcome.skipped)
    if bibliography:
        proposal, rendered = _search(outcome.proposal_json or {"queries": []}, outcome.interaction_id, root)
    elif proposal and prompt_name == "SuggestCitations":
        from latris.operations import ai_bibliography

        proposal = ai_bibliography.validate_proposal_urls(proposal)
    out = Called(prompt_name=prompt_name, model=outcome.model, interaction_id=outcome.interaction_id,
                 adoption=outcome.adoption, applied_ids=outcome.applied_ids, cost_usd=outcome.cost_usd,
                 token_usage=outcome.token_usage, rendered=rendered, proposal=proposal, skipped=outcome.skipped)
    if bibliography and apply:
        out.applied_ids, _ = apply_pending(outcome.interaction_id, root=root)
        out.adoption = "approved"
    after = _head(root)
    out.commit_sha = after if after != before else None
    return out


def _search(plan: dict[str, Any], interaction_id: str, root: Path | None) -> tuple[dict[str, Any], str]:
    """Run a bibliography search plan; record the references found on the interaction."""
    from latris.ai.interactions import set_built_proposal
    from latris.operations import ai_bibliography
    from latris.repo.project import require_project

    terms = ai_bibliography.extract_scoring_terms(require_project(root).root)
    found = ai_bibliography.search_bibliography(plan, terms)
    set_built_proposal(interaction_id, json.dumps(found), root=root)
    refs = found.get("new_references", [])
    lines = [f"Found {len(refs)} papers from Semantic Scholar:"]
    for r in refs:
        lines.append(f"  [{r['bibkey']}] {r['title']}")
        if r.get("authors"):
            lines.append(f"    {', '.join(r['authors'][:3])}" + (" et al." if len(r["authors"]) > 3 else ""))
        if r.get("url"):
            lines.append(f"    {r['url']}")
    return found, "\n".join(lines)


def apply_reporting(
    interaction_id: str,
    *,
    selected_index: int | None = None,
    approved_indices: list[int] | None = None,
    root: Path | None = None,
) -> tuple[list[str], list[dict[str, str]], str]:
    """Apply a pending proposal with the person's choices. Returns (the IDs it wrote, what it left out and why
    as ``{statement, why}``, the adoption's commit).

    Refused (``ValueError``) when the interaction isn't pending, or its prompt only answers (nothing to apply).
    """
    from latris.ai import prompts
    from latris.ai.call import READ_ONLY_PROMPTS
    from latris.ai.interactions import apply_proposal, get_interaction, set_adoption, skipped
    from latris.repo.project import require_project

    paths = require_project(root)
    record = get_interaction(interaction_id, root=paths.root)
    if record.adoption != "pending":
        raise ValueError(f"interaction {record.id} is already {record.adoption}; only a pending proposal applies")
    name = record.prompt_name
    spec = prompts.PROMPT_LIBRARY.get(name)
    if spec is None or spec.response_model is None:
        raise ValueError(f"no response model for {name}")
    if name in READ_ONLY_PROMPTS:
        raise ValueError(f"{name} only answers; there is nothing to apply")
    if _searches(name):
        from latris.ai.proposals import ExpandBibliographyProposal

        if record.built_proposal is None:
            raise ValueError("this search has no references recorded; run it again")
        proposal: Any = ExpandBibliographyProposal.model_validate_json(record.built_proposal)
    else:
        try:
            proposal = spec.response_model.model_validate_json(record.built_proposal or record.response_full or "")
        except Exception as exc:  # noqa: BLE001 — a log line that no longer parses is the caller's 422
            raise ValueError(f"the recorded proposal no longer reads as {name}: {exc}") from exc
    _choose_defaults(proposal)
    _choose(proposal, selected_index, approved_indices)
    applied = apply_proposal(proposal, paths, interaction_id=record.id, model_id=record.model_id)
    _, sha = set_adoption(record.id, adoption="approved", approved_by=approver(paths.root), root=paths.root)
    _completed(record, paths, "approved")
    return applied, skipped(proposal), sha


def apply_pending(
    interaction_id: str,
    *,
    selected_index: int | None = None,
    approved_indices: list[int] | None = None,
    root: Path | None = None,
) -> tuple[list[str], str]:
    """``apply_reporting`` for a caller that reads only what was written: (the IDs, the adoption's commit)."""
    applied, _, sha = apply_reporting(interaction_id, selected_index=selected_index,
                                      approved_indices=approved_indices, root=root)
    return applied, sha


def _completed(record: Any, paths: Any, adoption: str, rationale: str | None = None) -> None:
    """The ``ai.call.completed`` telemetry event, now a person has decided (docs/engineering/TELEMETRY.md)."""
    from latris.ai.call import _emit_completed

    _emit_completed(record, paths=paths, adoption=adoption, rejection_reason=rationale)


def _choose(proposal: Any, selected_index: int | None, approved_indices: list[int] | None) -> None:
    """The person's choices, onto the proposal: a framing, and which items to keep."""
    if selected_index is not None and hasattr(proposal, "selected_index"):
        proposal.selected_index = selected_index
    if approved_indices is None:
        return
    keep = set(approved_indices)
    if hasattr(proposal, "approved_indices"):
        proposal.approved_indices = approved_indices
    if hasattr(proposal, "new_references") and hasattr(proposal, "evidence_links"):
        # A citations proposal numbers its references first, then its evidence links.
        n = len(proposal.new_references)
        proposal.new_references = [r for i, r in enumerate(proposal.new_references) if i in keep]
        proposal.evidence_links = [e for i, e in enumerate(proposal.evidence_links) if i + n in keep or i in keep]
    elif hasattr(proposal, "new_references"):
        proposal.new_references = [r for i, r in enumerate(proposal.new_references) if i in keep]


def reject(interaction_id: str, *, rationale: str | None = None, root: Path | None = None) -> tuple[str, str]:
    """Reject a pending proposal, with the person's reason. Returns (the interaction ID, the commit)."""
    from latris.ai.interactions import get_interaction, set_adoption
    from latris.repo.project import require_project

    record = get_interaction(interaction_id, root=root)
    if record.adoption != "pending":
        raise ValueError(f"interaction {record.id} is already {record.adoption}; only a pending proposal is rejected")
    _, sha = set_adoption(record.id, adoption="rejected", approved_by=approver(root), rejection_reason=rationale,
                          root=root)
    _completed(record, require_project(root), "rejected", rationale)
    return record.id, sha


def emit_task(prompt_name: str, inputs: dict[str, Any], *, root: Path | None = None) -> dict[str, Any]:
    """A self-contained task package for an external agent to answer (no AI call, nothing written)."""
    from latris.ai import delegated

    return delegated.build_task_package(prompt_name, inputs, root=root)


def finish_task(
    task: str | Path | dict[str, Any],
    response: str | Path | dict[str, Any],
    *,
    actor: str | None = None,
    apply: bool = False,
    root: Path | None = None,
) -> Called:
    """An external agent's answer to a task package, through the same pipeline as a call: an answer is
    recorded as read, a proposal as pending unless ``apply``."""
    from latris.ai import delegated
    from latris.ai.render import render

    spec, _ = delegated.load_task(task, root=root)

    def confirm(_rendered: str, parsed: object) -> bool:
        _choose_defaults(parsed)
        return True

    before = _head(root)
    outcome = delegated.finalize_delegated(
        task=task, response=response, actor=actor, approver=approver(root), confirm=confirm,
        render=lambda parsed: render(spec.name, parsed), root=root, preview_only=not apply,
    )
    after = _head(root)
    return Called(prompt_name=spec.name, model=outcome.model, interaction_id=outcome.interaction_id,
                  adoption=outcome.adoption, applied_ids=outcome.applied_ids, cost_usd=outcome.cost_usd,
                  token_usage=outcome.token_usage,
                  rendered=_saying_what_was_skipped(outcome.rendered, outcome.skipped), proposal=outcome.proposal_json,
                  commit_sha=after if after != before else None, skipped=outcome.skipped)
