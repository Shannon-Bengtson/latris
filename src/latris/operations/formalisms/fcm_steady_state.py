"""FCM inference as an analysis layer on the fuzzy cognitive map (``operations/fcm_inference.py``).

Not a model type: it adds the ``fcm-inference`` result to the FCM — each factor's activation at steady
state, under a scenario (factors clamped at a value) — so a run is recorded for the report, rerun from a
build spec or share link, offered as a chat tool and generated as a form in the editor, like every other
analysis. One recorded result per scenario.

A scenario is stated as change from the baseline (the same run with nothing held), which is what a study
with the method reports: the result holds each factor's ``baseline`` and ``change``
(``analysis.fcm_steady_state``). A result recorded before it did has neither, and reads as levels alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis


def _moved(p: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The free factors a scenario moved from the baseline, the largest change first; ``None`` when the
    result has no baseline (no clamp, or recorded before a scenario was read against one).

    A change smaller than the threshold both runs stopped at is not told apart from no change: a run stops
    once no activation moves by more than that in a step, so the words don't call a smaller difference a
    rise or a fall (the table still gives the number)."""
    from latris.schema.settings import FCMSettings

    if p.get("baseline_converged") is None:
        return None
    least = p.get("settings", {}).get("convergence_threshold", FCMSettings().convergence_threshold)
    # No change is never a move, whatever the threshold: one of zero would otherwise let it through.
    return sorted((a for a in p["activations"]
                   if not a["clamped"] and a.get("change") and abs(a["change"]) >= least),
                  key=lambda a: -abs(a["change"]))


def _against_baseline(p: dict[str, Any]) -> str:
    """A scenario as change from the baseline, for the report and the claims; "" with no baseline."""
    from latris.exporters import md

    moved = _moved(p)
    if moved is None:
        return ""
    if not moved:
        return ("Against the baseline (the same run with nothing held), no free factor moves by as much as the "
                "threshold the runs stopped at.")
    said = [f"{a['label']} {'rises' if a['change'] > 0 else 'falls'} by {md.fmt(abs(a['change']))}" for a in moved[:3]]
    more = f"; {len(moved) - 3} more by less" if len(moved) > 3 else ""
    return f"Against the baseline (the same run with nothing held), {', '.join(said)}{more}."


