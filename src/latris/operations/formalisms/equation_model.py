"""Equation model as a formalism plugin — sourced formulas with units, no clock (``operations/equation_model.py``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import ranges as rg
from latris.operations.formalisms import (
    ChatOp,
    ChatTool,
    Formalism,
    ResultKind,
    Verification,
    default_origin,
    register,
    spec_checked,
    spec_checks,
)
from latris.operations.monte_carlo import driver_table, threshold_claims, threshold_table
from latris.operations.uncertainty_problem import ProblemSource

_ROLE_NAMES = {"input": "Input", "parameter": "Parameter", "computed": "Computed", "output": "Output"}


def _g(x: float | None) -> str:
    return "—" if x is None else f"{x:,.4g}"


def _u(units: str) -> str:
    from latris.operations.units import display

    return display(units)


def _v(x: float | None, units: str) -> str:
    """A value with its units as a reader sees them."""
    from latris.operations.units import with_units

    return with_units(_g(x), units)


def _range(lo: float | None, hi: float | None, units: str = "") -> str:
    if lo is None and hi is None:
        return "—"
    tail = f" {_u(units)}" if units and _u(units) else ""
    if lo is None:
        return f"up to {_g(hi)}{tail}"
    if hi is None:
        return f"from {_g(lo)}{tail}"
    return f"{_g(lo)} – {_g(hi)}{tail}"


def _outside_lines(arms: list[dict[str, Any]]) -> list[str]:
    out = []
    for a in arms:
        for o in a["outside"]:
            out.append(f"{o['quantity']} = {_v(o['value'], o['units'])} under {a['name']} is outside its valid "
                       f"range ({_range(o['valid_min'], o['valid_max'], o['units'])})")
    return out


# ── report sections ──────────────────────────────────────────────────


def _render_evaluation(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.equation_model import describe

    out = [md.esc(describe(p)) + ".", ""]
    arms = p["arms"]
    ref = arms[0]["values"]
    rows = []
    for q in p["quantities"]:
        defined = f"`{q['formula']}`" if q["formula"] else _range(q["valid_min"], q["valid_max"])
        rows.append([q["quantity"], _ROLE_NAMES[q["role"]], _v(ref[q["quantity"]], q["units"]), defined,
                     (q["source"] if q["source"] else "—") + ("; not verified" if q["weak"] else "")])
    out += md.table(["Quantity", "Role", "Value", "Formula, or valid range", "Source"], rows)
    if len(arms) > 1:
        units = p["units"]
        rows = [[a["name"], ", ".join(f"{c['quantity']} = {_v(c['value'], c['units'])}" for c in a["changes"]) or "—",
                 *(_v(a["values"][o], units[o]) for o in p["outputs"])] for a in arms]
        out += ["Under each scenario:", ""]
        out += md.table(["Scenario", "What it changes", *p["outputs"]], rows)
    outside = _outside_lines(arms)
    if outside:
        out += ["Outside the range the sources cover (an extrapolation, shown as computed):", ""]
        out += [f"- {md.esc(line)}" for line in outside] + [""]
    return out


def _render_sweep(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.equation_model import describe_sweep

    out = [md.esc(describe_sweep(p)) + ".", ""]
    xs, ys = p["x"], p["series"][p["target"]]
    step = max(1, (len(xs) - 1) // (md.MAX_ROWS - 1))
    picks = sorted(set(range(0, len(xs), step)) | {len(xs) - 1})
    rows = [[_v(xs[i], p["input_units"]), "can't be evaluated" if ys[i] is None else _v(ys[i], p["target_units"])]
            for i in picks]
    out += md.table([p["input"], p["target"]], rows)
    out += [f"Reference: {p['input']} = {_v(p['reference']['x'], p['input_units'])} gives "
            f"{_v(p['reference']['y'], p['target_units'])}. Every other value is held at its reference.", ""]
    if p["valid_min"] is not None or p["valid_max"] is not None:
        out += [f"{p['input']} is valid over {_range(p['valid_min'], p['valid_max'], p['input_units'])}"
                + ("; the sweep goes beyond it, so part of the curve is an extrapolation." if p["extrapolated"]
                   else "; the sweep stays inside it."), ""]
    return out


def _render_monte_carlo(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.equation_model import describe_monte_carlo

    out = [md.esc(describe_monte_carlo(p)) + ".", ""]
    rows = [[o["output"] + (f" ({_u(o['units'])})" if _u(o["units"]) else ""), _g(o["point"]), _g(o["mean"]),
             _g(o["p5"]), _g(o["p50"]), _g(o["p95"])] for o in p["outputs"][:md.MAX_ROWS]]
    out += md.table(["Output", "At the reference values", "Mean", "5th pct", "Median", "95th pct"], rows)
    out += threshold_table(p.get("thresholds") or [])
    out += driver_table(p["drivers"], f"What drives the spread in {p['primary']}: each uncertain value's range and "
                        "its rank correlation with the result.", noun="Value", g=_g,
                        high=lambda d: _v(d["p95"], d["units"]))
    beyond = [d for d in p["drivers"] if d["outside_valid"] > 0]
    if beyond:
        out += ["Ranges that reach outside the value's stated valid range: "
                + md.esc("; ".join(f"{d['input']} ({d['outside_valid']:.0%} of runs)" for d in beyond)) + ".", ""]
    if p["fixed"]:
        out += ["Held fixed (no range given): " + md.esc(", ".join(p["fixed"][:md.MAX_ROWS * 2])) + ".", ""]
    dropped = p["runs"] - p["evaluated"]
    out += [f"{p['runs']} runs, {'Latin hypercube' if p['sampling'] == 'lhs' else 'random'} sampling, seed "
            f"{p['seed']}" + (f"; {dropped} left out because the formulas couldn't be evaluated there" if dropped
                              else "") + ". Values are sampled independently.", ""]
    return out


# ── charts ───────────────────────────────────────────────────────────


def _charts_evaluation(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("eq-scenarios", {})] if len(p.get("arms") or []) > 1 else []


# ── claims from results ──────────────────────────────────────────────


def _claims_evaluation(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.equation_model import describe

    out["answer_to_question"].append(describe(p) + ".")
    outside = _outside_lines(p["arms"])
    if outside:
        out["assumptions_limitations"].append(
            "Some values are outside the range their sources cover, so these results extrapolate: "
            + "; ".join(outside[:4]) + ".")
    if p["unverified"]:
        out["open_questions"].append(
            f"{len(p['unverified'])} value(s) or formula(s) haven't been checked against a source: "
            + ", ".join(p["unverified"][:6]) + ".")


def _claims_sweep(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.equation_model import describe_sweep

    out["sensitivity"].append(describe_sweep(p) + ".")
    if p["extrapolated"]:
        out["assumptions_limitations"].append(
            f"The sweep of {p['input']} goes beyond its valid range "
            f"({_range(p['valid_min'], p['valid_max'], p['input_units'])}); outside it the curve is an extrapolation.")


def _claims_monte_carlo(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.equation_model import describe_monte_carlo

    out["sensitivity"].append(describe_monte_carlo(p) + ".")
    threshold_claims(p.get("thresholds") or [], out)
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    out["confidence_assessment"].append(
        f"Given the stated ranges, {p['primary']} is between {_g(main['p5'])} and "
        f"{_v(main['p95'], main['units'])} in 90% of runs.")
    weak = [d["input"] for d in p["drivers"][:3] if d["weak"] and d["spearman"] and abs(d["spearman"]) >= 0.3]
    if weak:
        out["open_questions"].append(
            f"The ranges driving most of the uncertainty in {p['primary']} haven't been checked: {', '.join(weak)}.")
    if p["fixed"]:
        out["assumptions_limitations"].append(
            f"The Monte Carlo treats {len(p['fixed'])} value(s) as exact (no range given), so the spread it shows "
            "is a lower bound on the real uncertainty.")


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


def _about(value: float, text: str) -> str:
    """"about " when the number shown isn't the number itself."""
    try:
        shown = float(text.split(" ")[0].replace(",", ""))
    except ValueError:
        return "about "
    return "" if shown == value else "about "


