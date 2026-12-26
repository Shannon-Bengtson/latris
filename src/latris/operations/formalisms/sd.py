"""System dynamics as a formalism plugin: its result kinds (simulation, options compared, Monte Carlo,
sensitivity, loop dominance), how the report shows them and how a link replays them, its readiness
validators, its build-spec block, and its outcome (kept with the SD settings, since SD roles are one
per factor).

SD's interpretation claims about the live model are composed by the generic section extractors in
``operations/interpret.py`` from the fields declared below, as for every type.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import ranges as rg
from latris.operations.checks.problem import Problem as CheckProblem
from latris.operations.formalisms import (
    ChatOp,
    ChatTool,
    Formalism,
    ResultKind,
    Verification,
    default_origin,
    keep_check,
    register,
    spec_check_of,
)
from latris.operations.uncertainty_problem import Problem, ProblemSource
from latris.schema.common import PROVENANCE_FIELDS, ProvenanceOrigin

_MAX_ROWS = 8  # rows a result table shows before folding the rest (as exporters.results)


# Where an SD range sits: a constant's value, or a stock's initial value.
SD_CELLS = {"constant": "sd:constant", "stock": "sd:initial_value"}

def _f(x: Any) -> str:
    from latris.exporters.results import _f as f

    return f(x)


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    from latris.exporters.results import _table as t

    return t(headers, rows)


def _grounding(origin: str | None, checked: object) -> str:
    from latris.exporters.results import _grounding as g

    return g(origin, checked)


# ── how the report shows each result ─────────────────────────────────

def _simulation(p: dict[str, Any]) -> list[str]:
    labels, units, roles = p["labels"], p["units"], p["roles"]
    t = p["times"]
    out = [f"Simulated {t[0]:g}–{t[-1]:g} {p['time_units']} ({p['method']})." if t else "No output.", ""]
    scenarios = p["scenarios"]
    for sc in scenarios[1:]:
        changes = "; ".join(f"{o['label']} {o['baseline']} → {o['value']:g} {o['units']}" for o in sc["overrides"])
        rationale = sc.get("rationale") or sc.get("reason")  # `reason` in a result recorded before #385
        why = f" _{rationale}_" if rationale else ""
        desc = f" — {sc['description']}" if sc.get("description") else ""
        out.append(
            f"- **{sc['name']}**{desc}: {changes}.{why} ({_grounding(sc.get('origin'), sc.get('checked'))})"
        )
    if len(scenarios) > 1:
        out.append("")
    order = {"stock": 0, "flow": 1, "auxiliary": 2}
    shown = sorted((v for v in labels if v in roles), key=lambda v: (order.get(roles[v], 9), labels[v]))[:_MAX_ROWS]
    base = scenarios[0]
    headers = ["Variable", "Start → end", "Peak (at)"] + [f"{sc['name']}: end (change)" for sc in scenarios[1:]]
    rows = []
    for v in shown:
        s = base["summary"].get(v)
        if not s:
            continue
        row = [
            f"{labels[v]} ({units[v]})",
            f"{_f(s['start'])} → {_f(s['end'])}",
            f"{_f(s['peak'])} (t={_f(s['peak_time'])})",
        ]
        for sc in scenarios[1:]:
            ss, ch = sc["summary"].get(v), sc.get("change_vs_baseline", {}).get(v)
            pct = f", {ch['end_pct']:+.3g}%" if ch and ch.get("end_pct") is not None else ""
            row.append(f"{_f(ss['end'])} ({ch['end']:+.4g}{pct})" if ss and ch else "—")
        rows.append(row)
    out += _table(headers, rows)
    for sc in scenarios:
        if not sc["success"]:
            out.append(f"_The {sc['name']} run failed: {sc['message']}_")
        for w in sc.get("warnings", []):
            out.append(f"_{sc['name']}: {w}_")
    return out

def _monte_carlo(p: dict[str, Any]) -> list[str]:
    on = f" on scenario **{p['scenario']}**" if p.get("scenario") else ""
    sampler = "Latin hypercube" if p["sampling"] == "lhs" else "random"
    out = [
        f"{p['succeeded']} of {p['runs']} runs succeeded{on} ({sampler} sampling, seed {p['seed']}). "
        f"Values at {p['times'][-1]:g} {p['time_units']}:",
        "",
    ]
    rows = []
    for v in p["variables"]:
        e = p["end"][v]
        rows.append(
            [
                f"{p['labels'][v]} ({p['units'][v]})",
                _f(e["baseline"]),
                _f(e["p50"]),
                f"{_f(e['p25'])}–{_f(e['p75'])}",
                f"{_f(e['p2.5'])}–{_f(e['p97.5'])}",
            ]
        )
    out += _table(["Variable", "Baseline", "Median", "50% of runs", "95% of runs"], rows)
    if p.get("thresholds"):
        from latris.operations.threshold_results import recorded_note

        out += ["The share of the runs that meet each threshold (± its Monte Carlo standard error):", ""]
        out += _table(["Threshold", "At", "Runs that meet it", "Share"], [
            [f"{p['labels'][t['variable']]} {t['op']} {_f(t['value'])} {p['units'][t['variable']]}".rstrip()
             + recorded_note(t),
             f"{t['at']:g} {p['time_units']}", f"{t['met']} of {t['runs']}",
             f"**{t['share']:.0%}** ± {t['se'] * 100:.1f} points"] for t in p["thresholds"]])
    out.append("Uncertain values sampled:")
    out.append("")
    for prm in p["parameters"]:
        pretty = ", ".join(f"{k} {v:g}" for k, v in prm["params"].items())
        why = f" — {prm['reason']}" if prm.get("reason") else ""
        out.append(
            f"- {prm['label']} ~ {prm['distribution']}({pretty}) {prm['units']}{why} "
            f"({_grounding(prm.get('origin'), prm.get('checked'))})"
        )
    for prm in p.get("skipped_parameters", []):
        out.append(f"- {prm['label']}: {prm['reason']}")
    out.append("")
    for v in p["variables"]:
        drivers = [r for r in p["influence"][v] if r["rho"] is not None and abs(r["rho"]) >= 0.1][:3]
        if drivers:
            listed = ", ".join(f"{r['label']} (rank correlation {r['rho']:+.2f})" for r in drivers)
            out.append(f"What drives the spread in {p['labels'][v]}: {listed}.")
    out.append("")
    return out

def _options(p: dict[str, Any]) -> list[str]:
    u = p["units"]
    out = [
        f"{p['label']}, {p['metric_label']} ({u}). Every option ran on the same {p['succeeded']} sampled draws "
        f"of the uncertain values ({', '.join(p['uncertain'])}; {p['sampling']}, seed {p['seed']}), so each "
        "difference from its reference is measured draw by draw (positive: higher than the reference). "
        "The baseline is the model with no scenario changes. 'Central values' is the run with every value "
        "at its stated value; with skewed ranges the median draw can sit away from it.",
        "",
    ]
    rows = []
    for r in p["options"]:
        d = r.get("difference")
        rows.append([
            "Baseline (no scenario changes)" if r["name"] == "baseline" else r["name"],
            f"{r['p50']:.4g}", f"{r['p2.5']:.4g}–{r['p97.5']:.4g}", f"{r['central']:.4g}",
            r.get("reference", "baseline") if d else "—",
            f"{d['p50']:+.4g} ({d['p2.5']:+.4g} to {d['p97.5']:+.4g})" if d else "—",
            f"{d['share_lower']:.0%} / {d['share_higher']:.0%}" if d else "—",
        ])
    out += _table(["Option", "Median", "95% of draws", "Central values", "Compared with",
                   "Difference (median, 95%)", "Draws lower / higher"], rows)
    out += _option_thresholds(p)
    for w in p.get("warnings", []):
        out += ["", f"> ⚠ {w}"]
    return out

def _option_thresholds(p: dict[str, Any]) -> list[str]:
    """Each option's share of the draws that meet each threshold, and how far it is from its reference's."""
    if not p.get("thresholds"):
        return []
    rows = []
    for r in p["options"]:
        for t in r.get("thresholds") or []:
            units = p.get("threshold_units", {}).get(t["variable"], "")
            diff = (f"{t['difference'] * 100:+.0f} points (± {t['difference_se'] * 100:.1f}) vs "
                    f"{r.get('reference', 'baseline')}" if "difference" in t else "—")
            rows.append(["Baseline (no scenario changes)" if r["name"] == "baseline" else r["name"],
                         f"{p['labels'][t['variable']]} {t['op']} {t['value']:g}{' ' + units if units else ''}",
                         f"{t['at']:g} {p['time_units']}", f"{t['met']} of {t['runs']}",
                         f"**{t['share']:.0%}** ± {t['se'] * 100:.1f} points", diff])
    return ["", "The share of the draws in which each option meets each threshold (± its Monte Carlo standard "
            "error), and the difference from its reference's share, measured on the same draws:", "",
            *_table(["Option", "Threshold", "At", "Draws that meet it", "Share", "Difference"], rows)]


def _sensitivity(p: dict[str, Any]) -> list[str]:
    on = f" on scenario **{p['scenario']}**" if p.get("scenario") else ""
    out = [
        f"How far each value moves {p['label']}'s {p['metric_label']}{on} (baseline {_f(p['baseline'])} "
        f"{p['units']}), swinging it across its uncertainty range where one is recorded, else ±{p['pct']:g}%.",
        "",
    ]
    rows = []
    for r in [r for r in p["parameters"] if r.get("swing")][:_MAX_ROWS]:
        rows.append(
            [
                r["label"],
                f"{_f(r['low'])}–{_f(r['high'])} {r['units']}",
                r["range_source"],
                f"{_f(r['result_low'])} → {_f(r['result_high'])}",
                _f(r["swing"]),
                _grounding(r.get("origin"), r.get("checked")),
            ]
        )
    out += _table(["Value", "Range tested", "Range from", f"{p['label']} range", "Swing", "Grounding"], rows)
    weak = [r for r in p["parameters"] if r.get("swing") and r.get("weak")][:3]
    top = next((r for r in p["parameters"] if r.get("swing")), None)
    if weak and top is not None and weak[0] is top:
        out.append(f"The result is most sensitive to {top['label']}, which has not been reviewed.")
        out.append("")
    return out

def _loops(p: dict[str, Any]) -> list[str]:
    from latris.operations.sd_loops import describe

    if not p["loops"]:
        return ["The model has no feedback loops.", ""]
    on = f" on scenario **{p['scenario']}**" if p.get("scenario") else ""
    lo, hi = p["window"]
    out = [
        f"Which feedback loop drives the behaviour{on}, {lo:g}–{hi:g} {p['time_units']} (Loops That Matter):",
        "",
        describe(p) + ".",
        "",
    ]
    rows = []
    for lp in p["loops"][:_MAX_ROWS]:
        kind = "reinforcing" if lp["polarity"] == "R" else "balancing"
        weak = "; ".join(f"{w['link']} ({w['why']})" for w in lp["weak_links"]) or "—"
        rows.append(
            [lp["id"], kind, " → ".join([*lp["members"], lp["members"][0]]), f"{lp['average_share'] * 100:.0f}%", weak]
        )
    out += _table(["Loop", "Type", "Path", "Average share", "Weak links"], rows)
    return out

def _sd_subtitle(kind: str, p: dict[str, Any]) -> str:
    """What an SD run was of: which scenarios it compared, or which one it ran on."""
    if kind == "sd-simulation":
        shown = [("unsaved what-if (" + "; ".join(f"{o['label']}={o['value']:g}" for o in sc.get("overrides", []))
                  + ")") if sc["name"] == "what-if" else sc["name"] for sc in p.get("scenarios", [])[1:]]
        return "baseline vs " + ", ".join(shown) if shown else "baseline"
    if kind == "sd-options":
        return f"{p['label']}, {p['metric_label']}"
    scenario = p.get("scenario")
    return f"scenario {scenario}" if scenario else "baseline"



def _sensitivity_title(p: dict[str, Any]) -> str:
    return f"Sensitivity of {p['label']}"


# ── how a build spec or link runs each, and describes a recorded one ─


def _settings(a: Any) -> dict[str, Any]:
    from latris.operations.analysis_replay import _settings as settings

    return settings(a.settings)


def _run_simulate(a: Any, root: Path) -> str:
    from latris.operations import sd as sd_ops

    payload, runs = sd_ops.simulate_scenarios(a.scenarios, a.set, **_settings(a), apply_to_all=a.apply_to_all or None,
                                              root=root)
    return sd_ops.record_comparison(payload, runs, root=root)[1]


def _run_monte_carlo(a: Any, root: Path) -> str:
    from latris.operations import sd as sd_ops

    payload = sd_ops.run_monte_carlo(
        runs=a.runs or 200, seed=a.seed if a.seed is not None else 1234, sampling=a.sampling or "lhs",
        variables=a.variables or None, scenario=a.scenario, settings=_settings(a), apply_to_all=a.apply_to_all or None,
        thresholds=a.thresholds or None, root=root,
    )
    return sd_ops.record_monte_carlo(payload, root=root)[1]


def _run_compare(a: Any, root: Path) -> str:
    from latris.operations import sd as sd_ops

    if not a.variable:
        raise ValueError("comparing options needs a variable")
    payload = sd_ops.run_compare(
        a.scenarios, a.variable, metric=a.metric or "final", runs=a.runs or 200,
        seed=a.seed if a.seed is not None else 1234, sampling=a.sampling or "lhs", settings=_settings(a),
        apply_to_all=a.apply_to_all or None, reference=a.reference, thresholds=a.thresholds or None, root=root,
    )
    return sd_ops.record_compare(payload, root=root)[1]


def _run_sensitivity(a: Any, root: Path) -> str:
    from latris.operations import sd as sd_ops

    if not a.variable:
        raise ValueError("a sensitivity analysis needs a variable")
    payload = sd_ops.run_sensitivity(
        a.variable, metric=a.metric or "final", pct=a.pct or 10.0, scenario=a.scenario, settings=_settings(a),
        apply_to_all=a.apply_to_all or None, root=root,
    )
    return sd_ops.record_sensitivity(payload, root=root)[1]


def _run_loops(a: Any, root: Path) -> str:
    from latris.operations import sd as sd_ops

    payload = sd_ops.run_loops(scenario=a.scenario, start=a.start, end=a.end, settings=_settings(a), root=root)
    return sd_ops.record_loops(payload, root=root)[1]


def _definition_args(h: dict[str, Any]) -> dict[str, Any]:
    from latris.operations.analysis_replay import _settings as settings

    return {"settings": settings(h)}


def _def_simulate(p: dict[str, Any], h: dict[str, Any]) -> Any:
    from latris.operations.analysis_replay import _what_if
    from latris.schema.build_spec import make_analysis

    saved = [n for n in h.get("scenarios", []) if n != "what-if"]
    return make_analysis(kind="simulate", **_definition_args(h), scenarios=saved, set=_what_if(p),
                         apply_to_all=p.get("world") or [])


def _def_monte_carlo(p: dict[str, Any], h: dict[str, Any]) -> Any:
    from latris.operations.threshold_results import asked_texts
    from latris.schema.build_spec import make_analysis

    labels = p.get("labels", {})
    return make_analysis(
        kind="monte_carlo", **_definition_args(h), runs=p["runs"], seed=p["seed"], sampling=p["sampling"],
        variables=[labels.get(v, v) for v in p["variables"]], scenario=p.get("scenario"),
        apply_to_all=p.get("world") or [], thresholds=asked_texts(p),
    )


def _def_compare(p: dict[str, Any], h: dict[str, Any]) -> Any:
    from latris.schema.build_spec import make_analysis

    metric = p["metric"] if p.get("at") is None else f"at:{p['at']:g}"
    return make_analysis(
        kind="compare", **_definition_args(h), scenarios=p["scenarios"], variable=p["label"], metric=metric,
        runs=p["runs"], seed=p["seed"], sampling=p["sampling"], apply_to_all=p.get("world") or [],
        reference=p.get("reference"), thresholds=p.get("thresholds") or [],
    )


def _def_sensitivity(p: dict[str, Any], h: dict[str, Any]) -> Any:
    from latris.schema.build_spec import make_analysis

    metric = p["metric"] if p.get("at") is None else f"at:{p['at']:g}"
    return make_analysis(
        kind="sensitivity", **_definition_args(h), variable=p["label"], metric=metric, pct=p["pct"],
        scenario=p.get("scenario"), apply_to_all=p.get("world") or [],
    )


def _def_loops(p: dict[str, Any], h: dict[str, Any]) -> Any:
    from latris.schema.build_spec import make_analysis

    lo, hi = p["window"]
    full = p["times"] and lo == p["times"][0] and hi == p["times"][-1]
    return make_analysis(kind="loops", **_definition_args(h), scenario=p.get("scenario"),
                         start=None if full else lo, end=None if full else hi)


# ── charts and the interpretation's claims from results ───────────────


def _charts_simulation(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    roles = p["roles"]
    stocks = [v for v in p["labels"] if roles.get(v) == "stock"][:4]
    return [("series", {"vars": [v]}) for v in stocks]


def _charts_monte_carlo(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("bands", {"vars": [v]}) for v in p["variables"][:4]]


def _charts_options(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("options-diff", {})] if len(p.get("options") or []) > 1 else []


def _charts_loops(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("loops", {})] if p["loops"] else []


def _claims(name: str):  # noqa: ANN202 — (payload, claims by section) → None
    def add(p: dict[str, Any], out: dict[str, list[str]]) -> None:
        from latris.operations import result_claims

        getattr(result_claims, name)(p, out)

    return add


def _reader(name: str):  # noqa: ANN202 — the reader's form of an SD result, from ``result_claims``
    def call(*args: Any) -> Any:
        from latris.operations import result_claims

        return getattr(result_claims, name)(*args)

    return call


# ── build spec, share link and outcome ───────────────────────────────


def _check(block: Any, known: Any, outcome: str | None) -> list[str]:
    names = ([("sd role", r.node) for r in block.roles] + [("sd stock", s.node) for s in block.stocks]
             + [("sd constant", c.node) for c in block.constants] + [("sd equation", e.node) for e in block.equations]
             + [("sd table", t.node) for t in block.tables] + [("sd uncertainty", u.node) for u in block.uncertainty])
    return [f"{where}: no factor named {n!r}" for where, n in names if not known(n)]


def _info(block: Any, root: Path) -> list[str]:
    """Which factor each equation's names resolve to, so a misspelt name shows at once, and a warning
    for units that parse but are very likely a slip (``_units.caution``)."""
    from latris.operations import sd as sd_ops
    from latris.operations.units import cautions

    units = [x.units for group in (block.stocks, block.constants, block.equations) for x in group]
    units += [u for t in getattr(block, "tables", []) for u in (getattr(t, "x_units", ""), getattr(t, "y_units", ""))]
    reads = [f"{e.node} reads: " + (", ".join(f"{k} = {v}" for k, v in reads.items()) or "nothing")
             for e in block.equations for reads in [sd_ops.equation_reads(e.expression, root=root)]]
    return reads + cautions(units)


def _apply(block: Any, verified_by: str, root: Path) -> int:
    return _apply_values(block, default_origin(verified_by), root)


def _apply_values(sd, default_origin: ProvenanceOrigin, root: Path) -> int:
    """Roles first (equations need them), then values, equations, tables, uncertainty, scenarios."""
    from latris.operations import sd as sd_ops
    from latris.operations import sd_scenarios

    n = 0
    for r in sd.roles:
        sd_ops.set_role(r.node, r.role, root=root)
        n += 1
    if sd.settings:
        sd_ops.set_settings(**{("method" if k == "integration_method" else k): v
                               for k, v in sd.settings.items()}, root=root)
        n += 1
    for s in sd.stocks:
        sd_ops.set_initial_value(s.node, s.value, s.units, non_negative=s.non_negative,
                                 origin=s.origin or default_origin, source_id=s.source, root=root)
        n += 1
    for c in sd.constants:
        sd_ops.set_constant(c.node, c.value, c.units, origin=c.origin or default_origin, source_id=c.source,
                            root=root)
        n += 1
    for e in sd.equations:
        sd_ops.set_equation(e.node, e.expression, e.units, origin=e.origin or default_origin, source_id=e.source,
                            root=root)
        n += 1
    for t in sd.tables:
        sd_ops.set_table(t.node, [tuple(p) for p in t.points], t.x_units, t.y_units, extrapolate=t.extrapolate,
                         origin=t.origin or default_origin, source_id=t.source, root=root)
        n += 1
    for u in sd.uncertainty:
        rg.set_range("sd", u.node, u.distribution, u.params, rationale=u.rationale, source_id=u.source,
                                    origin=u.origin or default_origin, root=root)  # type: ignore[arg-type]
        n += 1
    from latris.operations.build import _parents_first

    for sc in _parents_first(sd.scenarios):
        made, _ = sd_scenarios.set_scenario(
            sc.name, sc.set, description=sc.description, extends=sc.extends, rationale=sc.rationale,
            origin=sc.origin or default_origin, source_id=sc.source, root=root)  # type: ignore[arg-type]
        keep_check(sc, made.id, root)
        n += 1
    return n


def _export(paths, labels: dict[str, str]):  # noqa: ANN001, ANN202
    """System Dynamics parameters as spec entries (origins kept; reviews are not carried)."""
    from latris.operations import sd as sd_ops
    from latris.operations import sd_scenarios
    from latris.schema.build_spec import (
        SpecScenario,
        SpecSD,
        SpecSDEquation,
        SpecSDRole,
        SpecSDStock,
        SpecSDTable,
        SpecSDValue,
        SpecUncertainty,
    )

    def named(target_id: str) -> bool:
        return target_id in labels

    roles = [SpecSDRole(node=labels[r.target_id], role=r.value)
             for r in sd_ops.get_roles(root=paths.root).entries if named(r.target_id)]
    if not roles:
        return None
    stocks = [SpecSDStock(node=labels[e.target_id], value=e.initial_value, units=e.units,
                          non_negative=e.non_negative, origin=e.origin, source=e.source_id)
              for e in sd_ops.get_stocks(root=paths.root).entries if named(e.target_id)]
    constants = [SpecSDValue(node=labels[e.target_id], value=e.value, units=e.units, origin=e.origin,
                             source=e.source_id)
                 for e in sd_ops.get_constants(root=paths.root).entries if named(e.target_id)]
    equations = [SpecSDEquation(node=labels[e.target_id], expression=e.expression, units=e.units,
                                origin=e.origin, source=e.source_id)
                 for e in sd_ops.get_equations(root=paths.root).entries if named(e.target_id)]
    tables = [SpecSDTable(node=labels[e.target_id], points=[(p.x, p.y) for p in e.points], x_units=e.x_units,
                          y_units=e.y_units, extrapolate=e.extrapolate, origin=e.origin, source=e.source_id)
              for e in sd_ops.get_tables(root=paths.root).entries if named(e.target_id)]
    ranges = [SpecUncertainty(node=labels[e.target_id], distribution=e.distribution, params=e.params,
                              rationale=e.rationale, origin=e.origin, source=e.source_id)
              for e in rg.by_target("sd", paths).values() if named(e.target_id)]
    scenarios = [
        SpecScenario(
            name=s.name, extends=s.extends, description=s.description, rationale=s.rationale, origin=s.origin,
            source=s.source_id, checked=spec_check_of(s),
            set=[f"{labels[o.target_id]}={o.value!r} {o.units}" for o in s.overrides if named(o.target_id)],
        )
        for s in sd_scenarios.load(paths).scenarios
        if any(named(o.target_id) for o in s.overrides)
    ]
    stored = sd_ops.get_settings(root=paths.root).model_dump(exclude_none=True,
                                                             exclude={"outcome", *PROVENANCE_FIELDS})
    return SpecSD(settings=stored, roles=roles, stocks=stocks, constants=constants, equations=equations, tables=tables,
                  uncertainty=ranges, scenarios=scenarios)


def _outcome_ids(paths: Any) -> set[str]:
    from latris.operations import sd as sd_ops

    outcome = sd_ops.get_settings(root=paths.root).outcome
    return {outcome} if outcome else set()


def _set_outcome(target: str, root: Path) -> Any:
    from latris.operations import sd as sd_ops

    return sd_ops.set_outcome(target, root=root)


def _parameterised_nodes(paths: Any) -> set[str]:
    """Factors with an SD role, and both ends of every flow."""
    from latris.operations import sd as sd_ops
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    nodes = {e.target_id for e in sd_ops._load_roles(paths).entries}
    for e in load_model(Substrate, paths.conceptual_yaml).edges:
        if e.kind == "flow":
            nodes |= {e.from_id, e.to_id}
    return nodes


# A factor's SD role → the values it holds (``ModelTypeSpec.values``); a table is held besides, by any
# factor that has one.
_HELD_BY_ROLE = {"stock": ("initial_value",), "constant": ("constant",), "flow": ("equations",),
                 "auxiliary": ("equations",)}


def _held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which SD values a factor holds: a stock its initial value, a constant its value, a flow or an
    auxiliary its equation, and any factor with a lookup table that table."""
    from latris.operations import sd as sd_ops
    from latris.operations import sd_inference

    role = sd_inference.role_map(sd_ops._load_roles(paths)).get(factor_id)
    held = set(_HELD_BY_ROLE.get(role or "", ()))
    if any(t.target_id == factor_id for t in sd_ops.get_tables(root=paths.root).entries):
        held.add("table")
    return frozenset(held)


