"""The one ladder: how far a thing has been accepted. Single chokepoint.

Three rungs, the same on every thing that can be checked (a factor, a link, a finding, a mapping,
a milestone, a version):

- **proposed**: nobody has confirmed it; the thing's ``checked`` is empty;
- **checked**: a person has confirmed it is right as recorded; ``checked`` says who and when;
- **signed off**: a named person, with a role, formally accepts it; a standing ``Signoff`` is about it.

The rung is read, never stored. ``rung`` / ``Ladder.rung`` compute it from ``checked`` and the
sign-offs; a sign-off stands while what it covers is as it was when signed (``Signoff.fingerprint``) and it
hasn't been withdrawn, so nothing says "signed off" after its sign-off lapsed. Every caller that sets
or reads a rung goes through this module.

A single value a factor or a link holds (a constant, a probability table, an assessment) is a thing of
its own on the ladder, named by the factor or link and the value's ``attribute`` (``sd:constant``). Its
check is stored with the value, so checking the value leaves the factor's check as it was, and the other
way round (``value_standing``, and ``mark_checked`` and ``propose`` with ``attribute``).

What a sign-off covers follows one rule (PROVENANCE.md → "What a sign-off covers"). A thing a person
made is covered as it is, so a change somewhere else leaves its check and its sign-off standing. A thing
that is computed (the project and a version as a whole, a result, a binding's accepted output) is covered
with everything it was computed from, so a change to any of that lapses the sign-off. ``Ladder.fingerprint``
is where each kind's cover is taken; ``schema/targets.py`` says which kind is which (``TargetKind.computed``).

Derived badges (``compute_badges``) read from Evidence, Challenge, FloatSet, formalism stores,
and Prediction; never persisted.

Design: ``docs/engineering/PROVENANCE.md`` → "One ladder".
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from latris.operations import _bindings, step_review
from latris.operations import provenance as _entries
from latris.operations._actor import author as _author
from latris.operations._actor import check as _check
from latris.operations.commit import auto_commit
from latris.operations.targets import Address
from latris.operations.targets import resolve as _resolve_address
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import (
    dump_model,
    dump_raw,
    iter_jsonl,
    load_model,
    load_model_from_string,
    load_raw,
    load_raw_text,
    rewrite_jsonl,
)
from latris.schema import (
    ChallengeLog,
    EvidenceLog,
    Finding,
    HumanActor,
    LineageNode,
    MappingRegistry,
    Maturity,
    MaturityBadges,
    MilestoneLog,
    PredictionLog,
    ProjectFoundation,
    Signoff,
    SignoffLog,
    Substrate,
)
from latris.schema.bindings import Binding
from latris.schema.common import Check, ProvenanceOrigin
from latris.schema.maturity import MATURITY_ORDER, RUNG_WORDS
from latris.schema.recipes import Recipe, Step


class _ParameterEntries(BaseModel):
    """Any ``views/parameters`` file, read only for which targets it quantifies."""

    model_config = ConfigDict(extra="ignore")
    entries: list[dict] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Fingerprints: the state of a thing a sign-off covered
# ---------------------------------------------------------------------------

# Where a thing came from and who has accepted it. Not part of what it says, so checking a thing, or
# recording where it came from, doesn't make a sign-off about it lapse.
# ``supersedes`` is a pointer other findings add to a finding, not what it says.
_PROVENANCE_FIELDS = frozenset({"origin", "source_id", "source_type", "checked", "supersedes"})


# What of a step's entry is a way of looking at it, not part of what it says: its own chart (the founder,
# 2026-12-29, #549). Naming, changing or taking off a step's chart leaves a sign-off about the step standing,
# as it leaves its review standing (``step_review.definition`` has no chart in it either).
_STEP_LOOKS = ("chart",)

# The key bound data is hashed under in ``project_fingerprint``: not a file's path, so it can't meet one.
_BOUND_DATA = "bound data"

# The key the project's own text is hashed under in ``project_fingerprint``, likewise not a path.
_PROJECT_TEXT = "the project"
# What of ``project.yaml`` a sign-off about the whole model doesn't cover (the founder, 2026-12-26, #520):
# the project's name, which tells a reader nothing the model says, and the file's schema version, which a
# migration changes and nobody writes. Everything else is covered: the question, background, boundary and
# the rest of its text, the model types chosen, the decision thresholds and the probability-word scale.
# A field added later is covered unless it is named here.
_PROJECT_NOT_COVERED = frozenset({"name", "schema_version"})


def _digest(content: Any) -> str:
    text = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def fingerprint_of(thing: BaseModel, *, without: tuple[str, ...] = ()) -> str:
    """Hash of what a thing says, without its provenance block, and without a field its file leaves out
    while it holds its default (``OMIT_WHEN_DEFAULT``): such a field was added to a file earlier versions
    also wrote, and until it is set the thing says what it said before, so a sign-off given then stands.
    *without* names fields that are no part of what the thing says (``_STEP_LOOKS``)."""
    said = thing.model_dump(mode="json", exclude={*_PROVENANCE_FIELDS, *without})
    for name in getattr(type(thing), "OMIT_WHEN_DEFAULT", ()):
        if getattr(thing, name, None) == type(thing).model_fields[name].get_default(call_default_factory=True):
            said.pop(name, None)
    return _digest(said)


def _file_digest(path: Path) -> str:
    """Hash of a file's bytes; empty when it isn't there (a dataset kept outside the project)."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.is_file() else ""
    except OSError:
        return ""


