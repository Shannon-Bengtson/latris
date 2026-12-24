"""Interpretation claims drawn from recorded results (simulations, uncertainty, loops).

Claims are what the model supports — the interpretation's prose must stick to
them. Structural claims come from the diagram; these come from the numbers:
what a simulation shows, what each scenario changes, how wide the uncertainty
is and what drives it, which loop dominates. SD's claims live here; every
registered formalism's claims live on its ``ResultKind`` hooks. Each claim is
a deterministic sentence built from a recorded result, and results computed
before the model last changed are left out (they no longer describe the
model).

Claims also say when a conclusion rests on something unreviewed — an
influential value nobody has checked, a dominant loop built on unsourced
links — so the open questions surface it.
"""

from __future__ import annotations

from typing import Any

from latris.repo.layout import ProjectPaths


def _f(x: float) -> str:
    return f"{x:.4g}"


def _who(origin: str | None) -> str:
    return {"ai-proposed": "AI-proposed", "data-derived": "derived from data", "human-elicited": "elicited"}.get(
        origin or "", "entered"
    )


def _simulation(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    labels, units, roles = p["labels"], p["units"], p["roles"]
    base = p["scenarios"][0]
    t = p["times"]
    stocks = sorted((v for v in labels if roles.get(v) == "stock"), key=labels.get)[:3]
    for s in stocks:
        sm = base["summary"].get(s)
        if not sm:
            continue
        peak = (
            f", peaking at {_f(sm['peak'])} at t={_f(sm['peak_time'])}"
            if sm["peak"] > max(sm["start"], sm["end"])
            else ""
        )
        out["answer_to_question"].append(
            f"Simulation (baseline): {labels[s]} goes from {_f(sm['start'])} to {_f(sm['end'])} {units[s]} "
            f"over {t[0]:g}–{t[-1]:g} {p['time_units']}{peak}."
        )
    for sc in p["scenarios"][1:]:
        changes = "; ".join(f"{o['label']} {o['baseline']} → {o['value']:g} {o['units']}" for o in sc["overrides"])
        for s in stocks:
            ch, sm = sc.get("change_vs_baseline", {}).get(s), sc["summary"].get(s)
            if not ch or not sm:
                continue
            pct = f" ({ch['end_pct']:+.0f}%)" if ch.get("end_pct") is not None else ""
            claim = (
                f"Scenario {sc['name']} ({changes}): {labels[s]} ends at {_f(sm['end'])} {units[s]}, "
                f"{_f(abs(ch['end']))} {units[s]} {'more' if ch['end'] >= 0 else 'less'} than the baseline{pct}."
            )
            out["answer_to_question"].append(claim)
            out["implications"].append(claim)
        if not sc.get("checked") and sc.get("origin") == "ai-proposed":
            out["open_questions"].append(f"Scenario {sc['name']}'s values are AI-proposed and not yet reviewed.")


def _monte_carlo(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    on = f" on scenario {p['scenario']}" if p.get("scenario") else ""
    t = p["times"][-1]
    by_id = {prm["target_id"]: prm for prm in p["parameters"]}
    for v in p["variables"]:
        e = p["end"][v]
        central = e.get("baseline")
        claim = (
            f"Across {p['succeeded']} sampled runs{on}, {p['labels'][v]} at {t:g} {p['time_units']} is between "
            f"{_f(e['p2.5'])} and {_f(e['p97.5'])} {p['units'][v]} in 95% of runs (median {_f(e['p50'])}"
            + (f"; the run with every value at its stated value gives {_f(central)}" if central is not None else "")
            + ")."
        )
        out["sensitivity"].append(claim)
        out["confidence_assessment"].append(claim)
        width = e["p97.5"] - e["p2.5"]
        if central is not None and width > 0 and abs(e["p50"] - central) > 0.1 * width:
            out["confidence_assessment"].append(
                f"The typical sampled run of {p['labels'][v]} ({_f(e['p50'])}) sits "
                f"{'above' if e['p50'] > central else 'below'} the central-value run ({_f(central)}) because some "
                "uncertainty ranges are lopsided; quote the range, not the central value, as the expected outcome."
            )
        drivers = [r for r in p["influence"][v] if r["rho"] is not None and abs(r["rho"]) >= 0.3]
        if drivers:
            top = drivers[0]
            prm = by_id.get(top["target_id"], {})
            unreviewed = not prm.get("checked")
            note = f", whose range is {_who(prm.get('origin'))} and not yet reviewed" if unreviewed else ""
            out["sensitivity"].append(
                f"The spread in {p['labels'][v]} comes mostly from {top['label']} "
                f"(rank correlation {top['rho']:+.2f}){note}."
            )
            if unreviewed:
                out["open_questions"].append(
                    f"How wide is {top['label']} really? Its uncertainty range drives most of the spread in "
                    f"{p['labels'][v]} but is {_who(prm.get('origin'))} and not yet reviewed."
                )
    for row in p.get("thresholds") or []:
        from latris.operations.sd_montecarlo import describe_threshold

        claim = f"Across the sampled runs{on}, {describe_threshold(p, row)}."
        out["answer_to_question"].append(claim)
        out["confidence_assessment"].append(claim)


def _options(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.sd_montecarlo import arm_label, describe_option

    world = f"; in every run: {'; '.join(p['world'])}" if p.get("world") else ""
    intro = (f"Options compared on {p['label']} ({p['metric_label']}), {p['succeeded']} paired draws of the "
             f"uncertain values{world}. Each difference is measured against the arm named after 'vs'")
    out["answer_to_question"].append(intro + ":")
    for r in p["options"]:
        claim = "  - " + describe_option(p, r)
        out["answer_to_question"].append(claim)
    for r in p["options"]:
        d = r.get("difference")
        if not d:
            continue
        ref = arm_label(r.get("reference", "baseline"))
        if 0.1 < d["share_lower"] < 0.9:
            out["confidence_assessment"].append(
                f"Whether {r['name']} gives a lower {p['label']} ({p['metric_label']}) than {ref} is uncertain: "
                f"lower in {d['share_lower']:.0%} of draws, higher in {d['share_higher']:.0%}{world}."
            )
        else:
            out["implications"].append(describe_option(p, r) + ".")
    for r in p["options"]:
        for t in r.get("thresholds") or []:
            from latris.operations.sd_montecarlo import describe_option_threshold

            name = "the baseline (no scenario changes)" if r["name"] == "baseline" else r["name"]
            out["confidence_assessment"].append(
                f"Across the sampled draws under {name}, {describe_option_threshold(p, r, t)}{world}.")
    for w in p.get("warnings", []):
        out["open_questions"].append(w)


def _sensitivity(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    rows = [r for r in p["parameters"] if r.get("swing")]
    if not rows:
        return
    on = f" on scenario {p['scenario']}" if p.get("scenario") else ""
    ranged = [r for r in rows if r.get("range_kind", "uncertainty") == "uncertainty"]
    nudged = [r for r in rows if r.get("range_kind") == "pct"]
    top = ranged[:3]
    if top:
        listed = ", ".join(f"{r['label']} (moves it by {_f(r['swing'])} {p['units']})" for r in top)
        out["sensitivity"].append(
            f"Across their stated uncertainty ranges, {p['label']}'s {p['metric_label']}{on} is most sensitive to "
            f"{listed}."
        )
    if nudged:
        listed = ", ".join(f"{r['label']} ({_f(r['swing'])} {p['units']})" for r in nudged[:3])
        out["sensitivity"].append(
            f"Values with no stated range, each moved ±{p['pct']:g}% (a probe, not their real uncertainty): "
            f"{listed}."
        )
    for r in top + nudged[:2]:
        if r.get("weak"):
            out["open_questions"].append(
                f"{r['label']} strongly affects {p['label']} but its value is {_who(r.get('origin'))} and not yet "
                f"reviewed."
            )


def _loops(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.sd_loops import describe

    if not p["loops"]:
        return
    on = f" (scenario {p['scenario']})" if p.get("scenario") else ""
    claim = f"Loop dominance{on}: {describe(p)}."
    out["key_findings"].append(claim)
    out["answer_to_question"].append(claim)
    dominant = {lid for s in p["sets"] for per in s["dominant_periods"] for lid in per["loops"]}
    for lp in p["loops"]:
        if lp["id"] in dominant and lp["weak_links"]:
            links = "; ".join(f"{w['link']} ({w['why']})" for w in lp["weak_links"][:3])
            out["open_questions"].append(f"Loop {lp['id']} dominates for a period but rests on weak links: {links}.")


# ── system dynamics: the reader's form ───────────────────────────────
# The same results as above, worded for someone who has to decide something (#408): every number through
# ``operations/reader.py``, ranges and drivers in words, no statistic and no loop or parameter ids.

_SD_OPS = {"<": "below", "<=": "at or below", ">": "above", ">=": "at or above"}


def _plural(unit: str) -> str:
    return unit if not unit or unit.endswith("s") else f"{unit}s"


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _apart(values: list[float], units: str | None = None) -> list[str]:
    """Each of ``values`` rounded alike, with as many figures as it takes to tell the smallest and largest
    apart, so two numbers a reader compares don't read the same."""
    from latris.operations import reader

    low, high = min(values), max(values)
    return [reader.rounded(v, low=low, high=high, units=units) for v in values]


def _sd_stocks(p: dict[str, Any]) -> list[str]:
    labels, roles = p["labels"], p["roles"]
    return sorted((v for v in labels if roles.get(v) == "stock"), key=labels.get)[:3]


def _reader_stock_line(p: dict[str, Any], s: str) -> str | None:
    from latris.operations import reader

    sm = p["scenarios"][0]["summary"].get(s)
    if not sm:
        return None
    t = p["times"]
    units = p["units"][s]
    largest = max(abs(sm["start"]), abs(sm["peak"]), abs(sm["end"]))

    # An end a millionth of the largest value is, to a reader, none at all (an epidemic's last 1e-11 people).
    tiny = sm["end"] and abs(sm["end"]) < largest / 1_000_000
    start = reader.rounded(sm["start"], units=units)
    end = "almost none" if tiny else reader.rounded(sm["end"], units=units)
    line = (f"Between {reader.given(t[0])} and {reader.given(t[-1])} {_plural(p['time_units'])}, "
            f"{p['labels'][s]} goes from {start} to {end}")
    if sm["peak"] > max(sm["start"], sm["end"]):
        line += (f", highest at {reader.rounded(sm['peak'], units=units)} after about "
                 f"{reader.rounded(sm['peak_time'])} {_plural(p['time_units'])}")
    return line + "."


def _reader_override(o: dict[str, Any]) -> str:
    from latris.operations import reader

    return f"{o['label']} set to {reader.given(o['value'], o['units'] or None)} instead of {o['baseline']}"


def _reader_simulation_line(p: dict[str, Any]) -> str:
    stocks = _sd_stocks(p)
    line = next((said for s in stocks if (said := _reader_stock_line(p, s))), None)
    return line or "The simulation ran, but it follows no stock a reader can be told about."


def _reader_simulation(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    stocks = _sd_stocks(p)
    for s in stocks:
        said = _reader_stock_line(p, s)
        if said:
            out["answer_to_question"].append(said)
    base = p["scenarios"][0]
    for sc in p["scenarios"][1:]:
        changes = "; ".join(_reader_override(o) for o in sc["overrides"])
        for s in stocks:
            ch, sm, was = sc.get("change_vs_baseline", {}).get(s), sc["summary"].get(s), base["summary"].get(s)
            if not ch or not sm or not was:
                continue
            units = p["units"][s]
            now, before = _apart([sm["end"], was["end"]], units)
            if not ch["end"]:
                size = "no different"
            else:
                size = f"{reader.rounded(abs(ch['end']), units=units)} {'more' if ch['end'] > 0 else 'less'}"
                if ch.get("end_pct") is not None:
                    size += f" ({reader.rounded(abs(ch['end_pct']))}% {'more' if ch['end'] > 0 else 'less'})"
            claim = (f"With {sc['name']} ({changes}), {p['labels'][s]} ends at {now}, against {before} without it: "
                     f"{size}.")
            out["answer_to_question"].append(claim)
            out["implications"].append(claim)
        if not sc.get("checked") and sc.get("origin") == "ai-proposed":
            out["open_questions"].append(
                f"The values in {sc['name']} were proposed by AI and nobody has checked them yet.")


def _reader_mc_variable(p: dict[str, Any], v: str) -> str:
    from latris.operations import reader

    e = p["end"][v]
    on = f" with {p['scenario']}" if p.get("scenario") else ""
    units = p["units"].get(v) or None
    return (f"{p['labels'][v]} after {reader.given(p['times'][-1])} {_plural(p['time_units'])}{on}: "
            f"{reader.spread(e['p50'], e['p2.5'], e['p97.5'], units=units)}.")


def _reader_mc_threshold(p: dict[str, Any], row: dict[str, Any]) -> str:
    from latris.operations import reader

    v = row["variable"]
    units = p["units"].get(v) or None
    on = f" with {p['scenario']}" if p.get("scenario") else ""
    return (f"{p['labels'][v]} is {_SD_OPS.get(row['op'], row['op'])} {reader.given(row['value'], units)} after "
            f"{reader.given(row['at'])} {_plural(p['time_units'])}{on} in {reader.count(row['share'], 'runs')}.")


def _reader_monte_carlo_line(p: dict[str, Any]) -> str:
    return _reader_mc_variable(p, p["variables"][0])


def _reader_monte_carlo(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    by_id = {prm["target_id"]: prm for prm in p["parameters"]}
    for v in p["variables"]:
        e = p["end"][v]
        line = _reader_mc_variable(p, v)
        out["sensitivity"].append(line)
        out["confidence_assessment"].append(line)
        central = e.get("baseline")
        width = e["p97.5"] - e["p2.5"]
        units = p["units"].get(v) or None
        if central is not None and width > 0 and abs(e["p50"] - central) > 0.1 * width:
            typical, stated = _apart([e["p50"], central], units)
            out["confidence_assessment"].append(
                f"A typical run ends with {p['labels'][v]} at {typical}, {'above' if e['p50'] > central else 'below'} "
                f"the {stated} of the run with every value as stated, because some ranges are lopsided: quote the "
                "range, not that one run, as what to expect.")
        drivers = [r for r in p["influence"][v] if r["rho"] is not None and abs(r["rho"]) >= 0.3]
        if drivers:
            top = drivers[0]
            prm = by_id.get(top["target_id"], {})
            unreviewed = not prm.get("checked")
            note = f", whose range was {_who(prm.get('origin'))} and nobody has checked it" if unreviewed else ""
            out["sensitivity"].append(f"Most of the spread in {p['labels'][v]} comes from {top['label']}{note}.")
            if unreviewed:
                out["open_questions"].append(
                    f"How uncertain is {top['label']} really? Most of the spread in {p['labels'][v]} comes from "
                    f"it, and its range was {_who(prm.get('origin'))} and nobody has checked it.")
    for row in p.get("thresholds") or []:
        said = _reader_mc_threshold(p, row)
        out["answer_to_question"].append(said)
        out["confidence_assessment"].append(said)
    if p.get("failed"):
        out["assumptions_limitations"].append(
            f"Some runs failed ({reader.given(p['failed'])} of {reader.given(p['runs'])}) and are left out of the "
            "range.")


def _signed(text: str, value: float) -> str:
    """A rounded difference without its sign, said as more or less."""
    return f"{text.lstrip('-')} {'less' if value < 0 else 'more' if value > 0 else 'difference'}"


def _reader_option(p: dict[str, Any], r: dict[str, Any]) -> str:
    from latris.operations import reader
    from latris.operations._compare import arm_label

    name = "The baseline (no scenario changes)" if r["name"] == "baseline" else r["name"]
    units = p["units"] or None
    line = f"{name}: {reader.spread(r['p50'], r['p2.5'], r['p97.5'], units=units, draws='draws')}"
    d = r.get("difference")
    if d:
        ref = arm_label(r.get("reference", "baseline"))
        mid = reader.rounded(d["p50"], low=d["p2.5"], high=d["p97.5"], units=units)
        low, high = (reader.rounded(x, low=d["p2.5"], high=d["p97.5"]) for x in (d["p2.5"], d["p97.5"]))
        line += (f". Against {ref}, it most likely gives {_signed(mid, d['p50'])}; 95 in 100 draws fall between "
                 f"{_signed(low, d['p2.5'])} and {_signed(high, d['p97.5'])}")
        if d["share_lower"]:
            line += f"; it is lower in {reader.chance(d['share_lower'], 'draws')}"
    return line + "."


def _reader_options_line(p: dict[str, Any]) -> str:
    from latris.operations import reader

    world = f", with {'; '.join(p['world'])} in every draw" if p.get("world") else ""
    return (f"Options compared on {p['label']}, {p['metric_label']}, across {reader.given(p['succeeded'])} draws "
            f"of the uncertain values{world}.")


def _reader_option_threshold(p: dict[str, Any], r: dict[str, Any], t: dict[str, Any]) -> str:
    from latris.operations import reader
    from latris.operations._compare import arm_label

    v = t["variable"]
    units = p.get("threshold_units", {}).get(v) or None
    name = "in the baseline" if r["name"] == "baseline" else f"with {r['name']}"
    line = (f"{p['labels'][v]} is {_SD_OPS.get(t['op'], t['op'])} {reader.given(t['value'], units)} after "
            f"{reader.given(t['at'])} {_plural(p['time_units'])} {name} in {reader.count(t['share'], 'draws')}")
    if t.get("difference"):
        ref = arm_label(r.get("reference", "baseline"))
        line += f": {reader.points(t['difference'])} {'more' if t['difference'] > 0 else 'less'} often than {ref}"
    return line + "."


def _reader_options(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader
    from latris.operations._compare import arm_label

    out["answer_to_question"].append(_reader_options_line(p))
    for r in p["options"]:
        out["answer_to_question"].append(_reader_option(p, r))
    for r in p["options"]:
        d = r.get("difference")
        if not d:
            continue
        ref = arm_label(r.get("reference", "baseline"))
        if 0.1 < d["share_lower"] < 0.9:
            out["confidence_assessment"].append(
                f"Whether {r['name']} gives a lower {p['label']} than {ref} isn't settled: it is lower in "
                f"{reader.chance(d['share_lower'], 'draws')}.")
        else:
            out["implications"].append(_reader_option(p, r))
    for r in p["options"]:
        for t in r.get("thresholds") or []:
            out["confidence_assessment"].append(_reader_option_threshold(p, r, t))
    for w in p.get("warnings", []):
        out["open_questions"].append(w)


def _reader_sensitivity_line(p: dict[str, Any]) -> str:
    rows = [r for r in p["parameters"] if r.get("swing")]
    ranged = [r for r in rows if r.get("range_kind", "uncertainty") == "uncertainty"]
    on = f" with {p['scenario']}" if p.get("scenario") else ""
    if ranged:
        return (f"Of the values with a stated range, {_and([r['label'] for r in ranged[:3]])} "
                f"{'moves' if len(ranged) == 1 else 'move'} "
                f"{p['label']}'s {p['metric_label']}{on} most.")
    return f"No value with a stated range moves {p['label']}'s {p['metric_label']}{on}."


def _reader_swing(p: dict[str, Any], r: dict[str, Any]) -> str:
    low, high = sorted((r["result_low"], r["result_high"]))
    lo, hi = _apart([low, high], p["units"] or None)
    return f"across its range, {r['label']} takes it from {lo} to {hi}"


def _reader_sensitivity(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    rows = [r for r in p["parameters"] if r.get("swing")]
    if not rows:
        return
    ranged = [r for r in rows if r.get("range_kind", "uncertainty") == "uncertainty"]
    nudged = [r for r in rows if r.get("range_kind") == "pct"]
    top = ranged[:3]
    if top:
        out["sensitivity"].append(_reader_sensitivity_line(p))
        for r in top:
            said = _reader_swing(p, r)
            out["sensitivity"].append(said[0].upper() + said[1:] + ".")
    if nudged:
        out["sensitivity"].append(
            f"Values with no stated range were each moved {reader.given(p['pct'])}% either way, which tests the "
            f"model, not their real uncertainty: {_and([r['label'] for r in nudged[:3]])} move it most.")
    for r in top + nudged[:2]:
        if r.get("weak"):
            out["open_questions"].append(
                f"{r['label']} moves {p['label']} a lot, but its value was {_who(r.get('origin'))} and nobody has "
                "checked it.")


def _shown_name(name: str) -> str:
    """A variable's name without the bracketed suffix a built-in function's hidden stocks carry
    ("Smooth of Perceived Load [1.s1]")."""
    import re

    return re.sub(r"\s*\[[^\]]*\]", "", name)


def _loop_words(lp: dict[str, Any]) -> str:
    members = list(dict.fromkeys(_shown_name(m) for m in lp["members"]))
    kind = {"B": "balancing", "R": "reinforcing"}.get(lp["polarity"], "feedback")
    shown = members[:3] + (["others"] if len(members) > 3 else [])
    return f"the {kind} loop through {_and(shown)}" if len(shown) > 1 else f"the {kind} loop of {shown[0]}"


def _reader_loops_line(p: dict[str, Any]) -> str:
    from latris.operations import reader
    from latris.operations.sd_loops import MAX_PERIODS_DESCRIBED

    if not p["loops"]:
        return "The model has no feedback loops."
    by_id = {lp["id"]: lp for lp in p["loops"]}
    periods = [per for s in p["sets"] for per in s["dominant_periods"] if per["loops"]]
    if not periods:
        return "No feedback loop drives the model: its stocks barely change."
    shown = periods
    if len(periods) > MAX_PERIODS_DESCRIBED:
        longest = sorted(periods, key=lambda per: per["end"] - per["start"], reverse=True)[:MAX_PERIODS_DESCRIBED]
        shown = sorted(longest, key=lambda per: per["start"])
    unit = _plural(p["time_units"])
    on = f" (with {p['scenario']})" if p.get("scenario") else ""
    parts = [f"from {reader.rounded(per['start'])} to {reader.rounded(per['end'])} {unit}, "
             f"{_and([_loop_words(by_id[lid]) for lid in per['loops']])}" for per in shown]
    rest = len(periods) - len(shown)
    tail = " (and it changes hands briefly at other times)" if rest else ""
    return f"Which feedback drives the model changes over time{on}: " + "; then ".join(parts) + tail + "."


def _reader_loops(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    if not p["loops"]:
        return
    claim = _reader_loops_line(p)
    out["key_findings"].append(claim)
    out["answer_to_question"].append(claim)
    dominant = {lid for s in p["sets"] for per in s["dominant_periods"] for lid in per["loops"]}
    for lp in p["loops"]:
        if lp["id"] in dominant and lp["weak_links"]:
            links = "; ".join(f"{_shown_name(w['link'])} ({w['why']})" for w in lp["weak_links"][:3])
            words = _loop_words(lp)
            out["open_questions"].append(
                f"{words[0].upper() + words[1:]} drives the model for a while, but rests on links that are still "
                f"weak: {links}.")


def claims_by_section(model_type: str, paths: ProjectPaths, *, for_reader: bool = False) -> dict[str, list[str]]:
    """Claims per interpretation section from the current (non-stale) results of ``model_type``, worded on
    the project's scale of probability words: a claim that carries a word changes when the scale does, so
    prose written against it shows as out of date.

    ``for_reader``: each result whose kind has a reader's form gives its reader's claims
    (``ResultKind.reader_claims``) in place of its technical ones, for the sections someone deciding reads
    (``InterpretSectionSpec.reader_form``); a kind with none yet gives its technical claims."""
    from latris.operations import reader

    with reader.using(reader.for_project(paths.root)):
        return _claims_by_section(model_type, paths, for_reader)


def _claims_by_section(model_type: str, paths: ProjectPaths, for_reader: bool = False) -> dict[str, list[str]]:
    from collections import defaultdict

    from latris.operations.analysis_results import base_kind, report_results

    out: dict[str, list[str]] = defaultdict(list)
    results = [r for r in report_results(model_types=[model_type], root=paths.root) if not r.stale]
    if not results:
        return out
    from latris.operations import threshold_results
    from latris.operations.threshold_base import unanswered

    for r in results:
        kind = r.run.result_kind
        # A statement against a decision threshold changed or added since is said to be out of date, never
        # restated (``operations/threshold_results.py``).
        p, outdated = threshold_results.current_payload(
            r.payload, paths, unanswered(paths, kind == base_kind(model_type), model_type, r.payload))
        try:
            from latris.operations import formalisms

            found = formalisms.result_kind(kind)
            if found and for_reader and found[1].reader_claims:
                found[1].reader_claims(p, out)
                threshold_results.reader_claims(p, out)
            else:
                if found and found[1].claims:
                    found[1].claims(p, out)
                threshold_results.claims(p, out)
        except (KeyError, TypeError, ValueError, IndexError):
            continue  # an unreadable result contributes no claims rather than a wrong one
        out["open_questions"].extend(outdated)
        if r.run.origin == "imported" and r.run.checked is None:
            out["open_questions"].append(
                f"{r.run.output_summary.rstrip('.')}: made outside Latris and not yet checked by a person.")
    return out


def claims_for(kind: str, payload: dict[str, Any]) -> dict[str, list[str]]:
    """What one recorded result shows, by interpretation section — the claims its kind derives from it."""
    from collections import defaultdict

    from latris.operations import formalisms

    out: dict[str, list[str]] = defaultdict(list)
    found = formalisms.result_kind(kind)
    if found and found[1].claims:
        try:
            found[1].claims(payload, out)
        except (KeyError, TypeError, ValueError, IndexError):
            return {}
    return dict(out)


def reader_for(kind: str, payload: dict[str, Any]) -> tuple[str | None, dict[str, list[str]]]:
    """One recorded result's reader's form: its summary and its claims by interpretation section, worded
    for someone who has to decide something (``operations/reader.py``). ``(None, {})`` for a kind that has
    no reader's form yet, or a payload it can't read."""
    from collections import defaultdict

    from latris.operations import formalisms

    found = formalisms.result_kind(kind)
    if not found or not (found[1].reader_summary or found[1].reader_claims):
        return None, {}
    surface = found[1]
    out: dict[str, list[str]] = defaultdict(list)
    try:
        summary = surface.reader_summary(payload) if surface.reader_summary else None
        if surface.reader_claims:
            surface.reader_claims(payload, out)
    except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError):
        return None, {}
    return summary, dict(out)