def _problems(root: Path) -> list[CheckProblem]:
    from latris.operations import sd as sd_ops

    return sd_ops.structure_gaps(root=root)


def _advisories(root: Path) -> list[CheckProblem]:
    from latris.operations import sd as sd_ops

    return sd_ops.advisories(root, _polarity(root))


def _sign_conflicts(root: Path) -> list[Any]:
    from latris.operations import sd as sd_ops

    return sd_ops.sign_conflicts(_polarity(root), root=root)


def _polarity(root: Path) -> dict[str, str]:
    """Each link's '+' / '-', wherever the type whose links carry a polarity keeps it."""
    from latris.operations.formalisms import link_values
    from latris.repo.project import require_project

    return {e.target_id: e.value for e in link_values(require_project(root), "polarity").entries
            if e.attribute == "polarity"}


# Validator name → the problem kinds it reports. The sets are sd_inference's
# CLASSIFICATION_GAPS, FLOW_GAPS, … written out so importing this plugin stays cheap
# (sd_inference pulls in the unit machinery); the drift guard in
# tests/operations/test_sd_formalism.py keeps the two in step.
_VALIDATORS = {
    "sd_classification_complete": ("unclassified", "no_stocks"),
    "sd_flow_connects_stock": ("flow_not_connected", "flow_edge_invalid", "flow_ambiguous", "stock_causal_input"),
    "sd_no_algebraic_loops": ("algebraic_loop",),
    "sd_equations_complete": (
        "missing_equation", "equation_invalid", "unknown_reference", "reference_left_out", "self_reference",
        "name_collision", "missing_information_link", "unused_information_link",
    ),
    "sd_values_complete": ("missing_initial_value", "missing_constant_value"),
    "sd_tables_well_formed": ("missing_table", "unused_table"),
    "sd_dimensional_consistency": (
        "units_invalid", "flow_units_incompatible", "units_mismatch", "evaluation_error", "settings_invalid",
    ),
}