def _reader_outputs(p: dict[str, Any]) -> list[tuple[str, float, float]]:
    """Each output with the lowest and highest value it takes across the arms, so its values are rounded
    alike and two arms that differ never read the same."""
    return [(o, min(a["values"][o] for a in p["arms"]), max(a["values"][o] for a in p["arms"]))
            for o in p["outputs"]]


def _reader_value(p: dict[str, Any], arm: dict[str, Any], output: str, low: float, high: float) -> str:
    from latris.operations import reader

    v = arm["values"][output]
    text = reader.rounded(v, low=low, high=high, units=p["units"].get(output) or None)
    return f"{_about(v, text)}{text}"


def _reader_model_claims(paths, section: str) -> list[str]:
    """Its claims for a section someone deciding reads: the answer is the outputs at the model's own values,
    worded as the evaluation's reader's form words them; the rest say no number a reader needs rounding."""
    from latris.operations import equation_model as eq

    if section == "answer":
        p = eq.evaluate(root=paths.root)
        return [] if p["problems"] else [_reader_evaluation(p)]
    return _claims(paths, section)


def _reader_evaluation(p: dict[str, Any]) -> str:
    from latris.operations.formalisms._risk_mc import and_words

    if p["problems"] or not p["outputs"]:
        return "The equation model is incomplete, so it gives no result yet."
    ref = p["arms"][0]
    said = and_words([f"{o} is {_reader_value(p, ref, o, lo, hi)}" for o, lo, hi in _reader_outputs(p)])
    return f"At the model's own values, {said}."


