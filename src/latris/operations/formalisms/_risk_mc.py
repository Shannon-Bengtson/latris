"""Monte Carlo uncertainty, shared by the fault-tree, bow-tie and event-tree plugins (``operations/risk_uncertainty``).

One result kind per type, the same report section, claims and build-spec handling; each plugin adds
:func:`result_kind` to its results and calls the spec helpers from its own check, apply and export.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from latris.operations import ranges as rg
from latris.operations.formalisms import ChatTool, ResultKind, default_origin, spec_checked, spec_checks
from latris.operations.monte_carlo import driver_table, threshold_claims, threshold_table
from latris.operations.uncertainty_problem import Problem


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.risk_uncertainty import describe

    def g(x):
        return "—" if x is None else f"{x:.3g}"

    out = [md.esc(describe(p)) + ".", ""]
    rows = [[o["output"], g(o["point"]), g(o["mean"]), g(o["p5"]), g(o["p50"]), g(o["p95"])]
            for o in p["outputs"][:md.MAX_ROWS]]
    out += md.table(["Result", "Point estimate", "Mean", "5th pct", "Median", "95th pct"], rows)
    out += threshold_table(p.get("thresholds") or [])
    out += driver_table(p["drivers"], f"What drives the spread in {p['primary']}: each uncertain input's range and "
                        "its rank correlation with the result.", g=g)
    if p["fixed"]:
        out += ["Held at their point value (no range given): " + md.esc(", ".join(p["fixed"][:md.MAX_ROWS * 2])) + ".",
                ""]
    out += [f"{p['runs']} runs, {'Latin hypercube' if p['sampling'] == 'lhs' else 'random'} sampling, seed "
            f"{p['seed']}. Inputs are sampled independently, each once per run.", ""]
    return out


def _claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.risk_uncertainty import describe

    out["sensitivity"].append(describe(p) + ".")
    threshold_claims(p.get("thresholds") or [], out)
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    if main["mean_over_point"] and main["mean_over_point"] > 1.2:
        out["confidence_assessment"].append(
            f"Taking the uncertainty into account, the expected {p['primary']} is {main['mean_over_point']:.2g} "
            f"times the point estimate ({main['mean']:.3g} against {main['point']:.3g})."
        )
    weak = [d["input"] for d in p["drivers"][:3] if d["weak"] and d["spearman"] and abs(d["spearman"]) >= 0.3]
    if weak:
        out["open_questions"].append(
            f"The ranges driving most of the uncertainty in {p['primary']} haven't been checked: {', '.join(weak)}."
        )
    if p["fixed"]:
        out["assumptions_limitations"].append(
            f"The Monte Carlo treats {len(p['fixed'])} input(s) as exact (no range given), so the spread it shows "
            "is a lower bound on the real uncertainty."
        )


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──
# Names in words, never P(… | …); each number through operations/reader.py. The three risk types share
# these, and their own result kinds use the wording helpers.

_CHANCE = re.compile(r"^P\((?P<what>.+?)=(?P<state>[^=|]+?)(?: (?:\||given) (?P<given>.+?))?\)(?P<note>.*)$")


def and_words(parts: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    if not parts:
        return ""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def answers_words(text: str) -> str:
    """A path through an event tree as the tree writes it ("Gas detected=no, Ignition=yes"), in words:
    "Gas detected is no and Ignition is yes"; "(start)" is the start of the tree, before any question."""
    if text.strip() in ("", "(start)"):
        return ""
    parts = []
    for part in text.split(", "):
        name, _, answer = part.partition("=")
        parts.append(f"{name.strip()} is {answer.strip()}" if answer else part.strip())
    return and_words(parts)


def input_words(name: str) -> str:
    """An uncertain input's name, in words. The risk types name their inputs ``P(Ignition=yes | Gas
    detected=no)`` (an event-tree branch), ``Pressure relief valve (PFD)`` (a barrier's probability of
    failing on demand) and ``Loss of containment (frequency)``; anything else is a basic event's name, its
    probability."""
    m = _CHANCE.match(name)
    if m:
        given = answers_words(m["given"] or "")
        return (f"the chance that {m['what'].strip()} is {m['state'].strip()}"
                + (f" when {given}" if given else "") + m["note"])
    if name.endswith(" (PFD)"):
        return f"the chance that {name[:-6]} fails when it is needed"
    if name.endswith(" (frequency)"):
        return f"how often {name[:-12]} happens"
    return f'the chance of "{name}"'


def outcome_name(output: str) -> str:
    """A result's name without the unit the Monte Carlo adds to a frequency ("Jet fire (per year)")."""
    return output[:-11] if output.endswith(" (per year)") else output


