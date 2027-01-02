"""Provenance entries: the one writer.

An entry is evidence, an assumption, a decision, an exclusion, a question, a challenge, a
sign-off or a contribution to a session (``schema/provenance.py``). Each kind has one file in
``provenance/``. This module is the
only place that constructs an entry (``new_entry``) or writes one of those files (``save_entries``,
``append``): so every entry gets an ID, the responsible person, where it came from and the agent
that wrote it, the same way. ``tests/operations/test_one_writer.py`` fails when anything else does
either. Operations that add behaviour to a kind (a citation's check in ``operations/evidence.py``,
a challenge's conversation in ``operations/challenges.py``) call in here to store it.

Also the logs that are not entries: model choices and predictions. (A session's own record
is ``operations/sessions/``; what is said in one is a contribution, written here.)

Author identity is derived from git's effective identity (env or config) so
the commit author and the provenance record always agree on who did what.
Design: docs/engineering/PROVENANCE.md → "Entries".
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import Any, TypeVar

from latris.operations._actor import agent as _agent
from latris.operations._actor import author as _author
from latris.operations._actor import written_by as _written_by
from latris.operations._logs import append_entry as _append
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.operations.targets import name_of, resolve_id
from latris.operations.targets import resolve as _resolve
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model_or_default
from latris.schema import (
    ENTRY_KINDS,
    Assumption,
    Closure,
    Contribution,
    Decision,
    Entry,
    Evidence,
    Exclusion,
    HumanActor,
    Prediction,
    PredictionLog,
    Question,
    Signoff,
    new_id,
)

# Imported directly from the submodule (not re-exported via schema/__init__ yet).
from latris.schema.provenance import (
    VERBS_NOT_FOR,
    EntryKind,
    entry_kind,
    entry_kind_named,
)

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
    """Remove the citations on things that have been removed, and the evidence that cites a removed
    dataset: evidence describes a thing and goes with it, where what was argued about it stays
    (PROVENANCE.md → "Removal"). Returns the file when it changed, and how many went."""
    path = paths.evidence_yaml
    if not path.exists():
        return None, 0
    log = load_entries(paths, Evidence)
    kept = [e for e in log.entries if e.target_id not in removed_ids and e.dataset_id not in removed_ids]
    gone = len(log.entries) - len(kept)
    if not gone:
        return None, 0
    log.entries = kept
    dump_model(log, path)
    return path, gone


def responsible(paths: ProjectPaths) -> HumanActor:
    """The person responsible for what is recorded now: the configured identity."""
    return _author(paths.root)


def acting_agent() -> str | None:
    """The AI agent doing the writing now, when one is; None for a person."""
    return _agent()


def closed_now(paths: ProjectPaths, outcome: str, rationale: str | None = None) -> Closure:
    """A closure made now by the configured person, for a writer that closes entries as part of its own
    change (an answer given again supersedes the earlier one)."""
    from latris.operations._actor import closure

    return closure(paths.root, outcome, rationale)


# ── Writing one ──────────────────────────────────────────────────────────


def _required(text: str | None, what: str) -> str:
    """The record's own words, trimmed; a blank one is refused (it would sit in the report saying nothing)."""
    if text is None or not text.strip():
        raise ValueError(f"{what} needs some text.")
    return text.strip()


_ADD_VERB = {"decision": "Logged decision", "question": "Logged open question", "challenge": "Opened challenge"}


def add_entry(
    kind: str,
    statement: str,
    *,
    rationale: str | None = None,
    target: str | None = None,
    attribute: str | None = None,
    root: Path | None = None,
) -> tuple[Any, str]:
    """Add an assumption, a decision, an exclusion, a question or a challenge: what it says, what it is
    about (the model when ``target`` is None, one claim about the target when ``attribute`` is given)
    and why. Evidence and a sign-off carry more and have their own (``operations/evidence.add_evidence``,
    ``record_signoff``)."""
    k = entry_kind_named(kind)
    _refuse(k, "add")
    if k.model in (Evidence, Signoff):
        raise ValueError(f"{k.words} isn't added this way: it needs more than a statement.")
    statement = _required(statement, k.words.capitalize())
    paths = require_project(root)
    address = _resolve(target, paths, attribute=attribute)
    if k.model.REQUIRES_RATIONALE:
        rationale = _required(rationale, f"{k.words.capitalize()}'s rationale")
    entry = new_entry(
        k.model, paths, statement=statement, rationale=(rationale or "").strip(),
        target_id=address.target_id, attribute=address.attribute,
    )
    file = append(paths, entry)
    body = f"id: {entry.id}" + (f"\nrationale: {entry.rationale}" if entry.rationale else "")
    subject = f"{_ADD_VERB.get(k.name, f'Logged {k.name}')}: {_truncate(statement)}"
    return entry, auto_commit(paths.root, subject=subject, body=body, paths=[file])


