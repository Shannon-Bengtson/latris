"""Global sensitivity (Sobol indices, Morris screening) as an analysis layer (``operations/global_sensitivity``).

Not a model type: it adds a result to each type whose formalism declares an uncertainty problem
(``Formalism.problem``), read from the same ranges its Monte Carlo or probabilistic sensitivity analysis
uses. What it is recorded as and called comes from that declaration (``ProblemSource.short``, ``noun``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import formalisms
from latris.operations.formalisms import Analysis, ChatTool, ResultKind, register_analysis

_TOOL = ("Which uncertain inputs does the {what}'s result depend on, alone and through interactions? Varies every "
         "input with a range together: Sobol indices (method 'sobol': the share of the result's variance each "
         "explains alone and in total) or a cheaper Morris screen ('morris'). n, seed, output (the result to "
         "headline){sd}. Recorded with a chart.")


def _g(x: float | None, pct: bool = False) -> str:
    if x is None:
        return "—"
    return f"{x:.0%}" if pct else f"{x:.3g}"


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations import global_sensitivity as gs

    out = [md.esc(gs.describe(p)) + ".", ""]
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    if p["method"] == "sobol":
        rows = [[r["input"], f"{_g(r['ST'], True)} ± {_g(r['ST_conf'], True)}",
                 f"{_g(r['S1'], True)} ± {_g(r['S1_conf'], True)}", f"{r['distribution']} (5th–95th: "
                 f"{_g(r['p5'])} – {_g(r['p95'])})", "unverified" if r["weak"] else "verified"]
                for r in main["indices"][:md.MAX_ROWS]]
        out += [f"Share of the variance of {md.esc(p['primary'])} each input explains — in total (with its "
                "interactions) and alone — with 95% bootstrap intervals:", ""]
        out += md.table(["Input", "Total (ST)", "Alone (S1)", "Range", "Range checked"], rows)
    else:
        rows = [[r["input"], _g(r["mu_star"]), _g(r["mu_star_conf"]), _g(r["sigma"]),
                 f"{r['distribution']} (5th–95th: {_g(r['p5'])} – {_g(r['p95'])})",
                 "unverified" if r["weak"] else "verified"] for r in main["indices"][:md.MAX_ROWS]]
        out += [f"Elementary effects on {md.esc(p['primary'])}, in its units per unit of each input's quantile: "
                "μ* ranks influence, a σ near or above μ* means interaction or a non-linear effect.", ""]
        out += md.table(["Input", "μ*", "± (95%)", "σ", "Range", "Range checked"], rows)
    if p["fixed"]:
        out += ["Held at their point value (no range given): " + md.esc(", ".join(p["fixed"][:md.MAX_ROWS * 2]))
                + ".", ""]
    out += [md.esc(n) + "." for n in p["notes"]]
    how = f"Sobol, {p['n']} base samples" if p["method"] == "sobol" else f"Morris, {p['n']} trajectories"
    out += [f"{p['runs']} model runs ({how}), seed {p['seed']}. Inputs vary independently, each over its whole "
            "distribution.", ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import global_sensitivity as gs

    out["sensitivity"].append(gs.describe(p) + ".")
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    rank = "ST" if p["method"] == "sobol" else "mu_star"
    top = [r for r in main["indices"][:2] if r[rank]]
    weak = [r["input"] for r in top if r["weak"]]
    if weak:
        out["open_questions"].append(f"The uncertainty in {p['primary']} comes mostly from ranges nobody has "
                                     f"checked: {', '.join(weak)}. Narrowing them is where evidence pays most.")
    if p["fixed"]:
        out["assumptions_limitations"].append(
            f"The global sensitivity analysis treats {len(p['fixed'])} input(s) as exact (no range given); their "
            "share of the uncertainty isn't measured.")


def _reader_shares(p: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """The result's name in words, and its inputs with a share of its spread, largest first."""
    from latris.operations import global_sensitivity as gs
    from latris.operations.formalisms.tornado import words

    name = words(p["primary"])
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    if p["method"] != "sobol" or "doesn't vary over the ranges given" in gs.describe(p):
        return name, []
    return name, [r for r in main["indices"] if r["ST"] is not None and r["ST"] > 0]


def _share(x: float) -> float:
    return min(max(x, 0.0), 1.0)


def _reader_line(p: dict[str, Any]) -> str:
    from latris.operations import global_sensitivity as gs
    from latris.operations import reader
    from latris.operations.formalisms._risk_mc import and_words
    from latris.operations.formalisms.tornado import words

    name, rows = _reader_shares(p)
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    if p["method"] == "sobol" and not rows:
        if "doesn't vary over the ranges given" in gs.describe(p):
            return (f"{name[0].upper() + name[1:]} comes out the same whatever its uncertain inputs are, over the "
                    "ranges given.")
        return f"None of the uncertain inputs explains the spread in {name}."
    if p["method"] == "sobol":
        top = rows[0]
        return (f"Most of the uncertainty in {name} comes from {words(top['input'])}, which accounts for about "
                f"{reader.percent(_share(top['ST']))} of its spread, counting what it does together with the "
                "other inputs.")
    moving = [words(r["input"]) for r in main["indices"][:3] if r["mu_star"]]
    if not moving:
        return f"None of the uncertain inputs moves {name}."
    return f"The inputs that move {name} most are {and_words(moving)}, in that order."


