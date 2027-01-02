"""Structural, model-aware diffs between two project states.

Inputs are either two commit SHAs or HEAD vs working tree. Output is a flat
list of ``SemanticEvent``s — "Added node X", "Edge polarity flipped",
"Resolved challenge Y (modified)" — rather than raw text diffs. This is what
makes `latris log/diff/status` readable.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from latris.repo import git
from latris.repo.layout import STATE_DIR_NAME, ProjectPaths
from latris.repo.yaml_io import load_model, load_model_from_string
from latris.schema import (
    AssumptionLog,
    ChallengeLog,
    ConfidenceSet,
    DecisionLog,
    DescriptionSet,
    EvidenceLog,
    ExclusionLog,
    MappingRegistry,
    PolaritySet,
    PredictionLog,
    ProjectFoundation,
    QuestionLog,
    ReferenceLibrary,
    SignoffLog,
    Substrate,
)
from latris.schema.bindings import BindingRegister
from latris.schema.provenance import ContributionLog
from latris.schema.sessions import SessionLog


@dataclass
class SemanticEvent:
    kind: str
    summary: str
    path: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    target_id: str | None = None  # the factor or link the event is about, when it's about one
    # What happened to the thing the event is about: added, removed, or changed (an attribute set on a
    # factor, a source attached to a link, a challenge closed… all change something already there).
    change: str = ""  # derived from kind (kept a plain field so serialisers include it)

    def __post_init__(self) -> None:
        if self.target_id is None:
            self.target_id = self.details.get("id")
        if self.kind.startswith("mapping_"):  # putting a factor in or out of a view changes the factor
            self.change = "changed"
        elif self.kind.endswith("_added") or self.kind in ("project_initialised", "challenge_opened"):
            self.change = "added"
        elif self.kind.endswith("_removed"):
            self.change = "removed"
        else:
            self.change = "changed"


# Labels of the factors and links in the two states being compared, so a summary names what changed
# ("description on Rainfall") rather than its id. Set by the engine for the length of one diff.
_LABELS: ContextVar[dict[str, str] | None] = ContextVar("_LABELS", default=None)


def _name(element_id: str | None) -> str:
    if element_id is None:  # evidence and challenges with no target are about the model as a whole
        return "model"
    return (_LABELS.get() or {}).get(element_id) or _id_short(element_id)


def _cited(evidence) -> str:  # noqa: ANN001 — an Evidence entry
    """What a piece of evidence cites: a source's key, or a dataset by name."""
    return evidence.bibkey or f"data: {_name(evidence.dataset_id)}"


# ---------- helpers ----------


def _truncate(text: str | None, limit: int = 60) -> str:
    if not text:
        return ""
    clean = " ".join(text.split())
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


def _id_short(value: str, keep: int = 15) -> str:
    if len(value) <= keep + 1:
        return value
    return f"{value[:keep]}…"


def _keyed_diff(
    old: Iterable,
    new: Iterable,
    key: Callable[[Any], Any],
) -> tuple[list, list, list[tuple]]:
    old_map = {key(e): e for e in old}
    new_map = {key(e): e for e in new}
    added = [new_map[k] for k in new_map if k not in old_map]
    removed = [old_map[k] for k in old_map if k not in new_map]
    changed = [(old_map[k], new_map[k]) for k in old_map.keys() & new_map.keys() if old_map[k] != new_map[k]]
    return added, removed, changed


# ---------- per-file diffs ----------


def _diff_project(
    old: ProjectFoundation | None,
    new: ProjectFoundation | None,
    path: str,
) -> list[SemanticEvent]:
    if old is None and new is not None:
        return [
            SemanticEvent(
                "project_initialised",
                f"Initialised project: {_truncate(new.statement, 50)}",
                path,
            )
        ]
    if new is None or old is None:
        return []
    events: list[SemanticEvent] = []
    if old.statement != new.statement:
        events.append(
            SemanticEvent(
                "project_statement_changed",
                f"Project statement updated: {_truncate(new.statement, 50)}",
                path,
            )
        )
    return events


def _check_words(checked: Any) -> str:
    """What happened to a thing's check, for a reader: who made it, or that it was cleared."""
    return f"checked by {checked.author.name}" if checked else "check cleared"