def add_assumption(
    statement: str,
    rationale: str | None = None,
    *,
    target_id: str | None = None,
    attribute: str | None = None,
    root: Path | None = None,
) -> tuple[Assumption, str]:
    return add_entry("assumption", statement, rationale=rationale, target=target_id, attribute=attribute, root=root)


def log_decision(
    statement: str,
    rationale: str,
    *,
    target_id: str | None = None,
    attribute: str | None = None,
    root: Path | None = None,
) -> tuple[Decision, str]:
    return add_entry("decision", statement, rationale=rationale, target=target_id, attribute=attribute, root=root)


# The choice of a model type is a decision about the project, on its ``model_type:<id>`` attribute: one
# standing decision per chosen type, whose rationale is why that type suits the question.

MODEL_TYPE_CHOICE = "model_type:"


def model_type_decisions(root: Path | ProjectPaths | None = None) -> dict[str, Decision]:
    """The standing decision for each model type that has one, by model type ID."""
    paths = root if isinstance(root, ProjectPaths) else require_project(root)
    return {
        d.attribute.removeprefix(MODEL_TYPE_CHOICE): d
        for d in load_entries(paths, Decision).entries
        if d.target_id is None and d.stands and (d.attribute or "").startswith(MODEL_TYPE_CHOICE)
    }


def decide_model_type(
    model_type_id: str, rationale: str, *, origin: str | None = None, root: Path | None = None
) -> tuple[Decision | None, str | None]:
    """Record why a model type was chosen, or give the standing decision a new reason. A decision says
    nothing without a reason, so with none given nothing is written. Returns (decision, commit_sha)."""
    from latris.schema.model_types import get_model_type

    rationale = (rationale or "").strip()
    if not rationale:
        return None, None
    paths = require_project(root)
    name = get_model_type(model_type_id).display_name
    log = load_entries(paths, Decision)
    held = model_type_decisions(paths).get(model_type_id)
    standing = next((d for d in log.entries if held is not None and d.id == held.id), None)
    if standing is not None:
        if standing.rationale == rationale:
            return standing, None
        was, standing.rationale, standing.checked = standing.rationale, rationale, None
        if origin:
            standing.origin = origin  # type: ignore[assignment]
        file = save_entries(paths, Decision, log)
        sha = auto_commit(paths.root, subject=f"New reason for choosing {name}",
                          body=f"id: {standing.id}\nwas: {was}\nnow: {rationale}", paths=[file])
        return standing, sha
    entry = new_entry(
        Decision, paths, statement=f"Use {name}", rationale=rationale, target_id=None,
        attribute=f"{MODEL_TYPE_CHOICE}{model_type_id}", **({"origin": origin} if origin else {}),
    )
    file = append(paths, entry)
    sha = auto_commit(paths.root, subject=f"Logged decision: use {name}",
                      body=f"id: {entry.id}\nrationale: {rationale}", paths=[file])
    return entry, sha


def reverse_model_type_decision(
    model_type_id: str, rationale: str = "", *, root: Path | None = None
) -> tuple[Decision | None, str | None]:
    """Close the standing decision for a model type that is no longer used: it stays on record as
    reversed, with why. Returns (decision, commit_sha), or nothing when there was none."""
    from latris.operations._actor import closure

    paths = require_project(root)
    log = load_entries(paths, Decision)
    held = model_type_decisions(paths).get(model_type_id)
    standing = next((d for d in log.entries if held is not None and d.id == held.id), None)
    if standing is None:
        return None, None
    standing.closed = closure(paths.root, "reversed", (rationale or "").strip() or None)
    file = save_entries(paths, Decision, log)
    sha = auto_commit(paths.root, subject=f"Closed decision {standing.id[:20]}…: reversed",
                      body=f"id: {standing.id}\nmodel type no longer used: {model_type_id}", paths=[file])
    return standing, sha


