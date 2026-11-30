"""Survival extrapolation as an analysis layer on Markov cohort models (``operations/survival.py``).

Parametric survival distributions fitted to individual time-to-event data with censoring, compared by AIC and
against Kaplan–Meier, and (with a ``link``) written onto a Markov transition as its hazard — how the fit reads in
the report, the claims it supports, how a build spec reruns it, and the dataset files that make it out of date.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.survival import describe

    out = [md.esc(describe(p)) + ".", ""]
    groups = p["groups"][1:]
    head = ["Distribution", "Rate", "Shape", *[f"HR {g}" for g in groups], "Log-likelihood", "AIC", "ΔAIC", "BIC"]
    rows = [[f["distribution"], md.fmt(f["rate"]), md.fmt(f["shape"]) if f["shape"] is not None else "—",
             *[md.fmt(f["hazard_ratios"][g]["estimate"]) for g in groups],
             md.fmt(f["loglik"]), md.fmt(f["aic"]), md.fmt(f["delta_aic"]), md.fmt(f["bic"])] for f in p["fits"]]
    out += md.table(head, rows)
    cps = p["checkpoints"]
    srows = []
    for g in p["by_group"]:
        for f in p["fits"]:
            fit = g["fits"][f["distribution"]]
            srows.append([md.esc(g["group"]), f["distribution"], md.fmt(fit["max_gap"]),
                          md.fmt(fit["median"]) if fit["median"] is not None else "never",
                          *[md.fmt(fit["survival"][str(c)]) for c in cps]])
    out += ["Survival each fit implies, and its largest gap from the Kaplan–Meier curve within the data (follow-up "
            f"ends at {md.fmt(p['follow_up'])}):", ""]
    out += md.table(["Group", "Distribution", "Gap from KM", "Median", *[f"S({md.fmt(c)})" for c in cps]], srows)
    if p["warnings"]:
        out += ["Cautions: " + md.esc("; ".join(p["warnings"])) + ".", ""]
    out += ["The extrapolation holds only if: " + " ".join(p["assumptions"]), ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.survival import describe

    out["answer_to_question"].append(describe(p) + ".")
    out["assumptions_limitations"].append(
        "Beyond the follow-up the survival curve is an assumption: distributions that fit the data alike can "
        "extrapolate very differently, so the choice rests on plausibility as well as AIC."
    )
    for w in p["warnings"]:
        out["open_questions"].append(f"Survival fit: {w}.")


def _run(a, root: Path) -> str:
    from latris.operations import survival

    if not (a.dataset and a.time and a.event):
        raise ValueError("a survival fit needs dataset, time and event")
    payload, _ = survival.run(a.dataset, time=a.time, event=a.event, group=a.group, reference=a.reference_group,
                              distributions=a.distributions or None, link=a.link, distribution=a.distribution,
                              strategies=a.strategies, ranges=bool(a.ranges), clock=a.clock or "model", root=root)
    return payload["run_id"]


def _definition(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    how = p.get("apply") or {}  # what the fit was written onto, so a rebuilt project's hazard cites its own run
    return make_analysis(kind="markov_fit_survival", dataset=p["dataset"]["name"], time=p["time"], event=p["event"],
                         group=p["group"], reference_group=p["reference"],
                         distributions=[f["distribution"] for f in p["fits"]], link=how.get("link"),
                         distribution=how.get("distribution"), strategies=how.get("strategies") or {},
                         ranges=how.get("ranges") or None,
                         clock=how.get("clock") if how.get("clock") not in (None, "model") else None)


def _fingerprint(paths) -> list[Path]:
    files = sorted(paths.data_files_dir.glob("*")) if paths.data_files_dir.exists() else []
    return [paths.data_datasets_yaml, *files]


# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'markov-survival': ('fit_survival',
        'Fit exponential, Weibull and Gompertz survival distributions to individual time-to-event data with '
        'censoring (a time column and a 1/0 event column; optionally a group column, giving each group a hazard '
        'ratio), ranked by AIC and compared with Kaplan-Meier, with the survival each implies past the data. '
        'With link, writes the chosen fit onto that Markov transition as its hazard (and each group\'s ratio on '
        'the strategy in strategies), optionally with PSA ranges from the fit. Needs a dataset (latris data add).'),
}

register_analysis(Analysis(
    model_type="markov",
    result=ResultKind(step="analyse.estimation", tool=ChatTool(*_TOOLS['markov-survival']),
                      kind="markov-survival", title="Markov: survival fitted to data", render=_render,
                      analysis="markov_fit_survival", run=_run, definition=_definition, claims=_claims,
                      needs_dataset=True),
    fingerprint_files=_fingerprint,
))
