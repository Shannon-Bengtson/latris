"""The fuzzy cognitive map's structural indices as an analysis layer (``operations/fcm_indices.py``).

Not a model type: it adds the ``fcm-indices`` result to the FCM — density, the hierarchy index, complexity,
and each factor's outdegree, indegree, centrality and role — so the indices an FCM study reports are
recorded for the report, rerun from a build spec or share link and offered as a chat tool.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis


def _num(value: float | None) -> str:
    from latris.exporters import md

    return "n/a" if value is None else md.fmt(value)


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.fcm_indices import describe

    out = [describe(p) + ".", ""]
    out += md.table(["Index", "Value"], [
        ["Factors (N)", str(p["factors"])],
        ["Links (C)", str(p["connections"])],
        ["Density, C / (N(N − 1))", _num(p["density"])],
        ["Links per factor, C / N", _num(p["connections_per_factor"])],
        ["Transmitters (T)", str(p["transmitters"])],
        ["Receivers (R)", str(p["receivers"])],
        ["Ordinary", str(p["ordinary"])],
        ["Complexity, R / T", _num(p["complexity"])],
        ["Hierarchy index (0 democratic, 1 hierarchical)", _num(p["hierarchy"])],
    ])
    out += md.table(["Factor", "Outdegree", "Indegree", "Centrality", "Role"],
                    [[f["label"], md.fmt(f["outdegree"]), md.fmt(f["indegree"]), md.fmt(f["centrality"]),
                      f["role"]] for f in p["by_factor"]])
    out += ["Outdegree and indegree are the summed sizes of the weights a factor sends and receives; centrality "
            "is their sum. A transmitter only sends, a receiver only receives.", ""]
    if p["unweighted"]:
        out += [f"{len(p['unweighted'])} link(s) have no weight: each is counted as a link and adds nothing to a "
                f"degree ({', '.join(p['unweighted'][:5])}{'…' if len(p['unweighted']) > 5 else ''}).", ""]
    if p["unconnected"]:
        out += [f"{p['unconnected']} factor(s) have no weighted link and are none of the three roles.", ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.fcm_indices import describe

    out["key_findings"].append(describe(p) + ".")
    if p["unweighted"]:
        out["assumptions_limitations"].append(
            f"{len(p['unweighted'])} link(s) of the fuzzy cognitive map have no weight, so its degrees and "
            "hierarchy index leave them out.")


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


def _listed(names: list[str], most: int = 4) -> str:
    if len(names) > most:
        return ", ".join(names[:most]) + " and others"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _reader_summary(p: dict[str, Any]) -> str:
    from latris.operations import reader

    drivers = [f["label"] for f in p["by_factor"] if f["role"] == "transmitter"]
    driven = [f["label"] for f in p["by_factor"] if f["role"] == "receiver"]
    parts = [f"The map has {reader.given(p['factors'])} factors joined by {reader.given(p['connections'])} links"]
    parts.append(f"{_listed(drivers)} only {'drives' if len(drivers) == 1 else 'drive'} others" if drivers
                 else "no factor only drives others")
    parts.append(f"{_listed(driven)} {'is' if len(driven) == 1 else 'are'} only driven" if driven
                 else "none is only driven")
    return "; ".join(parts) + "."


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    out["key_findings"].append(_reader_summary(p))
    linked = [f for f in p["by_factor"] if f["centrality"] > 0]
    if linked:
        top = linked[0]
        out["key_findings"].append(
            f"{top['label']} is the most connected factor: the strengths of the links it sends and receives add up "
            "to more than any other's.")
    if p["unweighted"]:
        out["assumptions_limitations"].append(
            f"Some links have no strength given ({_listed(p['unweighted'], 3)}), so they count as links but add "
            "nothing to how connected a factor is.")


def _run(a: Any, root: Path) -> str:
    from latris.operations.fcm_indices import project_indices, record

    return record(project_indices(root), root=root)[1]


def _definition(p: dict[str, Any]) -> Any:
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="fcm_indices")


register_analysis(Analysis(
    model_type="fcm",
    result=ResultKind(step="analyse.base_case",
                      tool=ChatTool("fcm_indices",
                                    "A fuzzy cognitive map's structural indices: density, hierarchy index, "
                                    "complexity (receivers per transmitter), and each factor's outdegree, "
                                    "indegree, centrality and role (transmitter, receiver, ordinary)."),
                      kind="fcm-indices", title="Structure of the map", render=_render, analysis="fcm_indices",
                      run=_run, definition=_definition, claims=_claims,
                      reader_summary=_reader_summary, reader_claims=_reader_claims),
))