def new_signoff(
    paths: ProjectPaths,
    *,
    target_id: str | None,
    role: str,
    statement: str,
    rationale: str | None = None,
    author: HumanActor | None = None,
    fingerprint: str | None = None,
    tests: str | None = None,
) -> Signoff:
    """A sign-off given now, carrying the fingerprint of what it covers. A sign-off is a person's own
    act whoever typed it, so its origin is never an AI's proposal; ``agent`` still names the agent
    that recorded it. ``author`` is the person signing, when it isn't the configured one. ``tests`` is
    the state of the model's tests it was given under: read now unless the caller carries one."""
    from latris.operations.maturity import signoff_fingerprint
    from latris.operations.test_state import signoff_line

    return new_entry(
        Signoff, paths, origin="human-direct", agent=_agent(), target_id=target_id, role=role,
        statement=statement, rationale=(rationale or "").strip(),
        fingerprint=signoff_fingerprint(target_id, paths) if fingerprint is None else fingerprint,
        tests=signoff_line(paths) if tests is None else tests,
        **({"author": author} if author is not None else {}),
    )


def carried_closure(paths: ProjectPaths, model: type[Entry], closed: Any) -> Closure | None:
    """The closure a build spec carries (``SpecClosed``), as it was made: by the person and on the date
    it says. None when the outcome isn't one this kind of entry can have."""
    from latris.operations._actor import author

    if closed.outcome not in model.OUTCOMES:
        return None
    return Closure(outcome=closed.outcome, rationale=closed.rationale,
                   author=HumanActor(name=closed.by) if closed.by else author(paths.root),
                   **({"at": closed.at} if closed.at else {}))


def keep_closure(paths: ProjectPaths, entry: Entry, closed: Any) -> None:
    """Close the entry just written from a spec the way the spec says it was closed."""
    kept = carried_closure(paths, type(entry), closed)
    if kept is None:
        return
    log = load_entries(paths, type(entry))
    for e in log.entries:
        if e.id == entry.id:
            e.closed = kept
    save_entries(paths, type(entry), log)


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
    it covers, so it stands only while that is unchanged (``operations/maturity.py``). A result that is out
    of date is refused (``maturity.refuse_out_of_date``)."""
    from latris.operations.maturity import refuse_out_of_date_target

    paths = require_project(root)
    target_id = resolve_id(target_id, paths)
    refuse_out_of_date_target(target_id, paths)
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


def add_question(
    question: str,
    *,
    rationale: str | None = None,
    target_id: str | None = None,
    attribute: str | None = None,
    root: Path | None = None,
) -> tuple[Question, str]:
    return add_entry("question", question, rationale=rationale, target=target_id, attribute=attribute, root=root)


def add_exclusion(
    statement: str,
    rationale: str,
    *,
    target_id: str | None = None,
    attribute: str | None = None,
    root: Path | None = None,
) -> tuple[Exclusion, str]:
    return add_entry("exclusion", statement, rationale=rationale, target=target_id, attribute=attribute, root=root)


# ── The same verbs for every kind ────────────────────────────────────────

_MIN_PREFIX = 4


def _kinds(kind: str | None, ref: str | None = None) -> tuple[EntryKind, ...]:
    """The kinds to look in: the one named, the one an ID says it is, or all of them."""
    if kind:
        return (entry_kind_named(kind),)
    named = [k for k in ENTRY_KINDS if ref and ref.startswith(k.name + "_")]
    return tuple(named) or ENTRY_KINDS


def _find(ref: str, paths: ProjectPaths, kind: str | None = None) -> tuple[EntryKind, Any, Entry]:
    """The entry ``ref`` names (its ID, or an unambiguous start of it), with its kind and the log it is in."""
    ref = (ref or "").strip()
    kinds = _kinds(kind, ref)
    what = kinds[0].words if len(kinds) == 1 else "an entry"
    found: list[tuple[EntryKind, Any, Entry]] = []
    for k in kinds:
        log = load_entries(paths, k.model)
        exact = [e for e in log.entries if e.id == ref]
        if exact:
            return k, log, exact[0]
        if "_" in ref or len(ref) >= _MIN_PREFIX:
            starts = (e for e in log.entries if e.id.startswith(ref) or e.id.partition("_")[2].startswith(ref))
            found += [(k, log, e) for e in starts]
    if len(found) == 1:
        return found[0]
    if found:
        raise ValueError(f"{ref!r} could be any of: {', '.join(e.id for _, _, e in found)}")
    raise NotFoundError(f"no ID of {what} starts with {ref!r}")


def _refuse(kind: EntryKind, verb: str) -> None:
    why = VERBS_NOT_FOR.get((kind.name, verb))
    if why:
        raise ValueError(f"{kind.words.capitalize()} can't be {_PAST[verb]}: {why}.")


_PAST = {"add": "added", "edit": "edited", "close": "closed", "remove": "removed"}


def shown(paths: ProjectPaths, entries: list[Any]) -> list[Any]:
    """``entries`` less what a screen doesn't show yet: the answers of a session's activity that is
    private until revealed (``operations/session_file.py``). They are on file from the start; this is about what
    is shown, and the session says how many there are."""
    if not any(isinstance(e, Contribution) for e in entries):
        return entries
    from latris.operations import session_file

    hidden = session_file.hidden_activities(paths)
    return [e for e in entries if not (isinstance(e, Contribution) and e.activity_id in hidden)]


def _trailers(entry: Entry) -> list[str] | None:
    """The trailers a commit about this entry carries: a contribution's names its session, so the commit
    is in the session's log."""
    return [f"Session: {entry.session_id}"] if isinstance(entry, Contribution) else None