def _diff_substrate(
    old: Substrate | None,
    new: Substrate | None,
    path: str,
) -> list[SemanticEvent]:
    old_sub = old or Substrate()
    new_sub = new or Substrate()
    events: list[SemanticEvent] = []

    added, removed, changed = _keyed_diff(old_sub.entities, new_sub.entities, lambda e: e.id)
    for e in added:
        events.append(
            SemanticEvent(
                "node_added",
                f'Added node "{e.label}" ({e.kind})',
                path,
                {"id": e.id},
            )
        )
    for e in removed:
        events.append(
            SemanticEvent(
                "node_removed",
                f'Removed node "{e.label}"',
                path,
                {"id": e.id},
            )
        )
    for old_e, new_e in changed:
        if old_e.label != new_e.label:
            events.append(
                SemanticEvent(
                    "node_renamed",
                    f'Renamed "{old_e.label}" → "{new_e.label}"',
                    path,
                    {"id": new_e.id},
                )
            )
        if old_e.kind != new_e.kind:
            events.append(
                SemanticEvent(
                    "node_retyped",
                    f'Retyped node "{new_e.label}": {old_e.kind} → {new_e.kind}',
                    path,
                    {"id": new_e.id},
                )
            )
        if (old_e.checked is None) != (new_e.checked is None):
            events.append(
                SemanticEvent(
                    "node_check_changed",
                    f'Node "{new_e.label}": ' + _check_words(new_e.checked),
                    path,
                    {"id": new_e.id},
                )
            )
        if old_e.origin != new_e.origin:
            events.append(
                SemanticEvent(
                    "node_origin_changed",
                    f'Node "{new_e.label}" origin: {old_e.origin} → {new_e.origin}',
                    path,
                    {"id": new_e.id},
                )
            )
        if old_e.source_id != new_e.source_id:
            events.append(
                SemanticEvent(
                    "node_source_changed",
                    f'Node "{new_e.label}" source: {old_e.source_id or "none"} → {new_e.source_id or "none"}',
                    path,
                    {"id": new_e.id},
                )
            )

    # The new label wins: an edge on a renamed node is named as it now reads.
    labels = {e.id: e.label for e in list(old_sub.entities) + list(new_sub.entities)}

    added_edges, removed_edges, changed_edges = _keyed_diff(old_sub.edges, new_sub.edges, lambda e: e.id)
    for e in added_edges:
        src = labels.get(e.from_id, _id_short(e.from_id))
        dst = labels.get(e.to_id, _id_short(e.to_id))
        events.append(
            SemanticEvent(
                "edge_added",
                f'Added edge "{src}" → "{dst}" ({e.kind})',
                path,
                {"id": e.id},
            )
        )
    for e in removed_edges:
        src = labels.get(e.from_id, _id_short(e.from_id))
        dst = labels.get(e.to_id, _id_short(e.to_id))
        events.append(
            SemanticEvent(
                "edge_removed",
                f'Removed edge "{src}" → "{dst}"',
                path,
                {"id": e.id},
            )
        )
    for old_e, new_e in changed_edges:
        src = labels.get(new_e.from_id, _id_short(new_e.from_id))
        dst = labels.get(new_e.to_id, _id_short(new_e.to_id))
        if old_e.kind != new_e.kind:
            events.append(
                SemanticEvent(
                    "edge_kind_changed",
                    f'Changed edge kind "{src}" → "{dst}": {old_e.kind} → {new_e.kind}',
                    path,
                    {"id": new_e.id},
                )
            )
        if (old_e.checked is None) != (new_e.checked is None):
            events.append(
                SemanticEvent(
                    "edge_check_changed",
                    f'Edge "{src}" → "{dst}": ' + _check_words(new_e.checked),
                    path,
                    {"id": new_e.id},
                )
            )
        if old_e.origin != new_e.origin:
            events.append(
                SemanticEvent(
                    "edge_origin_changed",
                    f'Edge "{src}" → "{dst}" origin: {old_e.origin} → {new_e.origin}',
                    path,
                    {"id": new_e.id},
                )
            )
        if old_e.source_id != new_e.source_id:
            events.append(
                SemanticEvent(
                    "edge_source_changed",
                    f'Edge "{src}" → "{dst}" source: {old_e.source_id or "none"} → {new_e.source_id or "none"}',
                    path,
                    {"id": new_e.id},
                )
            )

    return events