def _without_provenance(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_provenance(v) for k, v in value.items() if k not in _PROVENANCE_FIELDS}
    if isinstance(value, list):
        return [_without_provenance(v) for v in value]
    return value


def _project_text(paths: ProjectPaths, ref: str | None) -> dict[str, Any] | None:
    """The project's own text as a sign-off about the whole model covers it: ``project.yaml`` as its model
    reads it, without the fields it doesn't cover (``_PROJECT_NOT_COVERED``), the provenance fields, or
    the fields that hold their defaults (so a field added to the schema later moves no fingerprint until
    someone sets it). None when there is no readable ``project.yaml``."""
    try:
        if ref is None:
            if not paths.project_yaml.exists():
                return None
            foundation = load_model(ProjectFoundation, paths.project_yaml)
        else:
            text = git.show_file(paths.root, ref, paths.project_yaml.relative_to(paths.root).as_posix())
            foundation = load_model_from_string(ProjectFoundation, text)
    except (git.GitError, ValueError):  # not there at that ref, or not a readable project file
        return None
    dumped = foundation.model_dump(mode="json", exclude=set(_PROJECT_NOT_COVERED), exclude_defaults=True)
    return _without_provenance(dumped)


def project_fingerprint(paths: ProjectPaths, *, ref: str | None = None) -> str:
    """Hash of what the model says: the map, and every file under ``views/`` (types, values, mappings),
    each without its provenance blocks; the project's own text (``_project_text``: its question, boundary
    and the rest, the model types chosen, its decision thresholds and its probability-word scale, not its
    name); and, where factors are bound to data, each binding with everything its column is made from (the
    steps behind it by their definitions, the datasets they start from by their fingerprints: what a
    sign-off about the binding covers). What a sign-off about the project, or about a version, covers: the
    whole model is a computed thing, so it lapses when any of these changes.

    A sign-off given before the project's text was covered (#520) is read as given for an earlier state.

    With ``ref``, of the model as committed there (another version's branch), read without a checkout."""
    conceptual = paths.conceptual_yaml.relative_to(paths.root).as_posix()
    content: dict[str, Any] = {}
    if ref is None:
        files = [paths.conceptual_yaml]
        views = paths.root / "views"
        if views.exists():
            files += sorted(f for f in views.rglob("*.yaml") if f.is_file())
        for f in files:
            if f.exists():
                content[f.relative_to(paths.root).as_posix()] = _without_provenance(load_raw(f))
    else:
        for rel in sorted(git.list_files(paths.root, ref, [conceptual, "views"])):
            if rel.endswith(".yaml"):
                content[rel] = _without_provenance(load_raw_text(git.show_file(paths.root, ref, rel)))
    bound = {b.id: {"binding": fingerprint_of(b), "upstream": _bindings.upstream(paths, b, ref=ref)}
             for b in _bindings.load(paths, ref=ref)}
    if bound:
        content[_BOUND_DATA] = bound
    project = _project_text(paths, ref)
    if project is not None:
        content[_PROJECT_TEXT] = project
    return _digest(content)


def _signoffs(paths: ProjectPaths, ref: str | None) -> list[Signoff]:
    if ref is None:
        return load_model(SignoffLog, paths.signoffs_yaml).entries if paths.signoffs_yaml.exists() else []
    try:
        text = git.show_file(paths.root, ref, paths.signoffs_yaml.relative_to(paths.root).as_posix())
        return load_model_from_string(SignoffLog, text).entries
    except (git.GitError, ValueError):  # no sign-offs at that ref, or not a readable log
        return []


# ---------------------------------------------------------------------------
# The ladder, read
# ---------------------------------------------------------------------------


def _id_of(thing: Any) -> str:
    """The ID a sign-off about ``thing`` carries (``schema/targets.py``: a mapping goes by its ``l3_id``)."""
    return thing.id if hasattr(thing, "id") else thing.l3_id