def _subtitle(kind: str):  # noqa: ANN202
    return lambda p: _sd_subtitle(kind, p)



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'sd-loops': ('loop_dominance',
        'Which feedback loop drives the behaviour, and when (Loops That Matter): every loop through the '
        'stocks and equations is scored over the run (or start to end); a loop holding half the total '
        'dominates. Flags dominant loops built on unsourced or contested links. Recorded with a chart.'),
    'sd-monte-carlo': ('monte_carlo_sd',
        'How sure is the simulation? Samples every constant and initial value with an uncertainty range '
        '(set_uncertainty), runs the model for each draw (Latin hypercube, seeded) and gives each '
        "variable's spread at the end (median, 50% and 95% of runs) and which values drive it. For a "
        "threshold question (the chance the stock stays below 30 by year 10), pass thresholds, each "
        "'Variable < value [units] [at T]' (or >): the share of the runs that meet it, with its Monte "
        'Carlo error. Recorded: the report shows the bands as a chart.'),
    'sd-options': ('compare_sd_options',
        'Which option is better, and how sure is that? Runs the baseline (the model with no scenario '
        'changes) and each saved scenario on the same sampled draws of every uncertain value '
        '(set_uncertainty), so each difference from its reference is paired: median, the range 95% of '
        'draws fall in, the central-value run, and the share of draws lower or higher. An option saved '
        'with extends=<another> is measured against it when both are compared; reference sets one arm for '
        "all. metric: final | peak | peak-time | min | mean | total | at:T. thresholds ('Water < 60 "
        "at 10') add each option's share of draws that meet each and its paired difference from its "
        "reference's. Read 'warnings' before writing a finding. Recorded with a chart."),
    'sd-sensitivity': ('sd_sensitivity',
        'Which values move a result? Swings every constant and initial value low and high (its '
        "uncertainty range's 5th-95th percentile, else ±pct%) and ranks them by how far variable's metric "
        'moves (final | peak | peak-time | min | mean | total | at:T); flags influential values nobody '
        'has reviewed. Recorded with a tornado chart.'),
    'sd-simulation': ('simulate_sd',
        "Run the system dynamics model (deterministic): each factor's trajectory and, for every scenario, "
        'its change against the baseline. scenarios: saved what-ifs (set_scenario) to compare with the '
        "baseline; set: unsaved changes like 'Emission Rate=80', run as one more scenario; apply_to_all: "
        "values that hold in every run, the baseline included (a 'world'). settings sets the clock "
        '(initial_time, final_time, dt, saveper, method, time_units); defaults come from set_sd_settings. '
        'Recorded: the report shows it with a chart.'),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", 'set_sd_settings', ('settings',),
        'The simulation clock: initial_time, final_time, dt, saveper, method (euler | rk2 | rk4 | '
        "adaptive), time_units (e.g. 'month')."),
    ChatOp("formalise.definitions", 'set_sd_role', ('roles',),
        'Classify a factor for the simulation: stock, flow, auxiliary, constant or source_sink. It '
        'joins the simulation; the rest stay in the model map, outside it. A flow fills or drains a stock '
        "through a link of kind 'flow' (flow → stock fills it, stock → flow drains it); any other link "
        'into a stock moves nothing.'),
    ChatOp("formalise.values", 'set_initial_value', ('stocks',),
        "A stock's initial value, with its units (pint, e.g. 'tonne'); non_negative keeps it at or "
        'above zero.'),
    ChatOp("formalise.values", 'set_constant', ('constants',),
        "A constant's value with its units."),
    ChatOp("formalise.values", 'set_equation', ('equations',),
        "A flow's or auxiliary's equation over the factors it reads (by label, spaces as underscores, "
        "e.g. 'water * drain_rate'), with its units; checked for units."),
    ChatOp("formalise.values", 'set_table', ('tables',),
        'A lookup table: (x, y) points with x and y units; extrapolate beyond the ends or hold the '
        'end values.'),
    ChatOp("formalise.ranges", 'set_uncertainty', ('uncertainty',),
        'An uncertainty range on a constant or initial value (triangular, uniform, normal, lognormal, '
        '…) with the reason; monte_carlo_sd, compare_sd_options and sd_sensitivity sample it.'),
    ChatOp("formalise.scenarios", 'set_scenario', ('scenarios',),
        "A saved what-if (an option): set lists 'Factor=value [units]'; extends builds on another "
        'scenario (a delayed or scaled-down version of an option extends it, and compare_sd_options '
        'then measures it against it).'),
)