def _fmt_value(v: Any) -> str:
    if isinstance(v, str):
        trimmed = _truncate(v, 60)
        return f'"{trimmed}"'
    return repr(v)


def _diff_attribute_set(
    old: BaseModel | None,
    new: BaseModel | None,
    path: str,
) -> list[SemanticEvent]:
    """Diff any set of entries keyed by (target_id, attribute)."""
    old_entries = getattr(old, "entries", []) if old else []
    new_entries = getattr(new, "entries", []) if new else []
    added, removed, changed = _keyed_diff(
        old_entries,
        new_entries,
        key=lambda e: (e.target_id, e.attribute),
    )
    events: list[SemanticEvent] = []
    for e in added:
        events.append(
            SemanticEvent(
                "attribute_set",
                f"Set {e.attribute} on {_name(e.target_id)}: {_fmt_value(e.value)}",
                path,
                target_id=e.target_id,
            )
        )
    for e in removed:
        events.append(
            SemanticEvent(
                "attribute_removed",
                f"Removed {e.attribute} from {_name(e.target_id)}",
                path,
                target_id=e.target_id,
            )
        )
    for o, n in changed:
        parts: list[str] = []
        if o.value != n.value:
            parts.append(f"value: {_fmt_value(o.value)} → {_fmt_value(n.value)}")
        if o.contested != n.contested:
            parts.append(f"contested: {o.contested} → {n.contested}")
        # Shared with entries that don't carry these fields: read them softly.
        if getattr(o, "quote_location", None) != getattr(n, "quote_location", None):
            parts.append("quote location updated" if n.quote_location else "quote location removed")
        if getattr(o, "notes", None) != getattr(n, "notes", None):
            parts.append("notes updated" if n.notes else "notes removed")
        if o.origin != n.origin:
            parts.append(f"origin: {o.origin} → {n.origin}")
        if (o.checked is None) != (n.checked is None):
            parts.append(_check_words(n.checked))
        if parts:
            events.append(
                SemanticEvent(
                    "attribute_changed",
                    f"{n.attribute} on {_name(n.target_id)}: {'; '.join(parts)}",
                    path,
                    target_id=n.target_id,
                )
            )
    return events


def _diff_evidence(
    old: EvidenceLog | None,
    new: EvidenceLog | None,
    path: str,
) -> list[SemanticEvent]:
    old_entries = old.entries if old else []
    new_entries = new.entries if new else []
    added, removed, changed = _keyed_diff(
        old_entries,
        new_entries,
        key=lambda e: (e.target_id, e.attribute, e.bibkey or e.dataset_id, *sorted(e.column_names)),
    )
    events: list[SemanticEvent] = []
    for e in added:
        events.append(
            SemanticEvent(
                "evidence_attached",
                f'Attached "{_cited(e)}" to {_name(e.target_id)}/{e.attribute}',
                path,
                target_id=e.target_id,
            )
        )
    for e in removed:
        events.append(
            SemanticEvent(
                "evidence_detached",
                f'Detached "{_cited(e)}" from {_name(e.target_id)}/{e.attribute}',
                path,
                target_id=e.target_id,
            )
        )
    for o, n in changed:
        parts: list[str] = []
        if o.origin != n.origin:
            parts.append(f"origin: {o.origin} → {n.origin}")
        if o.source_access != n.source_access:
            parts.append(f"source_access: {o.source_access} → {n.source_access}")
        if o.support_verdict != n.support_verdict:
            parts.append(f"support_verdict: {o.support_verdict} → {n.support_verdict}")
        if o.stance != n.stance:
            parts.append(f"stance: {o.stance} → {n.stance}")
        if o.quote != n.quote:
            parts.append("quote updated" if n.quote else "quote removed")
        if o.quote_verified != n.quote_verified:
            parts.append(f"quote_verified: {o.quote_verified} → {n.quote_verified}")
        # Shared with entries that don't carry these fields: read them softly.
        if getattr(o, "quote_location", None) != getattr(n, "quote_location", None):
            parts.append("quote location updated" if n.quote_location else "quote location removed")
        if getattr(o, "notes", None) != getattr(n, "notes", None):
            parts.append("notes updated" if n.notes else "notes removed")
        if (o.checked is None) != (n.checked is None):
            parts.append(_check_words(n.checked))
        if parts:
            events.append(
                SemanticEvent(
                    "evidence_changed",
                    f'Evidence "{_cited(n)}" on {_name(n.target_id)}/{n.attribute}: {"; ".join(parts)}',
                    path,
                    target_id=n.target_id,
                )
            )
    return events


