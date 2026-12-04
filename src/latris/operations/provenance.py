"""Provenance entries: the one writer.

An entry is evidence, an assumption, a decision, an exclusion, a question, a challenge or a
sign-off (``schema/provenance.py``). Each kind has one file in ``provenance/``. This module is the
only place that constructs an entry (``new_entry``) or writes one of those files (``save_entries``,
``append``): so every entry gets an ID, the responsible person, where it came from and the agent
that wrote it, the same way. ``tests/operations/test_one_writer.py`` fails when anything else does
either. Operations that add behaviour to a kind (a citation's check in ``operations/evidence.py``,
a challenge's conversation in ``operations/challenges.py``) call in here to store it.

Also the logs that are not entries: model choices, sessions and predictions.

Author identity is derived from git's effective identity (env or config) so
the commit author and the provenance record always agree on who did what.
Design: docs/engineering/PROVENANCE.md → "Entries".
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date
from pathlib import Path
from typing import Any, TypeVar

from latris.operations._actor import agent as _agent
from latris.operations._actor import author as _author
from latris.operations._actor import written_by as _written_by
from latris.operations._logs import append_entry as _append
from latris.operations.commit import auto_commit
from latris.operations.targets import name_of, resolve_id
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model, load_model_or_default
from latris.schema import (
    ENTRY_KINDS,
    Assumption,
    Decision,
    Entry,
    Evidence,
    Exclusion,
    HumanActor,
    Prediction,
    PredictionLog,
    Question,
    Session,
    SessionLog,
    Signoff,
    new_id,
)

# Imported directly from the submodule (not re-exported via schema/__init__ yet).
from latris.schema.provenance import ModelChoice, ModelChoiceLog, entry_kind

E = TypeVar("E", bound=Entry)


# ── The entry files ──────────────────────────────────────────────────────


def entries_path(paths: ProjectPaths, model: type[Entry]) -> Path:
    """The file that holds every entry of this kind."""
    return getattr(paths, entry_kind(model).file)


def load_entries(paths: ProjectPaths, model: type[E]) -> Any:
    """The log of this kind of entry (``.entries`` is the list); empty when nothing has been written."""
    kind = entry_kind(model)
    return load_model_or_default(kind.log, getattr(paths, kind.file))


def save_entries(paths: ProjectPaths, model: type[Entry], log: Any) -> Path:
    """Write a kind's log back after changing entries in it. Returns the file, for the commit."""
    path = entries_path(paths, model)
    dump_model(log, path)
    return path


def new_entry(model: type[E], paths: ProjectPaths, **fields: Any) -> E:
    """An entry of this kind, written now: its ID, the responsible person, where it comes from (a
    person, or an AI's proposal) and the agent that wrote it. ``fields`` are the rest, and may
    override those. The caller has resolved ``target_id`` (``operations/targets.py``)."""
    return model(**{"id": new_id(entry_kind(model).name), **_written_by(paths.root), **fields})  # type: ignore[arg-type]


def append(paths: ProjectPaths, entry: Entry) -> Path:
    """Add one entry to its kind's log. Returns the file, for the commit."""
    kind = entry_kind(type(entry))
    path = getattr(paths, kind.file)
    _append(kind.log, path, entry)
    return path


def init_entry_files(paths: ProjectPaths) -> None:
    """Write each kind's empty log: what a new project starts with."""
    for kind in ENTRY_KINDS:
        dump_model(kind.log(), getattr(paths, kind.file))


def drop_evidence_about(paths: ProjectPaths, removed_ids: Collection[str]) -> tuple[Path | None, int]:
    """Remove the citations on things that have been removed: evidence describes a thing and goes with
    it, where what was argued about it stays (PROVENANCE.md → "Removal"). Returns the file when it
    changed, and how many went."""
    path = paths.evidence_yaml
    if not path.exists():
        return None, 0
    log = load_entries(paths, Evidence)
    kept = [e for e in log.entries if e.target_id not in removed_ids]
    gone = len(log.entries) - len(kept)
    if not gone:
        return None, 0
    log.entries = kept
    dump_model(log, path)
    return path, gone