# ── diagram ──────────────────────────────────────────────────────────

_SHAPES = {
    "stock": ('["', '"]'),  # a box
    "flow": ('{{"', '"}}'),  # a hexagon (a valve doesn't exist in Mermaid)
    "auxiliary": ('("', '")'),
    "constant": ('("', '")'),
    "source_sink": ('(("', '"))'),  # a cloud, as a circle
}


def _mermaid(paths, entities, edges) -> str:  # noqa: ANN001
    """Stocks as boxes, flows as hexagons, sources and sinks as circles; flows thick, links with polarity."""
    from latris.exporters.mermaid import mermaid_text, polarities
    from latris.operations import sd as sd_ops

    roles = {r.target_id: r.value for r in sd_ops.get_roles(root=paths.root).entries}
    if not roles:
        return ""
    polarity = polarities(paths)
    alias = {e.id: f"n{i}" for i, e in enumerate(entities)}
    lines = ["flowchart LR"]
    for e in entities:
        left, right = _SHAPES.get(roles.get(e.id, ""), ('["', '"]'))
        lines.append(f"    {alias[e.id]}{left}{mermaid_text(e.label)}{right}")
    for e in edges:
        if e.from_id not in alias or e.to_id not in alias:
            continue
        if e.kind == "flow":
            lines.append(f"    {alias[e.from_id]} ==> {alias[e.to_id]}")
        elif polarity.get(e.id):
            lines.append(f'    {alias[e.from_id]} -->|"{mermaid_text(polarity[e.id])}"| {alias[e.to_id]}')
        else:
            lines.append(f"    {alias[e.from_id]} --> {alias[e.to_id]}")
    return "\n".join(lines) + "\n"