def list_entries(
    kind: str | None = None,
    *,
    target: str | None = None,
    attribute: str | None = None,
    standing_only: bool = False,
    root: Path | None = None,
) -> list[Entry]:
    """Every entry of one kind, or of all; about one thing when ``target`` names it (and one claim about
    it when ``attribute`` does); the ones not yet closed when ``standing_only``. Oldest first, by kind."""
    paths = require_project(root)
    out = shown(paths, [e for k in _kinds(kind) for e in load_entries(paths, k.model).entries])
    if target is not None:
        address = _resolve(target, paths, attribute=attribute)
        out = [e for e in out if e.target_id == address.target_id]
        if address.attribute:
            out = [e for e in out if e.attribute == address.attribute]
    return [e for e in out if e.stands] if standing_only else out


def get_entry(ref: str, *, kind: str | None = None, root: Path | None = None) -> Entry:
    """One entry, by its ID or an unambiguous start of it."""
    paths = require_project(root)
    entry = _find(ref, paths, kind)[2]
    if not shown(paths, [entry]):
        raise ValueError(f"{entry.id} is an answer in an activity that hasn't been revealed yet: "
                         "`latris session reveal` opens its answers")
    return entry


def edit_entry(
    ref: str,
    *,
    statement: str | None = None,
    rationale: str | None = None,
    target: str | None = None,
    attribute: str | None = None,
    kind: str | None = None,
    root: Path | None = None,
) -> tuple[Entry, str]:
    """Change what an entry says, why, or what it is about. Only what is given changes; ``target=""``
    moves it to the model as a whole. An edited entry is no longer what a person checked, so its check
    is cleared. A closed entry isn't edited, and nor is a sign-off. Of a citation only the note changes:
    its verdict is about that source and that claim."""
    paths = require_project(root)
    k, log, entry = _find(ref, paths, kind)
    _refuse(k, "edit")
    if not entry.stands:
        raise ValueError(f"{entry.id} is closed ({entry.closed.outcome}): a closed entry isn't edited.")  # type: ignore[union-attr]
    changed: dict[str, Any] = {}
    if statement is not None:
        changed["statement"] = statement.strip() if k.model is Evidence else _required(statement, k.words.capitalize())
    if k.model is Evidence and (rationale is not None or target is not None or attribute is not None):
        raise ValueError(
            "Only a citation's note can be edited. Its verdict is about that source and that claim: record "
            "a new check to change the reasoning, or remove it and cite the source where it belongs."
        )
    if rationale is not None:
        changed["rationale"] = rationale.strip()
    if target is not None or attribute is not None:
        address = _resolve(
            entry.target_id if target is None else target, paths,
            attribute=entry.attribute if attribute is None else attribute,
        )
        changed["target_id"], changed["attribute"] = address.target_id, address.attribute
    changed = {f: v for f, v in changed.items() if getattr(entry, f) != v}
    if not changed:
        raise ValueError("Nothing to change: give a new statement, rationale, target or attribute.")
    if k.model is not Evidence:
        changed["checked"] = None
    edited = k.model.model_validate({**entry.model_dump(), **changed})  # the kind's own rules still hold
    log.entries[log.entries.index(entry)] = edited
    file = save_entries(paths, k.model, log)
    sha = auto_commit(
        paths.root, subject=f"Edited {k.name} {edited.id[:20]}…",
        body="changed: " + ", ".join(f for f in changed if f != "checked"), paths=[file],
    )
    return edited, sha


