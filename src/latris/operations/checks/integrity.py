"""Does every pointer in the project resolve? One read-only pass.

The schema validates each file's *shape*; this checks the relationships
*between* files — the part a hand edit, a bad merge or a partial apply can
break while every file still loads. It never writes.

Severities:

- ``error`` — the project says something that can't be true: a link to a
  node that isn't there, a citation of a source that isn't in the library,
  two nodes sharing a label. Blocks ``latris gate communicate``.
- ``warning`` — a provenance or audit pointer that doesn't resolve or names
  the wrong kind of record (``source_id`` vs ``origin``), or a stored
  extract over the length limit. Worth fixing; doesn't block.
- ``info`` — history pointing at something since removed: a challenge,
  question, signoff, assumption, decision or finding about a deleted node
  or link. Expected after a removal; listed so a reviewer isn't surprised.

``source_id`` follows the origin → record table in
``docs/engineering/SCHEMA_NOTES.md``: ``ai-proposed`` → an AI interaction,
``data-derived`` → an analysis run, ``human-elicited`` → a session, ``human-direct`` → none. ``mixed`` may point at any of the three;
``imported`` may carry the source project's pointer, which needn't resolve
here.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ConfigDict, with_config

from latris.operations._words import a_or_an
from latris.operations.provenance import load_entries, save_entries
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import iter_jsonl, load_model, load_model_or_default, load_raw
from latris.schema.ids import parse_id
from latris.schema.origins import NOT_HERE, kind_of_source, kinds_for, origin_kind

if TYPE_CHECKING:
    from latris.schema import Substrate

Severity = Literal["error", "warning", "info"]



@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class IntegrityProblem:
    severity: Severity
    # e.g. dangling_edge_endpoint | dangling_target | unknown_bibkey | unknown_dataset | duplicate_label
    # | duplicate_edge | duplicate_id | malformed_id | source_mismatch | dangling_source
    # | dangling_supersedes | extract_too_long | audit_target_removed | unknown_target
    kind: str
    message: str
    where: str  # project-relative file the problem lives in
    ids: list[str] = field(default_factory=list)


@dataclass
class IntegrityReport:
    problems: list[IntegrityProblem]

    @property
    def errors(self) -> list[IntegrityProblem]:
        return [p for p in self.problems if p.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors


def _rel(paths: ProjectPaths, path: Path) -> str:
    try:
        return path.relative_to(paths.root).as_posix()
    except ValueError:
        return str(path)


def _entries(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = load_raw(path)
    rows = data.get("entries") if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _jsonl_ids(cls: type, path: Path) -> set[str]:
    return {rec.id for rec in iter_jsonl(cls, path)} if path.exists() else set()


@dataclass
class _Pass:
    """One pass over the project: what the checks read, and the problems they find."""

    paths: ProjectPaths
    substrate: Substrate
    problems: list[IntegrityProblem] = field(default_factory=list)
    # The provenance records a source_id can point at, by kind (see ``_source_records``).
    records: dict[str, set[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.entity_ids = {e.id for e in self.substrate.entities}
        self.element_ids = self.entity_ids | {e.id for e in self.substrate.edges}
        self.label_of = {e.id: e.label for e in self.substrate.entities}

    def add(self, severity: Severity, kind: str, message: str, where: Path, ids: Iterable[str] = ()) -> None:
        self.problems.append(IntegrityProblem(severity, kind, message, _rel(self.paths, where), list(ids)))

    def missing(self, ids: Iterable[Any]) -> list[str]:
        """Those of *ids* that name no node or link in the model, sorted."""
        return sorted({str(i) for i in ids if i and i not in self.element_ids})

    def check_source(self, origin: str | None, source_id: str | None, where: Path, owner: str) -> None:
        """Does *owner*'s ``source_id`` point at the kind of record its ``origin`` says it should?"""
        if not source_id or origin is None:
            return
        if origin in NOT_HERE:
            return  # the source project's pointer; needn't resolve here
        records = self.records
        allowed = [k.id_kind for k in kinds_for(origin)]  # read from the registry (schema/origins.py)
        if any(source_id in records.get(k, set()) for k in allowed):
            return
        # What the pointer names: a record this project holds, or failing that the kind its ID says.
        named = kind_of_source(source_id)
        actual = next((k for k, ids in records.items() if source_id in ids), named.id_kind if named else None)
        if actual is not None and actual not in allowed:
            self.add("warning", "source_mismatch",
                     f"{owner} is {origin} but its source_id is {_words(actual)} ({source_id})",
                     where, [source_id])
        elif not allowed:
            self.add("warning", "source_mismatch",
                     f"{owner} is {origin} but carries source_id {source_id}", where, [source_id])
        else:
            wanted = " or ".join(_words(k) for k in allowed)
            self.add("warning", "dangling_source",
                     f"{owner} ({origin}) points at {source_id}, which isn't a record of {wanted} here",
                     where, [source_id])


