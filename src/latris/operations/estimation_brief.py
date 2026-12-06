"""Hand an effect estimate off to another tool, and record the estimate that comes back (issue #104).

Latris estimates a DAG's effect by outcome regression only (``operations/estimation.py``). IP weighting,
standardization (the parametric g-formula), g-estimation, doubly robust and machine-learning estimators are
run well by R, Python and analysis agents. What only Latris has is the step before them: the DAG, the
adjustment set it identifies, and the sources behind each link. So rather than building more estimators,
Latris hands that step off and records what comes back.

- :func:`brief` — **out**: a self-contained brief for one treatment → outcome effect. The estimand; the
  adjustment set the DAG identifies, the alternatives, and why each is valid (which backdoor path each
  member blocks); the factors to leave out and why (mediators, other descendants of the treatment,
  colliders); the column mapping when a dataset is given; the links the answer rests on, with their
  sources; and the model's commit and fingerprint, so a result can be matched to the DAG it answers.
  :func:`render_markdown` writes it for a person; the dict itself, as JSON, is for an agent.
- :func:`record_external` — **back in**: an estimate made elsewhere, recorded as a ``dag-external-estimate``
  result in the analysis run log, marked external and unverified. When it answers a brief, the result is
  fingerprinted to the DAG the brief described, so it reads as out of date once the DAG has changed. It is
  shown beside Latris's own regression estimate for the same effect, never in its place.
- :func:`review_external` — a person marks an external estimate reviewed (checked), as for other
  evidence. The run log is append-only, so the review is a new run of the same analysis.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from latris.operations import graph_analysis as ga
from latris.operations._resolve import resolve_entity
from latris.operations.estimation import (
    EstimationError,
    _chosen_adjustment,
    _descendants,
    _map_columns,
    _require_acyclic,
    is_valid_adjustment,
)
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model, load_model_or_default
from latris.schema import Substrate

MODEL_TYPE = "dag"
KIND = "dag-external-estimate"
BRIEF_VERSION = 1
MAX_PATHS = 200  # backdoor paths listed; beyond this the brief says the list is cut short
ASSUMPTIONS = (
    "The DAG is right: no common cause of the treatment and the outcome is missing from it, and no link in it "
    "points the wrong way.",
    "Positivity: units with every combination of the adjustment variables could receive every treatment level.",
    "Consistency: the treatment is well defined, so 'receiving it' means the same thing for every unit.",
)


# ── the brief ────────────────────────────────────────────────────────


def _backdoor_paths(x: str, y: str, edges: list[Any]) -> tuple[list[list[tuple[str, str]]], bool]:
    """Every path from ``x`` to ``y`` that starts with an arrow into ``x``, as [(node, arrow into it)], where
    the arrow is "->" (entered along the link) or "<-" (against it); and whether the list is complete."""
    nbrs: dict[str, list[tuple[str, str]]] = {}
    for e in edges:
        nbrs.setdefault(e.from_id, []).append((e.to_id, "->"))
        nbrs.setdefault(e.to_id, []).append((e.from_id, "<-"))
    out: list[list[tuple[str, str]]] = []
    complete = True

    def walk(node: str, path: list[tuple[str, str]], seen: set[str]) -> None:
        nonlocal complete
        if len(out) >= MAX_PATHS:
            complete = False
            return
        if node == y:
            out.append(list(path))
            return
        for nxt, arrow in nbrs.get(node, []):
            if nxt not in seen:
                path.append((nxt, arrow))
                seen.add(nxt)
                walk(nxt, path, seen)
                seen.discard(nxt)
                path.pop()

    for parent, arrow in nbrs.get(x, []):
        if arrow == "<-" and parent != y:
            walk(parent, [(x, ""), (parent, arrow)], {x, parent})
    return out, complete


def _path_text(path: list[tuple[str, str]], labels: dict[str, str]) -> str:
    out = labels[path[0][0]]
    for node, arrow in path[1:]:
        out += f" {'→' if arrow == '->' else '←'} {labels[node]}"
    return out


def _colliders(path: list[tuple[str, str]]) -> set[str]:
    """Nodes where both arrows on the path point in: entered along a link and left against one."""
    return {path[i][0] for i in range(1, len(path) - 1) if path[i][1] == "->" and path[i + 1][1] == "<-"}


def _blocked_by(path: list[tuple[str, str]], z: set[str], edges: list[Any], labels: dict[str, str]) -> str:
    """How ``z`` blocks one backdoor path, in words."""
    inner = [n for n, _ in path[1:-1]]
    colliders = _colliders(path)
    held = [labels[n] for n in inner if n in z and n not in colliders]
    if held:
        return f"adjusting for {', '.join(held)}"
    for c in inner:
        if c in colliders and not ({c} | _descendants(c, edges)) & z:
            return f"the collider {labels[c]}, left unadjusted"
    return "nothing: it stays open"  # never for a valid set


def _why_valid(x: str, y: str, z: set[str], paths: list[list[tuple[str, str]]], edges: list[Any],
               labels: dict[str, str]) -> list[dict[str, str]]:
    return [{"path": _path_text(p, labels), "blocked_by": _blocked_by(p, z, edges, labels)} for p in paths]


def _ancestors(node: str, edges: list[Any]) -> set[str]:
    parents: dict[str, list[str]] = {}
    for e in edges:
        parents.setdefault(e.to_id, []).append(e.from_id)
    out: set[str] = set()
    stack = list(parents.get(node, []))
    while stack:
        n = stack.pop()
        if n not in out:
            out.add(n)
            stack.extend(parents.get(n, []))
    return out


def _leave_out(x: str, y: str, z: set[str], edges: list[Any], labels: dict[str, str]) -> list[dict[str, str]]:
    """Factors not to adjust for, each with the reason: mediators, other descendants of the treatment, and
    factors that would open a path (colliders, or a collider's descendant) if added to the set."""
    desc = _descendants(x, edges) - {y}
    to_outcome = _ancestors(y, edges)
    out: list[dict[str, str]] = []
    for n in sorted(desc, key=lambda n: labels[n]):
        if n in to_outcome:
            out.append({"factor": labels[n], "kind": "mediator",
                        "reason": f"it lies on a path from {labels[x]} to {labels[y]}: adjusting for it removes part "
                                  "of the effect being estimated"})
        else:
            out.append({"factor": labels[n], "kind": "descendant",
                        "reason": f"{labels[x]} affects it: adjusting for it can bias the estimate (it may share "
                                  f"causes with {labels[y]})"})
    nodes = {e.from_id for e in edges} | {e.to_id for e in edges}
    for n in sorted(nodes - desc - z - {x, y}, key=lambda n: labels[n]):
        if is_valid_adjustment(x, y, edges, z | {n}) == "open_backdoor":
            out.append({"factor": labels[n], "kind": "collider",
                        "reason": "adjusting for it (with the recommended set) opens a non-causal path between "
                                  f"{labels[x]} and {labels[y]}: it is a collider, or a collider's descendant"})
    return out


def _sources_by_link(paths, edges: list[Any]) -> dict[str, list[dict[str, Any]]]:
    from latris.schema import EvidenceLog

    ids = {e.id for e in edges}
    store = load_model_or_default(EvidenceLog, paths.evidence_yaml)
    out: dict[str, list[dict[str, Any]]] = {}
    for ev in store.citations:
        if ev.target_id is not None and ev.target_id in ids:
            out.setdefault(ev.target_id, []).append(
                {"source": ev.bibkey, "stance": ev.stance, "support": ev.support_verdict,
                 **({"quote": ev.quote} if ev.quote else {})})
    return out


def _rationales(paths, edges: list[Any]) -> dict[str, str]:
    from latris.schema.attributes import PolaritySet

    ids = {e.id for e in edges}
    pol = paths.attributes_dir / "polarity.yaml"
    store = load_model_or_default(PolaritySet, pol)
    return {p.target_id: p.rationale for p in store.entries if p.target_id in ids and p.rationale}


def _links(paths, x: str, y: str, z: set[str], edges: list[Any], labels: dict[str, str]) -> list[dict[str, Any]]:
    """The links the answer rests on: every link among the treatment, the outcome, the recommended set and
    the factors on a path between them; each with its sources and reason, and whether a person has checked it."""
    relevant = ({x, y} | z | _ancestors(x, edges) | _ancestors(y, edges)) - (_descendants(y, edges) - {y})
    sources = _sources_by_link(paths, edges)
    why = _rationales(paths, edges)
    out = []
    for e in sorted(edges, key=lambda e: (labels[e.from_id], labels[e.to_id])):
        if e.from_id in relevant and e.to_id in relevant:
            out.append({"from": labels[e.from_id], "to": labels[e.to_id], "id": e.id,
                        "checked": e.checked is not None, "origin": e.origin,
                        **({"reason": why[e.id]} if e.id in why else {}),
                        "sources": sources.get(e.id, [])})
    return out


def _dataset_columns(paths, dataset: str, columns: dict[str, str] | None, substrate: Substrate, x: str, y: str,
                     labels: dict[str, str]) -> tuple[dict[str, str], dict[str, Any]]:
    """Each factor's column in a registered dataset, and what the brief says of the dataset."""
    from latris.operations import datasets as data_ops
    from latris.operations._data_engine import load_dataframe

    ds = data_ops.get_dataset(dataset, root=paths.root)
    df = load_dataframe(paths.root / ds.location)
    overrides = {resolve_entity(k, substrate.entities).id: v for k, v in (columns or {}).items()}
    colmap = _map_columns(df, substrate.entities, overrides)
    for nid, role in ((x, "treatment"), (y, "outcome")):
        if nid not in colmap:
            raise EstimationError(f"the dataset has no column for {labels[nid]} ({role}); name one with "
                                  f"--column \"{labels[nid]}=<column>\"")
    return colmap, {"dataset": ds.name, "location": ds.location, "rows": int(len(df))}


_PARENTS = "the treatment's parents (always valid; the search for smaller sets stopped at its limit)"


def _recommended(x: str, y: str, edges: list[Any], labels: dict[str, str], complete: bool,
                 minimal: list[set[str]], given: set[str] | None, measured: set[str] | None,
                 dataset: str | None) -> tuple[set[str], str]:
    """The set the brief recommends, and how it was chosen."""
    parents = {e.from_id for e in edges if e.to_id == x}
    if given is not None:
        why = is_valid_adjustment(x, y, edges, given)
        if why:
            from latris.operations.estimation import _INVALID_ADJUSTMENT

            raise EstimationError(f"that adjustment set isn't valid for this DAG: {_INVALID_ADJUSTMENT[why]}")
        return given, "as given, and checked against the DAG"
    if measured is not None:
        if measured >= parents and not complete and not any(set(s) <= measured for s in minimal):
            return parents, _PARENTS
        z, _ = _chosen_adjustment(x, y, edges, measured, labels)
        return z, f"the smallest valid set {dataset} measures"
    if minimal:
        return set(minimal[0]), "the smallest valid set in the DAG"
    if is_valid_adjustment(x, y, edges, parents) is None:
        return parents, _PARENTS
    raise EstimationError(f"no valid adjustment set was found for {labels[x]} → {labels[y]}")


def brief_fingerprint(root: Path | None = None) -> str:
    """The fingerprint a brief records and an external estimate is judged by (``analysis_results.fingerprint``
    of the DAG): it changes when the DAG does, so an estimate made from an older brief reads as out of date."""
    from latris.operations.analysis_results import fingerprint

    return fingerprint(require_project(root), MODEL_TYPE)


def brief(
    treatment: str,
    outcome: str,
    *,
    dataset: str | None = None,
    columns: dict[str, str] | None = None,
    adjust: list[str] | None = None,
    contrast: str | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """A brief for estimating the effect of ``treatment`` on ``outcome`` outside Latris.

    The recommended set is ``adjust`` when given (checked against the DAG, not trusted); otherwise the
    smallest valid set (with ``dataset``, a registered one, the smallest it measures, and the brief maps each
    factor to its column). If the search for one stops at its limit, the treatment's parents, which are always
    a valid set when the DAG is right.
    """
    from latris.repo import git

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    labels = {e.id: e.label for e in substrate.entities}
    edges = ga.causal_edges(substrate.edges)
    _require_acyclic(edges, labels)
    x = resolve_entity(treatment, substrate.entities).id
    y = resolve_entity(outcome, substrate.entities).id
    if x == y:
        raise EstimationError("the treatment and the outcome are the same factor")
    if y not in _descendants(x, edges):
        raise EstimationError(f"the DAG has no directed path from {labels[x]} to {labels[y]}, so it says the effect "
                              "is zero; add the link you expect before asking for an estimate")

    search = ga.find_adjustment_sets(x, y, edges)
    minimal = sorted(search.sets, key=lambda s: (len(s), sorted(labels[n] for n in s)))
    colmap: dict[str, str] = {}
    data: dict[str, Any] | None = None
    if dataset is not None:
        colmap, data = _dataset_columns(paths, dataset, columns, substrate, x, y, labels)
    z, how = _recommended(x, y, edges, labels, search.complete, minimal,
                          None if adjust is None else {resolve_entity(a, substrate.entities).id for a in adjust},
                          None if data is None else set(colmap), None if data is None else data["dataset"])
    if data is not None:
        named = {x, y} | z | {m for s in minimal for m in s}
        data["columns"] = {labels[n]: colmap[n] for n in sorted(colmap, key=lambda n: labels[n]) if n in named}
        data["unmeasured"] = sorted({labels[n] for n in named if n not in colmap})

    paths_bd, complete = _backdoor_paths(x, y, edges)

    def described(s: set[str]) -> dict[str, Any]:
        return {"set": sorted(labels[n] for n in s), "why_valid": _why_valid(x, y, s, paths_bd, edges, labels)}

    alternatives = [described(set(s)) for s in minimal if set(s) != z]
    model_commit = git.head_sha(paths.root) if git.is_repo(paths.root) else ""
    return {
        "brief_version": BRIEF_VERSION,
        "question": _question(paths),
        "estimand": {
            "treatment": labels[x], "outcome": labels[y], "treatment_id": x, "outcome_id": y,
            "contrast": contrast or (f"the average causal effect of {labels[x]} on {labels[y]}: the mean of "
                                     f"{labels[y]} had everyone received the treatment level compared, minus had "
                                     "everyone received the reference level (for a numeric treatment, per unit)"),
        },
        "adjustment": {
            "recommended": described(z) | {"how": how},
            "alternatives": alternatives,
            "minimal_sets_complete": search.complete,
            "backdoor_paths": [_path_text(p, labels) for p in paths_bd],
            "backdoor_paths_complete": complete,
        },
        "leave_out": _leave_out(x, y, z, edges, labels),
        "data": data,
        "links": _links(paths, x, y, z, edges, labels),
        "assumptions": list(ASSUMPTIONS),
        "model": {"commit": model_commit, "fingerprint": brief_fingerprint(paths.root)},
        "return": {
            "how": "Record the estimate back with `latris analyse record-estimate` (pass this brief with --brief), "
                   "or the dag_external_estimate analysis in a build spec. It is recorded as unverified until a "
                   "person reviews it, and shown beside Latris's own regression estimate.",
            "fields": ["estimate", "ci_low", "ci_high", "estimator", "software", "measure", "n", "code_ref"],
        },
    }


def _question(paths) -> str:
    try:
        from latris.operations.project import load_foundation

        return (load_foundation(paths.root)[1].statement or "").strip()
    except Exception:  # noqa: BLE001 — the question is a courtesy; a brief doesn't depend on it
        return ""


def render_markdown(b: dict[str, Any]) -> str:
    """The brief for a person to read."""
    est, adj = b["estimand"], b["adjustment"]
    rec = adj["recommended"]
    lines = [f"# Estimation brief: the effect of {est['treatment']} on {est['outcome']}", ""]
    if b.get("question"):
        lines += [f"Question: {b['question']}", ""]
    lines += ["## Estimand", "", f"- Treatment: **{est['treatment']}**", f"- Outcome: **{est['outcome']}**",
              f"- Contrast: {est['contrast']}", ""]
    lines += ["## Adjust for", "", f"**{', '.join(rec['set']) or 'nothing: no backdoor path is open'}**: "
              f"{rec['how']}.", ""]
    if rec["why_valid"]:
        lines += ["It contains no factor the treatment affects, and blocks every backdoor path:", ""]
        lines += [f"- {w['path']}: blocked by {w['blocked_by']}" for w in rec["why_valid"]]
        lines.append("")
    if not adj["backdoor_paths_complete"]:
        lines += [f"(Only the first {len(adj['backdoor_paths'])} backdoor paths are listed.)", ""]
    if adj["alternatives"]:
        lines += ["Other valid sets, any of which removes the confounding the DAG shows:", ""]
        lines += [f"- {', '.join(a['set']) or '(none)'}" for a in adj["alternatives"]]
        lines.append("")
    if not adj["minimal_sets_complete"]:
        lines += ["The search for valid sets stopped at its limit; a larger one may also exist.", ""]
    if b["leave_out"]:
        lines += ["## Don't adjust for", ""]
        lines += [f"- **{f['factor']}** ({f['kind']}): {f['reason']}." for f in b["leave_out"]]
        lines.append("")
    if b.get("data"):
        d = b["data"]
        lines += ["## Data", "", f"{d['dataset']} ({d['location']}, {d['rows']} rows). Columns:", ""]
        lines += [f"- {k}: `{v}`" for k, v in d["columns"].items()]
        if d["unmeasured"]:
            lines += ["", f"Not measured: {', '.join(d['unmeasured'])}."]
        lines.append("")
    if b["links"]:
        lines += ["## The links this rests on", ""]
        for ln in b["links"]:
            src = "; ".join(s["source"] + ("" if s["stance"] == "for" else " (against)") for s in ln["sources"])
            lines.append(f"- {ln['from']} → {ln['to']}" + (f": {ln['reason']}" if ln.get("reason") else "")
                         + (f" [{src}]" if src else " [no source]")
                         + ("" if ln["checked"] else " (not yet checked by a person)"))
        lines.append("")
    lines += ["## Assumptions", ""] + [f"- {a}" for a in b["assumptions"]] + [""]
    m = b["model"]
    lines += ["## Bringing the estimate back", "", b["return"]["how"], "",
              f"Model commit `{m['commit'][:12] or 'none'}`, fingerprint `{m['fingerprint']}`.", ""]
    return "\n".join(lines)


# ── the estimate that comes back ─────────────────────────────────────


def _load_brief(brief_in: dict[str, Any] | str | Path | None) -> dict[str, Any] | None:
    if brief_in is None or isinstance(brief_in, dict):
        return brief_in
    try:
        data = json.loads(Path(brief_in).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EstimationError(f"couldn't read the brief {brief_in} as JSON ({exc}); write it with "
                              "`latris --json analyse brief`") from exc
    if isinstance(data, dict) and isinstance(data.get("result"), dict):
        data = data["result"]  # as `latris --json analyse brief` prints it
    if not isinstance(data, dict) or "estimand" not in data or "model" not in data:
        raise EstimationError(f"{brief_in} isn't an estimation brief")
    return data


def _latris_estimate(x: str, y: str, root: Path) -> dict[str, Any] | None:
    """Latris's own regression estimate of the same effect, if one is recorded: the latest."""
    from latris.operations.analysis_results import load_payload
    from latris.operations.analysis_runs import iter_runs

    latest = None
    for run in iter_runs(root=root):
        if run.result_kind == "dag-estimate" and run.analysis_key.startswith(f"dag-estimate|{x}|{y}|"):
            latest = run
    if latest is None:
        return None
    p = load_payload(latest, root=root) or {}
    e = p.get("effect") or {}
    if "estimate" not in e:
        return None
    return {"run_id": latest.id, "estimate": e["estimate"], "ci_low": e["ci_low"], "ci_high": e["ci_high"],
            "model": p.get("model"), "se_type": p.get("se_type"), "dataset": (p.get("dataset") or {}).get("name"),
            "adjustment": p.get("adjustment", []), "n": p.get("n")}


def record_external(
    treatment: str,
    outcome: str,
    estimate: float,
    *,
    estimator: str,
    ci_low: float | None = None,
    ci_high: float | None = None,
    software: str | None = None,
    measure: str | None = None,
    n: int | None = None,
    data_source: str | None = None,
    adjust: list[str] | None = None,
    brief: dict[str, Any] | str | Path | None = None,
    code_ref: str | None = None,
    notes: str | None = None,
    root: Path | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Record an effect estimate made outside Latris. Returns (commit_sha, run_id, payload).

    ``brief`` (the brief it answers, as a dict or a JSON file) ties it to the DAG the brief described: the
    result reads as out of date once the DAG has changed. ``adjust`` is what the analyst adjusted for
    (default: the brief's recommended set); it is checked against the DAG and a warning recorded if it isn't
    a valid backdoor set (the analyst may have identified the effect another way, e.g. an instrument).
    """
    from latris.schema.common import default_origin

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    labels = {e.id: e.label for e in substrate.entities}
    edges = ga.causal_edges(substrate.edges)
    x = resolve_entity(treatment, substrate.entities).id
    y = resolve_entity(outcome, substrate.entities).id
    if x == y:
        raise EstimationError("the treatment and the outcome are the same factor")
    _check_numbers(estimator, estimate, ci_low, ci_high)

    b = _load_brief(brief)
    fp = None
    brief_ref: dict[str, Any] | None = None
    if b is not None:
        est = b["estimand"]
        if (est.get("treatment_id"), est.get("outcome_id")) != (x, y):
            raise EstimationError(f"the brief is for {est.get('treatment')} → {est.get('outcome')}, not "
                                  f"{labels[x]} → {labels[y]}")
        fp = b["model"]["fingerprint"]
        brief_ref = {"commit": b["model"].get("commit", ""), "fingerprint": fp,
                     "recommended": b["adjustment"]["recommended"]["set"]}
    if adjust is not None:
        z_ids = {resolve_entity(a, substrate.entities).id for a in adjust}
    elif b is not None:
        z_ids = {resolve_entity(a, substrate.entities).id for a in b["adjustment"]["recommended"]["set"]}
    else:
        z_ids = None
    warnings: list[str] = []
    if z_ids is not None:
        why = is_valid_adjustment(x, y, edges, z_ids)
        if why:
            from latris.operations.estimation import _INVALID_ADJUSTMENT

            warnings.append(f"the adjustment set isn't a valid backdoor set for the DAG: {_INVALID_ADJUSTMENT[why]}")
    if fp is not None and fp != brief_fingerprint(paths.root):
        warnings.append("the DAG has changed since the brief was written")

    payload: dict[str, Any] = {
        "treatment": labels[x], "outcome": labels[y], "treatment_id": x, "outcome_id": y,
        "estimate": float(estimate),
        "ci_low": None if ci_low is None else float(ci_low), "ci_high": None if ci_high is None else float(ci_high),
        "estimator": estimator.strip(), "software": _clean(software), "measure": _clean(measure), "n": n,
        "data_source": _clean(data_source), "adjustment": None if z_ids is None else sorted(labels[i] for i in z_ids),
        "brief": brief_ref, "code_ref": _clean(code_ref), "notes": _clean(notes),
        "external": True, "origin": default_origin(), "checked": False, "reviewed_by": None,
        "latris_estimate": _latris_estimate(x, y, paths.root),
        "warnings": warnings,
    }
    sha, run = _record(payload, fp, paths.root)
    return sha, run, payload


def _check_numbers(estimator: str, estimate: float, ci_low: float | None, ci_high: float | None) -> None:
    if not estimator.strip():
        raise EstimationError("name the estimator (e.g. IPW, g-formula, AIPW)")
    for name, v in (("estimate", estimate), ("ci_low", ci_low), ("ci_high", ci_high)):
        if v is not None and not math.isfinite(v):
            raise EstimationError(f"{name} must be a finite number")
    if (ci_low is None) != (ci_high is None):
        raise EstimationError("give both ends of the interval, or neither")
    if ci_low is not None and ci_high is not None and not ci_low <= estimate <= ci_high:
        raise EstimationError(f"the interval ({ci_low}, {ci_high}) doesn't contain the estimate {estimate}")


def _clean(v: str | None) -> str | None:
    return (v or "").strip() or None


def _key(p: dict[str, Any]) -> str:
    return f"{KIND}|{p['treatment_id']}|{p['outcome_id']}|{p['estimator'].lower()}|{p.get('data_source') or ''}"


def _record(payload: dict[str, Any], fp: str | None, root: Path) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    sha, run = record_result(
        kind=KIND,
        key=_key(payload),
        payload=payload,
        purpose="parameter-estimation",
        algorithm=f"{payload['estimator']} (external)",
        library_version=payload["software"] or "external",
        summary=describe(payload),
        model_type=MODEL_TYPE,
        hyperparameters={"external": True, "estimator": payload["estimator"], "adjustment": payload["adjustment"],
                         "code_ref": payload["code_ref"], "brief_commit": (payload["brief"] or {}).get("commit")},
        metrics={"estimate": payload["estimate"], **({"n": payload["n"]} if payload["n"] is not None else {})},
        affected_target_ids=[payload["treatment_id"], payload["outcome_id"]],
        model_fingerprint=fp,
        imported=True,  # computed elsewhere and recorded here
        checked=_person_check(root) if payload["checked"] else None,
        commit_subject=(f"Analysis: external {payload['estimator']} estimate of {payload['treatment']} on "
                        f"{payload['outcome']}" + (" (reviewed)" if payload["checked"]
                                                   else "")),
        root=root,
    )
    return sha, run.id


def _person_check(root: Path) -> Any:
    from latris.operations._actor import check

    return check(root)


def review_external(run_id: str, *, root: Path | None = None) -> tuple[str, str, dict[str, Any]]:
    """A person marks an external estimate reviewed. Records the same result again, checked and
    naming the reviewer, judged against the same DAG as before. Returns (commit_sha, run_id, payload)."""
    from latris.operations.analysis_results import load_payload
    from latris.operations.analysis_runs import iter_runs
    from latris.operations.errors import NotFoundError
    from latris.repo import git
    from latris.schema.common import default_origin

    paths = require_project(root)
    if default_origin() != "human-direct":
        raise EstimationError("only a person can review an external estimate; an AI-driven session can't")
    runs = [r for r in iter_runs(root=paths.root) if r.result_kind == KIND]
    exact = [r for r in runs if r.id == run_id]
    found = exact or [r for r in runs if len(run_id) >= 4 and r.id.startswith(run_id)]
    if not found:
        raise NotFoundError(f"no external estimate {run_id!r}")
    if len(found) > 1:
        raise EstimationError(f"{run_id!r} starts more than one external estimate's run id; give more of it")
    run = found[0]
    payload = load_payload(run, root=paths.root)
    if payload is None:
        raise NotFoundError(f"the result of {run_id!r} is missing")
    name, email = git.get_effective_identity(paths.root)
    payload = {**payload, "checked": True, "reviewed_by": name or email}
    sha, new_id = _record(payload, run.model_fingerprint or None, paths.root)
    return sha, new_id, payload


def _g(v: float | None) -> str:
    return "?" if v is None else f"{v:.4g}"


def describe(p: dict[str, Any]) -> str:
    ci = f" (95% CI {_g(p['ci_low'])} to {_g(p['ci_high'])})" if p.get("ci_low") is not None else ""
    by = f"{p['estimator']}" + (f", {p['software']}" if p.get("software") else "")
    status = "reviewed" if p.get("checked") else "unverified"
    return (f"External estimate of the effect of {p['treatment']} on {p['outcome']} ({by}; {status}): "
            f"{_g(p['estimate'])}{' ' + p['measure'] if p.get('measure') else ''}{ci}")