def _diff_mappings(
    old: MappingRegistry | None,
    new: MappingRegistry | None,
    path: str,
) -> list[SemanticEvent]:
    old_entries = old.entries if old else []
    new_entries = new.entries if new else []
    added, removed, _ = _keyed_diff(
        old_entries,
        new_entries,
        key=lambda m: (m.l2_id, m.l3_view, m.l3_id),
    )
    events: list[SemanticEvent] = []
    for m in added:
        events.append(
            SemanticEvent(
                "mapping_added",
                f"Put {_name(m.l2_id)} in the {m.l3_view} view",
                path,
                target_id=m.l2_id,
            )
        )
    for m in removed:
        events.append(
            SemanticEvent(
                "mapping_removed",
                f"Took {_name(m.l2_id)} out of the {m.l3_view} view",
                path,
                target_id=m.l2_id,
            )
        )
    gone, back, _ = _keyed_diff(
        old.left_out if old else [], new.left_out if new else [], key=lambda x: (x.l2_id, x.l3_view),
    )
    for x in gone:
        why = f": {_truncate(x.rationale, 50)}" if x.rationale else ""
        events.append(SemanticEvent(
            "left_out_of_view", f"Left {_name(x.l2_id)} out of the {x.l3_view} view{why}", path, target_id=x.l2_id,
        ))
    for x in back:
        events.append(SemanticEvent(
            "put_back_in_view", f"Put {_name(x.l2_id)} back in the {x.l3_view} view", path, target_id=x.l2_id,
        ))
    return events


def _diff_challenges(
    old: ChallengeLog | None,
    new: ChallengeLog | None,
    path: str,
) -> list[SemanticEvent]:
    old_entries = old.entries if old else []
    new_entries = new.entries if new else []
    added, removed, changed = _keyed_diff(old_entries, new_entries, key=lambda c: c.id)
    events: list[SemanticEvent] = []
    for c in added:
        suffix = f"/{c.attribute}" if c.attribute else ""
        events.append(
            SemanticEvent(
                "challenge_opened",
                f"Opened challenge on {_name(c.target_id)}{suffix}: {_truncate(c.statement, 40)}",
                path,
                target_id=c.target_id,
            )
        )
    for c in removed:
        events.append(
            SemanticEvent(
                "challenge_removed",
                f"Removed challenge {_id_short(c.id)}",
                path,
            )
        )
    for o, n in changed:
        if o.state != n.state:
            if n.state == "open" and o.state != "open":
                events.append(
                    SemanticEvent(
                        "challenge_reopened",
                        f"Reopened challenge {_id_short(n.id)}",
                        path,
                    )
                )
            else:
                events.append(
                    SemanticEvent(
                        "challenge_resolved",
                        f"Resolved challenge {_id_short(n.id)}: {o.state} → {n.state}",
                        path,
                    )
                )
        if len(o.conversation) != len(n.conversation):
            delta = len(n.conversation) - len(o.conversation)
            if delta > 0:
                events.append(
                    SemanticEvent(
                        "challenge_turns_added",
                        f"Added {delta} turn(s) to challenge {_id_short(n.id)}",
                        path,
                    )
                )
    return events


def _summarise_log_entry(entry, kind: str) -> str:
    statement = getattr(entry, "statement", None) or ""
    verb = {
        "assumption": "Logged assumption",
        "decision": "Logged decision",
        "signoff": "Recorded sign-off",
        "question": "Logged question",
        "exclusion": "Logged exclusion",
        "prediction": "Logged prediction",
    }.get(kind, "Added")
    target_id = getattr(entry, "target_id", None)
    about = f" about {_name(target_id)}" if target_id else ""  # with no target it is about the model
    return f"{verb}{about}: {_truncate(statement, 60)}"