_BASELINE_UNSETTLED = ("The baseline (the run with nothing held) hadn't settled when it stopped, so each change is "
                       "measured from a snapshot of it, not from a steady state.")


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.analysis import describe_fcm

    compared = _moved(p) is not None
    held = lambda a: "held" if a["clamped"] else ""  # noqa: E731
    out = [describe_fcm(p) + ".", ""]
    if compared:
        change = lambda a: f"{a['change']:+.4g}" if a["change"] else "0"  # noqa: E731
        out += md.table(["Factor", "Activation (0–1)", "Baseline", "Change", "Scenario"],
                        [[a["label"], md.fmt(a["activation"]), md.fmt(a["baseline"]), change(a), held(a)]
                         for a in p["activations"]])
        out += [_against_baseline(p), ""]
    else:
        out += md.table(["Factor", "Activation (0–1)", "Scenario"],
                        [[a["label"], md.fmt(a["activation"]), held(a)] for a in p["activations"]])
    if p.get("settings", {}).get("memory"):
        out += ["Each factor's own previous level is added to what its links bring (the rule of Stylios & Groumpos); "
                "Kosko's rule, without it, settles at different levels.", ""]
    if not p["converged"]:
        out += ["It hadn't settled when the run stopped: the map may cycle; read the activations as a snapshot.", ""]
    if compared and not p["baseline_converged"]:
        out += [_BASELINE_UNSETTLED, ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.analysis import describe_fcm

    out["answer_to_question"].append(describe_fcm(p) + ".")
    if _moved(p) is not None:
        out["answer_to_question"].append(_against_baseline(p))
    if not p["converged"]:
        out["confidence_assessment"].append(
            "The fuzzy cognitive map didn't settle to a steady state; its activations are a snapshot, not an end point."
        )
    if p.get("baseline_converged") is False:
        out["confidence_assessment"].append(_BASELINE_UNSETTLED)
    out["assumptions_limitations"].append(
        "Fuzzy cognitive map activations are relative (0–1) and depend on the weights' signs and sizes, not "
        "measured quantities."
    )


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


def _level(a: dict[str, Any]) -> str:
    from latris.operations import reader

    return reader.rounded(a["activation"])


def _held(p: dict[str, Any]) -> str:
    from latris.operations import reader

    if not p["clamp"]:
        return ""
    held = [f"{k} held at {reader.given(v)}" for k, v in p["clamp"].items()]
    return " with " + (", ".join(held[:-1]) + " and " + held[-1] if len(held) > 1 else held[0])


def _move(a: dict[str, Any], scale: str = "") -> str:
    from latris.operations import reader

    verb = "rises" if a["change"] > 0 else "falls"
    return f"{a['label']} {verb} by about {reader.rounded(abs(a['change']))} (to about {_level(a)}{scale})"


def _versus(p: dict[str, Any]) -> str:
    if p["baseline_converged"]:
        return "compared with where the map settles with nothing held"
    return "compared with where the map stood, with nothing held, when that run stopped"


def _reader_summary(p: dict[str, Any]) -> str:
    free = [a for a in p["activations"] if not a["clamped"]]
    if not free:
        return f"Every factor of the map is held{_held(p)}, so nothing is left to settle."
    when = "Where the map settles" if p["converged"] else "Where the map stood when the run stopped"
    moved = _moved(p)
    if moved is not None:  # a scenario: what it changes, not where each factor ends
        if not moved:
            return (f"{when}{_held(p)}, no factor that was left free moves by more than the run can tell apart, "
                    f"{_versus(p)}.")
        first = moved[0]
        other = next((a for a in moved[1:] if (a["change"] > 0) != (first["change"] > 0)), None)
        also = f" and {_move(other)}" if other else ""
        return f"{when}{_held(p)}, {_move(first, ' on a scale from 0 to 1')}{also}, {_versus(p)}."
    if len(free) == 1:
        return f"{when}{_held(p)}, {free[0]['label']} is at about {_level(free[0])} on a scale from 0 to 1."
    high, low = free[0], free[-1]
    return (f"{when}{_held(p)}, {high['label']} ends highest (about {_level(high)} on a scale from 0 to 1) and "
            f"{low['label']} lowest (about {_level(low)}).")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    out["answer_to_question"].append(_reader_summary(p))
    free = [a for a in p["activations"] if not a["clamped"]]
    moved = _moved(p)
    if moved:
        still = len(free) - len(moved)
        rest = (f"The other {still} left free {'moves' if still == 1 else 'move'} by less than the run can tell "
                "apart, or not at all.") if still else ""
        ranked = ("From the largest change to the smallest: " + ", ".join(_move(a) for a in moved) + "."
                  if len(moved) > 1 else "")
        if ranked or rest:
            out["answer_to_question"].append(" ".join(x for x in (ranked, rest) if x))
    elif moved is None and len(free) > 2:
        out["answer_to_question"].append(
            "From highest to lowest: " + ", ".join(f"{a['label']} (about {_level(a)})" for a in free) + ".")
    if not p["converged"]:
        out["confidence_assessment"].append(
            "The map never settled: these levels are where it stood when the run stopped, not where it ends, and "
            "it may go round in a cycle.")
    if p.get("baseline_converged") is False:
        out["confidence_assessment"].append(
            "With nothing held the map never settled either, so each change is measured from where that run "
            "stood when it stopped, not from a steady state.")
    out["assumptions_limitations"].append(
        "The levels run from 0 to 1 and are relative, not measured amounts: they say which factors end higher than "
        "others, given the signs and strengths of the links, not by how much in the world.")
    if moved is not None:
        out["assumptions_limitations"].append(
            "A change is how far a factor's level moved from where the map settles with nothing held, on the same "
            "0 to 1 scale: it says which way the scenario pushes a factor and how strongly against the others, "
            "not an amount in the world.")


def _run(a, root: Path) -> str:
    from latris.operations.analysis import fcm_steady_state, record_fcm

    settings = {"transfer_function": a.transfer_function, "lambda_steepness": a.lambda_steepness,
                "max_iterations": a.max_iterations, "memory": a.memory,
                "convergence_threshold": a.convergence_threshold}
    return record_fcm(fcm_steady_state(clamp=a.clamp, initial=a.initial, settings=settings, root=root), root=root)[1]


def _definition(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="fcm_infer", clamp=p["clamp"], initial=p["initial"], **p["settings"])


_TOOLS = {
    "fcm-inference": ("run_fcm",
        "Fuzzy cognitive map inference to a steady state: each factor's activation (0-1). clamp holds "
        "factors at a value for a scenario, e.g. {'Price': 1.0}; one recorded result per scenario."),
}

register_analysis(Analysis(
    model_type="fcm",
    result=ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS["fcm-inference"]),
                      kind="fcm-inference", title="Steady state", render=_render, analysis="fcm_infer",
                      run=_run, definition=_definition, claims=_claims,
                      reader_summary=_reader_summary, reader_claims=_reader_claims),
))