# ── verification (the Test stage) ────────────────────────────────────

_STEP_TOLERANCE = 0.01  # halving the step may move a stock's final value by this share of its largest value


def _simulated(paths, **settings):  # noqa: ANN001, ANN003, ANN202
    from latris.operations import sd as sd_ops
    from latris.operations import sd_inference

    model = sd_ops.compile_project(root=paths.root, **settings)
    result = sd_inference.simulate(model)
    if not result.success:
        raise ValueError(f"the simulation failed: {result.message}")
    return model, result


def _compiles(paths):  # noqa: ANN001, ANN202
    from latris.operations import sd as sd_ops

    try:
        return sd_ops.compile_project(root=paths.root)
    except ValueError:
        return None


def _has_non_negative(paths) -> bool:  # noqa: ANN001
    model = _compiles(paths)
    return model is not None and bool(model.non_negative)


def _verify_non_negative(paths) -> tuple[str, str]:  # noqa: ANN001
    model, result = _simulated(paths)
    watched = sorted((s for s in model.non_negative if s in result.series), key=lambda i: model.labels[i].casefold())
    if not watched:
        raise ValueError("no stock is declared non-negative any more")
    below = [(model.labels[s], min(result.series[s]), model.unit_text.get(s) or "") for s in watched
             if result.series[s] and min(result.series[s]) < -1e-9]
    if below:
        return "failed", "; ".join(f"{label} went down to {low:.6g} {units}".rstrip() for label, low, units in
                                   below) + ", although declared non-negative."
    n = len(watched)
    return "passed", (f"The {n} stock{'s' if n != 1 else ''} declared non-negative stayed so over the run: "
                      + ", ".join(model.labels[s] for s in watched) + ".")