def _make_log_differ(kind: str):
    def _diff(old, new, path):
        old_entries = old.entries if old else []
        new_entries = new.entries if new else []
        added, removed, _ = _keyed_diff(old_entries, new_entries, key=lambda e: e.id)
        events: list[SemanticEvent] = []
        for e in added:
            events.append(
                SemanticEvent(
                    f"{kind}_added",
                    _summarise_log_entry(e, kind),
                    path,
                    target_id=getattr(e, "target_id", None),
                )
            )
        for e in removed:
            events.append(
                SemanticEvent(
                    f"{kind}_removed",
                    f"Removed {kind} {_id_short(e.id)}",
                    path,
                )
            )
        return events

    return _diff


def _diff_sessions(old: SessionLog | None, new: SessionLog | None, path: str) -> list[SemanticEvent]:
    """What changed in the sessions: one started, an activity added to one, answers revealed, one closed."""
    before = {s.id: s for s in (old.entries if old else [])}
    events: list[SemanticEvent] = []
    for s in new.entries if new else []:
        was = before.pop(s.id, None)
        if was is None:
            events.append(SemanticEvent("session_added", f"Started session: {_truncate(s.title, 60)}", path))
        had = {a.id: a for a in (was.activities if was else [])}
        for a in s.activities:
            if a.id not in had:
                events.append(SemanticEvent("session_activity_added", f"Added activity to session {_truncate(s.title, 40)}: "
                                            f"{_truncate(a.title, 60)}", path))
            elif a.revealed_at is not None and had[a.id].revealed_at is None:
                events.append(SemanticEvent("session_activity_revealed", f"Revealed the answers of: {_truncate(a.title, 60)}",
                                            path))
        if was is not None and was.phase != s.phase:
            events.append(SemanticEvent("session_phase_changed", f"Session {_truncate(s.title, 60)}: {s.phase}", path))
    events += [SemanticEvent("session_removed", f"Removed session {_id_short(s.id)}", path) for s in before.values()]
    return events


def _diff_contributions(old: ContributionLog | None, new: ContributionLog | None, path: str) -> list[SemanticEvent]:
    """Answers recorded in a session, and answers closed. What an answer says is the session's to show (an
    activity may not be revealed yet), so an event says only that there is one and what it is about."""
    before = {c.id: c for c in (old.entries if old else [])}
    events: list[SemanticEvent] = []
    for c in new.entries if new else []:
        was = before.pop(c.id, None)
        about = f" about {_name(c.target_id)}" if c.target_id else ""
        if was is None:
            events.append(SemanticEvent("contribution_added", f"Recorded an answer in a session{about}", path,
                                        target_id=c.target_id))
        elif c.closed is not None and was.closed is None:
            events.append(SemanticEvent("contribution_closed", f"Answer {_id_short(c.id)}{about}: {c.closed.outcome}",
                                        path, target_id=c.target_id))
    events += [SemanticEvent("contribution_removed", f"Removed contribution {_id_short(c.id)}", path)
               for c in before.values()]
    return events


def _diff_references(
    old: ReferenceLibrary | None,
    new: ReferenceLibrary | None,
    path: str,
) -> list[SemanticEvent]:
    old_entries = old.entries if old else []
    new_entries = new.entries if new else []
    added, removed, _ = _keyed_diff(old_entries, new_entries, key=lambda r: r.bibkey)
    events: list[SemanticEvent] = []
    for r in added:
        events.append(
            SemanticEvent(
                "reference_added",
                f'Added reference "{r.bibkey}": {_truncate(r.title, 50)}',
                path,
            )
        )
    for r in removed:
        events.append(
            SemanticEvent(
                "reference_removed",
                f'Removed reference "{r.bibkey}"',
                path,
            )
        )
    return events


def _step_name(recipe: Any, step: Any) -> str:
    return f"{recipe.name}/{step.name}"


