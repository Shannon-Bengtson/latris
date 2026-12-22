"""Impact estimation as an analysis layer on the theory of change (``operations/impact.py``).

Interrupted time series or difference-in-differences for one factor of the results chain, from a registered
dataset — how it reads in the report, the claims it supports, how a build spec or share link reruns it, and
the dataset files that make it out of date.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.impact import describe, its_rows

    e = p["effect"]
    out = [md.esc(describe(p)) + ".", ""]
    if p["method"] == "its":
        rows = [[name, md.fmt(c["estimate"]), f"{md.fmt(c['ci_low'])} – {md.fmt(c['ci_high'])}", md.fmt(c["p"])]
                for name, c in its_rows(p)]
        out += md.table(["", "Estimate", "95% CI", "p"], rows)
        what = "expected count" if p.get("scale") == "ratio" else p["outcome"]
        out += [f"Projected without the intervention, the {what} would have been {md.fmt(p['counterfactual_end'])} "
                f"at the last period. Standard errors: {p['se_type']}.", ""]
    else:
        m = p["means"]
        rows = [["Treated", md.fmt(m["treated_before"]), md.fmt(m["treated_after"]),
                 md.fmt(m["treated_after"] - m["treated_before"])],
                ["Comparison", md.fmt(m["comparison_before"]), md.fmt(m["comparison_after"]),
                 md.fmt(m["comparison_after"] - m["comparison_before"])]]
        out += md.table(["Group", "Before", "After", "Change"], rows)
        pt = p["pre_trend_difference"]
        trend = (f"Before the start the groups' trends differed by {md.fmt(pt['estimate'])} per period (p = "
                 f"{md.fmt(pt['p'])})." if pt.get("testable") else "Parallel pre-trends couldn't be checked.")
        out += [f"Difference-in-differences {md.fmt(e['estimate'])} "
                f"(95% CI {md.fmt(e['ci_low'])} – {md.fmt(e['ci_high'])}, "
                f"p = {md.fmt(e['p'])}); {p['se_type']} standard errors. {trend}", ""]
    if p["warnings"]:
        out += ["Cautions: " + md.esc("; ".join(p["warnings"])) + ".", ""]
    out += ["This is the intervention's impact only if: " + " ".join(p["assumptions"]), ""]
    return out


def _charts(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    if p["method"] == "its":
        return [("impact-its", {})] if p.get("series") else []
    return [("impact-did", {})]


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.impact import describe

    e = p["effect"]
    out["answer_to_question"].append(describe(p) + ".")
    none = 1.0 if p.get("scale") == "ratio" else 0.0  # no change: a ratio of 1, a difference of 0
    if e["ci_low"] <= none <= e["ci_high"]:
        out["confidence_assessment"].append(
            f"The 95% interval for the impact on {p['outcome']} includes no change."
        )
    design = "interrupted time series" if p["method"] == "its" else "difference-in-differences"
    out["assumptions_limitations"].append(
        f"The {design} estimate for {p['outcome']} is the intervention's impact only if: "
        + " ".join(a[0].lower() + a[1:] for a in p["assumptions"][:2])
    )
    for w in p["warnings"]:
        out["open_questions"].append(f"Impact on {p['outcome']}: {w}.")


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──

# A caution from the estimate, by how it starts, as a question or limit a reader can follow.
_READER_CAUTIONS = (
    ("the residuals are autocorrelated", "The range given is likely too narrow: from one period to the next, the "
                                         "data move together more than the method assumes."),
    ("the counts vary more than", "The range given is likely too narrow: the counts vary more than the method "
                                  "assumes."),
    ("only", "There are few periods on one side of the start, so the earlier course, and the impact measured "
             "against it, are less certain than they look."),
    ("before the start the groups' trends already differ", "Were the two groups on the same course before the "
                                                           "start? The data suggest not, so the estimate may be off."),
    ("several rows share a period", "Several rows share a period, and were combined into one."),
    ("the outcome has values that aren't whole numbers", "The outcome isn't a count, though the method used is "
                                                         "for counts."),
)


def _reader_caution(p: dict[str, Any], w: str) -> str:
    if w.startswith("only") and "group(s), too few" in w:
        return "There are too few groups to tell shocks they share from the intervention, so the range given is " \
               "likely too narrow."
    if w.startswith("only one period before the start"):
        return "Were the two groups on the same course before the start? With one period before it, that can't " \
               "be checked."
    if "rows dropped for missing values" in w:
        return "Some rows were left out because values were missing."
    if "in the theory of change" in w:
        return (f"{p['outcome']} is an early step in the theory of change; an impact is usually measured on an "
                "outcome.")
    for start, said in _READER_CAUTIONS:
        if w.startswith(start):
            return said
    return "The estimate comes with a caution about the data; the technical result says what it is."


def _reader_amount(p: dict[str, Any]) -> tuple[str, bool]:
    """The impact in words, and whether the data are also consistent with no change."""
    from latris.operations import reader

    e = p["effect"]
    est, lo, hi = e["estimate"], e["ci_low"], e["ci_high"]
    if p.get("scale") == "ratio":
        def per100(x: float) -> str:
            return reader.rounded(x * 100, low=lo * 100, high=hi * 100)

        return (f"there were about {per100(est)} for every 100 the earlier course would have given (the data are "
                f"consistent with anything from {per100(lo)} to {per100(hi)}, at 95%)"), lo <= 1 <= hi

    its = p["method"] == "its"
    up, down = "higher", "lower"

    def signed(x: float) -> str:
        text = reader.rounded(x, low=lo, high=hi)
        if x == 0 or not text.strip("-0.,"):
            return "no different"
        return f"{text.lstrip('-')} {up if x > 0 else down}"

    if its:
        lead = f"it was about {signed(est)} than the earlier course would have given"
    else:
        lead = f"its change in the treated group was about {signed(est)} than in the comparison group"
    return f"{lead} (the data are consistent with anything from {signed(lo)} to {signed(hi)}, at 95%)", lo <= 0 <= hi


def _reader_summary(p: dict[str, Any]) -> str:
    said, _ = _reader_amount(p)
    when = "By the last period" if p["method"] == "its" else "After the start"
    return f"{when}, for {p['outcome']}, {said}."


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    out["answer_to_question"].append(_reader_summary(p))
    _, includes_none = _reader_amount(p)
    rel = p.get("relative")
    if p["method"] == "its" and p.get("scale") != "ratio" and rel is not None and rel == rel and rel != 0:
        size = reader.rounded(abs(rel) * 100)
        out["answer_to_question"].append(
            f"That is about {size}% {'above' if rel > 0 else 'below'} where the earlier course would have taken it.")
    if includes_none:
        out["confidence_assessment"].append(
            f"The data are also consistent with the intervention having made no difference to {p['outcome']}.")
    else:
        out["confidence_assessment"].append(
            f"Every value the data allow points the same way, so the change in {p['outcome']} is unlikely to be "
            "chance variation alone.")
    out["assumptions_limitations"].append(
        "This is the intervention's impact only if "
        + "; and ".join(a[0].lower() + a[1:].rstrip(".") for a in p["assumptions"][:2]) + ".")
    for w in p["warnings"]:
        out["open_questions"].append(_reader_caution(p, w))


def _run(a, root: Path) -> str:
    from latris.operations import impact

    if not (a.outcome and a.dataset and a.time and a.at is not None):
        raise ValueError("an impact estimate needs outcome, dataset, time and at")
    payload = impact.estimate(a.outcome, a.dataset, time=a.time, at=a.at, group=a.group,
                              treated=a.treated or None, column=a.columns.get(a.outcome),
                              family=a.family or "linear", impact_model=a.impact_model or "level_and_slope",
                              offset=a.offset, seasons=a.seasons or 0, period=a.period, root=root)
    return impact.record(payload, root=root)[1]


def _definition(p: dict[str, Any]):
    from latris.operations.impact import ITS_DEFAULTS, its_options
    from latris.schema.build_spec import make_analysis

    model = {k: v for k, v in its_options(p).items() if v != ITS_DEFAULTS[k]}  # only what differs from the defaults
    return make_analysis(
        kind="toc_impact", outcome=p["outcome"], dataset=p["dataset"]["name"], time=p["time"], at=p["at"],
        group=p["group"], treated=p["treated"],
        columns={p["outcome"]: p["column"]} if p["column"] != p["outcome"] else {}, **model,
    )


def _fingerprint(paths) -> list[Path]:
    files = sorted(paths.data_files_dir.glob("*")) if paths.data_files_dir.exists() else []
    return [paths.data_datasets_yaml, *files]



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'toc-impact': ('estimate_impact',
        'Impact on an outcome from a registered dataset: interrupted time series (linear, or Poisson / '
        'quasi-Poisson for counts with an offset; a step, a change of slope or both; optional seasonal '
        'terms), or difference-in-differences with group and treated, with validity cautions. Needs a '
        'dataset (latris data add).'),
}

register_analysis(Analysis(
    model_type="theory_of_change",
    result=ResultKind(step="analyse.estimation", tool=ChatTool(*_TOOLS['toc-impact']),
                      kind="toc-impact", title="Theory of change: impact estimate", render=_render,
                      analysis="toc_impact", run=_run, definition=_definition, claims=_claims,
                      reader_summary=_reader_summary, reader_claims=_reader_claims,
                      charts=_charts, chart_kinds=("impact-its", "impact-did"), needs_dataset=True),
    fingerprint_files=_fingerprint,
))