def check_integrity(*, root: Path | None = None) -> IntegrityReport:
    """Check every cross-file pointer in the project. Read-only."""
    from latris.schema import Substrate

    paths = require_project(root)
    check = _Pass(paths, load_model(Substrate, paths.conceptual_yaml))
    _check_ids(check)
    _check_duplicate_labels(check)
    _check_edges(check)
    check.records = _source_records(paths)
    for item in [*check.substrate.entities, *check.substrate.edges]:
        check.check_source(item.origin, item.source_id, paths.conceptual_yaml, item.id)
    _check_stores(check)
    _check_mappings(check)
    _check_views(check)
    _check_evidence(check)
    _check_findings(check)
    _check_audit_logs(check)
    _check_thresholds(check)
    _check_bindings(check)
    _check_old_session_records(check)
    return IntegrityReport(check.problems)


def _check_old_session_records(check: _Pass) -> None:
    """Say plainly when the project still holds session records in a shape Latris no longer reads: they are
    not converted (docs/engineering/SESSIONS.md), and nothing else would mention them."""
    from latris.operations import session_file

    paths = check.paths
    if session_file.old_shape(paths):
        check.add("warning", "old_session_record",
                  "provenance/sessions.yaml holds sessions in an older shape (a date, attendees and notes), which "
                  "Latris no longer reads and doesn't convert: they appear nowhere. Remove the file (git keeps "
                  "its history) to record sessions with `latris session start`.", paths.sessions_yaml)
    for old in paths.old_session_records:
        holds = old.is_file() and bool(_entries(old)) or old.is_dir() and any(old.iterdir())
        if holds:
            check.add("warning", "old_session_record",
                      f"{_rel(paths, old)} holds elicitation sessions from before `latris session` replaced "
                      "`latris elicit`: Latris no longer reads them and doesn't convert them. They can be removed "
                      "(git keeps their history).", old)


# ── Substrate: IDs, endpoints, duplicates ───────────────────────────────


def _check_ids(check: _Pass) -> None:
    substrate, conceptual = check.substrate, check.paths.conceptual_yaml
    for expected, items in (("node", substrate.entities), ("edge", substrate.edges)):
        for item in items:
            try:
                kind, _ = parse_id(item.id)
            except ValueError as exc:
                check.add("error", "malformed_id", f"{expected} ID isn't valid: {exc}", conceptual, [item.id])
                continue
            if kind != expected:
                check.add("error", "malformed_id", f"{expected} has {a_or_an(repr(kind))} ID: {item.id}", conceptual,
                          [item.id])

    for dup, n in Counter([e.id for e in substrate.entities] + [e.id for e in substrate.edges]).items():
        if n > 1:
            check.add("error", "duplicate_id", f"ID used {n} times: {dup}", conceptual, [dup])


def _check_duplicate_labels(check: _Pass) -> None:
    by_label: dict[str, list[str]] = {}
    for e in check.substrate.entities:
        by_label.setdefault(" ".join(e.label.split()).casefold(), []).append(e.id)
    for ids in by_label.values():
        if len(ids) > 1:
            check.add("error", "duplicate_label",
                      f'{len(ids)} nodes are called "{check.label_of[ids[0]]}" — a label can address only one',
                      check.paths.conceptual_yaml, ids)