class Ladder:
    """A project's sign-offs, read once, to say which rung each thing is on.

    With ``ref``, the ladder as committed there: for a version on another branch, or a milestone
    read from one (``operations/lineage.py``, ``operations/predict.py``)."""

    def __init__(self, paths: ProjectPaths, *, ref: str | None = None) -> None:
        self._paths = paths
        self._ref = ref
        self.signoffs: list[Signoff] = _signoffs(paths, ref)
        self._by_target: dict[str | None, list[Signoff]] = {}  # in the order they were recorded
        for s in self.signoffs:
            self._by_target.setdefault(s.target_id, []).append(s)

    @cached_property
    def project_fingerprint(self) -> str:
        return project_fingerprint(self._paths, ref=self._ref)

    def fingerprint(self, thing: Any | None) -> str:
        """The state a sign-off about ``thing`` covers; the whole model for the project and for a version.

        A thing a person made is covered as it is. A computed thing is covered with what it was computed
        from: the project and a version by everything the model says, the project's own text and the
        data its factors are bound to, a binding by everything its column is made from, and a result by
        its record while the model and the inputs it read are what they were. A result that is out of date
        (``analysis_results.is_stale``) has no state a sign-off can cover: empty, which no sign-off
        matches, so one given before stops standing and one given now never stands."""
        if thing is None or isinstance(thing, LineageNode):
            return self.project_fingerprint
        if type(thing).__name__ == "AnalysisRun" and self._ref is None:
            from latris.operations import analysis_results  # it imports the formalisms, which import this

            if analysis_results.is_stale(thing, self._paths):
                return ""
        location = getattr(thing, "location", None) if type(thing).__name__ == "Dataset" else None
        if location:  # a dataset is its file as well as its description: a changed value changes it
            return _digest({"dataset": fingerprint_of(thing), "file": _file_digest(self._paths.root / location)})
        if isinstance(thing, Step):  # a step is its code as well as its entry in the recipe
            definition = step_review.definition(self._paths, thing, ref=self._ref)
            return _digest({"step": fingerprint_of(thing, without=_STEP_LOOKS), "definition": definition})
        if isinstance(thing, Binding):  # accepting a binding accepts what its column is made from
            made_from = _bindings.upstream(self._paths, thing, ref=self._ref)
            return _digest({"binding": fingerprint_of(thing), "upstream": made_from})
        return fingerprint_of(thing)

    def about(self, target_id: str | None) -> list[Signoff]:
        """The sign-offs about ``target_id`` (``None``: the project), in the order they were recorded."""
        return list(self._by_target.get(target_id, ()))

    def stands(self, signoff: Signoff, thing: Any | None, *, fingerprint: str | None = None) -> bool:
        """Whether ``signoff`` still holds: not withdrawn, and the thing is as it was when signed.
        ``fingerprint``: ``thing``'s, when the caller has it already."""
        if signoff.closed is not None or not signoff.fingerprint:
            return False
        return signoff.fingerprint == (fingerprint if fingerprint is not None else self.fingerprint(thing))

    def standing(self, thing: Any | None) -> list[Signoff]:
        """The sign-offs about ``thing`` (``None``: the project) that still hold."""
        target_id = None if thing is None else _id_of(thing)
        open_ = [s for s in self.about(target_id) if s.closed is None and s.fingerprint]
        if not open_:  # nothing to compare: don't fingerprint the thing at all
            return []
        current = self.fingerprint(thing)
        return [s for s in open_ if self.stands(s, thing, fingerprint=current)]

    def check_stands(self, thing: Any) -> bool:
        """Whether a person's check of ``thing`` holds. Changing a thing through Latris clears its check,
        so for most things one that is there holds. A step can change without Latris (its code is a file
        someone edits), so its check records what it covered and holds while that is unchanged
        (``operations/step_review.py``). On a ladder read at a ref, ``thing`` is the step as that commit's
        recipe has it, and its code is read from that commit too."""
        if thing.checked is None:
            return False
        return step_review.stands(self._paths, thing, ref=self._ref) if isinstance(thing, Step) else True

    def rung(self, thing: Any) -> Maturity:
        if self.standing(thing):
            return "signed-off"
        return "checked" if self.check_stands(thing) else "proposed"

    def accepted(self, thing: Any) -> bool:
        """Whether a person stands behind ``thing``: it is checked, or signed off."""
        return self.rung(thing) != "proposed"

    def project_rung(self) -> Maturity:
        """The project's own rung: signed off while a sign-off about the project stands. A project has no
        ``checked`` of its own."""
        return "signed-off" if self.standing(None) else "proposed"


class Ladders:
    """One :class:`Ladder` per ref, made the first time it is asked for: for an operation that reads rungs
    on several versions, so each ref's sign-offs are read once."""

    def __init__(self, paths: ProjectPaths) -> None:
        self._paths = paths
        self._at: dict[str | None, Ladder] = {}

    def at(self, ref: str | None = None) -> Ladder:
        """The ladder as committed at ``ref`` (``None``: the working tree)."""
        if ref not in self._at:
            self._at[ref] = Ladder(self._paths, ref=ref)
        return self._at[ref]


def rungs(things: Iterable[Any], *, root: Path | None = None) -> dict[str, Maturity]:
    """The rung each of ``things`` is on, by its ID."""
    ladder = Ladder(require_project(root))
    return {_id_of(t): ladder.rung(t) for t in things}


def describe(thing: BaseModel, *, root: Path | None = None, ladder: Ladder | None = None) -> dict[str, Any]:
    """``thing`` as a payload for a reader (an API response, ``--json``): its fields, and the rung it is on
    as ``maturity``. The rung isn't in the file, so a payload that left it out couldn't say it."""
    ladder = ladder or Ladder(require_project(root))
    return {**thing.model_dump(mode="json"), "maturity": ladder.rung(thing)}


def described(things: Iterable[BaseModel], *, root: Path | None = None) -> list[dict[str, Any]]:
    """``describe`` for each of ``things``, reading the sign-offs once."""
    ladder = Ladder(require_project(root))
    return [describe(t, ladder=ladder) for t in things]


