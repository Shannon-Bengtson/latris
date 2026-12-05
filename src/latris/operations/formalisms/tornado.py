"""One-at-a-time sensitivity (a tornado) as an analysis layer (``operations/tornado.py``).

Not a model type: it adds a result to each type with an uncertainty problem and no tornado of its own (fault
trees, bow-ties, event trees, decision trees, Markov models; system dynamics and Bayesian networks have
theirs), read from the same ranges their Monte Carlo uses. Its kinds are named from the type's global
sensitivity (``ft-gsa`` → ``ft-tornado``), so a new type with a problem gets one with no table to edit.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis

_TOOL = ("Which single uncertain input moves the {what}'s result most? Swings each input with a range from its "
         "5th to its 95th percentile while the others stay at their point values, and ranks them by how far the "
         "result moves (a tornado); flags ranges nobody has checked. output: the result to headline. Cheaper "
         "and plainer than the global sensitivity analysis, which also measures what inputs do together. "
         "Recorded with a chart.")


def _g(x: float | None) -> str:
    return "—" if x is None else f"{x:.4g}"


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations import tornado

    out = [md.esc(tornado.describe(p)) + ".", ""]
    rows = [[md.esc(r["label"]), f"{_g(r['low'])} – {_g(r['high'])}", f"{_g(r['result_low'])} – {_g(r['result_high'])}",
             _g(r["swing"]), "unverified" if r["weak"] else "verified" if r["checked"] else "—"]
            for r in p["parameters"][:md.MAX_ROWS]]
    out += [f"How far {md.esc(p['primary'])} moves as each input goes from its 5th to its 95th percentile, the "
            "others at their point values:", ""]
    out += md.table(["Input", "Range (5th–95th)", f"{md.esc(p['primary'])}", "Swing", "Range checked"], rows)
    if p["held"]:
        out += ["Held at their point (a set of probabilities moves as a whole; the Monte Carlo takes it in): "
                + md.esc(", ".join(p["held"])) + ".", ""]
    if p["fixed"]:
        out += ["No range given, so not swung: " + md.esc(", ".join(p["fixed"][:md.MAX_ROWS * 2])) + ".", ""]
    out += [f"{p['runs']} model runs. One input at a time: what inputs do together isn't measured here.", ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import tornado

    out["sensitivity"].append(tornado.describe(p) + ".")
    top = [r for r in p["parameters"][:2] if r["swing"]]
    weak = [r["label"] for r in top if r["weak"]]
    if weak:
        out["open_questions"].append(f"{p['primary']} moves most with ranges nobody has checked: {', '.join(weak)}. "
                                     "Narrowing them is where evidence pays most.")


def _kind(model_type: str) -> ResultKind:
    from latris.operations import tornado
    from latris.schema.model_types import get_model_type

    kind = tornado.kind(model_type)
    analysis = kind.replace("-", "_")
    what = get_model_type(model_type).display_name

    def run(a, root: Path) -> str:
        from latris.operations import tornado as t

        return t.record(t.analyse(model_type, output=a.output, root=root), root=root)[1]

    def definition(p: dict[str, Any]):
        from latris.schema.build_spec import make_analysis

        return make_analysis(kind=analysis, output=p["primary"])

    tool = ChatTool(f"tornado_{model_type}", _TOOL.format(what=what.lower()))
    return ResultKind(step="analyse.sensitivity", tool=tool,
                      kind=kind, title=f"{what}: tornado",
                      title_for=lambda p: f"{what}: tornado of {p['primary']}",
                      render=_render, analysis=analysis, run=run, definition=definition, claims=_claims,
                      charts=lambda p: [("tornado", {})] if p.get("parameters") else [], chart_kinds=("tornado",),
                      methods=("tornado",))


def _register() -> None:
    from latris.operations import tornado

    for mt in tornado.model_types():
        register_analysis(Analysis(model_type=mt, result=_kind(mt)))


_register()