def _check_edges(check: _Pass) -> None:
    label_of, conceptual = check.label_of, check.paths.conceptual_yaml
    seen_edges: dict[tuple[str, str, str], str] = {}
    for edge in check.substrate.edges:
        missing = [end for end in (edge.from_id, edge.to_id) if end not in check.entity_ids]
        if missing:
            check.add("error", "dangling_edge_endpoint",
                      f"link {edge.id} joins a node that isn't there: {', '.join(missing)}", conceptual, [edge.id])
        key = (edge.from_id, edge.to_id, edge.kind)
        if key in seen_edges:
            check.add("error", "duplicate_edge",
                      f'two {edge.kind} links "{label_of.get(edge.from_id, edge.from_id)}" → '
                      f'"{label_of.get(edge.to_id, edge.to_id)}"',
                      conceptual, [seen_edges[key], edge.id])
        else:
            seen_edges[key] = edge.id


def _source_records(paths: ProjectPaths) -> dict[str, set[str]]:
    """The provenance records a ``source_id`` can point at, by kind."""
    from latris.operations.origins import origin_record_ids

    return origin_record_ids(paths)


def _words(id_kind: str) -> str:
    kind = origin_kind(id_kind)
    return kind.words if kind else id_kind


# ── The files that point at the substrate ───────────────────────────────


def _check_stores(check: _Pass) -> None:
    """Attribute, parameter and role stores."""
    paths = check.paths
    store_files: list[Path] = []
    for directory in (paths.attributes_dir, paths.parameters_dir, paths.roles_dir):
        if directory.is_dir():
            store_files.extend(sorted(directory.glob("*.yaml")))
    for path in store_files:
        dangling = check.missing(r.get("target_id") for r in _entries(path))
        if dangling:
            check.add("error", "dangling_target",
                      f"{len(dangling)} row(s) describe a node or link that isn't there", path, dangling)
        for r in _entries(path):
            check.check_source(r.get("origin"), r.get("source_id"), path, str(r.get("target_id")))


def _check_mappings(check: _Pass) -> None:
    mappings = check.paths.mappings_yaml
    if not mappings.exists():
        return
    raw = load_raw(mappings)
    left_out = raw.get("left_out") if isinstance(raw, dict) else None
    rows = [*_entries(mappings), *(r for r in (left_out or []) if isinstance(r, dict))]
    dangling = check.missing(r.get("l2_id") for r in rows)
    if dangling:
        check.add("error", "dangling_target",
                  f"{len(dangling)} mapping(s) map a node or link that isn't there", mappings, dangling)


def _check_views(check: _Pass) -> None:
    if not check.paths.views_dir.is_dir():
        return
    for path in sorted(check.paths.views_dir.glob("*.yaml")):
        data = load_raw(path)
        if not isinstance(data, dict):
            continue
        listed = [*(data.get("entity_ids") or []), *(data.get("edge_ids") or [])]
        dangling = sorted({i for i in listed if i not in check.element_ids})
        if dangling:
            check.add("error", "dangling_target",
                      f"view lists {len(dangling)} node(s)/link(s) that aren't there", path, dangling)