def at_least(rung: str, level: str) -> bool:
    """Whether ``rung`` is ``level`` or higher on the ladder."""
    order: tuple[str, ...] = MATURITY_ORDER
    return order.index(rung) >= order.index(level)


# ---------------------------------------------------------------------------
# Finding the thing a target names, to read it or change it
# ---------------------------------------------------------------------------

_NO_RUNG = (
    "the model as a whole isn't checked item by item: name a factor, a link, a mapping, a finding, "
    "a milestone, a version, a source, a dataset, a result, a scenario, a test, a decision threshold, "
    "a step of a recipe or a binding "
    "(a sign-off about the whole model is "
    "`latris signoff add`)"
)


def _open(address: Address, paths: ProjectPaths) -> tuple[list[Any], Path, Callable[[], None]]:
    """The stored things ``address`` names, the file they are in, and how to write that file back."""
    kind, tid = address.kind, address.target_id
    if tid is None:
        raise ValueError(_NO_RUNG)
    if kind in ("factor", "link"):
        substrate = load_model(Substrate, paths.conceptual_yaml)
        pool: list[Any] = list(substrate.entities if kind == "factor" else substrate.edges)
        return [x for x in pool if x.id == tid], paths.conceptual_yaml, lambda: dump_model(
            substrate, paths.conceptual_yaml)
    if kind == "mapping":
        registry = load_model(MappingRegistry, paths.mappings_yaml)
        # l3_id isn't unique across views: every mapping with it is the target.
        return [m for m in registry.entries if m.l3_id == tid], paths.mappings_yaml, lambda: dump_model(
            registry, paths.mappings_yaml)
    if kind == "finding":
        records = list(iter_jsonl(Finding, paths.findings_jsonl))
        return [r for r in records if r.id == tid], paths.findings_jsonl, lambda: rewrite_jsonl(
            records, paths.findings_jsonl)
    if kind == "milestone":
        log = load_model(MilestoneLog, paths.milestones_yaml)
        return [m for m in log.entries if m.id == tid], paths.milestones_yaml, lambda: dump_model(
            log, paths.milestones_yaml)
    if kind == "version":
        node = load_model(LineageNode, paths.lineage_node_yaml)
        return [node] if node.id == tid else [], paths.lineage_node_yaml, lambda: dump_model(
            node, paths.lineage_node_yaml)
    return _open_kept_apart(kind, tid, paths)


def _open_kept_apart(kind: str, tid: str, paths: ProjectPaths) -> tuple[list[Any], Path, Callable[[], None]]:
    """``_open`` for the kinds kept outside the model map's own files: a source, a dataset, a result, a
    saved scenario, a test, a decision threshold."""
    if kind == "source":
        from latris.schema.references import ReferenceLibrary

        library = load_model(ReferenceLibrary, paths.references_yaml)
        return [r for r in library.entries if r.id == tid], paths.references_yaml, lambda: dump_model(
            library, paths.references_yaml)
    if kind == "dataset":
        from latris.schema.datasets import DatasetLibrary

        datasets = load_model(DatasetLibrary, paths.data_datasets_yaml)
        return [d for d in datasets.entries if d.id == tid], paths.data_datasets_yaml, lambda: dump_model(
            datasets, paths.data_datasets_yaml)
    if kind == "result":
        from latris.schema.analysis import AnalysisRun

        runs = list(iter_jsonl(AnalysisRun, paths.analysis_runs_jsonl))
        return [r for r in runs if r.id == tid], paths.analysis_runs_jsonl, lambda: rewrite_jsonl(
            runs, paths.analysis_runs_jsonl)
    if kind == "scenario":
        return _open_scenario(tid, paths)
    if kind == "test":
        from latris.schema.model_tests import ModelTestRegister

        register = load_model(ModelTestRegister, paths.tests_yaml)
        return [t for t in register.tests if t.id == tid], paths.tests_yaml, lambda: dump_model(
            register, paths.tests_yaml)
    if kind == "step":
        return _open_step(tid, paths)
    if kind == "binding":
        held = _bindings.load(paths)

        def save() -> None:
            _bindings.save(paths, held)

        return [b for b in held if b.id == tid], paths.data_bindings_yaml, save
    if kind == "threshold":
        from latris.schema import ProjectFoundation

        foundation = load_model(ProjectFoundation, paths.project_yaml)
        return [t for t in foundation.decision_thresholds if t.id == tid], paths.project_yaml, lambda: dump_model(
            foundation, paths.project_yaml)
    raise ValueError(_NO_RUNG)


def _open_step(tid: str, paths: ProjectPaths) -> tuple[list[Any], Path, Callable[[], None]]:
    """A step, in whichever recipe's file holds it."""
    files = sorted(paths.data_recipes_dir.glob("*.yaml")) if paths.data_recipes_dir.is_dir() else []
    for file in files:
        recipe = load_model(Recipe, file)
        found = [s for s in recipe.steps if s.id == tid]
        if found:
            return found, file, lambda recipe=recipe, file=file: dump_model(recipe, file)  # type: ignore[misc]
    return [], paths.data_recipes_dir, lambda: None


