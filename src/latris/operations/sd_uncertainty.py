"""System dynamics ranges: a constant's value or a stock's initial value (``sd:constant``, ``sd:initial_value``).

Set and cleared through ``operations/ranges.py`` like every type's; stored with the rest in
``operations/uncertainty``.
"""

from __future__ import annotations

from pathlib import Path

from latris.operations.uncertainty import load
from latris.repo.layout import ProjectPaths
from latris.schema.attributes import ParameterUncertainty
from latris.schema.common import ProvenanceOrigin

SD_CELLS = {"constant": "sd:constant", "stock": "sd:initial_value"}


def sd_specs(paths: ProjectPaths) -> dict[str, ParameterUncertainty]:
    """SD uncertainty specs by target id (constants and stock initial values)."""
    return {
        e.target_id: e
        for e in load(paths).entries
        if e.parameter_cell_id in SD_CELLS.values() and e.distribution != "unknown"
    }


def set_uncertainty(
    target: str,
    distribution: str,
    params: dict[str, float],
    *,
    rationale: str = "",
    source_id: str | None = None,
    origin: ProvenanceOrigin = "human-direct",
    root: Path | None = None,
) -> tuple[ParameterUncertainty, str]:
    """Give an SD constant or stock initial value a distribution (replacing any previous one).

    ``params`` may be ``{"mean": m, "sd": s}`` for a beta or gamma (converted by the method of moments).
    """
    from latris.operations.ranges import set_range

    return set_range("sd", target, distribution, params, rationale=rationale, source_id=source_id, origin=origin,
                     root=root)


def clear_uncertainty(target: str, *, root: Path | None = None) -> str:
    from latris.operations.ranges import clear_range

    return clear_range("sd", target, root=root)