def _check_evidence(check: _Pass) -> None:
    """Citations, and the reference library and datasets they cite."""
    from latris.schema import DatasetLibrary, ReferenceLibrary
    from latris.schema.references import SNAPSHOT_EXTRACT_MAX

    paths = check.paths
    evidence = paths.evidence_yaml
    library = load_model_or_default(ReferenceLibrary, paths.references_yaml)
    bibkeys = {r.bibkey for r in library.entries}
    ev_rows = _entries(evidence)
    # A citation can be on anything an entry can be about that has a claim to support, not only a
    # factor or a link.
    present = _present_targets(paths, check.element_ids)
    dangling = sorted({str(r["target_id"]) for r in ev_rows if r.get("target_id") and r["target_id"] not in present})
    if dangling:
        check.add("error", "dangling_target",
                  f"{len(dangling)} citation target(s) aren't in the model", evidence, dangling)
    unknown = sorted({str(r["bibkey"]) for r in ev_rows if r.get("bibkey") and r["bibkey"] not in bibkeys})
    if unknown:
        check.add("error", "unknown_bibkey",
                  f"cited source(s) not in the reference library: {', '.join(unknown)}", evidence, unknown)
    datasets = {d.id for d in load_model_or_default(DatasetLibrary, paths.data_datasets_yaml).entries}
    unknown = sorted({str(r["dataset_id"]) for r in ev_rows if r.get("dataset_id") and r["dataset_id"] not in datasets})
    if unknown:
        check.add("error", "unknown_dataset",
                  f"evidence names a dataset that isn't registered: {', '.join(unknown)}", evidence, unknown)
    for r in ev_rows:
        check.check_source(r.get("origin"), r.get("source_id"), evidence,
                           f"citation of {r.get('bibkey') or r.get('dataset_id')}")

    for ref in library.entries:
        snap = ref.source_snapshot
        if snap is not None and snap.extract and len(snap.extract) > SNAPSHOT_EXTRACT_MAX:
            check.add("warning", "extract_too_long",
                      f"{ref.bibkey}: stored extract is {len(snap.extract)} characters (limit {SNAPSHOT_EXTRACT_MAX})",
                      paths.references_yaml, [ref.bibkey])


def _check_findings(check: _Pass) -> None:
    from latris.schema import Finding

    path = check.paths.findings_jsonl
    findings = list(iter_jsonl(Finding, path)) if path.exists() else []
    finding_ids = {f.id for f in findings}
    for f in findings:
        missing = [s for s in f.supersedes if s not in finding_ids]
        if missing:
            check.add("warning", "dangling_supersedes",
                      f"finding {f.id} supersedes finding(s) that aren't recorded: {', '.join(missing)}",
                      path, missing)
        gone = [t for t in f.target_ids if t not in check.element_ids]
        if gone:
            check.add("info", "audit_target_removed",
                      f"finding {f.id} is about node(s)/link(s) since removed", path, gone)
        check.check_source(f.origin, f.source_id, path, f"finding {f.id}")


def _audit_logs(paths: ProjectPaths) -> list[tuple[Any, Path, str]]:
    """The entry logs kept as history when their target goes: (entry model, file, what a row is called).
    Evidence is not one: it describes its target and goes with it (``_check_evidence``)."""
    from latris.schema import ENTRY_KINDS

    order = ("challenge", "question", "signoff", "assumption", "decision")
    kinds = {k.name: k for k in ENTRY_KINDS}
    return [(kinds[name].model, getattr(paths, kinds[name].file), name) for name in order]


def _is_target_id(target_id: str) -> bool:
    """Is this a well-formed ID of a kind an entry can be about (``schema/targets.py``)?"""
    from latris.schema.targets import kind_of_id

    try:
        parse_id(target_id)
    except ValueError:
        return False
    return kind_of_id(target_id) is not None


