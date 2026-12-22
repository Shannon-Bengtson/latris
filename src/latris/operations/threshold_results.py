"""Results read against the project's decision thresholds: which side of the line, and by how much.

A decision threshold (``schema/thresholds.py``) is the number a decision turns on. Two kinds of result can
say where they stand against one:

- **The base case.** The model type's own run (``base_kind``: an SD simulation, a fault tree's analysis…)
  records, beside its result, the value the model gives the threshold's factor (at the threshold's time,
  when it names one) and which side of the threshold that is: ``payload["decision_thresholds"]``. The value
  comes from the type's predictor (``operations/predictors``), the same forward calculation a contract
  runs, with every input at its own value.
- **Monte Carlo and probabilistic sensitivity analysis.** When no ``--threshold`` is given, each recorded
  threshold whose factor is one of the analysis's outputs is asked (:func:`recorded`), and its row in
  ``payload["thresholds"]`` carries the threshold as it was (``recorded``), so the result says it used the
  recorded one.

Both keep the threshold as it was when the result was computed (:func:`snapshot`). When it is changed or
removed afterwards, or a threshold is added that the result could have answered, the statement is out of
date (:func:`sort_rows`): it is said so, never restated against a number nobody chose any more.

A project with no threshold records nothing here, and its results are as they were.
"""

from __future__ import annotations

import math
from typing import Any

from latris.repo.layout import ProjectPaths
from latris.schema.thresholds import DecisionThreshold

# The comparison each direction makes: "above 30" is met by a value over 30, not by 30 itself.
OPS = {"above": ">", "below": "<"}
BASE = "the base-case result"
_FIELDS = ("id", "factor_id", "direction", "value", "units", "time")


def snapshot(t: DecisionThreshold) -> dict[str, Any]:
    """A threshold as a result used it: what decides whether a statement about it still holds."""
    return {k: getattr(t, k) for k in _FIELDS}


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(a.get(k) == b.get(k) for k in _FIELDS)


def thresholds(paths: ProjectPaths) -> list[DecisionThreshold]:
    from latris.operations._thresholds import load

    return load(paths) if paths.project_yaml.exists() else []


# ── Monte Carlo and PSA: the recorded thresholds as the analyses ask them ─────────────────────────────


def recorded(paths: ProjectPaths) -> list[dict[str, Any]]:
    """Every recorded threshold as an analysis's ``thresholds`` takes one when none is given on the command:
    ``{"text", "label", "factor_id", "recorded"}``. An analysis answers those whose factor is one of its
    outputs and leaves the rest quietly (``monte_carlo.threshold_rows``, ``sd_montecarlo.resolve_thresholds``).
    Empty for a project with none, so the analysis is as it was."""
    from latris.operations._thresholds import _labels

    found = thresholds(paths)
    if not found:
        return []
    labels = _labels(paths)
    out = []
    for t in found:
        label = labels.get(t.factor_id)
        if label is None:  # its factor is gone: nothing can be measured against it
            continue
        units = f" {t.units}" if t.units else ""
        at = f" at {t.time!r}" if t.time is not None else ""
        out.append({"text": f"{label} {OPS[t.direction]} {t.value!r}{units}{at}", "label": label,
                    "factor_id": t.factor_id, "recorded": snapshot(t)})
    return out


def default_thresholds(given: list[str] | None, paths: ProjectPaths) -> list[Any] | None:
    """What an analysis asks: the thresholds given on the command, else the recorded ones (or None)."""
    return given if given else (recorded(paths) or None)


def asked_texts(payload: dict[str, Any]) -> list[str]:
    """The thresholds a result was asked on the command, leaving out the recorded ones it used by default
    (a build spec re-runs with those by itself)."""
    return [t["asked"] for t in payload.get("thresholds") or [] if not t.get("recorded")]


def recorded_note(row: dict[str, Any]) -> str:
    return " (the recorded decision threshold)" if row.get("recorded") else ""


# ── the base case ────────────────────────────────────────────────────


def base_kind(model_type: str) -> str | None:
    """The result kind that is ``model_type``'s base case: its first in the base-case step, or for a type
    whose main analysis compares options (a decision tree, a Markov model), its first there. None for a
    type with neither."""
    from latris.operations import formalisms

    kinds = [r for r in formalisms.result_kinds() if formalisms.kind_model_types().get(r.kind) == model_type]
    for step in ("analyse.base_case", "analyse.options"):
        for r in kinds:
            if r.step == step:
                return r.kind
    return None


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