def _reader_line(p: dict[str, Any]) -> str:
    from latris.operations import reader

    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    central = main["point"] if main["p5"] <= main["point"] <= main["p95"] else main["p50"]
    name = outcome_name(p["primary"])
    group = "years" if p["quantity"] == "frequency" else "cases"
    if p["quantity"] == "frequency" and main["p95"] >= 1:
        return f"How many times {name} happens a year: {reader.spread(central, main['p5'], main['p95'], level=0.9)}."
    n = reader.out_of(central) if 0 < central < 1 else 100
    return (f"How many times {name} happens in {n:,} {group}: "
            f"{reader.spread(central * n, main['p5'] * n, main['p95'] * n, level=0.9)}.")

_OPS = {"<": "below", "<=": "at or below", ">": "above", ">=": "at or above"}


def _reader_threshold(row: dict[str, Any]) -> str:
    from latris.operations import reader

    units = row.get("units") or None
    return (f"{outcome_name(row['output'])} stays {_OPS.get(row['op'], row['op'])} "
            f"{reader.given(row['value'], units)} in {reader.count(row['share'], 'runs')}.")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    line = _reader_line(p)
    out["sensitivity"].append(line)
    out["confidence_assessment"].append(line)
    for row in p.get("thresholds") or []:
        said = _reader_threshold(row)
        out["answer_to_question"].append(said)
        out["confidence_assessment"].append(said)
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    name = outcome_name(p["primary"])
    if main["mean_over_point"] and main["mean_over_point"] > 1.2:
        out["confidence_assessment"].append(
            f"Allowing for the uncertainty, {name} is to be expected {reader.rounded(main['mean_over_point'])} "
            "times as often as the single best estimate says, on average: the rare bad cases pull it up.")
    top = next((d for d in p["drivers"] if d["spearman"] is not None and abs(d["spearman"]) >= 0.3), None)
    if top:
        out["sensitivity"].append(f"The spread comes mostly from {input_words(top['input'])}.")
    weak = [d["input"] for d in p["drivers"][:3] if d["weak"] and d["spearman"] and abs(d["spearman"]) >= 0.3]
    if weak:
        named = and_words([input_words(w) for w in weak])
        out["open_questions"].append(
            (f"How well is {named} known? Nobody has checked its range" if len(weak) == 1 else
             f"How well are these known: {named}? Nobody has checked their ranges")
            + f", and {'it drives' if len(weak) == 1 else 'they drive'} most of the uncertainty in {name}.")
    if p["fixed"]:
        out["assumptions_limitations"].append(
            f"Some values are taken as exact, with no range given ({and_words([input_words(f) for f in p['fixed']])}), "
            "so the real uncertainty is wider than shown.")


def _charts(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("mc-strip", {})] if p.get("outputs") else []


def result_kind(model_type: str, *, kind: str, analysis: str, title: str, tool: ChatTool) -> ResultKind:
    """The type's Monte Carlo result. ``kind`` and ``analysis`` are what its runs and specs are recorded
    under, so each type names its own."""

    def run(a, root: Path) -> str:
        from latris.operations import risk_uncertainty as ru

        payload = ru.monte_carlo(model_type, runs=a.runs or 2000, seed=a.seed if a.seed is not None else 1234,
                                 sampling=a.sampling or "lhs", output=a.target,
                                 thresholds=a.thresholds or None, root=root)
        return ru.record(payload, root=root)[1]

    def definition(p: dict[str, Any]):
        from latris.operations.threshold_results import asked_texts
        from latris.schema.build_spec import make_analysis

        return make_analysis(kind=analysis, runs=p["runs"], seed=p["seed"],  # type: ignore[arg-type]
                            sampling=p["sampling"], target=p["primary"],
                            thresholds=asked_texts(p))

    return ResultKind(step="analyse.uncertainty", tool=tool, kind=kind, title=title, render=_render,
                      analysis=analysis, run=run, definition=definition, claims=_claims,
                      reader_summary=_reader_line, reader_claims=_reader_claims, charts=_charts,
                      chart_kinds=("mc-strip",))