def _present_targets(paths: ProjectPaths, element_ids: set[str]) -> set[str]:
    """The ID of everything an entry can be about that is in the project now (``schema/targets.py``).

    Read leniently, as the rest of this check reads: a malformed file is this check's to report, not to
    stop on."""
    from latris.schema import Finding

    present = set(element_ids)
    present.update(str(r["l3_id"]) for r in _entries(paths.mappings_yaml) if r.get("l3_id"))
    present.update(str(r["id"]) for r in _entries(paths.milestones_yaml) if r.get("id"))
    present.update(_jsonl_ids(Finding, paths.findings_jsonl))
    present.update(str(r["id"]) for r in _entries(paths.references_yaml) if r.get("id"))
    present.update(str(r["id"]) for r in _entries(paths.data_datasets_yaml) if r.get("id"))
    if paths.analysis_runs_jsonl.exists():
        from latris.schema.analysis import AnalysisRun

        present.update(_jsonl_ids(AnalysisRun, paths.analysis_runs_jsonl))
    if paths.lineage_node_yaml.exists():
        node = load_raw(paths.lineage_node_yaml)
        if isinstance(node, dict) and node.get("id"):
            present.add(str(node["id"]))
    if paths.parameters_dir.is_dir():
        for file in sorted(paths.parameters_dir.glob("*-scenarios.yaml")):
            held = load_raw(file)
            saved = held.get("scenarios") if isinstance(held, dict) else None
            present.update(str(s["id"]) for s in saved or [] if isinstance(s, dict) and s.get("id"))
    if paths.tests_yaml.exists():
        held = load_raw(paths.tests_yaml)
        tests = held.get("tests") if isinstance(held, dict) else None
        present.update(str(t["id"]) for t in tests or [] if isinstance(t, dict) and t.get("id"))
    present.update(str(t["id"]) for t in _thresholds(paths) if t.get("id"))
    present.update(str(b["id"]) for b in _bindings(paths) if b.get("id"))
    present.update(_step_ids(paths))
    return present


def _step_ids(paths: ProjectPaths) -> set[str]:
    """The ID of every step of every recipe as stored, read leniently."""
    found: set[str] = set()
    if paths.data_recipes_dir.is_dir():
        for file in sorted(paths.data_recipes_dir.glob("*.yaml")):
            held = load_raw(file)
            steps = held.get("steps") if isinstance(held, dict) else None
            found.update(str(s["id"]) for s in steps or [] if isinstance(s, dict) and s.get("id"))
    return found


def _thresholds(paths: ProjectPaths) -> list[dict[str, Any]]:
    """The project's decision thresholds as stored, read leniently."""
    held = load_raw(paths.project_yaml) if paths.project_yaml.exists() else None
    rows = held.get("decision_thresholds") if isinstance(held, dict) else None
    return [t for t in rows or [] if isinstance(t, dict)]


def _check_thresholds(check: _Pass) -> None:
    """A decision threshold is about a factor of the model: one whose factor has been removed is kept (it
    is what the person said the decision turns on) and listed, so it is moved to another factor or removed."""
    for t in _thresholds(check.paths):
        if t.get("factor_id") not in check.element_ids:
            check.add("warning", "threshold_factor_removed",
                      "a decision threshold is about a factor that is no longer in the model "
                      "(`latris threshold remove`, or add it again on the factor that replaced it)",
                      check.paths.project_yaml, [str(t.get("id"))])


def _bindings(paths: ProjectPaths) -> list[dict[str, Any]]:
    """The project's bindings as stored, read leniently."""
    held = load_raw(paths.data_bindings_yaml) if paths.data_bindings_yaml.exists() else None
    rows = held.get("bindings") if isinstance(held, dict) else None
    return [b for b in rows or [] if isinstance(b, dict)]


def _check_bindings(check: _Pass) -> None:
    """A binding says a column of some data measures a factor. One whose factor is gone, or whose data is
    gone (the dataset removed, the step removed or no longer an output of its recipe), is kept (it is what
    the person said) and listed, a warning, so it is made again or removed: nothing reads it. One whose
    data no longer has the column is an error: an analysis of that data stops on it. An output never run
    yet has no columns to compare, and is left alone."""
    from latris.operations import bindings as binding_ops

    where = check.paths.data_bindings_yaml
    for b in _bindings(check.paths):
        ids, data, column = [str(b.get("id"))], str(b.get("dataset_id") or ""), str(b.get("column") or "")
        if b.get("factor_id") not in check.element_ids:
            check.add("warning", "binding_factor_removed",
                      "a binding is of a factor that is no longer in the model (`latris data binding remove`, "
                      "or bind the factor that replaced it)", where, ids)
        name = binding_ops.dataset_name(check.paths, data)
        if name is None:
            check.add("warning", "binding_data_removed",
                      f"a binding reads column {column!r} of data that is no longer there: the dataset was "
                      "removed, or the step was removed or is no longer an output of its recipe "
                      "(`latris data bind` it to what replaced it, or `latris data binding remove`)", where, ids)
            continue
        columns = binding_ops.columns_of(check.paths, data)
        if columns is not None and column not in columns:
            check.add("error", "binding_column_missing",
                      f"a binding reads column {column!r} of {name}, which no longer has it (its columns: "
                      f"{', '.join(columns) or 'none'}): `latris data bind` the factor to the column that "
                      "holds it now, or `latris data binding remove`", where, ids)