def base_rows(paths: ProjectPaths, model_type: str) -> dict[str, Any] | None:
    """Each recorded threshold the base case of ``model_type`` gives a value for, with its side and margin;
    ``factors``: the factors the model gives a single value, so a threshold added on one of them later is
    known to be unanswered. None when the project has no threshold, or the type has no predictor or can't
    run yet."""
    from latris.operations import contract
    from latris.operations._thresholds import _labels, words

    found = thresholds(paths)
    if not found or model_type not in contract.predictor_types():
        return None
    try:
        predictor = contract.predictor_for(model_type, paths)
        if predictor.problems:
            return None
        factors = sorted({c.target_id for c in predictor.outputs() if "value" in c.kinds})
    except Exception:  # noqa: BLE001 — a half-built model states nothing against a threshold
        return None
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
    return {"factors": factors, "rows": rows}


def describe_base(row: dict[str, Any]) -> str:
    """'In the base case, Fish stock at time 10 is 42 kt, 12 kt above the decision threshold (Fish stock
    above 30 kt at time 10): it meets it.'"""
    from latris.operations._thresholds import number
    from latris.operations.units import with_units

    t = row["threshold"]
    at = f" at time {number(t['time'])}" if t.get("time") is not None else ""
    if row["margin"] == 0:
        where = "exactly at the decision threshold"
    else:
        side = "above" if row["value"] > row["line"] else "below"
        margin = with_units(f"{row['margin']:.4g}", row["units"])
        where = f"{margin} {side} the decision threshold"
    verdict = "it meets it" if row["met"] else "it does not meet it"
    value = with_units(f"{row['value']:.4g}", row["units"])
    return (f"In the base case, {row['label']}{at} is {value}, {where} "
            f"({row['statement']}): {verdict}")


def attach_base(payload: dict[str, Any], kind: str, model_type: str, paths: ProjectPaths, summary: str) -> str:
    """Add ``decision_thresholds`` to a base-case result about to be recorded, and return its summary with a
    sentence per threshold added. Nothing changes for another kind, or a project with no threshold the model
    gives a value for."""
    if kind != base_kind(model_type) or "decision_thresholds" in payload:
        return summary
    found = base_rows(paths, model_type)
    if not found or not found["rows"]:
        return summary
    payload["decision_thresholds"] = found
    said = summary.rstrip()
    said = said if not said or said.endswith((".", "!", "?")) else said + "."
    return " ".join([said, *(describe_base(row) + "." for row in found["rows"])]).strip()


# ── whether a statement still holds ──────────────────────────────────


def sort_rows(rows: list[dict[str, Any]], factors: list[str] | None, paths: ProjectPaths,
              key: str = "threshold", what: str = "this result") -> tuple[list[dict[str, Any]], list[str]]:
    """The rows whose threshold is as it was when the result was computed, and a sentence for each statement
    that is out of date: a threshold changed or removed since, or added on a factor the result covers
    (``factors``; None: don't look for added ones)."""
    from latris.operations._thresholds import _labels, words

    now = {t.id: t for t in thresholds(paths)}
    labels = _labels(paths) if now else {}
    current, stale = [], []
    seen = set()
    for row in rows:
        then = row.get(key)
        if not then:
            current.append(row)
            continue
        seen.add(then["id"])
        t = now.get(then["id"])
        if t is None:
            continue  # removed: the decision no longer turns on it, so nothing is said
        if _same(snapshot(t), then):
            current.append(row)
        else:
            stale.append(f"The decision threshold {words(t, labels.get(t.factor_id))} was changed after "
                         f"{what} was computed; run the analysis again to see the result against it.")
    for t in now.values():
        if factors is not None and t.id not in seen and t.factor_id in factors:
            stale.append(f"The decision threshold {words(t, labels.get(t.factor_id))} was recorded after "
                         f"{what} was computed; run the analysis again to see the result against it.")
    return current, stale


def value_factors(paths: ProjectPaths, model_type: str) -> list[str]:
    """The factors ``model_type``'s model gives a single value (none when it has no predictor or can't run)."""
    from latris.operations import contract

    if model_type not in contract.predictor_types():
        return []
    try:
        predictor = contract.predictor_for(model_type, paths)
        return [] if predictor.problems else sorted({c.target_id for c in predictor.outputs() if "value" in c.kinds})
    except Exception:  # noqa: BLE001 — a half-built model gives no value
        return []


