"""AI interaction log — write, read, filter.

Every AI call that happens (in a future milestone) gets a record here.
For now the recorder is callable by tests and any future call layer;
no CLI command synthesises a fake interaction.

The log doubles as bespoke project memory: a future retrieval layer will
query by target_id/related_attribute/adoption to assemble context for the
next call. The field is named ``adoption`` (not ``approval``) so the
word "approved" stays reserved for the unified Maturity ladder; see
docs/engineering/SCHEMA_NOTES.md → "The ladder".
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from latris.operations.commit import auto_commit
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_jsonl_append
from latris.schema import AIInteraction, HumanActor, new_id
from latris.schema.ai import Adoption
from latris.schema.common import now_utc

_RAW_RESPONSE_EXCERPT_LIMIT = 4096


def record_interaction(
    *,
    prompt_name: str,
    prompt_inputs: dict,
    model_id: str,
    response_summary: str,
    response_full: str | None = None,
    target_ids: list[str] | None = None,
    related_attributes: list[str] | None = None,
    proposal_ids: list[str] | None = None,
    token_usage: dict | None = None,
    cost_usd: float | None = None,
    adoption: Adoption = "pending",
    error_class: str | None = None,
    error_message: str | None = None,
    raw_response_excerpt: str | None = None,
    surface: str | None = None,
    session_id: str | None = None,
    latency_ms: int | None = None,
    interaction_id: str | None = None,
    commit: bool = True,
    root: Path | None = None,
) -> tuple[AIInteraction, str | None]:
    """Append a new interaction to ``ai/interactions.jsonl``.

    ``interaction_id``: the ID the record takes, when it was allotted before the record was written so
    that what the call's proposal created could point at it (``apply_proposal``).

    Returns the record and the commit SHA (or ``None`` if ``commit=False``).

    Pass ``adoption="failed"`` with the error fields populated to record an
    adapter-level failure (e.g. structured-output parse error). The
    raw-response excerpt is truncated to 4 KB so the JSONL stays manageable.

    ``surface`` / ``session_id`` / ``latency_ms`` are the telemetry fields
    (docs/engineering/TELEMETRY.md): where the call was driven from and how
    long the adapter took. ``at`` is stamped here, at write time.
    """
    paths = require_project(root)
    record = AIInteraction(
        id=interaction_id or new_id("interaction"),
        prompt_name=prompt_name,
        prompt_inputs=prompt_inputs,
        model_id=model_id,
        target_ids=list(target_ids or []),
        related_attributes=list(related_attributes or []),
        response_summary=response_summary,
        response_full=response_full,
        proposal_ids=list(proposal_ids or []),
        token_usage=dict(token_usage or {}),
        cost_usd=cost_usd,
        adoption=adoption,
        error_class=error_class,
        error_message=error_message,
        raw_response_excerpt=(
            raw_response_excerpt[:_RAW_RESPONSE_EXCERPT_LIMIT]
            if raw_response_excerpt is not None
            else None
        ),
        at=now_utc(),
        surface=surface,
        session_id=session_id,
        latency_ms=latency_ms,
    )
    dump_jsonl_append(record, paths.interactions_jsonl)

    sha: str | None = None
    if commit:
        sha = auto_commit(
            paths.root,
            subject=f"AI interaction: {prompt_name} ({record.adoption})",
            body=f"id: {record.id}\nmodel: {model_id}",
            provenance="ai-proposed",
            paths=[paths.interactions_jsonl],
        )
    return record, sha


def apply_proposal(proposal, paths, *, interaction_id: str, model_id: str) -> list[str]:  # noqa: ANN001
    """Apply an AI call's proposal. Everything it creates is recorded as that call's: ``origin:
    ai-proposed``, ``source_id`` the call's ID, and on an entry ``agent`` the model, whoever's session
    applies it. The one way a proposal is applied (``tests/ai/test_applied_provenance.py``)."""
    from latris.schema.common import produced_by

    with produced_by(interaction_id, origin="ai-proposed", agent=model_id):
        return proposal.apply(paths)


def skipped(proposal) -> list[dict[str, str]]:  # noqa: ANN001
    """What the proposal just applied left out and why, each ``{statement, why}``: a proposal that writes its
    items one by one, and skips one Latris refuses, says so here (``TestsProposal``). None for the others."""
    return list(getattr(proposal, "skipped", None) or [])


def set_built_proposal(query: str, proposal_json: str, *, root: Path | None = None) -> str:
    """Record the proposal Latris built from an interaction's response (``AIInteraction.built_proposal``), so
    applying it later, from any surface, applies what the person was shown. Returns the commit."""
    from ..repo.yaml_io import rewrite_jsonl

    paths = require_project(root)
    target = get_interaction(query, root=paths.root)
    records = list(iter_interactions(root=paths.root))
    for r in records:
        if r.id == target.id:
            r.built_proposal = proposal_json
    rewrite_jsonl(records, paths.interactions_jsonl)
    return auto_commit(paths.root, subject=f"AI interaction {target.id[:20]}…: proposal built",
                       body=f"prompt: {target.prompt_name}", provenance="human-authored",
                       paths=[paths.interactions_jsonl])


def iter_interactions(root: Path | None = None) -> Iterable[AIInteraction]:
    """Iterate validated AIInteraction records."""
    paths = require_project(root)
    if not paths.interactions_jsonl.exists():
        return
    with open(paths.interactions_jsonl, encoding="utf-8") as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            yield AIInteraction.model_validate(json.loads(raw))


def list_interactions(
    *,
    target_id: str | None = None,
    prompt_name: str | None = None,
    adoption: Adoption | None = None,
    limit: int | None = None,
    root: Path | None = None,
) -> list[AIInteraction]:
    """Read the log with optional filters, newest first."""
    records = list(iter_interactions(root=root))
    if target_id is not None:
        records = [r for r in records if target_id in r.target_ids]
    if prompt_name is not None:
        records = [r for r in records if r.prompt_name == prompt_name]
    if adoption is not None:
        records = [r for r in records if r.adoption == adoption]
    records.reverse()  # newest first
    if limit is not None:
        records = records[:limit]
    return records


def get_interaction(
    query: str,
    *,
    root: Path | None = None,
) -> AIInteraction:
    """Return the interaction whose id is ``query`` or whose id starts with it."""
    records = list(iter_interactions(root=root))
    exact = [r for r in records if r.id == query]
    if len(exact) == 1:
        return exact[0]
    prefix = [r for r in records if r.id.startswith(query)]
    if len(prefix) == 1:
        return prefix[0]
    if len(prefix) > 1:
        ids = ", ".join(r.id for r in prefix)
        raise ValueError(f"interaction prefix {query!r} is ambiguous (matches: {ids})")
    from latris.operations.errors import NotFoundError

    raise NotFoundError(f"no interaction matches {query!r}")


def set_adoption(
    query: str,
    *,
    adoption: Literal["approved", "rejected"],
    approved_by: HumanActor,
    rejection_reason: str | None = None,
    root: Path | None = None,
) -> tuple[AIInteraction, str]:
    """Update an interaction's adoption state. Rewrites the whole JSONL atomically.

    "approved" / "rejected" here mean "the human adopted the AI proposal"
    or "the human rejected it" — distinct from artifact maturity. See
    docs/engineering/SCHEMA_NOTES.md → "The ladder".

    ``rejection_reason`` is the optional human note captured on the reject
    path (docs/engineering/TELEMETRY.md); ignored for approvals.
    """
    paths = require_project(root)
    target = get_interaction(query, root=paths.root)
    all_records = list(iter_interactions(root=paths.root))
    for r in all_records:
        if r.id == target.id:
            r.adoption = adoption
            r.approved_by = approved_by
            if rejection_reason is not None and adoption == "rejected":
                r.rejection_reason = rejection_reason
            target = r
            break

    # Rewrite the whole file. Not ideal for huge logs; fine for the prototype.
    from ..repo.yaml_io import rewrite_jsonl

    rewrite_jsonl(all_records, paths.interactions_jsonl)

    sha = auto_commit(
        paths.root,
        subject=f"AI interaction {target.id[:20]}…: {adoption}",
        body=f"prompt: {target.prompt_name}",
        provenance="human-authored",
        paths=[paths.interactions_jsonl],
    )
    return target, sha