def _check_audit_logs(check: _Pass) -> None:
    """Entries about something not in the project: history about a thing since removed (kept, and listed
    so a reviewer isn't surprised), or about something that was never anything (an error)."""
    present = _present_targets(check.paths, check.element_ids)
    for cls, path, noun in _audit_logs(check.paths):
        if not path.exists():
            continue
        entries: list[Any] = load_entries(check.paths, cls).entries
        absent = {e.target_id for e in entries if e.target_id and e.target_id not in present}
        gone = sorted(t for t in absent if _is_target_id(t))
        never = sorted(absent - set(gone))
        if gone:
            check.add("info", "audit_target_removed",
                      f"{len(gone)} {noun} record(s) are about something since removed (kept as history)",
                      path, gone)
        if never:
            check.add("error", "unknown_target",
                      f"{len(never)} {noun} record(s) are about something that isn't in the model and never was "
                      "(text kept where an ID belongs) — `latris check fix` resolves those that "
                      "name a factor or a link",
                      path, never)


def resolve_unknown_targets(*, root: Path | None = None) -> tuple[int, str]:
    """Give entries whose target was kept as text (a label, "From -> To") the ID it names now.

    Entries written before every writer resolved its target can hold the text as typed. Those that name
    one factor or link today are pointed at it; the rest are left for ``check_integrity`` to report.

    Returns ``(entries_changed, commit_sha)``; ``(0, "")`` when there was nothing to do.
    """
    from latris.operations import targets
    from latris.operations.commit import auto_commit
    from latris.schema import Substrate

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    present = _present_targets(paths, {e.id for e in substrate.entities} | {e.id for e in substrate.edges})
    changed: list[Path] = []
    resolved = 0
    for cls, path, _noun in _audit_logs(paths):
        if not path.exists():
            continue
        log = load_entries(paths, cls)
        touched = False
        for entry in log.entries:
            if not entry.target_id or entry.target_id in present or _is_target_id(entry.target_id):
                continue
            try:
                entry.target_id = targets.resolve_id(entry.target_id, paths, substrate=substrate)
            except ValueError:
                continue
            touched, resolved = True, resolved + 1
        if touched:
            changed.append(save_entries(paths, cls, log))
    if not resolved:
        return 0, ""
    sha = auto_commit(
        paths.root,
        subject=f"Resolved the target of {resolved} record(s) kept as text",
        body=None,
        paths=changed,
    )
    return resolved, sha


def remove_dangling_rows(*, root: Path | None = None) -> tuple[int, str]:
    """Remove attribute, parameter, role, citation, data-link, mapping and view rows
    about nodes or links that no longer exist — the leftovers of removals made
    before removal cleaned up after itself. Audit history is kept.

    Returns ``(rows_removed, commit_sha)``; ``(0, "")`` when there was nothing to do.
    """
    from latris.operations._cascade import cascade_removed_ids
    from latris.operations.commit import auto_commit
    from latris.schema import Substrate

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    present = {e.id for e in substrate.entities} | {e.id for e in substrate.edges}
    missing = {
        i for p in check_integrity(root=paths.root).problems
        if p.kind == "dangling_target" for i in p.ids if i not in present
    }
    changed, removed = cascade_removed_ids(paths, missing)
    if not removed:
        return 0, ""
    sha = auto_commit(
        paths.root,
        subject=f"Removed {removed} row(s) about deleted nodes/links",
        body="ids: " + ", ".join(sorted(missing)),
        paths=changed,
    )
    return removed, sha