def _fixed_step(paths) -> bool:  # noqa: ANN001
    model = _compiles(paths)
    return model is not None and model.settings.integration_method != "adaptive" and bool(model.stocks)


def _verify_step_size(paths) -> tuple[str, str]:  # noqa: ANN001
    model, full = _simulated(paths)
    st = model.settings
    if st.integration_method == "adaptive":
        raise ValueError("the adaptive method chooses its own step")
    _, half = _simulated(paths, dt=st.dt / 2, saveper=st.saveper or st.dt)
    worst = (0.0, "", 0.0, 0.0)
    for s in model.stocks:
        if s not in full.series:
            continue  # the structure behind a SMOOTH or DELAY: computed, not a stock of the modeller's
        a, b = full.series[s][-1], half.series[s][-1]
        scale = max((abs(x) for x in full.series[s]), default=0.0) or 1.0
        worst = max(worst, (abs(a - b) / scale, model.labels[s], a, b))
    moved, label, a, b = worst
    step = f"Halving the time step ({st.dt:g} to {st.dt / 2:g} {st.time_units})"
    if moved > _STEP_TOLERANCE:
        return "failed", (f"{step} moved the final value of {label} from {a:.6g} to {b:.6g}, {moved:.1%} of its "
                          "largest value: the step is too long for this model.")
    return "passed", f"{step} moved no stock's final value by more than {max(moved, 0):.2%} of its largest value."


