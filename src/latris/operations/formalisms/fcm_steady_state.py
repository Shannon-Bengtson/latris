"""FCM inference as an analysis layer on the fuzzy cognitive map (``operations/fcm_inference.py``).

Not a model type: it adds the ``fcm-inference`` result to the FCM — each factor's activation at steady
state, under a scenario (factors clamped at a value) — so a run is recorded for the report, rerun from a
build spec or share link, offered as a chat tool and generated as a form in the editor, like every other
analysis. One recorded result per scenario.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.analysis import describe_fcm

    rows = [[a["label"], md.fmt(a["activation"]), "held" if a["clamped"] else ""] for a in p["activations"]]
    out = [describe_fcm(p) + ".", ""]
    out += md.table(["Factor", "Activation (0–1)", "Scenario"], rows)
    if p.get("settings", {}).get("memory"):
        out += ["Each factor's own previous level is added to what its links bring (the rule of Stylios & Groumpos); "
                "Kosko's rule, without it, settles at different levels.", ""]
    if not p["converged"]:
        out += ["It hadn't settled when the run stopped: the map may cycle; read the activations as a snapshot.", ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.analysis import describe_fcm

    out["answer_to_question"].append(describe_fcm(p) + ".")
    if not p["converged"]:
        out["confidence_assessment"].append(
            "The fuzzy cognitive map didn't settle to a steady state; its activations are a snapshot, not an end point."
        )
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
    return " with " + ", ".join(f"{k} held at {reader.given(v)}" for k, v in p["clamp"].items())


def _reader_summary(p: dict[str, Any]) -> str:
    free = [a for a in p["activations"] if not a["clamped"]]
    if not free:
        return f"Every factor of the map is held{_held(p)}, so nothing is left to settle."
    when = "Where the map settles" if p["converged"] else "Where the map stood when the run stopped"
    if len(free) == 1:
        return f"{when}{_held(p)}, {free[0]['label']} is at about {_level(free[0])} on a scale from 0 to 1."
    high, low = free[0], free[-1]
    return (f"{when}{_held(p)}, {high['label']} ends highest (about {_level(high)} on a scale from 0 to 1) and "
            f"{low['label']} lowest (about {_level(low)}).")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    out["answer_to_question"].append(_reader_summary(p))
    free = [a for a in p["activations"] if not a["clamped"]]
    if len(free) > 2:
        out["answer_to_question"].append(
            "From highest to lowest: " + ", ".join(f"{a['label']} (about {_level(a)})" for a in free) + ".")
    if not p["converged"]:
        out["confidence_assessment"].append(
            "The map never settled: these levels are where it stood when the run stopped, not where it ends, and "
            "it may go round in a cycle.")
    out["assumptions_limitations"].append(
        "The levels run from 0 to 1 and are relative, not measured amounts: they say which factors end higher than "
        "others, given the signs and strengths of the links, not by how much in the world.")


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
