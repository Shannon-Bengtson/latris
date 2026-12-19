"""Decision thresholds: the numbers a decision turns on (``latris threshold …``, ``/api/thresholds``).

A threshold is about one factor: it says which side of a value is meant, in what units, and at what time
when one is named. It is stored with the project (``ProjectFoundation.decision_thresholds``) and is a
target like any other (``schema/targets.py``): where its number comes from is evidence about it, what it
takes for granted is an assumption about it, and who set it and why is a decision about it, each added
with the ordinary commands. A threshold with nothing about it is accepted and shown for what it is
(``unsupported``).

Removing one follows the rule for every target (PROVENANCE.md → "Removal"): the evidence about it goes
with it, and what was argued about it stays.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import _actor
from latris.operations import provenance as _entries
from latris.operations._resolve import ResolveError, resolve_entity
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import ProjectFoundation, Substrate
from latris.schema.ids import new_id
from latris.schema.provenance import Assumption, Decision, Evidence
from latris.schema.thresholds import DecisionThreshold

_MIN_PREFIX = 4
REMOVED_FACTOR = "a factor since removed"


# ── reading ──────────────────────────────────────────────────────────


def _foundation(paths: ProjectPaths) -> ProjectFoundation:
    return load_model(ProjectFoundation, paths.project_yaml)


def load(paths: ProjectPaths) -> list[DecisionThreshold]:
    """The project's thresholds, in the order they were added."""
    return list(_foundation(paths).decision_thresholds)


def _labels(paths: ProjectPaths) -> dict[str, str]:
    return {e.id: e.label for e in load_model(Substrate, paths.conceptual_yaml).entities}


def number(value: float) -> str:
    """A threshold's number as a reader sees it: ``2,000,000``, ``0.0001``, ``30``."""
    return f"{value:,.10g}"


def words(threshold: DecisionThreshold, label: str | None) -> str:
    """A threshold in a few words: "Fish stock above 30 kt at time 10"."""
    from latris.operations.units import with_units

    said = f"{label or REMOVED_FACTOR} {threshold.direction} {with_units(number(threshold.value), threshold.units)}"
    return said if threshold.time is None else f"{said} at time {number(threshold.time)}"


def names_of(paths: ProjectPaths) -> dict[str, str]:
    """Each threshold's ID → what to call it for a reader."""
    found = load(paths)
    if not found:
        return {}
    labels = _labels(paths)
    return {t.id: words(t, labels.get(t.factor_id)) for t in found}


def _find(ref: str, thresholds: list[DecisionThreshold]) -> DecisionThreshold:
    """The threshold ``ref`` names: its ID or an unambiguous start of it."""
    ref = (ref or "").strip()
    exact = [t for t in thresholds if t.id == ref]
    if exact:
        return exact[0]
    found = [t for t in thresholds
             if ("_" in ref or len(ref) >= _MIN_PREFIX)
             and (t.id.startswith(ref) or t.id.partition("_")[2].startswith(ref))]
    if len(found) == 1:
        return found[0]
    if found:
        raise ValueError(f"{ref!r} could be any of: {', '.join(t.id for t in found)}")
    raise NotFoundError(f"no decision threshold's ID starts with {ref!r} (`latris threshold list` shows them)")


def _about(paths: ProjectPaths) -> dict[str, dict[str, int]]:
    """For each target ID: how many citations, standing assumptions and standing decisions are about it."""
    out: dict[str, dict[str, int]] = {}
    for name, cls in (("evidence", Evidence), ("assumptions", Assumption), ("decisions", Decision)):
        for e in _entries.load_entries(paths, cls).entries:
            if e.target_id and (name == "evidence" or e.stands):
                out.setdefault(e.target_id, {}).setdefault(name, 0)
                out[e.target_id][name] += 1
    return out


def describe(threshold: DecisionThreshold, paths: ProjectPaths, *, labels: dict[str, str] | None = None,
             about: dict[str, dict[str, int]] | None = None, ladder: Any = None) -> dict[str, Any]:
    """A threshold as a reader is given it: its fields, the factor's name, the sentence that states it,
    where it stands on the ladder, and how much is recorded about it."""
    from latris.operations.maturity import Ladder

    labels = labels if labels is not None else _labels(paths)
    rests = (about if about is not None else _about(paths)).get(threshold.id, {})
    counts = {name: rests.get(name, 0) for name in ("evidence", "assumptions", "decisions")}
    return {
        **threshold.model_dump(mode="json"),
        "factor": labels.get(threshold.factor_id),
        "statement": words(threshold, labels.get(threshold.factor_id)),
        "rung": (ladder or Ladder(paths)).rung(threshold),
        **counts,
        "supported": any(counts.values()),
    }


def list_thresholds(*, root: Path | None = None) -> list[dict[str, Any]]:
    """Every threshold, described (``describe``)."""
    from latris.operations.maturity import Ladder

    paths = require_project(root)
    found = load(paths)
    if not found:
        return []
    labels, about, ladder = _labels(paths), _about(paths), Ladder(paths)
    return [describe(t, paths, labels=labels, about=about, ladder=ladder) for t in found]


