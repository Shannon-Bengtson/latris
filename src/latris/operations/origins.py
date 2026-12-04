"""Finding what produced a thing: the one resolver for a ``source_id``.

``schema/origins.py`` registers the kinds of record a ``source_id`` can point at. This module reads
them: ``origin_record_ids`` lists the records a project holds, by kind, and ``resolve_origin_record``
finds one and returns it in the shape every kind is shown in (``OriginRecord``). Each kind has one
reader below, keyed by its ID kind; ``tests/operations/test_origins.py`` fails when a registered kind
has none. Design: docs/engineering/PROVENANCE.md → "One shape for what a thing came from".
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any

from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import iter_jsonl, load_model_or_default
from latris.schema.ids import id_timestamp
from latris.schema.origins import ORIGIN_KINDS, OriginRecord, kind_of_source


def _made(record_id: str) -> datetime | None:
    """When a record was written, from its ID (None for an ID that carries no time)."""
    try:
        return id_timestamp(record_id)
    except ValueError:
        return None


def _day(day: Any) -> datetime:
    return datetime.combine(day, time(), tzinfo=UTC)


def _interactions(paths: ProjectPaths) -> Iterable[Any]:
    from latris.schema.ai import AIInteraction

    return iter_jsonl(AIInteraction, paths.interactions_jsonl) if paths.interactions_jsonl.exists() else ()


def _runs(paths: ProjectPaths) -> Iterable[Any]:
    from latris.schema import AnalysisRun

    return iter_jsonl(AnalysisRun, paths.analysis_runs_jsonl) if paths.analysis_runs_jsonl.exists() else ()


def _elicitations(paths: ProjectPaths) -> Iterable[Any]:
    from latris.schema.elicitation import ElicitationLog

    return load_model_or_default(ElicitationLog, paths.elicitations_yaml).entries


def _sessions(paths: ProjectPaths) -> Iterable[Any]:
    from latris.schema import SessionLog

    return load_model_or_default(SessionLog, paths.sessions_yaml).entries


def _person_inputs(paths: ProjectPaths) -> Iterable[Any]:
    from latris.schema.person_input import PersonInputLog

    return load_model_or_default(PersonInputLog, paths.person_input_yaml).entries


def _review_sessions(paths: ProjectPaths) -> Iterable[Any]:
    from latris.schema.review import ReviewSessionLog

    return load_model_or_default(ReviewSessionLog, paths.review_sessions_yaml).entries


def _elicitation_session(entry: Any, paths: ProjectPaths) -> Any:
    """The session an index entry names (the index holds only where its file is)."""
    from latris.repo.yaml_io import load_model
    from latris.schema.elicitation import ElicitationSession

    file = paths.root / entry.file_path
    return load_model(ElicitationSession, file) if file.exists() else None


def _as_interaction(r: Any, _paths: ProjectPaths) -> dict:
    return {"author": r.approved_by, "agent": r.model_id, "at": r.at or _made(r.id), "read": list(r.target_ids),
            "summary": f"{r.prompt_name}: {r.response_summary}" if r.response_summary else r.prompt_name}


def _as_run(r: Any, _paths: ProjectPaths) -> dict:
    read = [*r.input_dataset_ids, *([f"model at {r.input_model_commit[:10]}"] if r.input_model_commit else [])]
    return {"author": r.author, "at": _made(r.id), "read": read, "summary": r.output_summary or r.algorithm}


def _as_elicitation(entry: Any, paths: ProjectPaths) -> dict:
    session = _elicitation_session(entry, paths)
    if session is None:
        return {"at": _made(entry.id)}
    experts = ", ".join(e.name for e in session.experts)
    return {"author": session.facilitator, "at": _day(session.held_at),
            "summary": f"{session.protocol.name} elicitation" + (f" with {experts}" if experts else "")}


def _as_session(s: Any, _paths: ProjectPaths) -> dict:
    return {"at": _day(s.held_at), "summary": "Session with " + ", ".join(a.name for a in s.attendees)}


def _as_person_input(p: Any, _paths: ProjectPaths) -> dict:
    said = p.answers if p.outcome == "answered" else f"skipped: {p.rationale}"
    return {"author": p.author, "agent": p.agent, "at": p.at, "read": list(p.covers),
            "summary": f"{p.checkpoint} checkpoint, {said}"}


def _as_review_session(r: Any, _paths: ProjectPaths) -> dict:
    who = f", reviewed by {r.reviewer.name}" if r.reviewer else ""
    return {"author": r.exported_by, "at": r.imported_at or r.exported_at,
            "read": [f"model at {r.export_commit_sha[:10]}"], "summary": f"{r.pack} review pack{who}"}


def _imports(paths: ProjectPaths) -> Iterable[Any]:
    from latris.schema.imports import ImportLog

    return load_model_or_default(ImportLog, paths.imports_yaml).entries


def _as_import(r: Any, _paths: ProjectPaths) -> dict:
    return {"author": r.author, "at": r.at, "summary": f"{r.name}, built by Latris {r.latris_version}"}


# One reader per registered kind: how to list its records, and how to show one.
_READERS: dict[str, tuple[Callable[[ProjectPaths], Iterable[Any]], Callable[[Any, ProjectPaths], dict]]] = {
    "interaction": (_interactions, _as_interaction),
    "analysis-run": (_runs, _as_run),
    "elicitation": (_elicitations, _as_elicitation),
    "session": (_sessions, _as_session),
    "person-input": (_person_inputs, _as_person_input),
    "review-session": (_review_sessions, _as_review_session),
    "import": (_imports, _as_import),
}


def origin_record_ids(paths: ProjectPaths) -> dict[str, set[str]]:
    """The records a ``source_id`` can point at that this project holds: their IDs, by kind."""
    return {kind.id_kind: {r.id for r in _READERS[kind.id_kind][0](paths)} for kind in ORIGIN_KINDS}


def resolve_origin_record(source_id: str | None, *, root: Path | None = None) -> OriginRecord | None:
    """The record ``source_id`` points at, in the one shape every kind is shown in. None when it
    names no registered kind of record, or no record this project holds (an imported thing's
    pointer needn't resolve here)."""
    kind = kind_of_source(source_id) if source_id else None
    if kind is None:
        return None
    paths = require_project(root)
    records, show = _READERS[kind.id_kind]
    found = next((r for r in records(paths) if r.id == source_id), None)
    if found is None:
        return None
    return OriginRecord(id=found.id, kind=kind.id_kind, words=kind.words, **show(found, paths))