def _open_scenario(tid: str, paths: ProjectPaths) -> tuple[list[Any], Path, Callable[[], None]]:
    """A saved scenario, in whichever model type's store holds it."""
    from latris.operations.scenarios import stores

    for _model_type, store in stores():
        held = store.load(paths)
        found = [s for s in held.scenarios if s.id == tid]
        if found:
            file = store.path(paths)
            return found, file, lambda held=held, file=file: dump_model(held, file)  # type: ignore[misc]
    return [], paths.parameters_dir, lambda: None


def thing_at(address: Address, paths: ProjectPaths) -> Any | None:
    """The stored thing ``address`` names, to read; None for the model as a whole."""
    if address.target_id is None:
        return None
    things, _, _ = _open(address, paths)
    return things[0] if things else None


def _resolve_open(target: str, paths: ProjectPaths) -> tuple[str, list[Any], Path, Callable[[], None]]:
    address = _resolve_address(target, paths)
    things, path, save = _open(address, paths)
    assert address.target_id is not None and things, f"{address.kind} {address.target_id} resolved but was not found"
    return address.target_id, things, path, save


def rung(target: str, *, root: Path | None = None) -> Maturity:
    """The rung ``target`` is on (a factor, link, finding, mapping, milestone or version, however named)."""
    paths = require_project(root)
    _, things, _, _ = _resolve_open(target, paths)
    return Ladder(paths).rung(things[0])


def refuse_out_of_date(thing: Any, paths: ProjectPaths) -> None:
    """Refuse to sign off a result that is out of date (``analysis_results.is_stale``): the model or the data
    it was computed from has changed since it was run, so it has no state a sign-off can cover
    (``Ladder.fingerprint``) and one given now would never stand (Shannon-Bengtson/latris#522)."""
    if type(thing).__name__ != "AnalysisRun":
        return
    from latris.operations import analysis_results  # it imports the formalisms, which import this

    if analysis_results.is_stale(thing, paths):
        raise ValueError(
            f"result {thing.id} is out of date: the model or the data it was computed from has changed since "
            "it was run, so a sign-off about it couldn't stand. Run the analysis again and sign off the new "
            "result (`latris results list` shows which results are out of date)."
        )


def refuse_out_of_date_target(target_id: str | None, paths: ProjectPaths) -> None:
    """:func:`refuse_out_of_date` for a target named by its ID (``None``: the project, never refused)."""
    if target_id is None:
        return
    from latris.schema.targets import kind_of_id

    kind = kind_of_id(target_id)
    if kind is None:
        return
    try:
        things, _, _ = _open(Address(kind.name, target_id), paths)
    except (ValueError, OSError):
        return
    if things:
        refuse_out_of_date(things[0], paths)


def signoff_fingerprint(target_id: str | None, paths: ProjectPaths) -> str:
    """The fingerprint a sign-off about ``target_id`` records now: of the thing, or of the whole model for
    the project (``None``) and for a version. Empty for a target whose state can't be read here."""
    ladder = Ladder(paths)
    if target_id is None:
        return ladder.project_fingerprint
    from latris.schema.targets import kind_of_id

    kind = kind_of_id(target_id)
    if kind is None:
        return ""
    try:
        things, _, _ = _open(Address(kind.name, target_id), paths)
    except (ValueError, OSError):
        return ""
    return ladder.fingerprint(things[0]) if things else ""


# ---------------------------------------------------------------------------
# A single value a factor or a link holds
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ValueStanding:
    """How one value stands: where it came from, a person's check of it, and its rung."""

    origin: ProvenanceOrigin  # "mixed" where the value is stored in several entries that came about differently
    source_id: str | None
    checked: Check | None
    rationale: str
    rung: Maturity


def is_value(address: Address) -> bool:
    """Whether ``address`` names a single value a factor or a link holds (``sd:constant``, ``polarity``),
    which has a check of its own. A claim about the thing itself (its ``description``, its ``existence``)
    is not one."""
    from latris.schema.targets import target_kind

    kind = target_kind(address.kind)
    return address.attribute is not None and kind.holds_values and address.attribute not in kind.attributes


def _value_files(paths: ProjectPaths, attribute: str) -> list[Path]:
    """The files that can hold the value ``attribute`` names: its model type's value files when it is
    written with the type (``sd:constant``), every value file otherwise (``polarity``)."""
    from latris.schema.model_types import MODEL_TYPE_REGISTRY

    model_type, sep, _ = attribute.partition(":")
    typed = bool(sep) and model_type in MODEL_TYPE_REGISTRY
    files: list[Path] = []
    if not typed and paths.attributes_dir.is_dir():
        files += sorted(paths.attributes_dir.glob("*.yaml"))
    if paths.parameters_dir.is_dir():
        files += sorted(paths.parameters_dir.glob(f"{model_type}-*.yaml" if typed else "*.yaml"))
    return files


def _rows(data: Any, target_id: str) -> list[dict]:
    """The rows of a value file about ``target_id``. Every value file has one shape: an ``entries`` list
    whose rows carry ``target_id`` and the ``attribute`` they hold (``operations/_cascade.py`` relies on
    the same), so a value is found without knowing its model type's classes."""
    entries = data.get("entries") if isinstance(data, dict) else None
    return [r for r in entries or [] if isinstance(r, dict) and r.get("target_id") == target_id]