# ── its uncertainty problem (operations/uncertainty_problem.py) ──


def _problem(paths, opts: dict[str, Any]) -> Problem:
    from latris.operations import sd
    from latris.operations.sd_inference import simulate
    from latris.operations.sd_montecarlo import _with_draw, baseline_value, resolve_variables
    from latris.operations.sd_sensitivity import measure, metric_label, parse_metric

    model = sd.compile_project(root=paths.root)
    variable = opts.get("variable")
    (vid,) = resolve_variables(model, [variable] if variable else None)[:1]
    kind, at = parse_metric(opts.get("metric") or "final")
    specs = {k: v for k, v in rg.by_target("sd", paths).items()
             if (k in model.constants or k in model.stock_units) and k not in model.hidden}
    keys = sorted(specs, key=lambda k: model.labels.get(k, k))
    reference = simulate(model)
    if not reference.success:
        raise ValueError(f"the baseline run failed: {reference.message}")
    name = f"{model.labels[vid]} ({metric_label(kind, at, reference.time_units)})"

    def evaluate(x: dict[str, float]) -> dict[str, float]:
        res = simulate(_with_draw(model, x))
        if not res.success:
            raise ValueError(f"a run failed: {res.message}")
        return {name: measure(res.times, res.series[vid], kind, at)}

    fixed = sorted(model.labels.get(k, k) for k in model.constants if k not in specs and k not in model.hidden)
    return Problem(keys, {k: model.labels.get(k, k) for k in keys}, specs,
                   {k: baseline_value(model, k) for k in keys}, evaluate, name, fixed,
                   units=model.unit_text.get(vid, ""))


def _range_slot(paths, target: str, _options) -> Any:  # noqa: ANN001
    """A constant's value or a stock's initial value, in its units (``operations/ranges.py``)."""
    from latris.operations import sd as sd_ops
    from latris.operations.ranges import InputSlot

    _, tid, label = sd_ops._resolve(paths, target)
    role = sd_ops._require_role(paths, tid, label, ("constant", "stock"), "an uncertainty range")
    store = sd_ops.get_constants(root=paths.root) if role == "constant" else sd_ops.get_stocks(root=paths.root)
    current = next((e for e in store.entries if e.target_id == tid), None)
    if current is None:
        raise ValueError(f"{label} has no value yet; set it before describing its uncertainty")
    value = current.value if role == "constant" else current.initial_value  # type: ignore[union-attr]
    return InputSlot(tid, label, SD_CELLS[role], value, units=current.units)


