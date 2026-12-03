"""Effect estimation as an analysis layer on the DAG (``operations/estimation.py``).

Not a model type: it adds the ``dag-estimate`` result to the existing DAG — how it reads in the report,
the claims it supports, how a build spec or share link reruns it, and the dataset files that make an
estimate out of date when they change.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.estimation import describe

    e, u = p["effect"], p["unadjusted"]
    logistic = p["model"] == "logistic"
    out = [describe(p) + ".", ""]
    how = "the smallest valid backdoor set the dataset measures" if p["adjustment_how"] != "given" else "as given"
    adj = ", ".join(p["adjustment"]) or "nothing (no backdoor path)"
    out += [f"Adjusted for {adj} — {how}. Model: {p['model']} regression, {p['se_type']} standard errors; "
            f"{p['n']} complete rows from {p['dataset']['name']}.", ""]
    if logistic:
        rows = [[name, md.fmt(r["odds_ratio"]), f"{md.fmt(r['or_ci_low'])} – {md.fmt(r['or_ci_high'])}", md.fmt(r["p"])]
                for name, r in (("Adjusted", e), ("Unadjusted", u))]
        out += md.table(["", "Odds ratio", "95% CI", "p"], rows)
    else:
        rows = [[name, md.fmt(r["estimate"]), f"{md.fmt(r['ci_low'])} – {md.fmt(r['ci_high'])}", md.fmt(r["p"])]
                for name, r in (("Adjusted", e), ("Unadjusted", u))]
        out += md.table(["", f"Change in {p['outcome']} per unit of {p['treatment']}", "95% CI", "p"], rows)
    if p["coding"]:
        out += ["Coded as 0/1: " + "; ".join(f"{k}: {v['0']} = 0, {v['1']} = 1" for k, v in p["coding"].items())
                + ".", ""]
    if p["warnings"]:
        out += ["Cautions: " + "; ".join(p["warnings"]) + ".", ""]
    out += ["This is the effect only if: " + " ".join(p["assumptions"]), ""]
    return out


def _charts(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("estimate-forest", {})]


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.estimation import describe

    out["answer_to_question"].append(describe(p) + ".")
    e, u = p["effect"], p["unadjusted"]
    if p["adjustment"] and abs(u["estimate"]) > 0:
        shift = (e["estimate"] - u["estimate"]) / abs(u["estimate"])
        if abs(shift) >= 0.1:
            out["answer_to_question"].append(
                f"Adjusting for {', '.join(p['adjustment'])} moved the estimate {abs(shift):.0%} "
                f"({'down' if shift < 0 else 'up'}) from the unadjusted association."
            )
    if e["ci_low"] <= 0 <= e["ci_high"]:
        out["confidence_assessment"].append(
            f"The 95% interval for the effect of {p['treatment']} on {p['outcome']} includes no effect."
        )
    out["assumptions_limitations"].append(
        f"The estimate of {p['treatment']} → {p['outcome']} is causal only if the DAG leaves out no common cause, "
        f"the {p['model']} model's form is right, and every unit could receive every treatment level."
    )
    for w in p["warnings"]:
        out["open_questions"].append(f"Estimate of {p['treatment']} → {p['outcome']}: {w}.")


def _run(a, root: Path) -> str:
    from latris.operations import estimation

    if not (a.treatment and a.outcome and a.dataset):
        raise ValueError("an effect estimate needs treatment, outcome and dataset")
    payload = estimation.estimate(a.treatment, a.outcome, a.dataset, adjust=a.adjust or None,
                                  columns=a.columns or None, estimator=a.estimator or "auto", se=a.se or "hc3",
                                  root=root)
    return estimation.record(payload, root=root)[1]


def _definition(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(
        kind="dag_estimate", treatment=p["treatment"], outcome=p["outcome"], dataset=p["dataset"]["name"],
        adjust=p["adjustment"] if p["adjustment_how"] == "given" else [],
        columns={k: v for k, v in p["columns"].items() if v != k}, estimator=p["model"],
        se=p.get("se") if p.get("se") == "model" else None,
    )


def _fingerprint(paths) -> list[Path]:
    # An estimate goes out of date when the data it was fitted to changes.
    files = sorted(paths.data_files_dir.glob("*")) if paths.data_files_dir.exists() else []
    return [paths.data_datasets_yaml, *files]



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'dag-estimate': ('estimate_effect',
        'The effect of treatment on outcome from a registered dataset, adjusting for the smallest valid '
        'set the DAG identifies (or adjust), with the unadjusted comparison beside it. Needs a dataset '
        '(latris data add).'),
}

register_analysis(Analysis(
    model_type="dag",
    result=ResultKind(step="analyse.estimation", tool=ChatTool(*_TOOLS['dag-estimate']),
                      kind="dag-estimate", title="Effect estimate", render=_render, analysis="dag_estimate",
                      run=_run, definition=_definition, claims=_claims, charts=_charts,
                      chart_kinds=("estimate-forest",), needs_dataset=True),
    fingerprint_files=_fingerprint,
))


# ── external estimates (operations/estimation_brief.py) ──────────────


def _ext_render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.estimation_brief import describe

    out = [describe(p) + ".", ""]
    status = ("Reviewed by " + p["reviewed_by"] if p.get("verification") == "human-verified"
              else "Not yet reviewed by a person")
    made = "; ".join(x for x in (
        f"from {p['data_source']}" if p.get("data_source") else "",
        f"n = {p['n']}" if p.get("n") else "",
        f"adjusting for {', '.join(p['adjustment'])}" if p.get("adjustment") else
        ("adjusting for nothing" if p.get("adjustment") == [] else ""),
        f"code: {p['code_ref']}" if p.get("code_ref") else "",
    ) if x)
    out += [f"Made outside Latris{': ' + made if made else ''}. {status}; recorded as "
            f"{p.get('origin', 'human-direct')}.", ""]
    own = p.get("latris_estimate")
    if own:
        def ci(r: dict[str, Any]) -> str:
            return f"{md.fmt(r['ci_low'])} – {md.fmt(r['ci_high'])}" if r.get("ci_low") is not None else "—"

        rows = [[f"{p['estimator']} (external)", md.fmt(p["estimate"]), ci(p)],
                [f"Latris: {own['model']} regression, {own['se_type']} errors", md.fmt(own["estimate"]), ci(own)]]
        out += md.table(["Estimator", f"Effect of {p['treatment']} on {p['outcome']}", "95% CI"], rows)
    if p.get("brief"):
        out += [f"Answers the brief written at commit {(p['brief'].get('commit') or '')[:10] or 'unknown'}.", ""]
    if p.get("notes"):
        out += [p["notes"], ""]
    if p.get("warnings"):
        out += ["Cautions: " + "; ".join(p["warnings"]) + ".", ""]
    return out


def _ext_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.estimation_brief import describe

    out["answer_to_question"].append(describe(p) + ".")
    own = p.get("latris_estimate")
    if own and own.get("ci_low") is not None and not own["ci_low"] <= p["estimate"] <= own["ci_high"]:
        out["confidence_assessment"].append(
            f"The external {p['estimator']} estimate of {p['treatment']} → {p['outcome']} lies outside the 95% "
            f"interval of Latris's own regression estimate; the two methods disagree.")
    if p.get("verification") != "human-verified":
        out["open_questions"].append(f"The external {p['estimator']} estimate of {p['treatment']} → {p['outcome']} "
                                     "hasn't been reviewed by a person.")
    for w in p.get("warnings") or []:
        out["open_questions"].append(f"External estimate of {p['treatment']} → {p['outcome']}: {w}.")


def _ext_run(a, root: Path) -> str:
    from latris.operations.estimation_brief import record_external

    if not (a.treatment and a.outcome and a.estimate is not None and a.estimator):
        raise ValueError("an external estimate needs treatment, outcome, estimate and estimator")
    return record_external(a.treatment, a.outcome, a.estimate, estimator=a.estimator, ci_low=a.ci_low,
                           ci_high=a.ci_high, software=a.software, measure=a.measure, n=a.sample_size,
                           data_source=a.data_source, adjust=a.adjust or None, code_ref=a.code_ref,
                           notes=a.notes, root=root)[1]


def _ext_definition(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(
        kind="dag_external_estimate", treatment=p["treatment"], outcome=p["outcome"], estimate=p["estimate"],
        ci_low=p.get("ci_low"), ci_high=p.get("ci_high"), estimator=p["estimator"], software=p.get("software"),
        measure=p.get("measure"), sample_size=p.get("n"), data_source=p.get("data_source"),
        adjust=p.get("adjustment") or [], code_ref=p.get("code_ref"), notes=p.get("notes"),
    )


_TOOLS['dag-external-estimate'] = (
    'record_external_estimate',
    'Record an effect of treatment on outcome estimated outside Latris (estimator, e.g. IPW, g-formula, '
    'g-estimation, AIPW), with its interval, software and code_ref. It is recorded as unverified and shown '
    'beside Latris\'s own regression estimate. Write the brief the analysis follows first '
    '(latris analyse brief).')

register_analysis(Analysis(
    model_type="dag",
    result=ResultKind(step="analyse.estimation", tool=ChatTool(*_TOOLS['dag-external-estimate']),
                      kind="dag-external-estimate", title="External effect estimate", render=_ext_render,
                      analysis="dag_external_estimate", run=_ext_run, definition=_ext_definition,
                      claims=_ext_claims),
))