def _parts(row: dict) -> list[dict]:
    """The parts of a value's entry that carry a check of their own: the rows of a probability table, the
    links of a noisy-OR. Each is a stored thing with the provenance fields, so it has an ``origin``."""
    return [
        part
        for held in row.values() if isinstance(held, list)
        for part in held if isinstance(part, dict) and "origin" in part
    ]


def _open_value(address: Address, paths: ProjectPaths) -> tuple[list[dict], Callable[[], list[Path]]]:
    """The stored entries of the value ``address`` names, and how to write their files back (it returns
    the files written). No entries: the factor or link holds no such value yet."""
    assert address.target_id is not None and address.attribute is not None
    name = address.attribute.rpartition(":")[2]
    opened: list[tuple[Path, Any]] = []
    found: list[dict] = []
    for file in _value_files(paths, address.attribute):
        data = load_raw(file)
        mine = [r for r in _rows(data, address.target_id) if r.get("attribute") == name]
        if mine:
            opened.append((file, data))
            found += mine

    def save() -> list[Path]:
        for file, data in opened:
            dump_raw(data, file)
        return [file for file, _ in opened]

    return found, save


def _held_here(address: Address, paths: ProjectPaths) -> list[str]:
    """The values the factor or link holds in this project, each as an entry names it (``sd:constant``;
    a value kept outside any model type's files by its own name, ``polarity``)."""
    from latris.schema.model_types import MODEL_TYPE_REGISTRY

    assert address.target_id is not None
    held: list[str] = []
    shared = {name for spec in MODEL_TYPE_REGISTRY.values() for name in spec.model_attributes}
    for file in sorted(paths.attributes_dir.glob("*.yaml")) if paths.attributes_dir.is_dir() else []:
        held += [r["attribute"] for r in _rows(load_raw(file), address.target_id) if r.get("attribute") in shared]
    for file in sorted(paths.parameters_dir.glob("*.yaml")) if paths.parameters_dir.is_dir() else []:
        model_type = file.stem.partition("-")[0]
        held += [f"{model_type}:{r['attribute']}" for r in _rows(load_raw(file), address.target_id)
                 if isinstance(r.get("attribute"), str)]
    return sorted(set(held))


def _counted(rows: list[dict]) -> list[dict]:
    """What a value's check is read from: each part of an entry that carries a check of its own, and the
    entry itself where it has none. A table whose rows are changed one at a time is then checked only
    while every row is."""
    return [unit for row in rows for unit in (_parts(row) or [row])]


def value_standing(address: Address, paths: ProjectPaths) -> ValueStanding | None:
    """How the value ``address`` names stands; None where it names no value, or one not set yet.

    A value is proposed or checked. It is checked while every entry it is stored in is (a score on each
    criterion; each row of a probability table), and the check shown is the latest of them. A sign-off is
    about the factor or the link (PROVENANCE.md → "One ladder")."""
    if address.target_id is None or not is_value(address) or _narrowed(address):
        return None
    rows, _ = _open_value(address, paths)
    if not rows:
        return None
    checks = [Check.model_validate(u["checked"]) if u.get("checked") else None for u in _counted(rows)]
    whole = [c for c in checks if c is not None]
    checked = max(whole, key=lambda c: c.at) if len(whole) == len(checks) else None
    origins: set[ProvenanceOrigin] = {r.get("origin", "human-direct") for r in rows}
    sources = {r.get("source_id") for r in rows}
    return ValueStanding(
        origin=origins.pop() if len(origins) == 1 else "mixed",
        source_id=sources.pop() if len(sources) == 1 else None,
        checked=checked,
        rationale=next((r["rationale"] for r in rows if r.get("rationale")), ""),
        rung="checked" if checked is not None else "proposed",
    )


def _narrowed(address: Address) -> bool:
    """Whether the attribute says more than which value (``event_tree:probability:pump=fails``)."""
    from latris.schema.model_types import MODEL_TYPE_REGISTRY

    assert address.attribute is not None
    model_type, sep, rest = address.attribute.partition(":")
    return bool(sep) and model_type in MODEL_TYPE_REGISTRY and ":" in rest


def _resolve_value(
    target: str, attribute: str, paths: ProjectPaths
) -> tuple[Address, list[dict], Callable[[], list[Path]]]:
    """The value ``target`` and ``attribute`` name, to change its check; refuses what isn't a value with
    a check of its own, saying what is."""
    from latris.schema.targets import target_kind

    address = _resolve_address(target, paths, attribute=attribute)
    if address.attribute is None:
        raise ValueError("name the value to check with --attribute, or leave it out to check the thing itself")
    words = target_kind(address.kind).words
    if not is_value(address):
        raise ValueError(
            f"{address.attribute!r} isn't a value {words} holds, so it has no check of its own. Leave the "
            "attribute out to check the thing itself"
            + ("" if not target_kind(address.kind).holds_values
               else ", or name a value it holds, written with its model type (sd:constant)") + "."
        )
    if _narrowed(address):
        whole = ":".join(address.attribute.split(":")[:2])
        raise ValueError(
            f"a check of a value covers all of it: name it as {whole!r}, without what narrows it "
            f"({address.attribute.split(':', 2)[2]!r})."
        )
    rows, save = _open_value(address, paths)
    if not rows:
        held = _held_here(address, paths)
        raise ValueError(
            f"{target} holds no {address.attribute!r} yet, so there is nothing to check. "
            + (f"The values it holds here: {', '.join(held)}." if held else "It holds no value here yet.")
        )
    return address, rows, save