def current_payload(payload: dict[str, Any], paths: ProjectPaths, kind: str = "",
                    model_type: str = "") -> tuple[dict[str, Any], list[str]]:
    """``payload`` with only the statements against thresholds that still hold, and a sentence for each that
    is out of date. A base-case result (``kind`` is ``model_type``'s :func:`base_kind`) computed before a
    threshold on one of its factors was recorded says so too. A payload with none is returned as it is."""
    notes: list[str] = []
    out = payload
    base = payload.get("decision_thresholds")
    if base:
        rows, stale = sort_rows(base.get("rows") or [], base.get("factors"), paths, what=BASE)
        out = {**out, "decision_thresholds": {**base, "rows": rows}}
        notes += stale
    elif kind and model_type and kind == base_kind(model_type) and thresholds(paths):
        # Recorded while the project had no threshold the model gave a value: the result is current (the
        # model hasn't changed), so the factors it gives a value are those the model gives now.
        notes += sort_rows([], value_factors(paths, model_type), paths, what=BASE)[1]
    asked = payload.get("thresholds")
    if isinstance(asked, list) and any(isinstance(r, dict) and r.get("recorded") for r in asked):
        rows, stale = sort_rows(asked, None, paths, key="recorded", what="the sampled runs")
        out = {**out, "thresholds": rows}
        notes += stale
    return out, notes


def claims(payload: dict[str, Any], out: dict[str, list[str]]) -> None:
    """The base case's statements against the thresholds, as interpretation claims."""
    for row in (payload.get("decision_thresholds") or {}).get("rows") or []:
        claim = describe_base(row) + "."
        out["answer_to_question"].append(claim)
        out["implications"].append(claim)


# ── the report's sentence per threshold ──────────────────────────────


def _against(t: DecisionThreshold, results: list[Any], paths: ProjectPaths) -> str:
    """What the current results say about one threshold, in the reader's form (``operations/reader.py``)."""
    from latris.operations import reader

    then = snapshot(t)
    outdated = False
    base = None
    for r in results:
        asked = r.payload.get("thresholds")
        for row in asked if isinstance(asked, list) else []:
            if isinstance(row, dict) and (row.get("recorded") or {}).get("id") == t.id:
                if not _same(row["recorded"], then):
                    outdated = True
                    continue
                share = row["met"] / row["runs"] if row.get("runs") else row.get("share", 0.0)
                return f"across the sampled runs, it holds in {reader.count(share, 'runs')}"
        found = r.payload.get("decision_thresholds") or {}
        for row in found.get("rows") or []:
            if row["threshold"]["id"] != t.id:
                continue
            if _same(row["threshold"], then):
                base = base or row
            else:
                outdated = True
        if found:
            factors = found.get("factors") or []
        else:  # a base case recorded while the project had no threshold it gave a value
            model_type = r.run.target_view or ""
            factors = value_factors(paths, model_type) if r.run.result_kind == base_kind(model_type) else []
        if t.factor_id in factors and not any(row["threshold"]["id"] == t.id for row in found.get("rows") or []):
            outdated = True
    if base is not None:
        value = reader.rounded(base["value"], units=base["units"] or None)
        verdict = "it holds" if base["met"] else "it does not hold"
        if base["margin"] == 0:
            return f"in the base case {verdict}: {base['label']} is {value}, exactly at the line"
        side = "above" if base["value"] > base["line"] else "below"
        margin = reader.rounded(base["margin"], units=base["units"] or None)
        return f"in the base case {verdict}: {base['label']} is {value}, {margin} {side} the line"
    if outdated:
        return "the results were computed before the threshold was set as it is now, so run the analysis again"
    return "no result computed so far says"


def sentences(paths: ProjectPaths, model_type: str | None = None) -> list[str]:
    """One sentence per decision threshold for a reader, stating it and the current results against it: the
    share of the sampled runs that meet it, else the base case's side. Empty for a project with none."""
    from latris.operations._thresholds import _labels, words
    from latris.operations.analysis_results import report_results

    found = thresholds(paths)
    if not found:
        return []
    labels = _labels(paths)
    results = [r for r in report_results(model_types=[model_type] if model_type else None, root=paths.root)
               if not r.stale and r.payload]
    out = []
    for t in found:
        if t.factor_id not in labels:
            continue
        out.append(f"The decision turns on {words(t, labels[t.factor_id])}: {_against(t, results, paths)}.")
    return out