def _reader_sobol(name: str, rows: list[dict[str, Any]], main: dict[str, Any], out: dict[str, list[str]]) -> None:
    """What a Sobol analysis adds for a reader: the next inputs, how much comes from inputs acting together,
    and the inputs that could be fixed."""
    from latris.operations import reader
    from latris.operations.formalisms._risk_mc import and_words
    from latris.operations.formalisms.tornado import words

    if len(rows) > 1:
        nxt = [f"{words(r['input'])} (about {reader.percent(_share(r['ST']))})" for r in rows[1:3]]
        out["sensitivity"].append(f"Then {'come' if len(nxt) > 1 else 'comes'} {and_words(nxt)}.")
    if main["sum_S1"] is not None and main["sum_S1"] < 0.85:
        out["sensitivity"].append(
            f"Inputs acting one at a time account for only about {reader.percent(_share(main['sum_S1']))} of "
            f"the spread in {name}; the rest comes from inputs acting together, so no single input can be "
            "studied on its own.")
    idle = [words(r["input"]) for r in main["indices"]
            if r["ST"] is not None and r["ST"] + (r["ST_conf"] or 0) < 0.01]
    if idle:
        listed = and_words(idle)
        out["sensitivity"].append(
            f"{listed[0].upper() + listed[1:]} could be fixed at "
            f"{'its' if len(idle) == 1 else 'their'} best estimate without changing the spread in {name}.")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.formalisms._risk_mc import and_words
    from latris.operations.formalisms.tornado import words

    out["sensitivity"].append(_reader_line(p))
    name, rows = _reader_shares(p)
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    if p["method"] == "sobol" and rows:
        _reader_sobol(name, rows, main, out)
    if p["method"] != "sobol":
        uneven = [words(r["input"]) for r in main["indices"]
                  if r["mu_star"] and r["sigma"] and r["sigma"] > 0.5 * r["mu_star"]]
        if uneven:
            out["sensitivity"].append(
                f"How much {and_words(uneven[:4])} {'moves' if len(uneven) == 1 else 'move'} {name} depends on "
                "the other inputs, or isn't in proportion to the change.")
    rank = "ST" if p["method"] == "sobol" else "mu_star"
    weak = [words(r["input"]) for r in main["indices"][:2] if r[rank] and r["weak"]]
    if weak:
        out["open_questions"].append(
            (f"How well is {weak[0]} known? Nobody has checked its range" if len(weak) == 1 else
             f"How well are these known: {and_words(weak)}? Nobody has checked their ranges")
            + f", and most of the uncertainty in {name} comes from {'it' if len(weak) == 1 else 'them'}: "
            + "narrowing that is where evidence pays most.")
    if p["fixed"]:
        out["assumptions_limitations"].append(
            f"Some inputs are taken as exact, with no range given ({and_words([words(f) for f in p['fixed']])}), "
            f"so how much of the uncertainty in {name} they would add isn't measured.")


def _charts(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("gsa-indices", {})] if p.get("outputs") else []


def _kind(model_type: str) -> ResultKind:
    from latris.operations import global_sensitivity as gs

    source = formalisms.FORMALISMS[model_type].problem
    analysis, what = f"{source.short}_gsa", source.noun

    def run(a, root: Path) -> str:
        payload = gs.analyse(model_type, method=a.method or "sobol", n=a.n, seed=1234 if a.seed is None else a.seed,
                             output=a.output, variable=a.variable, metric=a.metric, state=a.state,
                             evidence=a.evidence or None, root=root)
        return gs.record(payload, root=root)[1]

    def definition(p: dict[str, Any]):
        from latris.schema.build_spec import make_analysis

        return make_analysis(kind=analysis, method=p["method"], n=p["n"], seed=p["seed"], output=p["primary"],
                             variable=p.get("variable"), metric=p.get("metric"), state=p.get("state"),
                             evidence=p.get("evidence") or {})

    return ResultKind(step="analyse.sensitivity",
                      tool=ChatTool(f"gsa_{model_type}", _TOOL.format(what=what.lower(), sd=source.gsa_options)),
                      kind=gs.kind(model_type),
                      title=f"{what}: global sensitivity",
                      title_for=lambda p: f"{what}: global sensitivity of {p['primary']}",
                      render=_render, analysis=analysis, run=run, definition=definition, claims=_claims,
                      reader_summary=_reader_line, reader_claims=_reader_claims,
                      charts=_charts, chart_kinds=("gsa-indices",), methods=("sobol", "morris"))


# Loaded after every model type (``formalisms/_order.py``), so each type with a problem is registered by now.
for _f in formalisms.all_formalisms():
    if _f.problem is not None:
        register_analysis(Analysis(model_type=_f.model_type, result=_kind(_f.model_type)))