# ── Writing one ──────────────────────────────────────────────────────────


def _required(text: str | None, what: str) -> str:
    """The record's own words, trimmed; a blank one is refused (it would sit in the report saying nothing)."""
    if text is None or not text.strip():
        raise ValueError(f"{what} needs some text.")
    return text.strip()


def add_assumption(
    statement: str,
    rationale: str | None = None,
    *,
    target_id: str | None = None,
    root: Path | None = None,
) -> tuple[Assumption, str]:
    statement = _required(statement, "An assumption")
    paths = require_project(root)
    target_id = resolve_id(target_id, paths)
    entry = new_entry(
        Assumption, paths, statement=statement, rationale=(rationale or "").strip(), target_id=target_id
    )
    append(paths, entry)
    sha = auto_commit(
        paths.root,
        subject=f"Logged assumption: {_truncate(statement)}",
        body=f"id: {entry.id}",
        paths=[paths.assumptions_yaml],
    )
    return entry, sha


def log_decision(
    statement: str,
    rationale: str,
    *,
    target_id: str | None = None,
    root: Path | None = None,
) -> tuple[Decision, str]:
    statement = _required(statement, "A decision")
    paths = require_project(root)
    target_id = resolve_id(target_id, paths)
    entry = new_entry(
        Decision, paths, statement=statement, rationale=_required(rationale, "A decision's rationale"),
        target_id=target_id,
    )
    append(paths, entry)
    sha = auto_commit(
        paths.root,
        subject=f"Logged decision: {_truncate(statement)}",
        body=f"id: {entry.id}\nrationale: {rationale}",
        paths=[paths.decisions_yaml],
    )
    return entry, sha


def log_model_choice(
    model_type_id: str,
    action: str,
    rationale: str = "",
    *,
    origin: str = "human-direct",
    root: Path | None = None,
) -> tuple[ModelChoice, str]:
    """Append a model-choice entry (selection / retirement / rationale edit).

    Append-only: the latest entry for a ``model_type_id`` is its current
    rationale; the history shows how the choice and its justification evolved.
    """
    paths = require_project(root)
    entry = ModelChoice(
        id=new_id("model-choice"),
        model_type_id=model_type_id,
        action=action,  # type: ignore[arg-type]
        rationale=rationale,
        origin=origin,  # type: ignore[arg-type]
        author=_author(paths.root),
    )
    _append(ModelChoiceLog, paths.model_choices_yaml, entry)
    sha = auto_commit(
        paths.root,
        subject=f"Model choice: {action} {model_type_id}",
        body=f"id: {entry.id}\nmodel_type: {model_type_id}\naction: {action}\norigin: {origin}",
        paths=[paths.model_choices_yaml],
    )
    return entry, sha


def load_model_choices(root: Path | None = None) -> ModelChoiceLog:
    """Load the append-only model-choice log (empty if none recorded yet)."""
    paths = require_project(root)
    if not paths.model_choices_yaml.exists():
        return ModelChoiceLog()
    return load_model(ModelChoiceLog, paths.model_choices_yaml)


def new_signoff(
    paths: ProjectPaths,
    *,
    target_id: str | None,
    role: str,
    statement: str,
    rationale: str | None = None,
    author: HumanActor | None = None,
    fingerprint: str | None = None,
) -> Signoff:
    """A sign-off given now, carrying the fingerprint of what it covers. A sign-off is a person's own
    act whoever typed it, so its origin is never an AI's proposal; ``agent`` still names the agent
    that recorded it. ``author`` is the person signing, when it isn't the configured one."""
    from latris.operations.maturity import signoff_fingerprint

    return new_entry(
        Signoff, paths, origin="human-direct", agent=_agent(), target_id=target_id, role=role,
        statement=statement, rationale=(rationale or "").strip(),
        fingerprint=signoff_fingerprint(target_id, paths) if fingerprint is None else fingerprint,
        **({"author": author} if author is not None else {}),
    )