def _diff_recipe(old: Any, new: Any, path: str) -> list[SemanticEvent]:
    """A recipe's file: each step added, removed or changed, naming what of it changed, and what happened
    to a person's check of it. A change to a step's code is a change to its file under ``data/steps/``."""
    old_steps = {s.id: s for s in (old.steps if old else [])}
    new_steps = {s.id: s for s in (new.steps if new else [])}
    events: list[SemanticEvent] = []
    for step_id, step in new_steps.items():
        if step_id not in old_steps:
            events.append(SemanticEvent("step_added", f"Added step {_step_name(new, step)} ({step.run})", path,
                                        target_id=step_id))
    for step_id, step in old_steps.items():
        if step_id not in new_steps:
            events.append(SemanticEvent("step_removed", f"Removed step {_step_name(old, step)}", path,
                                        target_id=step_id))
    parts = {"name": "its name", "run": "the function it runs", "inputs": "what it reads", "params": "its settings",
             "key": "its key", "checks": "its checks", "keep": "whether its result is kept",
             "rationale": "the reason for it", "origin": "its origin", "source_id": "what produced it"}
    for step_id in old_steps.keys() & new_steps.keys():
        was, now = old_steps[step_id], new_steps[step_id]
        changed = [words for field_, words in parts.items() if getattr(was, field_) != getattr(now, field_)]
        if changed:
            events.append(SemanticEvent("step_changed", f"Changed step {_step_name(new, now)}: {', '.join(changed)}",
                                        path, target_id=step_id, details={"changed": changed}))
        if was.checked != now.checked:
            events.append(SemanticEvent("step_check_changed", f"Step {_step_name(new, now)}: "
                                        f"{_check_words(now.checked)}", path, target_id=step_id))
    was_out, now_out = set(old.outputs if old else []), set(new.outputs if new else [])
    if new is not None and was_out != now_out:
        events.append(SemanticEvent("recipe_outputs_changed",
                                    f"Recipe {new.name}: outputs are now {', '.join(new.outputs) or 'none'}", path))
    return events


def _diff_bindings(old: Any, new: Any, path: str) -> list[SemanticEvent]:
    """The bindings' file: each binding made, removed or changed (naming what of it changed), and what
    happened to a person's check of it. A binding is named by what it reads as the file stores it."""
    def said(b: Any) -> str:
        return f"column {b.column} of {b.dataset_id}" + (f" ({b.units})" if b.units else "")

    was_all = {b.id: b for b in (old.bindings if old else [])}
    now_all = {b.id: b for b in (new.bindings if new else [])}
    events: list[SemanticEvent] = []
    for binding_id, b in now_all.items():
        if binding_id not in was_all:
            events.append(SemanticEvent("binding_added", f"Bound {_name(b.factor_id)} to {said(b)}", path,
                                        target_id=binding_id))
    for binding_id, b in was_all.items():
        if binding_id not in now_all:
            events.append(SemanticEvent("binding_removed", f"Removed the binding of {_name(b.factor_id)} to {said(b)}",
                                        path, target_id=binding_id))
    parts = {"factor_id": "its factor", "attribute": "which of the factor's values", "dataset_id": "the data it reads",
             "column": "its column", "units": "its units", "rationale": "the reason for it", "origin": "its origin",
             "source_id": "what produced it"}
    for binding_id in was_all.keys() & now_all.keys():
        was, now = was_all[binding_id], now_all[binding_id]
        changed = [words for field_, words in parts.items() if getattr(was, field_) != getattr(now, field_)]
        if changed:
            summary = f"Changed the binding of {_name(now.factor_id)} to {said(now)}: {', '.join(changed)}"
            events.append(SemanticEvent("binding_changed", summary, path, target_id=binding_id,
                                        details={"changed": changed}))
        if was.checked != now.checked:
            events.append(SemanticEvent("binding_check_changed", f"Binding of {_name(now.factor_id)}: "
                                        f"{_check_words(now.checked)}", path, target_id=binding_id))
    return events


def _differ_for(
    path: str, registry: dict[str, tuple[type[BaseModel], Callable]],
) -> tuple[type[BaseModel], Callable] | None:
    """The model and differ for a changed file: one of the registry's, or a recipe's (one file each)."""
    if path in registry:
        return registry[path]
    if path.startswith(_RECIPES) and path.endswith(".yaml"):
        from latris.schema.recipes import Recipe

        return Recipe, _diff_recipe
    return None


