"""Network measures as an analysis layer over the whole-map types (``operations/network_measures.py``).

Not a model type: it adds a ``<type>-network`` result to each type whose model is the project's whole map
— a table per factor of its degrees, betweenness, closeness, eigenvector centrality, reach and community,
with the definition of each measure as it was computed — so the measures are recorded for the report,
rerun from a build spec or share link and offered as a chat tool. It names no type: it reads
``Formalism.whole_map``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis

_TOOL = ("Network measures of the {what}: for each factor its in- and out-degree, betweenness, closeness, "
         "eigenvector centrality, how many factors and outcomes it reaches, and its community; with how "
         "each measure treats direction, sign, weights and unconnected parts.")


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.network_measures import describe

    out = [describe(p) + ".", ""]
    head = ["Factor", "In", "Out"] + (["Weight in", "Weight out"] if p["weighted"] else []) + [
        "Betweenness", "Closeness", "Eigenvector", "Reaches", "Reached by"] + (
            ["Outcomes reached"] if p["outcomes"] else []) + ["Part", "Community"]
    rows = []
    for r in p["by_factor"]:
        row = [r["label"], str(r["in_degree"]), str(r["out_degree"])]
        if p["weighted"]:
            row += [md.fmt(r["weighted_in"]), md.fmt(r["weighted_out"])]
        row += [f"{r['betweenness']:.3f}", f"{r['closeness']:.3f}", f"{r['eigenvector']:.3f}", str(r["reach"]),
                str(r["reached_by"])]
        if p["outcomes"]:
            row.append(str(r["outcomes_reached"]))
        rows.append([*row, str(r["part"]), str(r["community"])])
    out += md.table(head, rows)
    if p["unweighted"]:
        out += [f"{len(p['unweighted'])} link(s) have no weight and add nothing to a weighted degree "
                f"({', '.join(p['unweighted'][:5])}{'…' if len(p['unweighted']) > 5 else ''}).", ""]
    out += ["How each measure is computed here:", ""]
    out += [f"- **{name.capitalize()}.** {text}" for name, text in p["definitions"].items()] + [""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.network_measures import describe

    out["key_findings"].append(describe(p) + ".")
    if p["parts"] > 1:
        out["assumptions_limitations"].append(
            f"The map is in {p['parts']} unconnected parts: eigenvector centrality is scaled inside each, so "
            "it is not compared across them.")


def _kind(model_type: str) -> ResultKind:
    from latris.operations import network_measures as nm
    from latris.schema.model_types import get_model_type

    kind = nm.kind(model_type)
    analysis = kind.replace("-", "_")
    what = get_model_type(model_type).display_name

    def run(a: Any, root: Path) -> str:
        return nm.record(nm.analyse(model_type, root=root), root=root)[1]

    def definition(p: dict[str, Any]) -> Any:
        from latris.schema.build_spec import make_analysis

        return make_analysis(kind=analysis)

    return ResultKind(step="analyse.structural", tool=ChatTool(f"network_{model_type}",
                                                               _TOOL.format(what=what.lower())),
                      kind=kind, title=f"{what}: network measures", render=_render, analysis=analysis, run=run,
                      definition=definition, claims=_claims)


def _register() -> None:
    from latris.operations import network_measures as nm

    for mt in nm.model_types():
        register_analysis(Analysis(model_type=mt, result=_kind(mt)))


_register()