def withdraw_signoffs(paths: ProjectPaths, ids: Collection[str], rationale: str) -> Path | None:
    """Close the named sign-offs as withdrawn. Returns the file written, if any were."""
    from latris.operations._actor import closure

    if not ids or not paths.signoffs_yaml.exists():
        return None
    log = load_entries(paths, Signoff)
    for s in log.entries:
        if s.id in ids:
            s.closed = closure(paths.root, "withdrawn", rationale)
    return save_entries(paths, Signoff, log)


def record_signoff(
    *,
    target_id: str | None = None,
    role: str = "Reviewer",
    scope: str | None = None,
    notes: str | None = None,
    root: Path | None = None,
) -> tuple[Signoff, str]:  # ``scope`` is stored as the sign-off's statement, ``notes`` as its rationale
    """Record a sign-off about the model, or about one thing in it. It carries the fingerprint of what
    it covers, so it stands only while that is unchanged (``operations/maturity.py``)."""
    paths = require_project(root)
    target_id = resolve_id(target_id, paths)
    effective_scope = scope or ("Model" if target_id is None else name_of(target_id, paths))
    entry = new_signoff(paths, target_id=target_id, role=role, statement=effective_scope, rationale=notes)
    append(paths, entry)
    label = target_id[:15] + "…" if target_id else "model"
    sha = auto_commit(
        paths.root,
        subject=f"Recorded sign-off on {label}",
        body=f"id: {entry.id}",
        paths=[paths.signoffs_yaml],
    )
    return entry, sha


def record_session(
    held_at: date,
    attendees: list[str],
    *,
    notes: str | None = None,
    notes_file: str | None = None,
    root: Path | None = None,
) -> tuple[Session, str]:
    if not attendees:
        raise ValueError("at least one attendee is required")
    paths = require_project(root)
    entry = Session(
        id=new_id("session"),
        held_at=held_at,
        attendees=[HumanActor(name=n) for n in attendees],
        notes=notes,
        notes_file=notes_file,
    )
    _append(SessionLog, paths.sessions_yaml, entry)
    sha = auto_commit(
        paths.root,
        subject=f"Recorded session on {held_at.isoformat()} ({len(attendees)} attendees)",
        body=f"id: {entry.id}\nattendees: {', '.join(attendees)}",
        paths=[paths.sessions_yaml],
    )
    return entry, sha


def add_question(
    question: str,
    *,
    target_id: str | None = None,
    root: Path | None = None,
) -> tuple[Question, str]:
    question = _required(question, "A question")
    paths = require_project(root)
    target_id = resolve_id(target_id, paths)
    entry = new_entry(Question, paths, statement=question, target_id=target_id)
    append(paths, entry)
    sha = auto_commit(
        paths.root,
        subject=f"Logged open question: {_truncate(question)}",
        body=f"id: {entry.id}",
        paths=[paths.questions_yaml],
    )
    return entry, sha


def add_exclusion(
    statement: str,
    rationale: str,
    *,
    root: Path | None = None,
) -> tuple[Exclusion, str]:
    paths = require_project(root)
    entry = new_entry(
        Exclusion, paths, statement=_required(statement, "An exclusion"),
        rationale=_required(rationale, "An exclusion's rationale"),
    )
    append(paths, entry)
    sha = auto_commit(
        paths.root,
        subject=f"Logged exclusion: {_truncate(statement)}",
        body=f"id: {entry.id}\nrationale: {rationale}",
        paths=[paths.exclusions_yaml],
    )
    return entry, sha


def add_prediction(
    statement: str,
    horizon: str,
    *,
    root: Path | None = None,
) -> tuple[Prediction, str]:
    paths = require_project(root)
    entry = Prediction(
        id=new_id("prediction"),
        statement=statement,
        horizon=horizon,
        author=_author(paths.root),
    )
    _append(PredictionLog, paths.predictions_yaml, entry)
    sha = auto_commit(
        paths.root,
        subject=f"Logged prediction ({horizon}): {_truncate(statement)}",
        body=f"id: {entry.id}",
        paths=[paths.predictions_yaml],
    )
    return entry, sha


def _truncate(text: str, limit: int = 60) -> str:
    clean = " ".join(text.split())
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"