# ---------- registry ----------

def _rel(attr: str) -> str:
    """A ``ProjectPaths`` path relative to the project root, posix (git's form)."""
    return getattr(ProjectPaths(Path()), attr).as_posix()


# Paths are stored as posix (forward-slash) to match git's output.
DIFF_REGISTRY: list[tuple[str, type[BaseModel], Callable]] = [
    (_rel("project_yaml"), ProjectFoundation, _diff_project),
    (_rel("conceptual_yaml"), Substrate, _diff_substrate),
    (_rel("mappings_yaml"), MappingRegistry, _diff_mappings),
    (_rel("descriptions_yaml"), DescriptionSet, _diff_attribute_set),
    (_rel("confidence_yaml"), ConfidenceSet, _diff_attribute_set),
    (_rel("polarity_yaml"), PolaritySet, _diff_attribute_set),
    (_rel("evidence_yaml"), EvidenceLog, _diff_evidence),
    (_rel("challenges_yaml"), ChallengeLog, _diff_challenges),
    (_rel("references_yaml"), ReferenceLibrary, _diff_references),
    (_rel("assumptions_yaml"), AssumptionLog, _make_log_differ("assumption")),
    (_rel("decisions_yaml"), DecisionLog, _make_log_differ("decision")),
    (_rel("signoffs_yaml"), SignoffLog, _make_log_differ("signoff")),
    (_rel("sessions_yaml"), SessionLog, _diff_sessions),
    (_rel("contributions_yaml"), ContributionLog, _diff_contributions),
    (_rel("questions_yaml"), QuestionLog, _make_log_differ("question")),
    (_rel("exclusions_yaml"), ExclusionLog, _make_log_differ("exclusion")),
    (_rel("predictions_yaml"), PredictionLog, _make_log_differ("prediction")),
    (_rel("data_bindings_yaml"), BindingRegister, _diff_bindings),
]


# ---------- engine ----------

_RECIPES = _rel("data_recipes_dir") + "/"  # each recipe is a file of its own under it

# Not changes to the model: latris's own bookkeeping (versions, checkpoints) and generated exports.
_NOT_THE_MODEL = (f"{STATE_DIR_NAME}/", _rel("reports_dir") + "/")


def _is_model_file(path: str) -> bool:
    return not path.startswith(_NOT_THE_MODEL)


def _file_at_commit(root: Path, sha: str, relpath: str) -> str | None:
    """Raw file content at ``sha``, or ``None`` if the file didn't exist there."""
    try:
        return git.show_file(root, sha, relpath)
    except git.GitError:
        return None


def _load_at(
    root: Path,
    sha: str | None,
    relpath: str,
    model_cls: type[BaseModel],
) -> BaseModel | None:
    """Load and validate the given path at a commit (or working tree if sha is None)."""
    if sha is None:
        file_path = root / relpath
        if not file_path.exists():
            return None
        return load_model(model_cls, file_path)
    content = _file_at_commit(root, sha, relpath)
    if content is None:
        return None
    return load_model_from_string(model_cls, content)


def _changed_files_between(root: Path, base: str, head: str) -> list[tuple[str, str]]:
    """Return (status, posix_path) pairs — status is A/M/D/R..."""
    return _parse_name_status_z(git.changed_between(root, base, head))


def _working_tree_changes(root: Path) -> list[tuple[str, str]]:
    """Return (status, posix_path) pairs for working-tree + index changes vs HEAD."""
    status = git.status_text(root)
    out: list[tuple[str, str]] = []
    # Each record is "XY path\0" — X is index, Y is worktree; both space means clean.
    # A rename or copy is "XY new\0old\0": the source path is its own chunk,
    # with no status in front, so skip it rather than read it as a record.
    chunks = status.split("\x00")
    i = 0
    while i < len(chunks):
        chunk = chunks[i]
        i += 1
        if len(chunk) < 4:
            continue
        xy = chunk[:2]
        path = chunk[3:]
        if "R" in xy or "C" in xy:
            i += 1
            out.append((xy.strip()[0], path))
            continue
        status = xy.strip() or "?"
        out.append((status, path))
    return out


