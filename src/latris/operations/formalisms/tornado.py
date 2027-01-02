"""One-at-a-time sensitivity (a tornado) as an analysis layer (``operations/tornado.py``).

Not a model type: it adds a result to each type with an uncertainty problem and no tornado of its own (fault
trees, bow-ties, event trees, decision trees, Markov models, equation models; system dynamics and Bayesian
networks have theirs), read from the same ranges their Monte Carlo uses. Its kinds are named from the type's global
sensitivity (``ft-gsa`` → ``ft-tornado``), so a new type with a problem gets one with no table to edit.
"""

from __future__ import annotations

import re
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


# ── the reader's form ────────────────────────────────────────────────

_MOVE = re.compile(r"^P\((?P<start>.+?) → (?P<end>.+?)\)(?P<rest>.*)$")


def words(name: str) -> str:
    """An uncertain input's or a result's name, in words, as the types with an uncertainty problem write it:
    ``P(Ignition=yes | Gas detected=no)``, ``Pressure relief valve (PFD)``, ``Corrosion (frequency)`` (the risk
    types'), ``P(Healthy → Sick) under New drug`` (a Markov transition), ``Launched, high demand (payoff)`` (a
    decision tree's), ``Air Quality (probability table)`` (a Bayesian network's). Any other name is itself."""
    from latris.operations.formalisms._risk_mc import input_words, outcome_name

    name = outcome_name(name)
    move = _MOVE.match(name)
    if move:
        return f"the chance of going from {move['start']} to {move['end']} each cycle{move['rest']}"
    if name.startswith("P(") or name.endswith((" (PFD)", " (frequency)")):
        return input_words(name)
    if name.endswith(" (payoff)"):
        return f'the payoff of "{name[:-9]}"'
    if name.endswith(" (probability table)"):
        return f"the probabilities in {name[:-20]}'s table"
    return name


def quantity(p: dict[str, Any]) -> str:
    """What the result is: a ``probability``, a ``frequency`` (times a year), or a value in its units."""
    units = p.get("units")
    return units if isinstance(units, str) and units in ("probability", "frequency") else "value"


def value_words(p: dict[str, Any], x: float) -> str:
    """One value of the result, as a reader is shown it."""
    from latris.operations import reader

    what = quantity(p)
    if what == "probability":
        return reader.chance(min(max(x, 0.0), 1.0), "cases")
    if what == "frequency":
        return reader.frequency(max(x, 0.0))
    return reader.rounded(x, units=p.get("units") or None)


def range_words(p: dict[str, Any], a: float, b: float) -> str:
    """The result moving between two values, as a reader is shown it: both ends rounded alike."""
    from latris.operations import reader

    lo, hi = min(a, b), max(a, b)
    what = quantity(p)
    if what == "probability":
        return reader.change(min(max(lo, 0.0), 1.0), min(max(hi, 0.0), 1.0), "cases")
    if what == "frequency":
        return f"from {reader.frequency(max(lo, 0.0))} to {reader.frequency(max(hi, 0.0))}"
    units = p.get("units") or None
    return f"from {reader.rounded(lo, low=lo, high=hi)} to {reader.rounded(hi, low=lo, high=hi, units=units)}"


def _reader_line(p: dict[str, Any]) -> str:
    name = words(p["primary"])
    s = f"{name[0].upper() + name[1:]} is {value_words(p, p['baseline'])} at the best estimates"
    top = next((r for r in p["parameters"] if r["swing"]), None)
    if not top:
        return s + "; none of the inputs with a range moves it."
    s += (f"; {words(top['label'])} moves it most, {range_words(p, top['result_low'], top['result_high'])} across "
          "the range that input is likely to lie in")
    lo, hi = min(top["result_low"], top["result_high"]), max(top["result_low"], top["result_high"])
    if quantity(p) == "value" and lo < 0 < hi and p["baseline"]:
        s += (", enough on its own to turn it from positive to negative" if p["baseline"] > 0 else
              ", enough on its own to turn it from negative to positive")
    return s + "."


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.formalisms._risk_mc import and_words

    out["sensitivity"].append(_reader_line(p))
    moving = [r for r in p["parameters"] if r["swing"]]
    if len(moving) > 1:
        nxt = [f"{words(r['label'])}, which moves it {range_words(p, r['result_low'], r['result_high'])}"
               for r in moving[1:3]]
        out["sensitivity"].append(f"Next {'come' if len(nxt) > 1 else 'comes'} {'; and '.join(nxt)}: each taken "
                                  "across its likely range with the other inputs at their best estimates.")
    weak = [words(r["label"]) for r in moving[:2] if r["weak"]]
    if weak:
        name = words(p["primary"])
        out["open_questions"].append(
            (f"How well is {weak[0]} known? Nobody has checked its range" if len(weak) == 1 else
             f"How well are these known: {and_words(weak)}? Nobody has checked their ranges")
            + f", and {'it moves' if len(weak) == 1 else 'they move'} {name} most: narrowing "
            + f"{'it' if len(weak) == 1 else 'them'} is where evidence pays most.")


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
                      reader_summary=_reader_line, reader_claims=_reader_claims,
                      charts=lambda p: [("tornado", {})] if p.get("parameters") else [], chart_kinds=("tornado",),
                      methods=("tornado",))


def _register() -> None:
    from latris.operations import tornado

    for mt in tornado.model_types():
        register_analysis(Analysis(model_type=mt, result=_kind(mt)))


_register()
