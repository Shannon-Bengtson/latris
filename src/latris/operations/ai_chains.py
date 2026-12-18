"""Prompt chains, one step at a time (#155).

A chain (``ai/chains.py``) runs prompts in order, each step's inputs built from the trigger's and what the
earlier steps applied. Each step records its proposal as pending, like any call
(``operations/ai_calls.py``); the person then advances (applying it, with their choices), rejects the step
(with a reason) or aborts. The chain in progress is kept in the user's cache folder
(``layout.chain_session_path``), so the CLI can carry one on between commands and the server keeps it
across a restart.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from latris.operations.ai_calls import Called
from latris.repo.yaml_io import atomic_replace


class ChainStepRecord(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    prompt_name: str
    interaction_id: str
    adoption: str  # pending | approved | rejected | skipped (nothing earlier gave it a target)
    applied_ids: list[str] = []


class ChainSession(BaseModel):
    """A chain in progress: where it is, and what each step it has run gave."""

    id: str
    chain_name: str
    project: str  # the project it runs against
    trigger_inputs: dict[str, Any]
    current_step: int
    total_steps: int
    status: Literal["active", "completed", "aborted"] = "active"
    steps: list[ChainStepRecord] = []


def _project(root: Path | None) -> str:
    from latris.repo.project import require_project

    return str(require_project(root).root.resolve())


def _save(session: ChainSession) -> None:
    from latris.repo.layout import chain_session_path

    path = chain_session_path(Path(session.project), session.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(session.model_dump_json(indent=2), encoding="utf-8")
    atomic_replace(tmp, path)


def get_session(session_id: str, *, root: Path | None = None) -> ChainSession:
    """The chain ``session_id`` of this project. ``NotFoundError`` when there is none."""
    from latris.operations.errors import NotFoundError
    from latris.repo.layout import chain_session_path

    path = chain_session_path(Path(_project(root)), session_id)
    if not path.exists():
        raise NotFoundError(f"no prompt chain {session_id} in this project")
    return ChainSession.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _active(session_id: str, root: Path | None) -> ChainSession:
    session = get_session(session_id, root=root)
    if session.status != "active":
        raise ValueError(f"chain {session_id} is {session.status}")
    return session


def _run_step(session: ChainSession, root: Path | None) -> Called | None:
    """Run the current step: its proposal is recorded as pending. A step whose target would come from what
    an earlier step applied, when that applied nothing, is skipped (None) and the next one runs."""
    from latris.ai.call import CallOutcome
    from latris.ai.chains import CHAIN_LIBRARY
    from latris.operations import ai_calls

    step = CHAIN_LIBRARY[session.chain_name].steps[session.current_step]
    prior = [CallOutcome(prompt_name=s.prompt_name, model="", interaction_id=s.interaction_id,
                         adoption=s.adoption, applied_ids=s.applied_ids, cost_usd=None, token_usage={})
             for s in session.steps]
    inputs = step.input_builder(session.trigger_inputs, prior)
    if inputs.get("target_id") == "":
        session.steps.append(ChainStepRecord(prompt_name=step.prompt_name, interaction_id="", adoption="skipped"))
        return _next(session, root)
    called = ai_calls.call(step.prompt_name, inputs, root=root)
    session.steps.append(ChainStepRecord(prompt_name=called.prompt_name, interaction_id=called.interaction_id,
                                         adoption=called.adoption, applied_ids=called.applied_ids))
    return called


def _next(session: ChainSession, root: Path | None) -> Called | None:
    session.current_step += 1
    if session.current_step >= session.total_steps:
        session.status = "completed"
        return None
    return _run_step(session, root)


def start(
    chain_name: str, inputs: dict[str, Any], *, root: Path | None = None
) -> tuple[ChainSession, Called | None]:
    """Start ``chain_name`` and run its first step."""
    from latris.ai.chains import get_chain
    from latris.schema import new_id

    try:
        spec = get_chain(chain_name)
    except KeyError as exc:
        raise ValueError(str(exc).strip("'\"")) from exc
    session = ChainSession(id=new_id("chain"), chain_name=chain_name, project=_project(root),
                           trigger_inputs=inputs, current_step=0, total_steps=spec.step_count)
    called = _run_step(session, root)
    _save(session)
    return session, called


def advance(
    session_id: str,
    *,
    selected_index: int | None = None,
    approved_indices: list[int] | None = None,
    root: Path | None = None,
) -> tuple[ChainSession, Called | None]:
    """Apply the current step's proposal (with the person's choices), then run the next step."""
    from latris.operations import ai_calls

    session = _active(session_id, root)
    current = session.steps[-1]
    if current.adoption == "pending":
        current.applied_ids, _ = ai_calls.apply_pending(current.interaction_id, selected_index=selected_index,
                                                        approved_indices=approved_indices, root=root)
        current.adoption = "approved"
    called = _next(session, root)
    _save(session)
    return session, called


def reject_step(
    session_id: str, *, rationale: str | None = None, root: Path | None = None
) -> tuple[ChainSession, Called | None]:
    """Reject the current step's proposal (with the reason), then run the next step."""
    from latris.operations import ai_calls

    session = _active(session_id, root)
    current = session.steps[-1]
    if current.adoption == "pending":
        ai_calls.reject(current.interaction_id, rationale=rationale, root=root)
    current.adoption = "rejected"
    called = _next(session, root)
    _save(session)
    return session, called


def abort(session_id: str, *, root: Path | None = None) -> ChainSession:
    """Stop the chain. A step still pending stays pending, for `ai apply` or `ai reject`."""
    session = _active(session_id, root)
    session.status = "aborted"
    _save(session)
    return session
