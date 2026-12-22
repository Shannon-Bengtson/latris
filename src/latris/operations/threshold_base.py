"""A model type's base case read against the project's decision thresholds (``threshold_results``).

The part that runs the model: the value the type's predictor (``operations/predictors``) gives each
threshold's factor with every input at its own value, recorded with a base-case result by
``analysis_results.record_result``. Kept apart from ``threshold_results``, which the analyses import, so
that the analyses don't import the predictors that import them.
"""

from __future__ import annotations

import math
from typing import Any

from latris.operations.threshold_results import describe_base, snapshot, thresholds
from latris.repo.layout import ProjectPaths
from latris.schema.thresholds import DecisionThreshold


def _measured(predictor: Any, t: DecisionThreshold) -> tuple[Any, float] | None:
    """The base-case value the model gives the threshold's factor, and the output it was read from; None
    when the model doesn't give the factor a single value (a factor it doesn't compute, a distribution)."""
    from latris.schema.contract import ContractOutput

    for c in predictor.outputs():
        if c.target_id != t.factor_id or "value" not in c.kinds:
            continue
        if c.needs_metric:
            if t.time is not None and c.time_range and not c.time_range[0] <= t.time <= c.time_range[1]:
                return None
            metric = "final" if t.time is None else f"at:{t.time!r}"
        else:
            if t.time is not None:  # a model with no clock can't give a value at a time
                return None
            metric = None
        out = ContractOutput(name="threshold", target_id=c.target_id, cell=c.cell, kind="value", metric=metric)
        value = predictor.run({}, {}, [out]).outputs["threshold"]
        if not isinstance(value, int | float) or not math.isfinite(value):
            return None
        return c, float(value)
    return None


def base_rows(paths: ProjectPaths, model_type: str, only: set[str] | None = None) -> list[dict[str, Any]]:
    """Each recorded threshold (or those whose IDs are in ``only``) the base case of ``model_type`` gives a
    value for, with its side and margin. Empty when the project has none, the type has no predictor, or the
    model can't run yet."""
    from latris.operations import contract
    from latris.operations._thresholds import _labels, words

    found = [t for t in thresholds(paths) if only is None or t.id in only]
    if not found or model_type not in contract.predictor_types():
        return []
    try:
        predictor = contract.predictor_for(model_type, paths)
        if predictor.problems:
            return []
    except Exception:  # noqa: BLE001 — a half-built model states nothing against a threshold
        return []
    labels = _labels(paths)
    rows = []
    for t in found:
        try:
            got = _measured(predictor, t)
            if got is None:
                continue
            c, value = got
            own = c.units or ""
            line = contract.convert(t.value, t.units or own, own) if t.units and own else t.value
        except Exception:  # noqa: BLE001 — a run that fails, or units that don't convert: no statement
            continue
        met = value > line if t.direction == "above" else value < line
        rows.append({"threshold": snapshot(t), "statement": words(t, labels.get(t.factor_id)),
                     "label": labels.get(t.factor_id, c.label), "value": value, "line": line, "units": own,
                     "time_units": c.time_units or "", "met": met, "margin": abs(value - line)})
    return rows


def attach_base(payload: dict[str, Any], model_type: str, paths: ProjectPaths, summary: str) -> str:
    """Add ``decision_thresholds`` (a row per threshold the model gives a value for) to the base-case result
    of ``model_type`` about to be recorded (``analysis_results.base_kind``), and return its summary with a
    sentence per threshold added. Nothing changes for a project with no threshold the model gives a value
    for."""
    if "decision_thresholds" in payload:
        return summary
    rows = base_rows(paths, model_type)
    if not rows:
        return summary
    payload["decision_thresholds"] = rows
    said = summary.rstrip()
    said = said if not said or said.endswith((".", "!", "?")) else said + "."
    return " ".join([said, *(describe_base(row) + "." for row in rows)]).strip()


def unanswered(paths: ProjectPaths, base: bool, model_type: str, payload: dict[str, Any]) -> list[str]:
    """For a current base-case result (``base``), the thresholds the model answers now that the result has no
    statement about: recorded after it was computed (a changed one keeps its ID, and is told apart by
    ``threshold_results.sort_rows``). The result is current, so the model is as it was when it ran. Empty
    for any other result."""
    if not base:
        return []
    said = {row["threshold"]["id"] for row in payload.get("decision_thresholds") or []}
    missing = {t.id for t in thresholds(paths)} - said
    if not missing:
        return []
    return [row["threshold"]["id"] for row in base_rows(paths, model_type, only=missing)]
