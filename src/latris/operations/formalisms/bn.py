"""Bayesian networks as a formalism plugin — the oldest quantitative type, wired into the registry.

Everything report-facing about BN lives here: the four recorded result kinds (query, explanation,
Monte Carlo over the tables, parameter sensitivity) with their Markdown renderers, interpretation
claims and chart markers; the build-spec block (check/apply/export for share links); and the
Mermaid sketch (states, observed evidence, query target).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import bn_uncertainty
from latris.operations import ranges as rg
from latris.operations.formalisms import (
    GRAPH_ANALYSES,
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
from latris.operations.monte_carlo import threshold_claims, threshold_table
from latris.operations.uncertainty_problem import Problem, ProblemSource
from latris.schema.substrate import MECHANISM_EDGE_KINDS

# ── results: render ──────────────────────────────────────────────────


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.1f}%"


def _given(p: dict[str, Any]) -> str:
    from latris.operations.bn import evidence_description

    labels = p["labels"]
    observed = evidence_description(p.get("evidence", {}), p.get("soft"), p.get("likelihood"), labels)
    do = p.get("interventions") or {}
    text = observed
    if do:
        set_text = "we set " + ", ".join(f"{labels.get(k, k)} = {v}" for k, v in sorted(do.items()))
        text = f"{set_text} and {observed}" if observed else set_text
    if p.get("scenario"):
        tables = [c for c in p.get("scenario_changes", []) if c.startswith("P(")]
        what = f"scenario {p['scenario']}" + (f" ({'; '.join(tables)})" if tables else "")
        text = f"{what}: {text}" if text else what
    return text


def _subtitle_given(p: dict[str, Any]) -> str:
    given = _given(p)
    return f"given {given}" if given else "no evidence (prior)"


def _subtitle_target(p: dict[str, Any]) -> str:
    labels = p["labels"]
    target = p.get("target") or p.get("target_id")
    state = p.get("focus_state") or p.get("target_state")
    head = f"P({labels.get(target, target)} = {state})" if target and state else ""
    given = _given(p)
    return f"{head} given {given}" if given and head else head


def _render_query(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md

    labels = p["labels"]
    given = _given(p)
    out = [f"Given {given}:" if given else "With no evidence (prior probabilities):", ""]
    rows = []
    for node in sorted(p["posteriors"], key=lambda n: labels.get(n, n))[:md.MAX_ROWS]:
        for state, prob in p["posteriors"][node].items():
            prior = p["priors"].get(node, {}).get(state)
            rows.append([labels.get(node, node), state, _pct(prior) if given else "", _pct(prob)])
    headers = ["Node", "State", "Prior", "Posterior"] if given else ["Node", "State", "", "Probability"]
    out += md.table(headers, rows)
    return out


def _render_explanation(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md

    labels = p["labels"]
    given = _given(p) or "no evidence"
    what = ("every factor not observed or set" if p.get("interventions") else "every unobserved factor") \
        if p["kind"] == "MPE" else "the factors asked about"
    prob = f" Its probability given the evidence: {_pct(p['probability'])}." if p.get("probability") is not None else ""
    out = [f"The single most likely combination of states of {what}, given {given}.{prob}", ""]
    rows = []
    for r in p["rows"]:
        if r.get("alternatives_impossible"):
            vs = "alternatives impossible"
        elif r.get("times_likelier") is not None:
            vs = f"{r['times_likelier']:.3g}× likelier than {r['runner_up']}"
        else:
            vs = "—"
        rows.append([labels.get(r["node"], r["node"]), r["state"], _pct(r["marginal"]), vs])
    out += md.table(["Factor", "Most likely", "Its own probability", "Against its runner-up"], rows)
    differs = [r for r in p["rows"] if r.get("differs_from_marginal")]
    for r in differs:
        out.append(
            f"On its own, {labels.get(r['node'], r['node'])} is likelier to be {r['favourite']}; it's "
            f"{r['state']} in the most likely combination because of how it fits with the other factors."
        )
    if differs:
        out.append("")
    if p.get("note"):
        out += [f"_{p['note']}_", ""]
    return out


def _render_monte_carlo(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.bn_montecarlo import describe

    out = [
        describe(p) + ".",
        "",
        f"{p['runs']} draws of the uncertain probability tables (seed {p['seed']}); the point estimate uses the "
        "tables as they stand.",
        "",
    ]
    rows = []
    for st in p["states"]:
        b = p["by_state"][st]
        rows.append(
            [
                st,
                _pct(b["point"]),
                _pct(b["p50"]),
                f"{_pct(b['p25'])}–{_pct(b['p75'])}",
                f"{_pct(b['p2.5'])}–{_pct(b['p97.5'])}",
            ]
        )
    out += md.table(["State", "Point estimate", "Median", "50% of draws", "95% of draws"], rows)
    out.append("Tables sampled:")
    out.append("")
    for t in p["tables"]:
        if t["fixed"]:
            continue
        n = f"worth about {t['n']:g} observations" if t.get("n") else "some rows uncertain"
        why = f" — {t['reason']}" if t.get("reason") else ""
        out.append(f"- {t['label']}: {n}{why} ({md.grounding(t.get('origin'), t.get('checked'))})")
    fixed = [t["label"] for t in p["tables"] if t["fixed"]]
    if fixed:
        out.append(f"- Held fixed: {', '.join(fixed)}")
    out.append("")
    drivers = [d for d in p["drivers"] if d["rho"] is not None and abs(d["rho"]) >= 0.1][:3]
    if drivers:
        listed = ", ".join(f"{d['label']} (rank correlation {d['rho']:+.2f})" for d in drivers)
        out += [f"What drives the spread: {listed}.", ""]
    return out + threshold_table(p.get("thresholds") or [])


def _render_options(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md

    given = _given(p)
    draws = (f"Every option was asked on the same {p['runs']} draws of the uncertain tables "
             f"({', '.join(p['uncertain'])}; seed {p['seed']}), so each difference from its reference is "
             "measured draw by draw." if p["runs"] else
             "Point probabilities: no table has a stated uncertainty, so there is no spread to show.")
    out = [
        f"P({p['label']} = {p['focus_state']}){' given ' + given if given else ''}. {draws} Differences are in "
        "percentage points (positive: higher than the reference). The baseline is the network with no scenario "
        "changes; a scenario's overridden rows and the factors it sets are held at its values.",
        "",
    ]
    rows = []
    for r in p["options"]:
        d = r.get("difference")
        row = ["Baseline (no scenario changes)" if r["name"] == "baseline" else r["name"], _pct(r["point"])]
        if p["runs"]:
            row.append(f"{_pct(r['p2.5'])}–{_pct(r['p97.5'])}")
        row.append(r.get("reference", "baseline") if d else "—")
        if d:
            diff = f"{d['point'] * 100:+.3g}"
            if "p2.5" in d:
                diff += f" ({d['p2.5'] * 100:+.3g} to {d['p97.5'] * 100:+.3g})"
            row.append(diff)
        else:
            row.append("—")
        if p["runs"]:
            row.append(f"{d['share_lower']:.0%} / {d['share_higher']:.0%}" if d else "—")
        row.append("; ".join(r.get("changes", [])) or "—")
        rows.append(row)
    headers = ["Option", "Probability"] + (["95% of draws"] if p["runs"] else []) + ["Compared with",
               "Difference (points" + (", 95%)" if p["runs"] else ")")]
    headers += (["Draws lower / higher"] if p["runs"] else []) + ["What it changes"]
    out += md.table(headers, rows)
    for w in p.get("warnings", []):
        out += [f"> ⚠ {w}", ""]
    return out


def _claims_options(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations._compare import arm_label
    from latris.operations.bn_compare import describe_option

    head = f"Options compared on P({p['label']} = {p['focus_state']})"
    head += f", {p['runs']} paired draws of the uncertain tables" if p["runs"] else ", point probabilities"
    out["answer_to_question"].append(head + ". Each difference is measured against the arm named after 'vs':")
    for r in p["options"]:
        out["answer_to_question"].append("  - " + describe_option(p, r))
    for r in p["options"]:
        d = r.get("difference")
        if not d:
            continue
        if "share_lower" in d and 0.1 < d["share_lower"] < 0.9:
            out["confidence_assessment"].append(
                f"Whether {r['name']} gives a lower P({p['label']} = {p['focus_state']}) than "
                f"{arm_label(r.get('reference', 'baseline'))} is uncertain: lower in {d['share_lower']:.0%} of "
                f"draws, higher in {d['share_higher']:.0%}."
            )
        else:
            out["implications"].append(describe_option(p, r) + ".")
    if not p["runs"]:
        out["confidence_assessment"].append(
            f"The comparison on P({p['label']} = {p['focus_state']}) uses point probabilities: no table has a "
            "stated uncertainty, so how sure the differences are isn't shown."
        )
    for w in p.get("warnings", []):
        out["open_questions"].append(w)


def _render_sensitivity(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md

    labels = p["labels"]  # baked in at record time
    target = labels.get(p["target_id"], p["target_id"])
    given = _given(p)
    out = [f"Which probabilities move P({target} = {p['target_state']}{' | ' + given if given else ''}) "
           f"(baseline {_pct(p['baseline'])}):", ""]
    rows = []
    for f in p["findings"][:md.MAX_ROWS]:
        given = ", ".join(f"{labels.get(k, k)}={v}" for k, v in f["parent_states"].items())
        cell = f"P({labels.get(f['node_id'], f['node_id'])}={f['state']}{' | ' + given if given else ''})"
        rows.append(
            [
                cell,
                _pct(f["baseline_prob"]),
                f"{_pct(f.get('low', 0.0))}–{_pct(f.get('high', 1.0))} "
                f"({f.get('range_source', 'any value from 0 to 1')})",
                f"{f['influence'] * 100:.1f} points",
                md.grounding(f.get("origin"), f.get("checked")),
            ]
        )
    out += md.table(["Probability", "Value", "Range tried", "Target moves by up to", "Grounding"], rows)
    return out


# ── results: interpretation claims ───────────────────────────────────


def _who(origin: str | None) -> str:
    return {"ai-proposed": "AI-proposed", "data-derived": "derived from data", "human-elicited": "elicited"}.get(
        origin or "", "entered"
    )


def _soft_question(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    labels = p["labels"]
    for k, dist in sorted((p.get("soft") or {}).items()):
        state = max(dist, key=dist.get)  # type: ignore[arg-type]
        question = (
            f"How sure are we that {labels.get(k, k)} is {state}? The analysis takes it as {dist[state]:.0%} — "
            "an estimate entered by hand, not an observation."
        )
        if question not in out["open_questions"]:
            out["open_questions"].append(question)


def _claims_query(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    labels = p["labels"]
    if not (p["evidence"] or p.get("soft") or p.get("likelihood") or p.get("interventions")):
        return
    _soft_question(p, out)
    given = _given(p)
    for node in sorted(p["posteriors"], key=lambda n: labels.get(n, n))[:4]:
        dist = p["posteriors"][node]
        state = max(dist, key=dist.get)  # type: ignore[arg-type]
        prior = p["priors"].get(node, {}).get(state)
        before = f" (prior {prior * 100:.0f}%)" if prior is not None else ""
        out["answer_to_question"].append(
            f"Given {given}, P({labels.get(node, node)} = {state}) = {dist[state] * 100:.0f}%{before}."
        )


def _claims_explanation(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.bn import describe_explanation

    out["answer_to_question"].append(describe_explanation(p) + ".")
    _soft_question(p, out)
    labels = p["labels"]
    weak = [r for r in p["rows"] if r.get("times_likelier") is not None and r["times_likelier"] < 1.5]
    for r in weak:
        out["confidence_assessment"].append(
            f"In the most likely explanation, {labels.get(r['node'], r['node'])} = {r['state']} is only "
            f"{r['times_likelier']:.2g}× likelier than {r['runner_up']} — close to a coin-flip."
        )


def _claims_monte_carlo(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    labels = p["labels"]
    s = p["focus_state"]
    b = p["by_state"][s]
    given = _given(p)
    cond = f" | {given}" if given else ""
    claim = (
        f"P({labels.get(p['target'], p['target'])} = {s}{cond}) is between {b['p2.5']:.0%} and {b['p97.5']:.0%} "
        f"in 95% of {p['runs']} draws of the uncertain probability tables (point estimate {b['point']:.0%})."
    )
    out["sensitivity"].append(claim)
    out["confidence_assessment"].append(claim)
    threshold_claims(p.get("thresholds") or [], out)
    _soft_question(p, out)
    tables = {t["node"]: t for t in p["tables"]}
    drivers = [d for d in p["drivers"] if d["rho"] is not None and abs(d["rho"]) >= 0.3]
    if drivers:
        top = drivers[0]
        t = tables.get(top["node"], {})
        unreviewed = not t.get("checked")
        note = f", and its uncertainty is {_who(t.get('origin'))} and not yet reviewed" if unreviewed else ""
        out["sensitivity"].append(f"The spread comes mostly from {top['label']}'s probability table{note}.")
        if unreviewed:
            out["open_questions"].append(
                f"How well is {top['label']}'s probability table known? It drives most of the uncertainty in "
                f"P({labels.get(p['target'], p['target'])} = {s})."
            )


def _claims_sensitivity(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    labels = p["labels"]  # baked in at record time
    target = f"P({labels.get(p['target_id'], p['target_id'])} = {p['target_state']})"
    top = p["findings"][:3]
    if not top:
        return
    listed = ", ".join(
        f"P({labels.get(f['node_id'], f['node_id'])} = {f['state']}) (up to {f['influence'] * 100:.0f} points)"
        for f in top
    )
    out["sensitivity"].append(f"{target} is most sensitive to {listed}.")
    for f in top:
        if f.get("weak"):
            out["open_questions"].append(
                f"P({labels.get(f['node_id'], f['node_id'])} = {f['state']}) strongly affects {target} but is not "
                f"yet reviewed."
            )


# ── results: the reader's form ───────────────────────────────────────
# The same results worded for someone who has to decide something (docs/engineering/REPORT-SURFACE.md →
# "The reader's form"): names in words, never P(… | …); each number through operations/reader.py.


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _given_words(p: dict[str, Any]) -> str:
    """What a result was conditioned on, in words: "Transport Policy is strict and Smoking is set to no"."""
    from latris.operations import reader

    labels = p["labels"]
    parts = [f"{labels.get(k, k)} is {v}" for k, v in sorted((p.get("evidence") or {}).items())]
    for k, dist in sorted((p.get("soft") or {}).items()):
        state = max(dist, key=dist.get)  # type: ignore[arg-type]
        parts.append(f"{labels.get(k, k)} is probably {state} (taken as {reader.percent(dist[state])})")
    parts += [f"there is an uncertain observation of {labels.get(k, k)}" for k in sorted(p.get("likelihood") or {})]
    parts += [f"{labels.get(k, k)} is set to {v}" for k, v in sorted((p.get("interventions") or {}).items())]
    if p.get("scenario"):
        parts.append(f"the scenario {p['scenario']} holds")
    return _and(parts) if parts else ""


def _first_up(text: str) -> str:
    return text[:1].upper() + text[1:]


def _where(p: dict[str, Any]) -> str:
    given = _given_words(p)
    return f"where {given}" if given else ""


def _reader_soft_question(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    labels = p["labels"]
    for k, dist in sorted((p.get("soft") or {}).items()):
        state = max(dist, key=dist.get)  # type: ignore[arg-type]
        question = (f"How sure are we that {labels.get(k, k)} is {state}? The analysis takes it as "
                    f"{reader.percent(dist[state])}: an estimate entered by hand, not an observation.")
        if question not in out["open_questions"]:
            out["open_questions"].append(question)


def _reader_query_lines(p: dict[str, Any]) -> list[str]:
    from latris.operations import reader

    labels, where = p["labels"], _where(p)
    lines = []
    for node in sorted(p["posteriors"], key=lambda n: labels.get(n, n))[:4]:
        dist = p["posteriors"][node]
        state = max(dist, key=dist.get)  # type: ignore[arg-type]
        group = "cases like this" if where else "cases"
        line = f"{_first_up(where) + ', ' if where else ''}{labels.get(node, node)} is {state} in " \
               f"{reader.chance(dist[state], group)}."
        prior = p["priors"].get(node, {}).get(state)
        if where and prior is not None:
            line += (" Knowing this doesn't change it." if prior == dist[state] else
                     f" Knowing this takes it {reader.change(prior, dist[state])}.")
        lines.append(_first_up(line))
    return lines


def _reader_summary_query(p: dict[str, Any]) -> str:
    lines = _reader_query_lines(p)
    return lines[0] if lines else "Nothing was asked."


def _reader_claims_query(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    if not (p["evidence"] or p.get("soft") or p.get("likelihood") or p.get("interventions")):
        return
    _reader_soft_question(p, out)
    out["answer_to_question"].extend(_reader_query_lines(p))


def _reader_summary_explanation(p: dict[str, Any]) -> str:
    from latris.operations import reader

    labels, where = p["labels"], _where(p)
    states = _and([f"{labels.get(n, n)} is {p['assignment'][n]}" for n in p["over"]])
    line = f"{_first_up(where) + ', the' if where else 'The'} most likely combination is that {states}."
    if p.get("probability") is not None:
        line += f" This exact combination comes about in {reader.chance(p['probability'], 'cases')}."
    return line


def _reader_claims_explanation(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    out["answer_to_question"].append(_reader_summary_explanation(p))
    _reader_soft_question(p, out)
    labels = p["labels"]
    for r in p["rows"]:
        if r.get("times_likelier") is not None and r["times_likelier"] < 1.5:
            out["confidence_assessment"].append(
                f"In it, {labels.get(r['node'], r['node'])} being {r['state']} is only "
                f"{reader.rounded(r['times_likelier'])} times as likely as {r['runner_up']}: close to even.")


def _reader_monte_carlo_line(p: dict[str, Any]) -> str:
    from latris.operations import reader

    labels, s = p["labels"], p["focus_state"]
    b = p["by_state"][s]
    central = b["point"] if b["p2.5"] <= b["point"] <= b["p97.5"] else b["p50"]
    where = _where(p)
    said = reader.spread(central * 100, b["p2.5"] * 100, b["p97.5"] * 100,
                         draws="draws of the uncertain probability tables")
    return (f"How often {labels.get(p['target'], p['target'])} is {s}{', ' + where if where else ''}, "
            f"out of 100 cases: {said}.")


def _reader_claims_monte_carlo(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    line = _reader_monte_carlo_line(p)
    out["sensitivity"].append(line)
    out["confidence_assessment"].append(line)
    _reader_soft_question(p, out)
    labels, s = p["labels"], p["focus_state"]
    tables = {t["node"]: t for t in p["tables"]}
    drivers = [d for d in p["drivers"] if d["rho"] is not None and abs(d["rho"]) >= 0.3]
    if drivers:
        top = drivers[0]
        t = tables.get(top["node"], {})
        unreviewed = not t.get("checked")
        note = f", and its uncertainty is {_who(t.get('origin'))} and not yet reviewed" if unreviewed else ""
        out["sensitivity"].append(f"The spread comes mostly from {top['label']}'s probability table{note}.")
        if unreviewed:
            out["open_questions"].append(
                f"How well is {top['label']}'s probability table known? It drives most of the uncertainty in "
                f"how often {labels.get(p['target'], p['target'])} is {s}.")


def _option_name(name: str) -> str:
    return "the network as it is, with no scenario's changes" if name == "baseline" else name


def _reader_option_lines(p: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    from latris.operations import reader

    by_name = {r["name"]: r for r in p["options"]}
    target, s = p["label"], p["focus_state"]
    lines = []
    for r in p["options"]:
        ref = by_name.get(r.get("reference") or "baseline")
        if r.get("difference") and ref is not None:
            lines.append((r, f"Compared with {_option_name(ref['name'])}, {_option_name(r['name'])} takes how often "
                             f"{target} is {s} {reader.change(ref['point'], r['point'], 'cases')}."))
        else:
            lines.append((r, f"With {_option_name(r['name'])}, {target} is {s} in "
                             f"{reader.chance(r['point'], 'cases')}."))
    return lines


def _reader_summary_options(p: dict[str, Any]) -> str:
    lines = _reader_option_lines(p)
    return next((line for r, line in lines if r.get("difference")), lines[0][1] if lines else "No options.")


def _reader_claims_options(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    target, s, where = p["label"], p["focus_state"], _where(p)
    out["answer_to_question"].append(
        f"The options compared on how often {target} is {s}{', ' + where if where else ''}:")
    by_name = {r["name"]: r for r in p["options"]}
    for r, line in _reader_option_lines(p):
        out["answer_to_question"].append("  - " + line)
        d = r.get("difference")
        if not d:
            continue
        ref = _option_name((by_name.get(r.get("reference") or "baseline") or {"name": "baseline"})["name"])
        if "share_lower" in d and 0.1 < d["share_lower"] < 0.9:
            out["confidence_assessment"].append(
                f"Whether {_option_name(r['name'])} makes {target} {s} less often than {ref} is uncertain: it "
                f"does in {reader.chance(d['share_lower'], 'draws of the uncertain tables')}, and not in the rest.")
        else:
            out["implications"].append(line)
    if not p["runs"]:
        out["confidence_assessment"].append(
            f"The comparison of how often {target} is {s} uses single values: no probability table has a stated "
            "uncertainty, so how sure the differences are isn't shown.")
    for w in p.get("warnings", []):
        out["open_questions"].append(_reader_options_warning(p, w))


def _reader_options_warning(p: dict[str, Any], warning: str) -> str:
    """A warning about a comparison likely to be misread, as a question for the reader. The warnings are
    the shared comparison rules' (``_compare.references``), each starting with the option's name: one
    built on an option not in the comparison, or one that sounds deferred and is measured against the
    network as it is."""
    baseline = _option_name("baseline")
    for r in sorted(p["options"], key=lambda r: len(r["name"]), reverse=True):
        if r["name"] == "baseline" or not warning.startswith(r["name"] + " "):
            continue
        if r.get("extends"):
            return (f"{r['name']} is built on {r['extends']}, which isn't among the options compared, so it is "
                    f"compared with {baseline} rather than with {r['extends']}. Should {r['extends']} be compared "
                    "too?")
        return (f"{r['name']} sounds like a delayed option, but it is compared with {baseline}, so what waiting "
                "costs isn't shown. Should it be compared with the option it delays?")
    return "One of these comparisons may be misread: the result in full says which and why."


def _reader_parent_words(f: dict[str, Any], labels: dict[str, str]) -> str:
    given = [f"{labels.get(k, k)} is {v}" for k, v in f["parent_states"].items()]
    return f" when {_and(given)}" if given else ""


def _reader_summary_sensitivity(p: dict[str, Any]) -> str:
    from latris.operations import reader

    labels = p["labels"]
    target = f"how often {labels.get(p['target_id'], p['target_id'])} is {p['target_state']}"
    top = p["findings"][:3]
    if not top:
        return f"No probability was found to move {target}."
    listed = "; ".join(
        f"the chance that {labels.get(f['node_id'], f['node_id'])} is {f['state']}{_reader_parent_words(f, labels)} "
        f"(it moves it by up to {reader.points(f['influence'])})" for f in top)
    return f"{_first_up(target)} depends most on {listed}."


def _reader_claims_sensitivity(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    labels = p["labels"]
    top = p["findings"][:3]
    if not top:
        return
    out["sensitivity"].append(_reader_summary_sensitivity(p))
    target = f"how often {labels.get(p['target_id'], p['target_id'])} is {p['target_state']}"
    for f in top:
        if f.get("weak"):
            out["open_questions"].append(
                f"The chance that {labels.get(f['node_id'], f['node_id'])} is {f['state']}"
                f"{_reader_parent_words(f, labels)} strongly affects {target}, but it hasn't been reviewed yet.")


# ── results: run and replay ──────────────────────────────────────────


def _run_query(a, root: Path) -> str:
    from latris.operations import bn as bn_ops

    result = bn_ops.infer(query=a.query or None, evidence=a.evidence or None, soft=a.soft or None,
                          likelihood=a.likelihood or None, interventions=a.interventions or None,
                          scenario=a.scenario, root=root)
    return bn_ops.record_query(result, root=root)[1]


def _run_explain(a, root: Path) -> str:
    from latris.operations import bn as bn_ops

    out = bn_ops.explain(over=a.over or None, evidence=a.evidence or None, soft=a.soft or None,
                         likelihood=a.likelihood or None, interventions=a.interventions or None, root=root)
    return bn_ops.record_explanation(out, root=root)[1]


def _run_monte_carlo(a, root: Path) -> str:
    from latris.operations import bn as bn_ops

    if not a.target:
        raise ValueError("a BN Monte Carlo needs a target")
    out = bn_ops.run_monte_carlo(
        a.target, state=a.state, evidence=a.evidence or None, soft=a.soft or None,
        likelihood=a.likelihood or None, interventions=a.interventions or None, runs=a.runs or 500,
        seed=a.seed if a.seed is not None else 1234, scenario=a.scenario, thresholds=a.thresholds or None,
        root=root,
    )
    return bn_ops.record_monte_carlo(out, root=root)[1]


def _run_compare(a, root: Path) -> str:
    from latris.operations import bn as bn_ops

    if not a.target or not a.scenarios:
        raise ValueError("a BN comparison needs a target and at least one scenario")
    out = bn_ops.run_compare(
        a.target, a.scenarios, state=a.state, evidence=a.evidence or None, soft=a.soft or None,
        likelihood=a.likelihood or None, reference=a.reference, runs=a.runs if a.runs is not None else 500,
        seed=a.seed if a.seed is not None else 1234, root=root,
    )
    return bn_ops.record_compare(out, root=root)[1]


def _run_sensitivity(a, root: Path) -> str:
    from latris.operations import bn_sensitivity

    if not a.target or not a.state:
        raise ValueError("a BN sensitivity analysis needs a target and a state")
    result = bn_sensitivity.sensitivity(a.target, a.state, evidence=a.evidence or None,
                                        interventions=a.interventions or None, root=root)
    return bn_sensitivity.record_sensitivity(result, root=root)[1]


def _def_query(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    labels = p["labels"]
    return make_analysis(
        kind="bn_query",
        evidence={labels.get(k, k): v for k, v in p["evidence"].items()},
        soft={labels.get(k, k): v for k, v in (p.get("soft") or {}).items()},
        likelihood={labels.get(k, k): v for k, v in (p.get("likelihood") or {}).items()},
        interventions={labels.get(k, k): v for k, v in (p.get("interventions") or {}).items()},
        query=[labels.get(n, n) for n in p["posteriors"]],
        scenario=p.get("scenario"),
    )


def _def_explanation(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    labels = p["labels"]
    return make_analysis(
        kind="bn_explain",
        evidence={labels.get(k, k): v for k, v in p["evidence"].items()},
        soft={labels.get(k, k): v for k, v in (p.get("soft") or {}).items()},
        likelihood={labels.get(k, k): v for k, v in (p.get("likelihood") or {}).items()},
        interventions={labels.get(k, k): v for k, v in (p.get("interventions") or {}).items()},
        over=[labels.get(n, n) for n in p["over"]] if p["kind"] == "MAP" else [],
    )


def _def_monte_carlo(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    labels = p["labels"]
    return make_analysis(
        kind="bn_monte_carlo", target=labels.get(p["target"], p["target"]), state=p["focus_state"],
        evidence={labels.get(k, k): v for k, v in p["evidence"].items()},
        soft={labels.get(k, k): v for k, v in (p.get("soft") or {}).items()},
        likelihood={labels.get(k, k): v for k, v in (p.get("likelihood") or {}).items()},
        # A scenario's own SET factors come back with it; only the ones asked for beside it are the analysis's.
        interventions={labels.get(k, k): v for k, v in
                       (p.get("interventions_asked" if p.get("scenario") else "interventions") or {}).items()},
        runs=p["runs"], seed=p["seed"], scenario=p.get("scenario"),
        thresholds=[t["asked"] for t in p.get("thresholds") or []],
    )


def _def_compare(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    labels = p["labels"]
    return make_analysis(
        kind="bn_compare", target=p["label"], state=p["focus_state"], scenarios=list(p["scenarios"]),
        evidence={labels.get(k, k): v for k, v in p["evidence"].items()},
        soft={labels.get(k, k): v for k, v in (p.get("soft") or {}).items()},
        likelihood={labels.get(k, k): v for k, v in (p.get("likelihood") or {}).items()},
        reference=p.get("reference"), runs=p["runs"], seed=p["seed"],
    )


def _def_sensitivity(p: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    labels = p["labels"]
    return make_analysis(
        kind="bn_sensitivity", target=labels.get(p["target_id"], p["target_id"]), state=p["target_state"],
        evidence={labels.get(k, k): v for k, v in (p.get("evidence") or {}).items()},
        interventions={labels.get(k, k): v for k, v in (p.get("interventions") or {}).items()},
    )


# ── outcome of interest ──────────────────────────────────────────────


def _outcome_ids(paths) -> set[str]:
    """Factors given the ``outcome`` role before BN joined the registry (new projects are refused the role)."""
    path = paths.role_path("bn")
    if not path.exists():
        return set()
    from latris.repo.yaml_io import load_model
    from latris.schema.roles import RoleSet

    return {e.target_id for e in load_model(RoleSet, path).entries if e.value == "outcome"}


# ── interpretation (structural claims; the numbers' claims sit on the ResultKinds) ──


def _claims(paths, section: str) -> list[str]:
    from latris.operations import bn as bn_ops

    if section == "structure":
        problems = bn_ops.structure_problems(root=paths.root)
        if problems:
            return [f"The Bayesian network is incomplete: {len(problems)} structural problem(s) "
                    f"(e.g. {problems[0].message})"]
        return [f"Bayesian network: {len(bn_ops.get_cpts(root=paths.root).entries)} probability table(s), "
                "all complete and normalised, structure acyclic."]
    if section == "gaps":
        rows = [r for cpt in bn_ops.get_cpts(root=paths.root).entries for r in cpt.rows]
        unreviewed = [r for r in rows if r.checked is None]
        if unreviewed:
            return [f"{len(unreviewed)} of {len(rows)} probability row(s) not yet reviewed by a person."]
    return []


# ── states ───────────────────────────────────────────────────────────


def _factor_states(paths) -> dict[str, list[str]]:  # noqa: ANN001
    from latris.operations import bn as bn_ops

    return {e.target_id: list(e.states) for e in bn_ops._load_state_spaces(paths).entries}


# ── build spec and share links ───────────────────────────────────────


def _check(block, known, outcome: str | None) -> list[str]:
    names = (
        [("bn states", s.node) for s in block.states]
        + [("bn table", t.node) for t in block.tables]
        + [("bn table", parent) for t in block.tables for parent in t.parents]
        + [("bn noisy-or", n.node) for n in block.noisy_or]
        + [("bn noisy-or cause", c.parent) for n in block.noisy_or for c in n.causes]
        + [("bn uncertainty", u.node) for u in block.uncertainty]
        + [("bn learn", n) for lr in block.learn for n in lr.nodes]
        + [("bn scenario", n) for sc in block.scenarios
           for n in [*sc.observe, *sc.soft, *sc.likelihood, *sc.set]]
    )
    return [f"{where}: no factor named {n!r}" for where, n in names if not known(n)]


def _apply_learn(steps, root: Path) -> int:
    """Learn tables from data, in order. A dataset the project doesn't have, or one that doesn't fit the network,
    raises, and the build changes nothing."""
    from latris.operations import bn_learn
    from latris.operations.datasets import get_dataset

    n = 0
    for lr in steps:
        try:
            get_dataset(lr.dataset, root=root)
        except (LookupError, ValueError) as exc:
            raise ValueError(f"bn learn: no dataset named {lr.dataset!r} in this project; add it first "
                             f"(latris data add FILE --name {lr.dataset}), then build") from exc
        try:
            proposal = bn_learn.learn_cpts(lr.dataset, nodes=lr.nodes or None, estimator=lr.estimator,
                                           prior=lr.prior, equivalent_sample_size=lr.equivalent_sample_size,
                                           root=root)
            bn_learn.apply_learned(proposal, root=root)
        except ValueError as exc:
            raise ValueError(f"bn learn from {lr.dataset!r}: {exc}") from exc
        n += len(proposal.affected_ids)
    return n


def _apply(block, verified_by: str, root: Path) -> int:
    from latris.operations import bn as bn_ops

    origin = default_origin(verified_by)
    n = 0
    for s in block.states:
        bn_ops.set_state_space(s.node, s.states, ordered=s.ordered, root=root)
        n += 1
    for t in block.tables:
        bn_ops.set_cpt(t.node, t.parents, t.probabilities, origin=t.origin or origin,  # type: ignore[arg-type]
                       source_id=t.source, root=root)
        n += 1
    for no in block.noisy_or:
        bn_ops.set_noisy_or(no.node, no.leak, [(c.parent, c.active_state, c.probability) for c in no.causes],
                            active=no.active, origin=no.origin or origin, source_id=no.source,
                            root=root)  # type: ignore[arg-type]
        n += 1
    n += _apply_learn(block.learn, root)

    for u in block.uncertainty:
        rg.set_range("bn", u.node, "dirichlet", {"n": float(u.n)}, row=u.row, rationale=u.rationale, source_id=u.source,
                                          origin=u.origin or origin, root=root)  # type: ignore[arg-type]
        n += 1
    from latris.operations import bn_scenarios
    from latris.operations.build import _parents_first

    def dist(block: dict[str, dict[str, float]]) -> list[str]:
        return [f"{k}=" + ",".join(f"{st}:{v:g}" for st, v in d.items()) for k, d in block.items()]

    for sc in _parents_first(block.scenarios):
        made, _ = bn_scenarios.set_scenario(
            sc.name, observe=[f"{k}={v}" for k, v in sc.observe.items()], soft=dist(sc.soft),
            likelihood=dist(sc.likelihood), set_=[f"{k}={v}" for k, v in sc.set.items()], tables=sc.tables,
            extends=sc.extends, description=sc.description, rationale=sc.rationale,
            origin=sc.origin or origin, source_id=sc.source, root=root,  # type: ignore[arg-type]
        )
        keep_check(sc, made.id, root)
        n += 1
    return n


def _export(paths, labels: dict[str, str]):
    """Bayesian network states and tables as spec entries (flattened, first parent slowest)."""
    import itertools

    from latris.operations import bn as bn_ops
    from latris.schema.build_spec import (
        SpecBN,
        SpecBNStates,
        SpecBNTable,
        SpecBNUncertainty,
        SpecNoisyOr,
        SpecNoisyOrCause,
    )

    spaces = {e.target_id: e for e in bn_ops.get_state_spaces(root=paths.root).entries if e.target_id in labels}
    if not spaces:
        return None
    states = [SpecBNStates(node=labels[k], states=e.states, ordered=e.ordered) for k, e in spaces.items()]
    tables = []
    for cpt in bn_ops.get_cpts(root=paths.root).entries:
        if cpt.target_id not in labels or any(p not in spaces for p in cpt.parents):
            continue
        rows = {tuple(sorted(r.parent_states.items())): r for r in cpt.rows}
        probs: list[float] = []
        for combo in itertools.product(*(spaces[p].states for p in cpt.parents)):
            row = rows.get(tuple(sorted(zip(cpt.parents, combo, strict=True))))
            if row is None:
                break
            probs.extend(row.p)
        else:
            first = cpt.rows[0] if cpt.rows else None
            tables.append(SpecBNTable(
                node=labels[cpt.target_id], parents=[labels[p] for p in cpt.parents], probabilities=probs,
                origin=first.origin if first else None, source=first.source_id if first else None,
            ))
    noisy = [
        SpecNoisyOr(
            node=labels[e.target_id], leak=e.leak, origin=e.origin, source=e.source_id, active=e.active,
            causes=[SpecNoisyOrCause(parent=labels[c.parent_id], active_state=c.active_state, probability=c.prob)
                    for c in e.links if c.parent_id in labels],
        )
        for e in bn_ops.get_noisy_or(root=paths.root).entries if e.target_id in labels and e.links
    ]
    ranges = []
    for node, cells in bn_uncertainty.bn_specs(paths).items():
        if node not in labels:
            continue
        for cell, e in cells.items():
            row_key: str | None = None
            if cell != bn_uncertainty.BN_TABLE:
                pairs = [part.split("=", 1) for part in cell.split(":", 2)[-1].split(",")]
                row_key = ",".join(f"{labels.get(pid, pid)}={state}" for pid, state in pairs)
            ranges.append(SpecBNUncertainty(node=labels[node], n=e.params["n"], row=row_key, rationale=e.rationale,
                                            origin=e.origin, source=e.source_id))
    from latris.operations import bn_scenarios
    from latris.schema.build_spec import SpecBNScenario

    def named(block: dict) -> bool:
        return all(k in labels for k in block)

    def table_text(o) -> str:  # noqa: ANN001
        cond = ",".join(f"{labels[k]}={v}" for k, v in o.parent_states.items())
        return f"{labels[o.target_id]}{'[' + cond + ']' if cond else ''}=" + ",".join(f"{x!r}" for x in o.p)

    scenarios = [
        SpecBNScenario(
            name=s.name, extends=s.extends, description=s.description, rationale=s.rationale, origin=s.origin,
            source=s.source_id, checked=spec_check_of(s), observe={labels[k]: v for k, v in s.evidence.items()},
            soft={labels[k]: v for k, v in s.soft.items()}, likelihood={labels[k]: v for k, v in s.likelihood.items()},
            set={labels[k]: v for k, v in s.interventions.items()}, tables=[table_text(o) for o in s.tables],
        )
        for s in bn_scenarios.load(paths).scenarios
        if all(named(b) for b in (s.evidence, s.soft, s.likelihood, s.interventions))
        and all(o.target_id in labels and named(o.parent_states) for o in s.tables)
    ]
    return SpecBN(states=states, tables=tables, noisy_or=noisy, uncertainty=ranges, scenarios=scenarios)


# ── diagram ──────────────────────────────────────────────────────────


def _mermaid(paths, entities, edges) -> str:
    """The network with each node's states; the latest query's observed evidence and target marked.

    Numbers stay in Results — the diagram shows structure and what was observed/asked.
    """
    from latris.exporters.mermaid import mermaid_text
    from latris.operations import bn as bn_ops
    from latris.operations.analysis_results import report_results

    spaces = {e.target_id: e.states for e in bn_ops.get_state_spaces(root=paths.root).entries}
    if not spaces:
        return ""  # no parameterisation yet — the generic sketch says as much
    evidence: dict[str, str] = {}
    targets: set[str] = set()
    for r in report_results(model_types=["bn"], root=paths.root):
        if r.run.result_kind == "bn-query" and not r.stale:
            evidence = r.payload.get("evidence") or {}
            targets = set(r.payload.get("posteriors") or {})
            break
    alias = {e.id: f"n{i}" for i, e in enumerate(entities)}
    lines = ["flowchart LR"]
    for e in entities:
        text = mermaid_text(e.label)
        states = spaces.get(e.id)
        if states:
            text += "<br/>" + " · ".join(mermaid_text(s) for s in states)
        if e.id in evidence:
            lines.append(f'    {alias[e.id]}(["{text}<br/>observed: {mermaid_text(evidence[e.id])}"])')
        elif e.id in targets:
            lines.append(f'    {alias[e.id]}(("{text}"))')
        else:
            lines.append(f'    {alias[e.id]}["{text}"]')
    for e in edges:
        if e.kind in MECHANISM_EDGE_KINDS:
            lines.append(f"    {alias[e.from_id]} --> {alias[e.to_id]}")
        else:
            lines.append(f'    {alias[e.from_id]} -.->|"{mermaid_text(e.kind)}"| {alias[e.to_id]}')
    return "\n".join(lines) + "\n"


def _parameterised_nodes(paths) -> set[str]:
    """Factors with states, and every parent of a table."""
    from latris.operations import bn as bn_ops

    nodes = {e.target_id for e in bn_ops._load_state_spaces(paths).entries}
    for target, cpt in bn_ops._effective_cpt_map(paths).items():
        nodes |= {target, *cpt.parents}
    return nodes


def _problems(root: Path) -> list:
    from latris.operations import bn as bn_ops

    return bn_ops.structure_problems(root=root)



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'bn-explanation': ('explain_bn',
        'The most likely explanation: the single likeliest combination of states given the evidence '
        '(every unobserved factor, or just over), with its probability, how many times likelier each '
        "state is than its runner-up, and where a factor's own favourite differs. interventions SET factors "
        "(an option or policy): they leave the explanation, and their causes are explained as if unset. "
        "Recorded with a chart."),
    'bn-monte-carlo': ('monte_carlo_bn',
        'How sure is a probability when the tables behind it are estimates? Re-asks P(target = state | '
        "evidence) while sampling every table given an uncertainty ('worth n observations'); gives the "
        'point estimate, median, the ranges 50% and 95% of draws fall in, and which tables drive the '
        'spread. Seeded. interventions SET factors (their tables are held); scenario applies a saved BN '
        'scenario. Recorded with a chart.'),
    'bn-options': ('compare_bn_options',
        'Which Bayesian-network option is better, and how sure is that? Asks P(target = state) under the '
        'baseline network (no scenario changes) and each saved BN scenario; evidence holds for every '
        'option. When tables have an uncertainty, every option is asked on the same draws, so each '
        'difference is paired, with the share of draws lower or higher; otherwise point probabilities. An '
        'option saved with extends=<another> is measured against it; reference sets one arm for all. Read '
        "'warnings' before writing a finding. Recorded with a chart."),
    'bn-query': ('query_bn',
        'Bayesian network inference: the probability of each state of the query factors (all if none '
        "given) given evidence (factor → state). soft is for uncertain observations: {'Wet': {'yes': "
        '0.8}} makes P(Wet = yes) 80% afterwards; likelihood gives relative weights. interventions SET '
        'factors (an option or policy) instead of observing them. scenario applies a saved BN scenario '
        'without changing the model. No evidence gives the prior. Recorded: the report shows the latest '
        'query for each evidence set, against the prior.'),
    'bn-sensitivity': ('bn_sensitivity',
        'Which probability-table entries most move P(target = state), each with its origin and whether a '
        'person has verified it: shows when a conclusion rests on weakly grounded numbers. interventions '
        'SET factors first (their own tables then no longer count). Recorded with a tornado chart.'),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", 'set_states', ('states',),
        "Give a factor its discrete states (e.g. ['low', 'high']); ordered when they have a natural "
        'order. It joins the Bayesian network.'),
    ChatOp("formalise.values", 'set_probability_table', ('tables',),
        "A factor's conditional probability table: probabilities run one block per combination of "
        'parent states (first parent slowest), in state order, each block summing to 1.'),
    ChatOp("formalise.values", 'set_noisy_or', ('noisy_or',),
        'A Noisy-OR table for an effect with independent binary causes: one probability per cause '
        '(the chance it alone produces the active state) plus a leak, instead of a full table.'),
    ChatOp("formalise.values", 'learn_probability_tables', ('learn',),
        'Learn probability tables from a registered dataset whose columns are named like the factors: '
        'maximum likelihood (mle) or Bayesian (BDeu or K2 prior); rows a person elicited or verified are '
        'kept, and nodes limits which tables are written.'),
    ChatOp("formalise.ranges", 'set_table_uncertainty', ('uncertainty',),
        'How well a probability table (or one row) is known, as worth about n observations; '
        'monte_carlo_bn and compare_bn_options sample it.'),
    ChatOp("formalise.scenarios", 'set_bn_scenario', ('scenarios',),
        'A named what-if over the network that never changes its tables: observe (factor → state), '
        'soft or likelihood evidence, set (interventions), and table overrides '
        "('Factor[Parent=state]=p1,p2'); extends builds on another scenario. Use it with "
        'query_bn(scenario), monte_carlo_bn(scenario) and compare_bn_options.'),
)

# ── its uncertainty problem (operations/uncertainty_problem.py) ──


def _problem(paths, opts: dict[str, Any]) -> Problem:
    """Each table with a stated uncertainty ("worth n observations") is one input: a group of its rows'
    Dirichlets (a Noisy-OR table: a Beta around each cause's strength and the leak)
    (``bn_montecarlo.table_problem``), under the evidence given."""
    from latris.operations import bn
    from latris.operations._resolve import resolve_target
    from latris.operations.bn_montecarlo import table_problem
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    variable = opts.get("variable")
    if not variable:
        raise ValueError("say which factor's probability to explain (variable), and optionally its state")
    sub = load_model(Substrate, paths.conceptual_yaml)
    labels = {e.id: e.label for e in sub.entities}
    ss_map, cpts = bn.network(paths)
    noisy = {e.target_id: e for e in bn._load_noisy_or(paths).entries}
    target = resolve_target(variable, sub)
    if target not in cpts:
        raise ValueError(f"{labels.get(target, variable)} is not in the network")
    evidence = {resolve_target(k, sub): v for k, v in (opts.get("evidence") or {}).items()}
    if target in evidence:
        raise ValueError(f"{labels[target]} is observed; ask about a factor that isn't")
    states = ss_map[target]
    state = opts.get("state") or states[0]
    if state not in states:
        raise ValueError(f"{state!r} is not a state of {labels[target]} (states: {', '.join(states)})")
    return table_problem(ss_map, cpts, noisy, bn_uncertainty.bn_specs(paths), target, state=state,
                         evidence=evidence, labels=labels).problem


def _range_slot(paths, node: str, options) -> Any:  # noqa: ANN001
    """A probability table, or one row of it (``Parent=state,...``), as a set of probabilities worth n
    observations (``operations/ranges.py``)."""
    from latris.operations import bn as bn_ops
    from latris.operations._resolve import resolve_target
    from latris.operations.bn_uncertainty import BN_TABLE, row_cell
    from latris.operations.ranges import InputSlot
    from latris.repo.yaml_io import load_model as _load
    from latris.schema import Substrate

    substrate = _load(Substrate, paths.conceptual_yaml)
    node_id = resolve_target(node, substrate)
    label = next((e.label for e in substrate.entities if e.id == node_id), node)
    tables = {e.target_id: e for e in bn_ops.get_cpts(root=paths.root).entries}
    noisy = {e.target_id for e in bn_ops.get_noisy_or(root=paths.root).entries}
    if node_id not in tables and node_id not in noisy:
        raise ValueError(f"{label} has no probability table yet; set one before describing its uncertainty")
    row = options.row
    if not row:
        return InputSlot(node_id, f"{label}'s probabilities", BN_TABLE, None, probability_set=True,
                         clears_parts=True)
    if node_id in noisy:
        raise ValueError(f"{label} is a Noisy-OR; its uncertainty applies to the whole table, not one row")
    table = tables[node_id]
    spaces = {e.target_id: e.states for e in bn_ops.get_state_spaces(root=paths.root).entries}
    given: dict[str, str] = {}
    for part in row.split(","):
        if "=" not in part:
            raise ValueError(f"a row is 'Parent=state,...', got {row!r}")
        name, state = (x.strip() for x in part.rsplit("=", 1))
        pid = resolve_target(name, substrate)
        if pid not in table.parents:
            raise ValueError(f"{name} is not a parent of {label}")
        if state not in spaces.get(pid, []):
            raise ValueError(f"{state!r} is not a state of {name} (states: {spaces.get(pid, [])})")
        given[pid] = state
    missing = [p for p in table.parents if p not in given]
    if missing:
        names = {e.id: e.label for e in substrate.entities}
        raise ValueError(f"the row must give every parent; missing {', '.join(names.get(m, m) for m in missing)}")
    return InputSlot(node_id, f"{label}'s probabilities (row {row})", row_cell(table.parents, given), None,
                     probability_set=True)


def _held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which Bayesian network values a factor holds: a factor in the network its state space, and its
    probabilities as a Noisy-OR when it has one, otherwise as a table (set or still to set). A factor
    outside the network (no states yet) holds none of them."""
    from latris.operations import bn as bn_ops

    if factor_id not in {e.target_id for e in bn_ops._load_state_spaces(paths).entries}:
        return frozenset()
    noisy = factor_id in {e.target_id for e in bn_ops._load_noisy_or(paths).entries}
    return frozenset({"state_space", "noisy_or" if noisy else "cpt"})


register(Formalism(
    model_type="bn",
    graph_analyses=GRAPH_ANALYSES,  # a network's links are a causal graph, and directed links like any other
    predictor="latris.operations.predictors.bn",
    data_tester="latris.operations.bn_data_test",
    outcome_role=None,
    outcome_refusal=("A Bayesian network has no single outcome — query the factor you care about "
                     "(latris bn query <factor> --state …) instead of giving it an 'outcome' role."),
    outcome_ids=_outcome_ids,
    structure_problems=_problems,
    validators={
        "state_space_defined": ("missing_state_space",),
        "cpt_complete": ("cpt_conflict", "missing_cpt", "cpt_incomplete", "cpt_unnormalised", "cpt_parent_left_out"),
    },
    verification={
        "conservation": Verification(kinds=("cpt_unnormalised",),
                                     passed="Every row of every probability table sums to one."),
    },
    claims=_claims,
    results=(
        ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS['bn-query']),
                   kind="bn-query", title="Probabilities", render=_render_query, analysis="bn_query",
                   run=_run_query, definition=_def_query, claims=_claims_query, report_limit=6,
                   reader_summary=_reader_summary_query, reader_claims=_reader_claims_query,
                   charts=lambda p: [("posterior", {})], chart_kinds=("posterior",), subtitle=_subtitle_given),
        ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS['bn-explanation']),
                   kind="bn-explanation", title="Most likely explanation", render=_render_explanation,
                   analysis="bn_explain", run=_run_explain, definition=_def_explanation,
                   claims=_claims_explanation, subtitle=_subtitle_given,
                   reader_summary=_reader_summary_explanation, reader_claims=_reader_claims_explanation,
                   charts=lambda p: [("bn-explanation", {})] if p.get("rows") else [],
                   chart_kinds=("bn-explanation",)),
        ResultKind(step="analyse.uncertainty", tool=ChatTool(*_TOOLS['bn-monte-carlo']),
                   kind="bn-monte-carlo", title="How sure the probability is (Monte Carlo)",
                   render=_render_monte_carlo, analysis="bn_monte_carlo", run=_run_monte_carlo,
                   definition=_def_monte_carlo, claims=_claims_monte_carlo,
                   reader_summary=_reader_monte_carlo_line, reader_claims=_reader_claims_monte_carlo,
                   charts=lambda p: [("bn-interval", {})], chart_kinds=("bn-interval",), subtitle=_subtitle_target),
        ResultKind(step="analyse.options", tool=ChatTool(*_TOOLS['bn-options']),
                   kind="bn-options", title="Options compared", render=_render_options,
                   analysis="bn_compare", run=_run_compare, definition=_def_compare, claims=_claims_options,
                   reader_summary=_reader_summary_options, reader_claims=_reader_claims_options,
                   charts=lambda p: [("options-diff", {})] if len(p.get("options") or []) > 1 else [],
                   chart_kinds=("options-diff",),
                   subtitle=lambda p: f"P({p['label']} = {p['focus_state']})"
                   + (f" given {_given(p)}" if _given(p) else "")),
        ResultKind(step="analyse.sensitivity", tool=ChatTool(*_TOOLS['bn-sensitivity']),
                   kind="bn-sensitivity", title="Probability sensitivity", render=_render_sensitivity,
                   analysis="bn_sensitivity", run=_run_sensitivity, definition=_def_sensitivity,
                   reader_summary=_reader_summary_sensitivity, reader_claims=_reader_claims_sensitivity,
                   claims=_claims_sensitivity, charts=lambda p: [("bn-tornado", {})], chart_kinds=("bn-tornado",),
                   subtitle=_subtitle_target, methods=("tornado",)),
    ),
    scope_noun="network",
    source_label="Network",
    factor_states=_factor_states,
    empty_scope_gap=("empty_network", "No factor is in the Bayesian network yet. A factor joins it when it gets "
                     "states (set_states); the rest stay in the model map, outside the network."),
    parameterised_nodes=_parameterised_nodes,
    held_values=_held_values,
    scenario_store="latris.operations.bn_scenarios",
    spec_field="bn",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    chat_ops=_CHAT_OPS,
    mermaid=_mermaid,
    # A BN query is quick, but each table is a group of many columns; recorded per question asked.
    problem=ProblemSource(_problem, "latris range set", options=frozenset({"variable", "state", "evidence"}),
                          default_n=(256, 20), keyed_by_output=True, short="bn", noun="Bayesian network",
                          gsa_options="; variable (the factor asked about), state and evidence: each probability "
                                      "table worth n observations is one input"),
    range_slot=_range_slot,
    range_options=frozenset({"row"}),
    cli=("latris.cli.bn_cmd", "bn"),
    routes="latris.server.routes.bn",
))
