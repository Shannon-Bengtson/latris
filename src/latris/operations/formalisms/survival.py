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


def _reader_group(g: dict[str, Any], best: str, grouped: bool) -> str:
    """When half of a group have had the event, on the curve that fits best."""
    from latris.operations import reader

    who = f"the {g['group']} group" if grouped else "them"
    median = g["fits"][best]["median"]
    if median is None:
        return f"fewer than half of {who} have had the event by the end of the curve"
    return f"half of {who} have had the event after about {reader.rounded(median)}"


def _reader_line(p: dict[str, Any]) -> str:
    from latris.operations import reader

    grouped = bool(p["group"]) and len(p["by_group"]) > 1
    first = p["by_group"][0]
    said = _reader_group(first, p["best"], grouped)
    return (f"Of the {p['n']} records in {p['dataset']['name']}, {p['events']} had the event during up to about "
            f"{reader.rounded(p['follow_up'])} of follow-up (time in {p['time']}). On the curve that fits them best, "
            f"{said}.")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    out["answer_to_question"].append(_reader_line(p))
    grouped = bool(p["group"]) and len(p["by_group"]) > 1
    best = next(f for f in p["fits"] if f["distribution"] == p["best"])
    for g in p["by_group"][1:] if grouped else []:
        ratio = best["hazard_ratios"].get(g["group"])
        faster = (f"The {g['group']} group has the event at about {reader.rounded(ratio['estimate'])} times the "
                  f"rate of the {p['reference']} group, and " if ratio else f"In the {g['group']} group, ")
        out["answer_to_question"].append(f"{faster}{_reader_group(g, p['best'], grouped)}.")
    first = p["by_group"][0]
    last = p["checkpoints"][-1]
    left = first["fits"][p["best"]]["survival"].get(str(last))
    limit = (f"Past the end of the data (about {reader.rounded(p['follow_up'])}), the curve is an assumption: "
             "curves that fit the data about as well can say very different things about later years.")
    if left is not None and last > p["follow_up"]:
        who = f"of the {first['group']} group" if grouped else ""
        share = (f"almost none {who}".rstrip() if left * 1_000_000 < 0.5 else
                 reader.count(min(max(left, 0.0), 1.0), who or None))
        limit += f" At about {reader.rounded(last)}, the curve that fits best has {share} still without the event."
    out["assumptions_limitations"].append(limit)
    if p["warnings"]:
        out["open_questions"].append("The fit carries cautions that whoever checks it should look at before the "
                                     "curve is relied on; they are in its technical summary.")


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
    # The registration holds each dataset's fingerprint: new bytes change it (per input: is_stale).
    return [paths.data_datasets_yaml]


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
                      reader_summary=_reader_line, reader_claims=_reader_claims, needs_dataset=True),
    fingerprint_files=_fingerprint,
))
