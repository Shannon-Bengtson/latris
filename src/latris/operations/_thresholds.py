"""Reading the project's decision thresholds and wording one for a reader.

The part of ``operations/thresholds.py`` that the target resolver needs (``operations/targets.py`` names
a threshold for a reader), kept apart so the resolver doesn't import the operations that write entries,
which import the resolver. Everything else about thresholds is in ``operations/thresholds.py``.
"""

from __future__ import annotations

from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import ProjectFoundation, Substrate
from latris.schema.thresholds import DecisionThreshold

REMOVED_FACTOR = "a factor since removed"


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