# ── build spec ───────────────────────────────────────────────────────


def spec_check(where: str, entries, known) -> list[str]:
    names = [n for u in entries for n in (u.node, *u.given)]
    return [f"{where} uncertainty: no factor named {n!r}" for n in names if not known(n)]


def spec_apply(model_type: str, entries, verified_by: str, root: Path) -> int:

    for u in entries:
        rg.set_range(model_type, u.node, u.distribution, dict(u.params), given=list(u.given.items()) or None,
                           rationale=u.rationale, source_id=u.source, origin=u.origin or default_origin(verified_by),
                           checked=spec_checked(u, verified_by), root=root)
    return len(entries)


def spec_export(model_type: str, paths, labels: dict[str, str]) -> list:
    from latris.schema.build_spec import SpecRiskUncertainty

    out = []
    for e in rg.by_key(model_type, paths).values():
        if e.target_id not in labels:
            continue
        parts = (e.parameter_cell_id or "").split(":", 2)
        given = dict(x.split("=", 1) for x in parts[2].split(",")) if len(parts) == 3 and parts[2] else {}
        if any(h not in labels for h in given):
            continue
        out.append(SpecRiskUncertainty(node=labels[e.target_id], distribution=e.distribution,  # type: ignore[arg-type]
                                       params=dict(e.params), given={labels[h]: a for h, a in given.items()},
                                       rationale=e.rationale, source=e.source_id, origin=e.origin,
                                       **spec_checks(e)))
    return sorted(out, key=lambda u: (u.node, sorted(u.given.items())))


# ── the uncertainty problem the three share (operations/uncertainty_problem.py) ──


def problem(model_type: str, ranges_how: str, *, short: str, noun: str, model, target,  # noqa: ANN001
            hint: tuple[str, str]):  # noqa: ANN201
    """The risk type's uncertainty problem: its probabilities and frequencies with a range, its top result.
    ``model`` and ``target`` are the type's own (``risk_uncertainty.RiskSource``)."""
    from latris.operations import risk_uncertainty as ru

    def build(paths, _opts) -> Problem:  # noqa: ANN001
        m = model(paths)
        ranges = {k: v for k, v in rg.by_key(model_type, paths).items() if k in m.inputs}
        keys = sorted(ranges, key=lambda k: m.labels[k])

        def evaluate(x: dict[str, float]) -> dict[str, float]:
            vals = {k: min(max(v, 0.0), 1.0) if ru._is_probability(k) else max(v, 0.0) for k, v in x.items()}
            return m.evaluate({**m.inputs, **vals})

        fixed = sorted(m.labels[k] for k in m.inputs if k not in ranges)
        return Problem(keys, {k: m.labels[k] for k in keys}, ranges, {k: m.inputs[k] for k in keys}, evaluate,
                       m.primary, fixed, units=m.quantity)

    return ru.RiskSource(build, ranges_how, short=short, noun=noun, model=model, target=target, hint=hint)


def range_slot(model_type: str):  # noqa: ANN201
    """The risk type's ranged values: a probability or a frequency (``operations/ranges.py``)."""
    from latris.operations.ranges import InputSlot

    def resolve(paths, target: str, o) -> InputSlot:  # noqa: ANN001
        from latris.operations import risk_uncertainty as ru

        t = ru.target(model_type, target, o.given, paths)
        q = t["quantity"]
        return InputSlot(t["id"], t["label"], t["cell"], t["value"], noun=q,
                         bound=lambda d, p: ru._bounded(d, p, q))

    return resolve