def _parse_name_status_z(stream: str) -> list[tuple[str, str]]:
    tokens = [t for t in stream.split("\x00") if t]
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        status = tokens[i]
        if status.startswith(("R", "C")) and i + 2 < len(tokens):
            # Renames/copies have two following paths; keep the destination.
            out.append((status[0], tokens[i + 2]))
            i += 3
            continue
        if i + 1 < len(tokens):
            out.append((status, tokens[i + 1]))
        i += 2
    return out


def _labels(root: Path, *substrates: Substrate | None) -> dict[str, str]:
    """What to call each thing an event can be about: factor labels and "From → To" link names across the
    states compared (the later state wins), over the names of everything else an entry can be about
    (a source, a dataset, a result, a finding) as the project has them now."""
    out: dict[str, str] = {}
    try:
        from latris.operations.targets import names

        out.update(names(root))
    except Exception:  # noqa: BLE001 - a file that doesn't load mustn't stop the diff that would show why
        pass
    for sub in substrates:
        if sub is None:
            continue
        nodes = {e.id: e.label for e in sub.entities}
        out.update(nodes)
        out.update({e.id: f"{nodes.get(e.from_id, '?')} → {nodes.get(e.to_id, '?')}" for e in sub.edges})
    return out


def diff_commits(root: Path, base: str, head: str) -> list[SemanticEvent]:
    conceptual = _rel("conceptual_yaml")
    token = _LABELS.set(_labels(
        root, _load_at(root, base, conceptual, Substrate), _load_at(root, head, conceptual, Substrate),
    ))
    try:
        return _diff_commits(root, base, head)
    finally:
        _LABELS.reset(token)


def _diff_commits(root: Path, base: str, head: str) -> list[SemanticEvent]:
    events: list[SemanticEvent] = []
    registry = {p: (cls, fn) for p, cls, fn in DIFF_REGISTRY}
    for status, path in _changed_files_between(root, base, head):
        if not _is_model_file(path):
            continue
        differ = _differ_for(path, registry)
        if differ is not None:
            cls, fn = differ
            old = None if status == "A" else _load_at(root, base, path, cls)
            new = None if status == "D" else _load_at(root, head, path, cls)
            events.extend(fn(old, new, path))
        else:
            events.append(
                SemanticEvent(
                    "file_changed",
                    f"{status} {path}",
                    path,
                )
            )
    return events


def diff_working_tree(root: Path) -> list[SemanticEvent]:
    conceptual = _rel("conceptual_yaml")
    token = _LABELS.set(_labels(
        root, _load_at(root, "HEAD", conceptual, Substrate), _load_at(root, None, conceptual, Substrate),
    ))
    try:
        return _diff_working_tree(root)
    finally:
        _LABELS.reset(token)


def _diff_working_tree(root: Path) -> list[SemanticEvent]:
    events: list[SemanticEvent] = []
    registry = {p: (cls, fn) for p, cls, fn in DIFF_REGISTRY}
    for status, path in _working_tree_changes(root):
        if not _is_model_file(path):
            continue
        differ = _differ_for(path, registry)
        if differ is not None:
            cls, fn = differ
            is_new = status in ("A", "?", "??")
            old = None if is_new else _load_at(root, "HEAD", path, cls)
            new = _load_at(root, None, path, cls)
            events.extend(fn(old, new, path))
        else:
            events.append(
                SemanticEvent(
                    "file_changed",
                    f"{status} {path}",
                    path,
                )
            )
    return events


def read_log(root: Path, limit: int = 20) -> list[dict[str, str]]:
    """Return the last ``limit`` commits as dicts with sha, subject, iso_date, author."""
    fmt = "%H%x1f%s%x1f%aI%x1f%an"
    out: list[dict[str, str]] = []
    for line in git.log_text(root, fmt, limit=limit).strip().split("\n"):
        if not line:
            continue
        parts = line.split("\x1f")
        if len(parts) < 4:
            continue
        sha, subject, iso_date, author = parts[:4]
        out.append(
            {
                "sha": sha,
                "subject": subject,
                "date": iso_date,
                "author": author,
            }
        )
    return out