def _set_value_check(
    target: str, attribute: str, made: Check | None, paths: ProjectPaths
) -> tuple[Address, list[Path]]:
    address, rows, save = _resolve_value(target, attribute, paths)
    for row in rows:
        for unit in (row, *_parts(row)):  # each its own copy: one object written twice becomes a YAML alias
            unit["checked"] = made.model_dump(mode="json") if made is not None else None
    return address, save()


# ---------------------------------------------------------------------------
# The ladder, set
# ---------------------------------------------------------------------------


def _withdraw(target_id: str, things: list[Any], paths: ProjectPaths) -> Path | None:
    """Take back every sign-off about the target that still stands. Returns the file written, if any."""
    if not paths.signoffs_yaml.exists():
        return None
    ladder = Ladder(paths)
    standing = {s.id for thing in things for s in ladder.standing(thing)}
    if not standing:
        return None
    return _entries.withdraw_signoffs(paths, standing, "taken back to proposed")


def _given(attribute: str | None) -> str | None:
    """The attribute named, stripped; one given blank is refused rather than read as none, since acting on
    the whole factor or link when a value was named would clear its check and withdraw its sign-offs."""
    if attribute is None:
        return None
    if not attribute.strip():
        raise ValueError(
            "the attribute given is blank: name the value (sd:constant), or leave the attribute out to act on "
            "the thing itself"
        )
    return attribute.strip()


def propose(target: str, *, attribute: str | None = None, root: Path | None = None) -> tuple[Maturity, str]:
    """Put ``target`` back to proposed: clear its check and withdraw any sign-off about it that stands.
    Returns (rung, commit_sha).

    With ``attribute``, one value it holds (``sd:constant``): that value's check is cleared and nothing
    else, the factor's or link's own check and any sign-off about it included."""
    attribute = _given(attribute)
    paths = require_project(root)
    if attribute is not None:
        address, files = _set_value_check(target, attribute, None, paths)
        sha = auto_commit(
            paths.root,
            subject=f"Back to proposed: {str(address.target_id)[:20]}… ({address.attribute})",
            body=f"target: {address.target_id}\nattribute: {address.attribute}",
            paths=files,
        )
        return "proposed", sha
    resolved_id, things, path, save = _resolve_open(target, paths)
    for thing in things:
        thing.checked = None
    save()
    written = [path]
    withdrawn = _withdraw(resolved_id, things, paths)
    if withdrawn is not None:
        written.append(withdrawn)
    sha = auto_commit(
        paths.root,
        subject=f"Back to proposed: {resolved_id[:20]}…",
        body=f"target: {resolved_id}" + ("\nsign-off withdrawn" if withdrawn is not None else ""),
        paths=written,
    )
    return "proposed", sha


def mark_checked(
    target: str, *, attribute: str | None = None, how: str | None = None, root: Path | None = None
) -> tuple[Maturity, str]:
    """Record that a person has checked ``target``: who and when. Returns (rung, commit_sha); the rung is
    ``signed-off`` when a sign-off about it already stands.

    With ``attribute``, one value it holds (``sd:constant``, ``bn:cpt``) is checked and nothing else: the
    check is stored with the value (on a probability table, on each of its rows too), and the factor's or
    link's own check is left as it is. A value is proposed or checked; an attribute the thing can't have
    is refused by the resolver, naming what it can, and a value not set yet by naming the ones that are.

    A step of a recipe is checked by reviewing its definition, and ``how`` says how that was done: ``code``
    (by reading it) or ``behaviour`` (by what a run of it did). The review records what it covered
    (``operations/step_review.py``). Nothing else takes ``how``."""
    attribute = _given(attribute)
    paths = require_project(root)
    if attribute is not None:
        if how is not None:
            raise ValueError("`--how` says how a step of a recipe was reviewed; nothing else takes it")
        check = _check(paths.root)
        assert check is not None
        address, files = _set_value_check(target, attribute, check, paths)
        sha = auto_commit(
            paths.root,
            subject=f"Checked: {str(address.target_id)[:20]}… ({address.attribute})",
            body=f"target: {address.target_id}\nattribute: {address.attribute}\nchecked by: {check.author.name}",
            paths=files,
        )
        return "checked", sha
    resolved_id, things, path, save = _resolve_open(target, paths)
    if isinstance(things[0], Step):
        made: Any = step_review.make(paths, things[0], how, recipe=path.stem)
    elif how is not None:
        raise ValueError("`--how` says how a step of a recipe was reviewed; nothing else takes it")
    else:
        made = _check(paths.root)
    assert made is not None
    for thing in things:
        thing.checked = made
    save()
    sha = auto_commit(
        paths.root,
        subject=f"Checked: {resolved_id[:20]}…",
        body=f"target: {resolved_id}\nchecked by: {made.author.name}" + (f"\nhow: {how}" if how else ""),
        paths=[path],
    )
    return Ladder(paths).rung(things[0]), sha