def _analysis_links(edges: list[Any], paths: Any) -> tuple[list[Any], dict[str, str]]:
    """The links the graph analyses walk in a stock-and-flow model: its information links and its flows,
    each outflow read also as draining its stock, signed as the loops read them (``operations/feedback.py``)."""
    from latris.operations.feedback import feedback_edges, link_polarity

    return feedback_edges(edges, paths), link_polarity(edges, paths)


register(Formalism(
    model_type="sd",
    # The loops of the stocks, flows and information links, and propagate, drivers and paths read the same
    # links (latris#512). The independence analyses read an acyclic graph of random variables: none here.
    graph_analyses=("loops", "propagate", "drivers", "paths"),
    analysis_links=_analysis_links,
    propagate_note=("In a stock-and-flow model a flow changes a stock's rate of change, not its level at once: "
                    "an effect on a stock says which way it starts to move."),
    # SD roles are one per factor (stock, flow, ...), so the outcome is kept with the SD settings.
    outcome_role="outcome",
    outcome_refusal="System dynamics keeps its outcome with its settings: `latris view role sd <factor> outcome`.",
    outcome_ids=_outcome_ids,
    set_outcome=_set_outcome,
    structure_problems=_problems,
    validators=_VALIDATORS,
    advisories=_advisories,
    sign_conflicts=_sign_conflicts,
    verification={
        "units": Verification(kinds=("units_invalid", "flow_units_incompatible", "units_mismatch"),
                              passed="Every equation and every flow into a stock is dimensionally consistent."),
        "conservation": Verification(run=_verify_non_negative, applies=_has_non_negative),
        "step-size": Verification(run=_verify_step_size, applies=_fixed_step),
    },
    results=(
        ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS['sd-simulation']),
                   kind="sd-simulation", title="Simulation", render=_simulation, analysis="simulate",
                   superseded_by_wider=True,
                   run=_run_simulate, definition=_def_simulate, definition_reads_run=True,
                   claims=_claims("_simulation"),
                   reader_summary=_reader("_reader_simulation_line"), reader_claims=_reader("_reader_simulation"),
                   charts=_charts_simulation, chart_kinds=("series",),
                   subtitle=_subtitle("sd-simulation")),
        ResultKind(step="analyse.options", tool=ChatTool(*_TOOLS['sd-options']),
                   kind="sd-options", title="Options compared under uncertainty", render=_options,
                   analysis="compare", run=_run_compare, definition=_def_compare, definition_reads_run=True,
                   claims=_claims("_options"),
                   reader_summary=_reader("_reader_options_line"), reader_claims=_reader("_reader_options"),
                   charts=_charts_options, chart_kinds=("options-diff",),
                   subtitle=_subtitle("sd-options")),
        ResultKind(step="analyse.uncertainty", tool=ChatTool(*_TOOLS['sd-monte-carlo']),
                   kind="sd-monte-carlo", title="Uncertainty (Monte Carlo)", render=_monte_carlo,
                   analysis="monte_carlo", run=_run_monte_carlo, definition=_def_monte_carlo,
                   definition_reads_run=True, claims=_claims("_monte_carlo"),
                   reader_summary=_reader("_reader_monte_carlo_line"), reader_claims=_reader("_reader_monte_carlo"),
                   charts=_charts_monte_carlo,
                   chart_kinds=("bands",), subtitle=_subtitle("sd-monte-carlo")),
        ResultKind(step="analyse.sensitivity", tool=ChatTool(*_TOOLS['sd-sensitivity']),
                   kind="sd-sensitivity", title="Sensitivity", render=_sensitivity, analysis="sensitivity",
                   run=_run_sensitivity, definition=_def_sensitivity, definition_reads_run=True,
                   claims=_claims("_sensitivity"),
                   reader_summary=_reader("_reader_sensitivity_line"), reader_claims=_reader("_reader_sensitivity"),
                   charts=lambda p: [("tornado", {})], chart_kinds=("tornado",),
                   subtitle=_subtitle("sd-sensitivity"), title_for=_sensitivity_title, methods=("tornado",)),
        ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS['sd-loops']),
                   kind="sd-loops", title="Feedback loop dominance", render=_loops, analysis="loops",
                   run=_run_loops, definition=_def_loops, definition_reads_run=True, claims=_claims("_loops"),
                   reader_summary=_reader("_reader_loops_line"), reader_claims=_reader("_reader_loops"),
                   charts=_charts_loops, chart_kinds=("loops",), subtitle=_subtitle("sd-loops")),
    ),
    scope_noun="simulation",
    source_label="Simulation",
    findings_priority=("dynamics", "inference", "sensitivity", "structure"),
    feedback_via_stocks=True,
    parameterised_nodes=_parameterised_nodes,
    held_values=_held_values,
    scenario_store="latris.operations.sd_scenarios",
    predictor="latris.operations.predictors.sd",
    data_tester="latris.operations.sd_data_test",
    spec_field="sd",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    spec_info=_info,
    chat_ops=_CHAT_OPS,
    mermaid=_mermaid,
    # SD runs are slower, so fewer by default; each variable and metric is its own result.
    problem=ProblemSource(_problem, "latris range set", options=frozenset({"variable", "metric"}),
                          default_n=(128, 10), keyed_by_output=True, short="sd", noun="System dynamics",
                          gsa_options="; variable and metric (final, peak, peak-time, min, mean, total, at:T)"),
    range_slot=_range_slot,
    cli=("latris.cli.sd_cmd", "sd"),
    routes="latris.server.routes.sd",
))