def close_entry(
    ref: str,
    *,
    outcome: str | None = None,
    rationale: str | None = None,
    kind: str | None = None,
    rationale_required: bool = True,
    root: Path | None = None,
) -> tuple[Entry, str]:
    """Close an entry: it stays on record with what happened to it, why, who closed it and when. A
    person closes one (an agent only on their instruction). ``outcome`` is needed when the kind has
    more than one (a question is answered or abandoned)."""
    from latris.operations._actor import closure, require_person

    paths = require_project(root)
    k, log, entry = _find(ref, paths, kind)
    _refuse(k, "close")
    if not entry.stands:
        raise ValueError(f"{entry.id} is already closed ({entry.closed.outcome}).")  # type: ignore[union-attr]
    outcomes = k.model.OUTCOMES
    if outcome is None and len(outcomes) > 1:
        raise ValueError(f"{k.words.capitalize()} is closed as one of: {', '.join(outcomes)}. Say which.")
    outcome = outcome or outcomes[0]
    if outcome not in outcomes:
        raise ValueError(f"{k.words.capitalize()} is closed as {' or '.join(outcomes)}, not {outcome!r}.")
    if rationale_required:
        rationale = _required(rationale, "Closing an entry")
    require_person(f"Closing {k.words}")
    entry.closed = closure(paths.root, outcome, rationale)
    file = save_entries(paths, k.model, log)
    said = f"\nrationale: {entry.closed.rationale}" if entry.closed.rationale else ""
    body = f"id: {entry.id}\noutcome: {outcome}{said}"
    sha = auto_commit(paths.root, subject=f"Closed {k.name} {entry.id[:20]}…: {outcome}", body=body, paths=[file],
                      trailers=_trailers(entry))
    return entry, sha


def remove_entry(ref: str, *, kind: str | None = None, root: Path | None = None) -> tuple[Entry, str]:
    """Take an entry off the record: for a mistake, such as the wrong target. One that no longer applies
    is closed instead, so it stays in the audit. An agent removes only what an AI proposed and nobody
    has checked; anything else is the person's to remove."""
    from latris.operations._actor import require_person

    paths = require_project(root)
    k, log, entry = _find(ref, paths, kind)
    _refuse(k, "remove")
    if entry.origin != "ai-proposed" or entry.checked is not None or not entry.stands:
        require_person(f"Removing {k.words} a person wrote, checked or closed")
    log.entries.remove(entry)
    file = save_entries(paths, k.model, log)
    sha = auto_commit(
        paths.root, subject=f"Removed {k.name} {entry.id[:20]}…",
        body=f"statement: {_truncate(entry.statement, 200)}", paths=[file],
    )
    return entry, sha


def add_prediction(
    statement: str,
    horizon: str,
    *,
    claim: dict[str, Any] | None = None,
    root: Path | None = None,
) -> tuple[Prediction, str]:
    """Write a claim about the world down. ``claim``: what it says in numbers, as ``Prediction`` holds it
    (``operations/outcomes.py`` builds one from what a person named, and scores the register)."""
    from latris.operations import _actor

    paths = require_project(root)
    statement, horizon = (statement or "").strip(), (horizon or "").strip()
    if not statement:
        raise ValueError("say what is claimed")
    if not horizon:
        raise ValueError("say when the outcome will be known (a horizon: '6 months', 'by 2027-Q1')")
    entry = Prediction(
        id=new_id("prediction"),
        statement=statement,
        horizon=horizon,
        author=_author(paths.root),
        agent=_actor.agent(),
        **(claim or {}),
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