def approve(
    target: str,
    *,
    reviewer: HumanActor | None = None,
    role: str = "Reviewer",
    scope: str = "Model",
    notes: str | None = None,
    root: Path | None = None,
) -> tuple[Maturity, str]:
    """Sign ``target`` off: write a ``Signoff`` about it, with the fingerprint of what it covers.

    The sign-off is the only thing written: the rung is read from it, so it can't be said twice. It
    stands until what it covers changes or it is withdrawn (``propose``). A result that is out of date
    can't be signed off (:func:`refuse_out_of_date`): a sign-off given then could never stand."""
    paths = require_project(root)
    resolved_id, things, _, _ = _resolve_open(target, paths)
    refuse_out_of_date(things[0], paths)
    actor = reviewer if reviewer is not None else _author(paths.root)

    signoff = _entries.new_signoff(
        paths, target_id=resolved_id, role=role, statement=scope, rationale=notes, author=actor,
        fingerprint=Ladder(paths).fingerprint(things[0]),
    )
    _entries.append(paths, signoff)

    sha = auto_commit(
        paths.root,
        subject=f"Signed off: {resolved_id[:20]}…",
        body=f"target: {resolved_id}\nreviewer: {actor.name}\nrole: {role}",
        paths=[paths.signoffs_yaml],
    )
    return "signed-off", sha


def set_rung(
    target: str,
    level: str,
    *,
    role: str = "Reviewer",
    scope: str = "Model",
    notes: str | None = None,
    root: Path | None = None,
) -> tuple[Maturity, str]:
    """Move ``target`` to ``level``: ``proposed`` (``propose``), ``checked`` (``mark_checked``) or
    ``signed-off`` (``approve``)."""
    if level == "proposed":
        return propose(target, root=root)
    if level == "checked":
        return mark_checked(target, root=root)
    if level == "signed-off":
        return approve(target, role=role, scope=scope, notes=notes, root=root)
    raise ValueError(f"unknown rung {level!r}: expected one of {', '.join(MATURITY_ORDER)}")


# ---------------------------------------------------------------------------
# Derived badges
# ---------------------------------------------------------------------------


def compute_badges(
    target_id: str,
    *,
    model_type: str | None = None,
    root: Path | None = None,
) -> MaturityBadges:
    """Compute the derived badges for *target_id* by reading the related stores.

    Never persisted. The canonical source for each badge is the related
    store; recomputed on every call. Caching belongs in
    ``server/state.py`` with file-watcher invalidation.

    *model_type* is consulted for the ``has_formalism`` and
    ``has_quantification`` checks (per-view stores).
    """
    paths = require_project(root)

    has_evidence = False
    if paths.evidence_yaml.exists():
        ev = load_model(EvidenceLog, paths.evidence_yaml)
        has_evidence = any(e.target_id == target_id for e in ev.entries)

    has_challenges = False
    if paths.challenges_yaml.exists():
        ch = load_model(ChallengeLog, paths.challenges_yaml)
        has_challenges = any(c.target_id == target_id and c.state == "open" for c in ch.entries)

    has_quantification = False
    if model_type is not None:
        # FloatSet attributes (FCM weights, SD parameters, etc.) live per
        # view at views/parameters/{model_type}-{attr}.yaml. We don't know
        # the attr name here, so do a directory scan when available.
        params_dir = paths.root / "views" / "parameters"
        if params_dir.exists():
            for f in params_dir.glob(f"{model_type}-*.yaml"):
                # Any per-target parameter file counts (FCM weights, SD constants
                # and equations, BN tables), whatever its entry shape.
                try:
                    fs = load_model(_ParameterEntries, f)
                except (OSError, ValueError):  # unreadable or not a parameter file
                    continue
                if any(e.get("target_id") == target_id for e in fs.entries):
                    has_quantification = True
                    break

    has_formalism = False
    if paths.mappings_yaml.exists():
        registry = load_model(MappingRegistry, paths.mappings_yaml)
        has_formalism = any(
            m.l2_id == target_id and (model_type is None or m.l3_view == model_type)
            for m in registry.entries
        )

    has_confirmed_prediction = False
    if paths.predictions_yaml.exists():
        plog = load_model(PredictionLog, paths.predictions_yaml)
        # Predictions don't carry target_id today; treat any confirmed
        # prediction as a project-level signal (badge surfaces on the
        # project root). When Prediction gains target_id this becomes
        # per-element.
        has_confirmed_prediction = any(p.resolution == "confirmed" for p in plog.entries)

    return MaturityBadges(
        has_evidence=has_evidence,
        has_challenges=has_challenges,
        has_formalism=has_formalism,
        has_quantification=has_quantification,
        has_confirmed_prediction=has_confirmed_prediction,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


__all__ = [
    "MATURITY_ORDER",
    "Ladder",
    "RUNG_WORDS",
    "approve",
    "ValueStanding",
    "at_least",
    "compute_badges",
    "describe",
    "described",
    "fingerprint_of",
    "mark_checked",
    "project_fingerprint",
    "propose",
    "rung",
    "rungs",
    "set_rung",
    "signoff_fingerprint",
    "value_standing",
]