def get_threshold(ref: str, *, root: Path | None = None) -> dict[str, Any]:
    """One threshold, by its ID or the start of it, described."""
    paths = require_project(root)
    return describe(_find(ref, load(paths)), paths)


def unsupported(paths: ProjectPaths) -> list[DecisionThreshold]:
    """The thresholds with no evidence, standing assumption or standing decision about them: nothing on
    record says where the number comes from."""
    found = load(paths)
    if not found:
        return []
    about = _about(paths)
    return [t for t in found if not any(about.get(t.id, {}).values())]


# ── units ────────────────────────────────────────────────────────────


def factor_units(paths: ProjectPaths, factor_id: str, model_types: list[str] | None = None) -> dict[str, str]:
    """The units each model type holds the factor in: model type → units. Every type that computes
    outputs from inputs is asked (or ``model_types`` alone), whether or not the project has selected it:
    a factor has units as soon as a type's values give it some. Empty when none does (a model map alone,
    a type without units, a model not yet able to run)."""
    from latris.operations import contract, formalisms

    asked = model_types if model_types is not None else [
        f.model_type for f in formalisms.all_formalisms() if f.predictor]
    found: dict[str, str] = {}
    for model_type in asked:
        try:
            predictor = contract.predictor_for(model_type, paths)
            candidates = [*predictor.outputs(), *predictor.inputs()]
        except Exception:  # noqa: S112: a half-built model has no units to hold a threshold to yet
            continue
        for c in candidates:
            if c.target_id == factor_id and c.units and model_type not in found:
                found[model_type] = c.units
    return found


def _check_units(units: str, label: str, held: dict[str, str]) -> None:
    """Refuse units the factor's own can't be read in. Nothing to check when the factor has none."""
    from latris.operations.contract import units_compatible

    if not units or not held or any(units_compatible(units, own) for own in held.values()):
        return
    own = " and ".join(dict.fromkeys(held.values()))
    raise ValueError(f"{label} is in {own}, and a threshold in {units} can't be read against it: give the "
                     f"threshold in units that convert to {own}")


# ── writing ──────────────────────────────────────────────────────────


def _save(paths: ProjectPaths, foundation: ProjectFoundation) -> Path:
    dump_model(foundation, paths.project_yaml)
    return paths.project_yaml


def add_threshold(
    factor: str,
    direction: str,
    value: float,
    *,
    units: str | None = None,
    time: float | None = None,
    description: str | None = None,
    checked: bool = False,
    root: Path | None = None,
) -> tuple[DecisionThreshold, str]:
    """Record a threshold on a factor. Refuses a factor the model doesn't have, and units that can't be
    read against the factor's own. Who or what proposed it is recorded as for anything else."""
    paths = require_project(root)
    foundation = _foundation(paths)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    try:
        entity = resolve_entity((factor or "").strip(), substrate.entities)
    except ResolveError as exc:
        raise ResolveError(f"a threshold is about a factor of the model, and {factor!r} isn't one: {exc}") from exc
    if direction not in ("above", "below"):
        raise ValueError(f"a threshold says which side of the value is meant: above or below, not {direction!r}")
    units = (units or "").strip()
    _check_units(units, entity.label, factor_units(paths, entity.id))
    threshold = DecisionThreshold(
        id=new_id("threshold"), factor_id=entity.id, direction=direction, value=value, units=units,  # type: ignore[arg-type]
        time=time, description=(description or "").strip(), checked=_actor.check(paths.root, checked),
        **_actor.written_by(paths.root),
    )
    foundation.decision_thresholds.append(threshold)
    sha = auto_commit(paths.root, subject=f"Decision threshold added: {words(threshold, entity.label)[:60]}",
                      body=f"id: {threshold.id}", paths=[_save(paths, foundation)])
    return threshold, sha


def remove_threshold(ref: str, *, root: Path | None = None) -> tuple[DecisionThreshold, str]:
    """Take a threshold off the project. The evidence about it describes it and goes with it; what was
    argued about it (assumptions, decisions, questions, challenges, sign-offs) stays, as history."""
    paths = require_project(root)
    foundation = _foundation(paths)
    threshold = _find(ref, foundation.decision_thresholds)
    said = words(threshold, _labels(paths).get(threshold.factor_id))
    foundation.decision_thresholds = [t for t in foundation.decision_thresholds if t.id != threshold.id]
    touched = [_save(paths, foundation)]
    evidence_file, _ = _entries.drop_evidence_about(paths, {threshold.id})
    if evidence_file is not None:
        touched.append(evidence_file)
    sha = auto_commit(paths.root, subject=f"Decision threshold removed: {said[:60]}", body=f"id: {threshold.id}",
                      paths=touched)
    return threshold, sha


__all__ = [
    "add_threshold",
    "describe",
    "factor_units",
    "get_threshold",
    "list_thresholds",
    "load",
    "names_of",
    "remove_threshold",
    "unsupported",
    "words",
]