def _reader_claims_evaluation(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader
    from latris.operations.formalisms._risk_mc import and_words

    out["answer_to_question"].append(_reader_evaluation(p))
    if p["problems"] or not p["outputs"]:
        return
    outputs = _reader_outputs(p)
    first, lo, hi = outputs[0]
    for arm in p["arms"][1:]:
        changes = and_words([f"{c['quantity']} set to {reader.given(c['value'], c['units'] or None)}"
                             for c in arm["changes"]])
        out["answer_to_question"].append(
            f"Under {arm['name']}{f' ({changes})' if changes else ''}, {first} is "
            f"{_reader_value(p, arm, first, lo, hi)}, against {_reader_value(p, p['arms'][0], first, lo, hi)} at "
            "the model's own values.")
    outside = sorted({(o["quantity"], a["name"]) for a in p["arms"] for o in a["outside"]})
    if outside:
        out["assumptions_limitations"].append(
            "Some values go beyond the range their sources cover, so the results there are extrapolations: "
            + and_words([f"{q} under {arm}" for q, arm in outside[:4]]) + ".")
    if p["unverified"]:
        out["open_questions"].append(
            "Are these right? Nobody has checked them against a source yet: "
            + (and_words(p["unverified"]) if len(p["unverified"]) <= 6 else
               ", ".join(p["unverified"][:6]) + ", among others") + ".")


_RISES = {"increasing": "rises", "decreasing": "falls", "flat": "stays", "mixed": "goes"}


def _reader_sweep(p: dict[str, Any]) -> str:
    from latris.operations import reader

    ys = p["series"][p["target"]]
    good = [(x, y) for x, y in zip(p["x"], ys, strict=False) if y is not None]
    if not good:
        return f"{p['target']} can't be worked out anywhere over the range of {p['input']} tried."
    lo, hi = min(y for _, y in good), max(y for _, y in good)
    units = p["target_units"] or None
    start, end = good[0][1], good[-1][1]
    first = reader.rounded(start, low=lo, high=hi)
    last = reader.rounded(end, low=lo, high=hi, units=units)
    lo_x = p["low"] if good[0][0] == p["x"][0] else good[0][0]
    hi_x = p["high"] if good[-1][0] == p["x"][-1] else good[-1][0]
    x_units = p["input_units"] or None

    def shown(x: float, units: str | None = None) -> str:  # a value someone set is shown as they gave it
        if x in (p["low"], p["high"]):
            return reader.given(x, units)
        return reader.rounded(x, low=min(p["low"], p["high"]), high=max(p["low"], p["high"]), units=units)

    across = f"as {p['input']} goes from {shown(lo_x)} to {shown(hi_x, x_units)}"
    if p["shape"] == "flat":
        return f"{p['target']} stays at {_about(start, last)}{last} {across}."
    said = f"{p['target']} {_RISES.get(p['shape'], 'goes')} from {_about(start, first)}{first} to {last} {across}"
    if p["shape"] == "mixed":
        peak = reader.rounded(hi, low=lo, high=hi, units=units)
        said += f", reaching its highest, {_about(hi, peak)}{peak}, on the way"
    return said + "."


def _reader_claims_sweep(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    out["sensitivity"].append(_reader_sweep(p))
    e = p["elasticity"]
    if e:
        size = reader.rounded(abs(e))
        out["sensitivity"].append(
            f"Near the model's own value of {p['input']}, each 1% more {p['input']} gives {_about(abs(e), size)}"
            f"{size}% {'more' if e > 0 else 'less'} {p['target']}.")
    if p["extrapolated"]:
        out["assumptions_limitations"].append(
            f"Part of this goes beyond the values of {p['input']} its sources cover, so that part of the curve is "
            "an extrapolation.")
    if p["failed"]:
        out["assumptions_limitations"].append(
            f"For some values of {p['input']}, {p['target']} can't be worked out at all.")


_BELOW = {"<": "below", "<=": "at or below", ">": "above", ">=": "at or above"}


def _reader_monte_carlo(p: dict[str, Any]) -> str:
    from latris.operations import reader

    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    central = main["point"] if main["p5"] <= main["point"] <= main["p95"] else main["p50"]
    return (f"{p['primary']}, allowing for the uncertain values: "
            f"{reader.spread(central, main['p5'], main['p95'], level=0.9, units=main['units'] or None)}.")


def _reader_claims_monte_carlo(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader
    from latris.operations.formalisms._risk_mc import and_words

    line = _reader_monte_carlo(p)
    out["sensitivity"].append(line)
    out["confidence_assessment"].append(line)
    for row in p.get("thresholds") or []:
        said = (f"{row['output']} stays {_BELOW.get(row['op'], row['op'])} "
                f"{reader.given(row['value'], row.get('units') or None)} in {reader.count(row['share'], 'runs')}.")
        out["answer_to_question"].append(said)
        out["confidence_assessment"].append(said)
    top = next((d for d in p["drivers"] if d["spearman"] is not None and abs(d["spearman"]) >= 0.3), None)
    if top:
        way = "higher" if top["spearman"] > 0 else "lower"
        out["sensitivity"].append(f"The spread comes mostly from {top['input']}: the higher it is, the {way} "
                                  f"{p['primary']}.")
    weak = [d["input"] for d in p["drivers"][:3] if d["weak"] and d["spearman"] and abs(d["spearman"]) >= 0.3]
    if weak:
        out["open_questions"].append(
            (f"How well is {weak[0]} known? Nobody has checked its range" if len(weak) == 1 else
             f"How well are these known: {and_words(weak)}? Nobody has checked their ranges")
            + f", and {'it drives' if len(weak) == 1 else 'they drive'} most of the uncertainty in {p['primary']}.")
    beyond = [d["input"] for d in p["drivers"] if d["outside_valid"] > 0]
    if beyond:
        out["assumptions_limitations"].append(
            f"The range given for {and_words(beyond)} reaches beyond the values its sources cover, so some runs "
            "are extrapolations.")
    if p["fixed"]:
        out["assumptions_limitations"].append(
            "Some values are taken as exact, with no range given ("
            + (and_words(p["fixed"]) if len(p["fixed"]) <= 6 else ", ".join(p["fixed"][:6]) + ", among others")
            + "), so the real uncertainty is wider than shown.")
    if p["evaluated"] < p["runs"]:
        out["assumptions_limitations"].append(
            "Some runs couldn't be worked out with the values drawn and are left out of the range.")


# ── claims from the model itself ─────────────────────────────────────


def _claims(paths, section: str) -> list[str]:
    from latris.operations import equation_model as eq

    m = eq.load(root=paths.root)
    lab = m.labels
    if m.problems:
        first = m.problems[0]
        return [f"The equation model is incomplete: {len(m.problems)} structure problem(s) (e.g. "
                f"{lab.get(first.target_id or '', '(model)')}: {first.message})"] if section == "structure" else []
    count = {r: sum(1 for v in m.roles.values() if v == r) for r in ("input", "parameter", "computed", "output")}
    values = eq.compute(m)
    claims: list[str] = []
    if section == "structure":
        claims.append(f"{count['input']} input(s) and {count['parameter']} parameter(s) feed "
                      f"{count['computed'] + count['output']} formula(s); the result is "
                      + ", ".join(lab[i] for i in m.outputs) + ".")
        claims += [f"{lab[i]} = {m.formulas[i].expression}" + (f" [{_u(m.formulas[i].units)}]"
                   if _u(m.formulas[i].units) else "") for i in m.order][:8]
    elif section == "answer":
        claims.append("; ".join(f"{lab[i]} = {_v(values[i], m.quantity_units(i))}" for i in m.outputs)
                      + " at the reference values.")
    elif section == "sensitivity":
        ranges = rg.by_target("equation_model", paths)
        claims.append(f"{len(ranges)} of {len(m.values)} input(s) and parameter(s) carry an uncertainty range."
                      if ranges else "No input or parameter carries an uncertainty range yet.")
    elif section == "implications":
        outside = eq.outside_range(m, values)
        if outside:
            claims.append("The reference values are outside the range their sources cover for: "
                          + ", ".join(o["quantity"] for o in outside) + ". Treat the result as an extrapolation.")
        else:
            bounded = sum(1 for v in m.values.values() if v.valid_min is not None or v.valid_max is not None)
            claims.append(f"Every value with a stated valid range ({bounded} of {len(m.values)}) is inside it at "
                          "the reference values.")
    elif section == "gaps":
        unbounded = [lab[i] for i in eq._by_label(m.values, lab)
                     if m.values[i].valid_min is None and m.values[i].valid_max is None]
        if unbounded:
            claims.append(f"No valid range stated for: {', '.join(unbounded[:8])}.")
    return claims


# ── diagram ──────────────────────────────────────────────────────────

_SHAPES = {"input": ('(["', '"])'), "parameter": ('("', '")'), "computed": ('["', '"]'), "output": ('[["', '"]]')}


def _mermaid(paths, entities, edges) -> str:  # noqa: ANN001
    """Inputs and parameters on the left with their values, formulas to the right; an arrow is "is read by"."""
    from latris.exporters.mermaid import mermaid_text
    from latris.operations import equation_model as eq

    m = eq.load(root=paths.root, check_units=False)
    if not m.roles:
        return ""
    ids = [i for i in eq._by_label(m.roles, m.labels)]
    alias = {i: f"q{k}" for k, i in enumerate(ids)}
    lines = ["flowchart LR"]
    for i in ids:
        left, right = _SHAPES[m.roles[i]]
        text = mermaid_text(m.labels[i])
        if i in m.values:
            text += f"<br/>{mermaid_text(_v(m.values[i].value, m.values[i].units))}"
        elif i in m.formulas and _u(m.formulas[i].units):
            text += f"<br/>{mermaid_text(_u(m.formulas[i].units))}"
        lines.append(f"    {alias[i]}{left}{text}{right}")
    for i in ids:
        lines += [f"    {alias[d]} --> {alias[i]}" for d in m.reads.get(i, []) if d in alias]
    return "\n".join(lines) + "\n"


# ── readiness, outcome, scope ────────────────────────────────────────


def _problems(root: Path) -> list:
    from latris.operations import equation_model as eq

    return eq.structure_problems(root=root)


def _outcome_ids(paths) -> set[str]:
    from latris.operations import equation_model as eq

    return {i for i, r in eq.get_roles(root=paths.root).items() if r == "output"}


def _set_outcome(target: str, root: Path):
    from latris.operations import equation_model as eq

    return eq.set_role(target, "output", root=root)


def _parameterised_nodes(paths) -> set[str]:
    from latris.operations import equation_model as eq

    return set(eq.get_roles(root=paths.root))


def _held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which equation model values a quantity holds, by its role: an input or a parameter its value, a
    computed quantity or an output its formula (set or still to set). A factor with no role holds neither."""
    from latris.operations import equation_model as eq
    from latris.schema.equation_model import FORMULA_ROLES, VALUE_ROLES

    role = eq.get_roles(root=paths.root).get(factor_id)
    return frozenset({"value"} if role in VALUE_ROLES else {"formula"} if role in FORMULA_ROLES else ())


def _parameter_sources(paths) -> dict[str, bool]:
    """The quantities whose value or formula names a source, and whether a person has verified it."""
    from latris.operations import equation_model as eq

    entries = [*eq.get_values(root=paths.root).entries, *eq.get_formulas(root=paths.root).entries]
    return {e.target_id: not e.is_weak for e in entries if e.source_id}


# ── build spec and share link ────────────────────────────────────────


def _check(block: Any, known: Any, outcome: str | None) -> list[str]:
    names = ([("equation_model value", v.node) for v in block.values]
             + [("equation_model formula", f.node) for f in block.formulas]
             + [("equation_model uncertainty", u.node) for u in block.uncertainty])
    return [f"{where}: no factor named {n!r}" for where, n in names if not known(n)]


def _info(block: Any, root: Path) -> list[str]:
    """Which factor each formula's names resolve to, so a misspelt name shows at once, and a warning
    for units that parse but are very likely a slip (``_units.caution``)."""
    from latris.operations import equation_model as eq
    from latris.operations.units import cautions

    reads = [f"{f.node} reads: " + (", ".join(f"{k} = {v}" for k, v in reads.items()) or "nothing")
             for f in block.formulas for reads in [eq.formula_reads(f.expression, root=root)]]
    return reads + cautions([x.units for group in (block.values, block.formulas) for x in group])


def _apply(block: Any, verified_by: str, root: Path) -> int:
    """Roles first (a formula may read a quantity defined after it), then values, formulas, ranges, scenarios."""
    from latris.operations import equation_model as eq

    origin = default_origin(verified_by)
    n = 0
    for f in block.formulas:
        eq.ensure_role(f.node, f.role, root=root)
    for v in block.values:
        eq.set_value(v.node, v.value, v.units, role=v.role, valid_min=v.valid_min, valid_max=v.valid_max,
                     notes=v.notes, origin=v.origin or origin, source_id=v.source,
                     checked=spec_checked(v, verified_by), root=root)
        n += 1
    for f in block.formulas:
        eq.set_formula(f.node, f.expression, f.units, role=f.role, notes=f.notes, origin=f.origin or origin,
                       source_id=f.source, checked=spec_checked(f, verified_by), root=root)
        n += 1
    for u in block.uncertainty:
        rg.set_range("equation_model", u.node, u.distribution, dict(u.params), rationale=u.rationale,
                     source_id=u.source, origin=u.origin or origin, checked=spec_checked(u, verified_by), root=root)
        n += 1
    for s in block.scenarios:
        eq.set_scenario(s.name, list(s.set), description=s.description, rationale=s.rationale,
                        origin=s.origin or origin, source_id=s.source,
                        checked=spec_checked(s, verified_by), root=root)
        n += 1
    return n


def _export(paths, labels: dict[str, str]):
    from latris.operations import equation_model as eq
    from latris.schema.build_spec import (
        SpecEquationFormula,
        SpecEquationModel,
        SpecEquationScenario,
        SpecEquationUncertainty,
        SpecEquationValue,
    )

    roles = {k: v for k, v in eq.get_roles(root=paths.root).items() if k in labels}
    if not roles:
        return None

    values = [SpecEquationValue(node=labels[e.target_id], role=roles[e.target_id], value=e.value,  # type: ignore[arg-type]
                                units=e.units, valid_min=e.valid_min, valid_max=e.valid_max, notes=e.notes,
                                source=e.source_id, origin=e.origin, **spec_checks(e))
              for e in eq.get_values(root=paths.root).entries if roles.get(e.target_id) in eq.VALUE_ROLES]
    formulas = [SpecEquationFormula(node=labels[e.target_id], role=roles[e.target_id],  # type: ignore[arg-type]
                                    expression=e.expression, units=e.units, notes=e.notes, source=e.source_id,
                                    origin=e.origin, **spec_checks(e))
                for e in eq.get_formulas(root=paths.root).entries if roles.get(e.target_id) in eq.FORMULA_ROLES]
    ranges = [SpecEquationUncertainty(node=labels[e.target_id], distribution=e.distribution,  # type: ignore[arg-type]
                                      params=dict(e.params), rationale=e.rationale, source=e.source_id, origin=e.origin,
                                      **spec_checks(e))
              for e in rg.by_target("equation_model", paths).values() if e.target_id in roles]
    scenarios = [SpecEquationScenario(name=s.name, description=s.description, rationale=s.rationale, source=s.source_id,
                                      origin=s.origin, **spec_checks(s),
                                      set=[f"{labels[o.target_id]}={o.value!r} {o.units}" for o in s.overrides])
                 for s in eq.get_scenarios(root=paths.root).scenarios
                 if all(o.target_id in labels for o in s.overrides)]
    key = lambda x: x.node  # noqa: E731
    return SpecEquationModel(values=sorted(values, key=key), formulas=sorted(formulas, key=key),
                             uncertainty=sorted(ranges, key=key), scenarios=scenarios)


# ── running and replaying analyses ───────────────────────────────────


def _run_evaluate(a, root: Path) -> str:
    from latris.operations import equation_model as eq

    payload = eq.evaluate(scenarios=list(a.scenarios) or None, set=list(a.set) or None, root=root)
    if payload["problems"]:
        raise ValueError(eq.describe(payload))
    return eq.record(payload, root=root)[1]


def _def_evaluate(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="eq_evaluate", scenarios=list(p["scenarios"]), set=list(p["set"]))


def _run_sweep(a, root: Path) -> str:
    from latris.operations import equation_model as eq

    payload = eq.sweep(input=a.input, target=a.target, low=a.low, high=a.high, steps=a.steps or 25, root=root)
    return eq.record_sweep(payload, root=root)[1]


def _def_sweep(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="eq_sweep", input=p["input"], target=p["target"], low=p["low"], high=p["high"],
                         steps=p["steps"])


def _run_monte_carlo(a, root: Path) -> str:
    from latris.operations import equation_model as eq

    payload = eq.monte_carlo(runs=a.runs or 2000, seed=a.seed if a.seed is not None else 1234,
                             sampling=a.sampling or "lhs", target=a.target, thresholds=a.thresholds or None,
                             root=root)
    return eq.record_monte_carlo(payload, root=root)[1]


def _def_monte_carlo(p: dict[str, Any]):
    from latris.operations.threshold_results import asked_texts
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="eq_monte_carlo", runs=p["runs"], seed=p["seed"], sampling=p["sampling"],
                         target=p["primary"], thresholds=asked_texts(p))


# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    "eq-evaluation": ("evaluate_equations",
        "Work out an equation model: the value of every quantity at the model's reference inputs and under each "
        "saved scenario (scenarios: names, default all; set: unsaved 'Quantity=value [units]' values to try), "
        "flagging any input or parameter outside its valid range. Recorded with a chart."),
    "eq-sweep": ("sweep_equations",
        "How does an equation model's output respond to one input? Moves input from low to high (default: its "
        "valid range) in steps, holding everything else at its reference value, and gives the curve for target "
        "(default: the first output), its shape and the elasticity at the reference value. Recorded with a chart."),
    "eq-monte-carlo": ("monte_carlo_equations",
        "How sure is an equation model's result? Samples every input and parameter given an uncertainty range, "
        "recomputes the formulas, and gives each output's percentiles and which values drive the spread (runs, "
        "seed, sampling; target: the output to headline; thresholds: each 'Output < value [units]' gives the share "
        "of runs that meet it). Recorded with a chart."),
}

# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.values", "set_equation_value", ("values",),
        "Make a factor an input (something the model is given) or a parameter (a coefficient of the method) and "
        "set its value and units, the range it is valid over (valid_min, valid_max) and its source."),
    ChatOp("formalise.values", "set_equation_formula", ("formulas",),
        "Make a factor a computed quantity or an output and set its formula and the units it gives. The formula "
        "names other quantities by slugified label (Hydraulic radius → hydraulic_radius); arithmetic, ** and "
        "MIN, MAX, ABS, IF_THEN_ELSE, EXP, LN, LOG10, SQRT, SIN, COS, TAN, MODULO. Give the formula's source."),
    ChatOp("formalise.ranges", "set_equation_uncertainty", ("uncertainty",),
        "Give an input or parameter a distribution over its value (uniform, triangular, normal, lognormal, beta, "
        "gamma) with the reason for it, for the Monte Carlo."),
    ChatOp("formalise.scenarios", "set_equation_scenario", ("scenarios",),
        "Save a named set of input values to evaluate ('Quantity=value [units]' assignments), e.g. a design case."),
)

def _range_slot(paths, target: str, _options) -> Any:  # noqa: ANN001
    """An input's or parameter's value, in its units (``operations/ranges.py``)."""
    from latris.operations import equation_model as em
    from latris.operations.ranges import InputSlot

    tid, label = em._factor(paths, target)
    em._require_role(paths, tid, label, em.VALUE_ROLES, "an uncertainty range")
    current = next((e for e in em.get_values(root=paths.root).entries if e.target_id == tid), None)
    if current is None:
        raise ValueError(f"{label} has no value yet; set it before describing its uncertainty")
    return InputSlot(tid, label, em.CELL, current.value, units=current.units or None)


def _problem(paths, _options) -> Any:  # noqa: ANN001
    from latris.operations import equation_model as em

    return em.sensitivity_problem(paths)


register(Formalism(
    model_type="equation_model",
    outcome_role="output",
    outcome_refusal=("An equation model's results are its outputs: mark one with `latris eq formula <factor> "
                     "\"<formula>\" <units> --output` (or `latris eq role <factor> output`)."),
    outcome_ids=_outcome_ids,
    set_outcome=_set_outcome,
    structure_problems=_problems,
    validators={
        "eq_quantities_complete": ("eq_no_output", "eq_unclassified", "eq_no_value", "eq_no_formula"),
        "eq_formulas_valid": ("eq_formula_invalid", "eq_unknown_reference", "eq_reference_left_out",
                              "eq_name_collision", "eq_circular", "eq_units", "eq_scenario_invalid",
                              "eq_range_invalid"),
        "eq_links_match": ("eq_missing_link", "eq_unused_link"),
    },
    verification={
        "units": Verification(kinds=("eq_units",), passed="Every formula is dimensionally consistent."),
    },
    claims=_claims,
    reader_claims=_reader_model_claims,
    centrality=False,
    own_implications=True,
    sensitivity_fallback="Give the inputs and parameters uncertainty ranges and run the Monte Carlo to see how "
                         "sure the result is.",
    results=(
        ResultKind(step="analyse.base_case",
                   tool=ChatTool(*_TOOLS["eq-evaluation"]), kind="eq-evaluation", title="Equation model: results",
                   render=_render_evaluation, analysis="eq_evaluate", run=_run_evaluate, definition=_def_evaluate,
                   claims=_claims_evaluation, charts=_charts_evaluation, chart_kinds=("eq-scenarios",),
                   reader_summary=_reader_evaluation, reader_claims=_reader_claims_evaluation),
        ResultKind(step="analyse.sensitivity",
                   tool=ChatTool(*_TOOLS["eq-sweep"]), kind="eq-sweep", title="Equation model: response to an input",
                   render=_render_sweep, analysis="eq_sweep", run=_run_sweep, definition=_def_sweep,
                   claims=_claims_sweep, charts=lambda p: [("eq-response", {})], chart_kinds=("eq-response",),
                   reader_summary=_reader_sweep, reader_claims=_reader_claims_sweep,
                   subtitle=lambda p: f"{p['target']} against {p['input']}", methods=("sweep",),
                   # `latris analyse sensitivity --input X` was the sweep before this type had a tornado and
                   # global sensitivity too, and still is.
                   without_method=True),
        ResultKind(step="analyse.uncertainty", tool=ChatTool(*_TOOLS["eq-monte-carlo"]), kind="eq-monte-carlo",
                   title="Equation model: uncertainty (Monte Carlo)", render=_render_monte_carlo,
                   analysis="eq_monte_carlo", run=_run_monte_carlo, definition=_def_monte_carlo,
                   claims=_claims_monte_carlo, charts=lambda p: [("mc-strip", {})], chart_kinds=("mc-strip",),
                   reader_summary=_reader_monte_carlo, reader_claims=_reader_claims_monte_carlo),
    ),
    scope_noun="equation model",
    source_label="Equations",
    parameterised_nodes=_parameterised_nodes,
    parameter_sources=_parameter_sources,
    held_values=_held_values,
    links_from_values=True,
    predictor="latris.operations.predictors.equation_model",
    scenario_store="latris.operations.equation_model_scenarios",
    spec_field="equation_model",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    spec_info=_info,
    chat_ops=_CHAT_OPS,
    mermaid=_mermaid,
    # Its tornado and global sensitivity (``eq-tornado``, ``eq-gsa``) come from the shared analyses, which
    # read this. Its Monte Carlo samples the ranges independently, so it takes no correlations.
    problem=ProblemSource(_problem, "latris range set", short="eq", noun="Equation model"),
    range_slot=_range_slot,
    cli=("latris.cli.eq_cmd", "eq"),
    routes="latris.server.routes.equation_model",
))
