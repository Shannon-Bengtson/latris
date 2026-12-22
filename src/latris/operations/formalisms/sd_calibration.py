"""Calibration as an analysis layer on system dynamics (``operations/sd_calibration.py``).

Constants and stocks' starting values fitted to a registered dataset by least squares — how the fit reads in the
report, the claims it supports, how a build spec reruns it, and the dataset files that make it out of date.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.sd_calibration import describe

    out = [md.esc(describe(p)) + ".", ""]
    rows = [[md.esc(q["name"]), "starting value" if q["kind"] == "initial" else "constant", md.fmt(q["start"]),
             md.fmt(q["estimate"]), f"{md.fmt(q['ci_low'])} – {md.fmt(q['ci_high'])}", md.esc(q["units"])]
            for q in p["parameters"]]
    out += md.table(["Fitted", "What", "Was", "Estimate", "95% CI", "Units"], rows)
    fit = [[md.esc(s["variable"]), md.esc(s["column"]), str(s["n"]), md.fmt(s["rmse"]),
            md.fmt(s["r2"]) if s["r2"] is not None else "—"] for s in p["series"]]
    out += md.table(["Variable", "Column", "Points", f"RMS error ({p['scale']} scale)", "R²"], fit)
    if p["warnings"]:
        out += ["Cautions: " + md.esc("; ".join(p["warnings"])) + ".", ""]
    out += ["The fitted values describe the system only if: " + " ".join(p["assumptions"]), ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.sd_calibration import describe

    out["answer_to_question"].append(describe(p) + ".")
    out["assumptions_limitations"].append(
        "The calibrated values are only as good as the model's structure and the values held fixed; the intervals "
        "are local approximations around the best fit."
    )
    for w in p["warnings"]:
        out["open_questions"].append(f"Calibration: {w}.")


def _reader_value(q: dict[str, Any]) -> str:
    """A fitted value as a reader is shown it: the estimate with its units, then its 95% interval, the three
    rounded alike."""
    from latris.operations import reader

    low, high = min(q["ci_low"], q["estimate"]), max(q["ci_high"], q["estimate"])
    est = reader.rounded(q["estimate"], low=low, high=high, units=q["units"] or None)
    lo, hi = (reader.rounded(x, low=low, high=high) for x in (low, high))
    return f"about {est} (95% interval {lo} to {hi})"


def _reader_name(q: dict[str, Any]) -> str:
    return f"the starting value of {q['name']}" if q["kind"] == "initial" else q["name"]


def _reader_line(p: dict[str, Any]) -> str:
    from latris.operations import reader

    observed = [s["column"] for s in p["series"]]
    observed_words = observed[0] if len(observed) == 1 else ", ".join(observed[:-1]) + " and " + observed[-1]
    fitted = "; ".join(f"{_reader_name(q)} {_reader_value(q)}" for q in p["parameters"])
    return (f"Fitted to {reader.given(p['n'])} observations of {observed_words} in {p['dataset']['name']}: "
            f"{fitted}.")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    out["answer_to_question"].append(_reader_line(p))
    for q in p["parameters"]:
        if q["estimate"] != q["start"]:
            name = _reader_name(q)
            out["answer_to_question"].append(
                f"The fit moves {name} from the {reader.given(q['start'], q['units'] or None)} the model had to "
                f"{_reader_value(q)}.")
    out["assumptions_limitations"].append(
        "The fitted values are only as good as the model's structure and the values held fixed, and each "
        "interval holds only close to the best fit.")
    for w in p["warnings"]:
        out["open_questions"].append(f"Calibration: {w}.")


def _run(a, root: Path) -> str:
    from latris.operations import sd_calibration

    if not (a.dataset and a.time and a.fit):
        raise ValueError("a calibration needs dataset, time and fit")
    payload, _ = sd_calibration.run(a.dataset, time=a.time, fit=a.fit, columns=a.columns or None,
                                    scale=a.scale or "linear", root=root)
    return payload["run_id"]


def _definition(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(
        kind="sd_calibrate", dataset=p["dataset"]["name"], time=p["time"], fit=[q["name"] for q in p["parameters"]],
        columns={s["variable"]: s["column"] for s in p["series"]}, scale=p["scale"],
    )


def _fingerprint(paths) -> list[Path]:
    # The registration holds each dataset's fingerprint: new bytes change it (per input: is_stale).
    return [paths.data_datasets_yaml]


# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'sd-calibration': ('calibrate_sd',
        'Fit system dynamics constants or starting values of stocks (fit) to a registered dataset by least '
        'squares, on the linear or log scale, with standard errors, fit statistics and cautions. Needs a '
        'dataset (latris data add) with a time column on the model clock.'),
}

register_analysis(Analysis(
    model_type="sd",
    result=ResultKind(step="analyse.estimation", tool=ChatTool(*_TOOLS['sd-calibration']),
                      kind="sd-calibration", title="System dynamics: calibration to data", render=_render,
                      analysis="sd_calibrate", run=_run, definition=_definition, claims=_claims,
                      reader_summary=_reader_line, reader_claims=_reader_claims, needs_dataset=True),
    fingerprint_files=_fingerprint,
))
