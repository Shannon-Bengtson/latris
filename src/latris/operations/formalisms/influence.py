"""Influence and dependence as an analysis layer over the whole-map types (``operations/influence.py``).

Not a model type: it adds a ``<type>-influence`` result to each type whose model is the project's whole
map — every factor's direct and indirect influence and dependence, and its class (influential, relay,
dependent, autonomous) — so the classification is recorded for the report, rerun from a build spec or
share link and offered as a chat tool. It names no type: it reads ``Formalism.whole_map``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis, whole_map_types

_TOOL = ("Which factors of the {what} drive it and which follow: each factor's influence (what it acts on) "
         "and dependence (what acts on it), directly and through chains of links, and its class: "
         "influential, relay, dependent or autonomous (structural analysis by a cross-impact matrix).")
_MEANING = {
    "influential": "acts on much, acted on by little: a driver, set from outside the rest of the map",
    "relay": "acts on much and is acted on by much: a change here is passed on and comes back",
    "dependent": "acted on by much, acts on little: where the map's effects arrive",
    "autonomous": "little of either: weakly tied to the rest of the map",
}


def model_types() -> list[str]:
    """The types this is for: those whose model is the project's whole map."""
    return list(whole_map_types())


def analyse(model_type: str, *, power: int | None = None, root: Any = None) -> dict[str, Any]:
    """``operations.influence.analyse`` for a type whose model is the whole map; any other is refused."""
    from latris.operations import influence

    if model_type not in model_types():
        raise ValueError(f"influence and dependence are read from a whole map: {', '.join(model_types())}")
    return influence.analyse(model_type, power=power, root=root)


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.influence import CLASSES, counted, describe

    out = [describe(p) + ".", ""]
    out += md.table(["Class", "Factors", "Reads as"],
                    [[c, ", ".join(r["label"] for r in p["by_factor"] if r["class"] == c) or "none", _MEANING[c]]
                     for c in CLASSES])
    out += md.table(["Factor", "Acts on", "Acted on by", "Direct class", "Influence", "Dependence", "Class"],
                    [[r["label"], str(r["direct_influence"]), str(r["direct_dependence"]), r["direct_class"],
                      f"{r['influence']:.1%}", f"{r['dependence']:.1%}",
                      r["class"] + (" (changed)" if r["moved"] else "")] for r in p["by_factor"]])
    out += ["Acts on and acted on by count a factor's own links. Influence and dependence are its share of "
            f"what leaves it and what reaches it, counting {counted(p)}. A factor is high on either when it is "
            "above the mean of the factors. Every link counts the same: its sign, weight or strength is not "
            "read.", ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.influence import describe

    out["key_findings"].append(describe(p) + ".")
    if p["settled"] is False:
        out["assumptions_limitations"].append(
            f"The influence and dependence ranking had not settled by power {p['cap']}, so a factor's class "
            "can differ at another power.")


# What each class is, for a reader: (one factor, several), in the order the reader's form names them.
_READER = {
    "influential": ("drives the map: it acts on much and is acted on by little",
                    "drive the map: they act on much and are acted on by little"),
    "relay": ("passes change on: it acts on much and is acted on by much, so a change there comes back",
              "pass change on: they act on much and are acted on by much, so a change there comes back"),
    "dependent": ("is where the map's effects arrive: acted on by much, it acts on little",
                  "are where the map's effects arrive: acted on by much, they act on little"),
    "autonomous": ("is only loosely tied to the rest", "are only loosely tied to the rest"),
}
_ORDER = ("influential", "relay", "dependent", "autonomous")


def _said(p: dict[str, Any], cls: str) -> str:
    from latris.operations.formalisms._risk_mc import and_words

    names = [r["label"] for r in p["by_factor"] if r["class"] == cls]
    named = f"{', '.join(names[:3])} and others ({len(names)} in all)" if len(names) > 4 else and_words(names)
    return f"{named} {_READER[cls][len(names) > 1]}."


def _reader_line(p: dict[str, Any]) -> str:
    first = next((c for c in _ORDER[:3] if p["classes"][c]), None)
    if first is None:
        return f"All {p['factors']} factors are only loosely tied to one another: none drives the rest."
    return _said(p, first)


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    out["key_findings"].append(_reader_line(p))
    first = next((c for c in _ORDER[:3] if p["classes"][c]), None)
    if first is not None:
        out["key_findings"] += [_said(p, c) for c in _ORDER if c != first and p["classes"][c]]
    if p["settled"] is False:
        out["assumptions_limitations"].append(
            "Which of these groups a factor falls in can still change as longer chains of links are counted.")


def _kind(model_type: str) -> ResultKind:
    from latris.operations import influence
    from latris.schema.model_types import get_model_type

    kind = influence.kind(model_type)
    analysis = kind.replace("-", "_")
    what = get_model_type(model_type).display_name

    def run(a: Any, root: Path) -> str:
        return influence.record(analyse(model_type, power=a.power, root=root), root=root)[1]

    def definition(p: dict[str, Any]) -> Any:
        from latris.schema.build_spec import make_analysis

        return make_analysis(kind=analysis, power=p["power_asked"])

    return ResultKind(step="analyse.structural", tool=ChatTool(f"influence_{model_type}",
                                                               _TOOL.format(what=what.lower())),
                      kind=kind, title=f"{what}: influence and dependence", render=_render, analysis=analysis,
                      run=run, definition=definition, claims=_claims,
                      reader_summary=_reader_line, reader_claims=_reader_claims,
                      charts=lambda p: [("influence-plane", {})], chart_kinds=("influence-plane",))


def _register() -> None:
    from latris.operations import influence

    for mt in model_types():
        influence.declare(mt)
        register_analysis(Analysis(model_type=mt, result=_kind(mt)))


_register()
