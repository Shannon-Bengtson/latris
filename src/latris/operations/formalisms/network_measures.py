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

from latris.operations.formalisms import (
    Analysis,
    ChatTool,
    ResultKind,
    get,
    link_values,
    register_analysis,
    whole_map_types,
)

_TOOL = ("Network measures of the {what}: for each factor its in- and out-degree, betweenness, closeness, "
         "eigenvector centrality, how many factors and outcomes it reaches, and its community; with how "
         "each measure treats direction, sign, weights and unconnected parts.")


def model_types() -> list[str]:
    """The types this is for: those whose model is the project's whole map."""
    return list(whole_map_types())


def _weights(model_type: str, paths: Any) -> dict[tuple[str, str], float | None] | None:
    """The numbers the type's links carry, by (from, to); None when they carry none (a sign, say). Of the
    links the type is read with (``membership.without_left_out``): a link left out of it gives no weight,
    not even to another link between the same two factors."""
    from latris.operations.membership import without_left_out
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    f = get(model_type)
    if f is None or f.link_attribute is None or f.link_store is None:
        return None
    try:  # a store that reads "0.5" as a number holds weights; one that refuses it holds something else
        if not isinstance(f.link_store.coerce("0.5"), float):
            return None
    except ValueError:
        return None
    numbers = {e.target_id: float(e.value) for e in link_values(paths, f.link_attribute[0]).entries}
    read = without_left_out(paths, model_type, load_model(Substrate, paths.conceptual_yaml))
    return {(e.from_id, e.to_id): numbers.get(e.id) for e in read.edges}


def analyse(model_type: str, *, root: Any = None) -> dict[str, Any]:
    """``operations.network_measures.analyse`` for a type whose model is the whole map, with the weights
    its links carry and its outcomes; any other type is refused."""
    from latris.operations import network_measures as nm
    from latris.repo.project import require_project

    if model_type not in model_types():
        raise ValueError(f"network measures are read from a whole map: {', '.join(model_types())}")
    paths = require_project(root)
    f = get(model_type)
    return nm.analyse(model_type, weights=_weights(model_type, paths),
                      outcomes=f.outcome_ids(paths) if f else (), root=root)


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.network_measures import NOT_SETTLED, describe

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
    if not p.get("eigenvector_settled", True):
        out += [NOT_SETTLED, ""]
    out += ["How each measure is computed here:", ""]
    out += [f"- **{name.capitalize()}.** {text}" for name, text in p["definitions"].items()] + [""]
    return out


def _in_words(p: dict[str, Any]) -> str:
    """The one thing the measures say that needs no term of art: which factors the routes run through."""
    through = [r["label"] for r in p["by_factor"][:3] if r["betweenness"] > 0]
    if not through:
        return ""
    if len(through) == 1:
        return f"The shortest routes from one factor to another most often pass through {through[0]}."
    return ("The shortest routes from one factor to another most often pass through "
            f"{', '.join(through[:-1])} and {through[-1]}, in that order.")


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.network_measures import NOT_SETTLED, describe

    out["key_findings"].append(describe(p) + ".")
    if p["parts"] > 1:
        out["assumptions_limitations"].append(
            f"The map is in {p['parts']} unconnected parts: eigenvector centrality is scaled inside each, so "
            "it is not compared across them.")
    if not p.get("eigenvector_settled", True):
        out["assumptions_limitations"].append(NOT_SETTLED)


def _reader_line(p: dict[str, Any]) -> str:
    """Which factors the map's routes run through, and which reaches furthest, in words: no measure named."""
    through = [r["label"] for r in p["by_factor"][:3] if r["betweenness"] > 0]
    far = max(p["by_factor"], key=lambda r: r["reach"], default=None)
    parts = []
    if through:
        parts.append(_in_words(p).rstrip("."))
    if far and far["reach"]:
        parts.append(f"{far['label']} leads, through chains of links, to the most other factors ({far['reach']} "
                     f"of the {p['factors']})")
    if not parts:
        return f"None of the {p['factors']} factors leads on to another through more than one link."
    return "; ".join(parts) + "."


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.formalisms._risk_mc import and_words

    out["key_findings"].append(_reader_line(p))
    reached = max(p["by_factor"], key=lambda r: r["reached_by"], default=None)
    if reached and reached["reached_by"]:
        out["key_findings"].append(f"{reached['label']} is where the most other factors end up acting, directly or "
                                   f"through others ({reached['reached_by']} of them).")
    best = max(p["by_factor"], key=lambda r: (r["outcomes_reached"], r["reach"]), default=None)
    if p["outcomes"] and best and best["outcomes_reached"]:
        out["key_findings"].append(f"{best['label']} leads to the most outcomes ({best['outcomes_reached']} of "
                                   f"the {len(p['outcomes'])}).")
    loose = [r["label"] for r in p["by_factor"] if not r["in_degree"] and not r["out_degree"]]
    if loose:
        out["key_findings"].append(f"{and_words(loose[:5])} {'is' if len(loose) == 1 else 'are'} linked to "
                                   "nothing else in the map.")
    if p["parts"] > 1:
        out["assumptions_limitations"].append(
            f"The map falls into {p['parts']} parts with no link between them, so a factor's place in one says "
            "nothing about the others.")


def _kind(model_type: str) -> ResultKind:
    from latris.operations import network_measures as nm
    from latris.schema.model_types import get_model_type

    kind = nm.kind(model_type)
    analysis = kind.replace("-", "_")
    what = get_model_type(model_type).display_name

    def run(a: Any, root: Path) -> str:
        return nm.record(analyse(model_type, root=root), root=root)[1]

    def definition(p: dict[str, Any]) -> Any:
        from latris.schema.build_spec import make_analysis

        return make_analysis(kind=analysis)

    return ResultKind(step="analyse.structural", tool=ChatTool(f"network_{model_type}",
                                                               _TOOL.format(what=what.lower())),
                      kind=kind, title=f"{what}: network measures", render=_render, analysis=analysis, run=run,
                      definition=definition, claims=_claims, in_words=_in_words,
                      reader_summary=_reader_line, reader_claims=_reader_claims)


def _register() -> None:
    for mt in model_types():
        register_analysis(Analysis(model_type=mt, result=_kind(mt)))


_register()
