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


# ── whether a statement still holds ──────────────────────────────────


def sort_rows(rows: list[dict[str, Any]], paths: ProjectPaths, key: str = "threshold", what: str = "this result",
              unanswered: list[str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """The rows whose threshold is as it was when the result was computed, and a sentence for each statement
    that is out of date: its threshold changed since, or (``unanswered``, by ID) recorded since on something
    the result could have answered. A removed threshold's statement is dropped with nothing said."""
    from latris.operations._thresholds import _labels, words

    now = {t.id: t for t in thresholds(paths)}
    labels = _labels(paths) if now else {}
    current, stale = [], []
    for row in rows:
        then = row.get(key)
        t = now.get(then["id"]) if then else None
        if not then or (t is not None and _same(snapshot(t), then)):
            current.append(row)
        elif t is not None:
            stale.append(f"The decision threshold {words(t, labels.get(t.factor_id))} was changed after "
                         f"{what} was computed; run the analysis again to see the result against it.")
    for tid in unanswered or []:
        t = now[tid]
        stale.append(f"The decision threshold {words(t, labels.get(t.factor_id))} was recorded after "
                     f"{what} was computed; run the analysis again to see the result against it.")
    return current, stale


def current_payload(payload: dict[str, Any], paths: ProjectPaths,
                    unanswered: list[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    """``payload`` with only the statements against thresholds that still hold, and a sentence for each that
    is out of date. ``unanswered``: for a base-case result, the thresholds recorded since that its model
    answers (``threshold_base.unanswered``). A payload with none is returned as it is."""
    notes: list[str] = []
    out = payload
    if payload.get("decision_thresholds") or unanswered:
        rows, notes = sort_rows(payload.get("decision_thresholds") or [], paths, what=BASE, unanswered=unanswered)
        out = {**out, "decision_thresholds": rows}
    asked = payload.get("thresholds")
    if isinstance(asked, list) and any(isinstance(r, dict) and r.get("recorded") for r in asked):
        rows, stale = sort_rows(asked, paths, key="recorded", what="the sampled runs")
        out = {**out, "thresholds": rows}
        notes += stale
    return out, notes


def claims(payload: dict[str, Any], out: dict[str, list[str]]) -> None:
    """The base case's statements against the thresholds, as interpretation claims."""
    for row in payload.get("decision_thresholds") or []:
        claim = describe_base(row) + "."
        out["answer_to_question"].append(claim)
        out["implications"].append(claim)


def reader_claims(payload: dict[str, Any], out: dict[str, list[str]]) -> None:
    """The base case's statements against the thresholds as the reader's form words them (``operations/reader.py``),
    for the interpretation sections someone deciding reads: "In the base case it holds: Fish stock is 42 kt, 12 kt
    above the line (Fish stock above 30 kt at time 10)." The threshold itself is as it was given."""
    for row in payload.get("decision_thresholds") or []:
        said = _base_words(row)
        claim = f"{said[0].upper()}{said[1:]} ({row['statement']})."
        out["answer_to_question"].append(claim)
        out["implications"].append(claim)


# ── the report's sentence per threshold ──────────────────────────────


def _against(t: DecisionThreshold, results: list[tuple[dict[str, Any], list[str]]]) -> str:
    """What the current results say about one threshold, in the reader's form (``operations/reader.py``).
    ``results``: each current result's payload, with the thresholds recorded since that it could have
    answered (``threshold_base.unanswered``)."""
    from latris.operations import reader

    then = snapshot(t)
    outdated = False
    base = None
    for payload, unanswered in results:
        asked = payload.get("thresholds")
        for row in asked if isinstance(asked, list) else []:
            if isinstance(row, dict) and (row.get("recorded") or {}).get("id") == t.id:
                if not _same(row["recorded"], then):
                    outdated = True
                    continue
                share = row["met"] / row["runs"] if row.get("runs") else row.get("share", 0.0)
                return f"across the sampled runs, it holds in {reader.count(share, 'runs')}"
        for row in payload.get("decision_thresholds") or []:
            if row["threshold"]["id"] == t.id and _same(row["threshold"], then):
                base = base or row
            elif row["threshold"]["id"] == t.id:
                outdated = True
        outdated = outdated or t.id in unanswered
    if base is not None:
        return _base_words(base)
    if outdated:
        return "the results were computed before the threshold was set as it is now, so run the analysis again"
    return "no current result is read against it yet"


def _base_words(base: dict[str, Any]) -> str:
    from latris.operations import reader

    value = reader.rounded(base["value"], units=base["units"] or None)
    verdict = "it holds" if base["met"] else "it does not hold"
    if base["margin"] == 0:
        return f"in the base case {verdict}: {base['label']} is {value}, exactly at the line"
    side = "above" if base["value"] > base["line"] else "below"
    margin = reader.rounded(base["margin"], units=base["units"] or None)
    return f"in the base case {verdict}: {base['label']} is {value}, {margin} {side} the line"


def sentences(paths: ProjectPaths, results: list[tuple[dict[str, Any], list[str]]]) -> list[str]:
    """One sentence per decision threshold for a reader, stating it and the current results against it: the
    share of the sampled runs that meet it, else the base case's side. ``results`` as :func:`_against` takes
    them. Empty for a project with none."""
    from latris.operations._thresholds import _labels, words

    found = thresholds(paths)
    if not found:
        return []
    labels = _labels(paths)
    return [f"The decision turns on {words(t, labels[t.factor_id])}: {_against(t, results)}."
            for t in found if t.factor_id in labels]
