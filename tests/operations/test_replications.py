"""Replications: every shipped model reproduces its expected results, and each expected value is recomputed
here without Latris — so a typo in a manifest or a regression in an engine fails, not just a mismatch
between the two."""

from __future__ import annotations

import itertools
import json
import math
import re
from pathlib import Path
from typing import Any

import networkx as nx
import pytest

from latris.operations import replications as ops
from latris.operations.errors import NotFoundError
from latris.schema.replication import Replication, ReplicationCheck

REPS = {r.id: r for r in ops.list_replications()}


def _spec(rep_id: str) -> dict[str, Any]:
    return json.loads(ops.spec_path(rep_id).read_text(encoding="utf-8"))


def _check(rep_id: str, check_id: str) -> ReplicationCheck:
    return next(c for c in REPS[rep_id].checks if c.id == check_id)


# ── Every replication passes ─────────────────────────────────────────────────


def _fetched(rep_id: str) -> list[Path]:
    """The data a replication fetches rather than ships; the test is skipped where they can't be fetched (the
    one place the suite reaches the network)."""
    try:
        return ops.fetch_external(rep_id)
    except ops.ExternalDataError as e:
        pytest.skip(f"{rep_id}'s data can't be fetched here: {e}")


@pytest.mark.parametrize("rep_id", sorted(REPS))
def test_reproduces(rep_id: str, git_identity: tuple[str, str]) -> None:
    if REPS[rep_id].external_data:
        _fetched(rep_id)
    report = ops.check_replication(rep_id)
    failed = [(o.id, o.expected, o.actual) for o in report.outcomes if not o.passed]
    assert report.passed, f"{rep_id}: {failed}"
    assert len(report.outcomes) == len(REPS[rep_id].checks)
    assert report.root is None


def test_keep_builds_a_project(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    report = ops.check_replication("kn-earthquake", root=tmp_path / "quake")
    assert report.passed and report.root == str(tmp_path / "quake")
    assert (tmp_path / "quake" / "project.yaml").is_file()


def test_unknown_replication() -> None:
    with pytest.raises(NotFoundError, match="known: "):
        ops.get_replication("nope")


def test_a_wrong_expectation_fails(monkeypatch: pytest.MonkeyPatch, git_identity: tuple[str, str]) -> None:
    rep = REPS["kn-earthquake"]  # a quick one: this tests the checking, not the model
    check = rep.checks[0]
    wrong = rep.model_copy(update={"checks": [check.model_copy(update={"expected": check.expected + 3})]})
    monkeypatch.setattr(ops, "get_replication", lambda _id: wrong)
    report = ops.check_replication("kn-earthquake")
    assert not report.passed
    assert report.outcomes[0].actual == pytest.approx(check.expected, abs=check.abs_tol)  # the right answer


def test_a_failed_analysis_refuses(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, git_identity: tuple[str, str]) -> None:
    from latris.operations import build

    real = build.build_from_spec

    def broken(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        result.notes.append("analysis 'bn_query' not run: boom")
        return result

    monkeypatch.setattr(build, "build_from_spec", broken)
    with pytest.raises(ValueError, match="boom"):
        ops.build_replication("asia", tmp_path / "asia")


# ── Reading values from a thinned series ─────────────────────────────────────


def test_interpolate_and_peak() -> None:
    times = [float(t) for t in range(11)]
    series = [-(t - 4.3) ** 2 + 10 for t in times]
    assert ops._interpolate(times, series, 2.5) == pytest.approx(-(2.5 - 4.3) ** 2 + 10)
    t_peak, v_peak = ops._peak(times, series)
    assert t_peak == pytest.approx(4.3) and v_peak == pytest.approx(10)
    assert ops._peak(times, list(range(11))) == (10.0, 10.0)  # rising to the end: the last point
    assert ops._interpolate([0.0, 1.0], [0.0, 2.0], 0.5) == 1.0
    with pytest.raises(ValueError, match="outside the run"):
        ops._interpolate(times, series, 11)


def test_value_at_peak(git_identity: tuple[str, str]) -> None:
    report = ops.check_replication("sir-epidemic")
    at_peak = next(o for o in report.outcomes if o.id == "threshold-at-peak")
    assert at_peak.passed and at_peak.actual == pytest.approx(500_000, rel=5e-3)


def test_agrees() -> None:
    base = _check("bass-diffusion", "peak-rate")
    assert ops._agrees(base, base.expected * (1 + 5e-5))
    assert not ops._agrees(base, base.expected * (1 + 5e-4))
    assert not ops._agrees(base, float("nan"))
    flag = _check("pearl-backdoor", "x4-alone-insufficient")
    assert ops._agrees(flag, False) and not ops._agrees(flag, True)
    sets = _check("pearl-backdoor", "minimal-sets")
    assert ops._agrees(sets, [["X1", "X4"], ["X2", "X4"], ["X3", "X4"], ["X4", "X5"]])


# ── Expected values, recomputed without Latris ───────────────────────────────


def _bn_joint(
    rep_id: str, interventions: dict[str, str] | None = None, scenario: str | None = None
) -> list[tuple[dict[str, str], float]]:
    """Every joint state of the spec's network and its probability. An intervention sets a factor and drops
    its own table (graph surgery: its parents no longer matter); a scenario replaces root factors' tables."""
    spec = _spec(rep_id)["bn"]
    states = {s["node"]: s["states"] for s in spec["states"]}
    tables = {t["node"]: dict(t) for t in spec["tables"]}
    if scenario is not None:
        [scen] = [x for x in spec["scenarios"] if x["name"] == scenario]
        for entry in scen["tables"]:  # "Node=p1,p2,..." (root factors only, in these replications)
            node, probs = entry.split("=")
            assert "[" not in node
            tables[node]["probabilities"] = [float(x) for x in probs.split(",")]
    done = interventions or {}
    nodes = list(states)
    joint: list[tuple[dict[str, str], float]] = []
    for combo in itertools.product(*(states[n] for n in nodes)):
        world = dict(zip(nodes, combo, strict=True))
        if any(world[k] != v for k, v in done.items()):
            continue
        p = 1.0
        for n in nodes:
            if n in done:
                continue
            t = tables[n]
            # Rows run over the parents' states, first parent slowest; each row lists the node's states.
            row = 0
            for parent in t.get("parents", []):
                row = row * len(states[parent]) + states[parent].index(world[parent])
            p *= t["probabilities"][row * len(states[n]) + states[n].index(world[n])]
        joint.append((world, p))
    assert sum(p for _, p in joint) == pytest.approx(1.0)
    return joint


def _bn_check_value(rep_id: str, c: ReplicationCheck) -> float:
    """The check's probability by enumeration: hard evidence filters the joint states, likelihood evidence
    weights them (virtual evidence), and the result is normalised."""
    analysis = _spec(rep_id)["analyses"][c.measure.analysis]
    joint = _bn_joint(rep_id, analysis.get("interventions"), analysis.get("scenario"))
    evidence = analysis.get("evidence", {})
    likelihood = analysis.get("likelihood", {})
    weighted = []
    for w, p in joint:
        if all(w[k] == v for k, v in evidence.items()):
            for node, weights in likelihood.items():
                p *= weights[w[node]]
            weighted.append((w, p))
    return sum(p for w, p in weighted if w[c.measure.node] == c.measure.state) / sum(p for _, p in weighted)


def test_asia_by_enumeration() -> None:
    """Enumerate the joint distribution the spec's tables define and compare with every BN check."""
    for c in REPS["asia"].checks:
        # A published value is the paper's three decimals; an exact one must agree to rounding error.
        tol = c.abs_tol if c.basis == "published" else 1e-12
        assert _bn_check_value("asia", c) == pytest.approx(c.expected, abs=tol), c.id
    assert sum(c.basis == "published" for c in REPS["asia"].checks) == 22


def test_front_door_by_formula_and_surgery() -> None:
    """Pearl's front-door formula (3.29) on Table 3.1, and graph surgery on the spec's network, give each check."""
    # Table 3.1: P(x, z) and P(cancer | x, z), x = smoker, z = tar.
    p_xz = {(0, 0): 0.475, (1, 0): 0.025, (0, 1): 0.025, (1, 1): 0.475}
    cancer = {(0, 0): 0.10, (1, 0): 0.90, (0, 1): 0.05, (1, 1): 0.85}
    p_x = {x: p_xz[(x, 0)] + p_xz[(x, 1)] for x in (0, 1)}
    p_z_x = {(z, x): p_xz[(x, z)] / p_x[x] for x in (0, 1) for z in (0, 1)}

    def front_door(x: int) -> float:
        return sum(p_z_x[(z, x)] * sum(cancer[(xx, z)] * p_x[xx] for xx in (0, 1)) for z in (0, 1))

    assert front_door(1) == pytest.approx(_check("pearl-front-door", "do-smoke").expected, abs=1e-12)
    assert front_door(0) == pytest.approx(_check("pearl-front-door", "do-not-smoke").expected, abs=1e-12)
    for c in REPS["pearl-front-door"].checks:
        assert _bn_check_value("pearl-front-door", c) == pytest.approx(c.expected, abs=1e-12), c.id
    # The network reproduces Table 3.1's group sizes too.
    joint = _bn_joint("pearl-front-door")
    for (x, z), share in p_xz.items():
        smoker, tar = ("yes" if x else "no"), ("yes" if z else "no")
        got = sum(p for w, p in joint if w["Smoking"] == smoker and w["Tar deposits"] == tar)
        assert got == pytest.approx(share, abs=1e-12)


def test_korb_nicholson_cancer_by_enumeration() -> None:
    """Every published value agrees with enumeration to the book's three decimals; the three misprints don't."""
    rep = REPS["kn-cancer"]
    for c in rep.checks:
        tol = c.abs_tol if c.basis == "published" else 1e-12
        assert _bn_check_value("kn-cancer", c) == pytest.approx(c.expected, abs=tol), c.id
    misprinted = {c.id: c for c in rep.checks if c.basis == "exact"}
    assert set(misprinted) == {"s50-none-cancer", "s50-predictive-xray", "s50-predictive-dyspnoea"}
    # What the book prints for them is wrong by more than rounding.
    printed = {"s50-none-cancer": 0.174, "s50-predictive-xray": 0.311, "s50-predictive-dyspnoea": 0.222}
    for cid, value in printed.items():
        assert abs(misprinted[cid].expected - value) > 0.05, cid
    # The book's own argument: with the patient known to smoke, the smoking rate can't matter.
    s30 = {c.id.removeprefix("s30-"): c.expected for c in rep.checks if c.id.startswith("s30-predictive")}
    s50 = {c.id.removeprefix("s50-"): c.expected for c in rep.checks if c.id.startswith("s50-predictive")}
    assert s30.keys() == s50.keys()
    for k in s30:
        assert s50[k] == pytest.approx(s30[k], abs=0.001), k


@pytest.mark.parametrize("rep_id", ["kn-earthquake", "pearl-1985-holmes", "pearl-1985-detectors"])
def test_bn_replications_by_enumeration(rep_id: str) -> None:
    for c in REPS[rep_id].checks:
        assert _bn_check_value(rep_id, c) == pytest.approx(c.expected, abs=c.abs_tol), c.id


def test_holmes_by_pearls_arithmetic() -> None:
    """Pearl's own steps (p. 5, pp. 14-17), done here as he does them."""
    odds = 0.95 / 0.01 * 1e-4 / (1 - 1e-4)
    assert odds / (1 + odds) == pytest.approx(_check("pearl-1985-holmes", "alarm-burglary").expected, abs=1e-5)
    p_s = 0.95 * 1e-4 + 0.01 * (1 - 1e-4)
    p_s_e = 36 * p_s / (36 * p_s + (1 - p_s))
    assert p_s_e == pytest.approx(_check("pearl-1985-holmes", "testimony-alarm").expected, abs=5e-4)
    assert 0.7 * p_s_e == pytest.approx(_check("pearl-1985-holmes", "daughter-calls").expected, abs=1e-3)
    lam_h = (0.95 * 36 + 0.05, 0.01 * 36 + 0.99)  # (34.25, 1.35)
    p_h = lam_h[0] * 1e-4 / (lam_h[0] * 1e-4 + lam_h[1] * (1 - 1e-4))
    assert p_h == pytest.approx(_check("pearl-1985-holmes", "testimony-burglary").expected, abs=1e-5)


def _constants(rep_id: str) -> dict[str, float]:
    sd = _spec(rep_id)["sd"]
    return {v["node"]: v["value"] for v in sd["constants"] + sd["stocks"]}


def test_bass_closed_form_and_table_2() -> None:
    k = _constants("bass-diffusion")
    p, q, m = k["Innovation coefficient"], k["Imitation coefficient"], k["Market size"]
    assert (p, q, m) == (0.017206, 0.35688, 15_092_000)  # Bass (1969), Table 1, clothes dryers

    def adopters(t: float) -> float:
        e = math.exp(-(p + q) * t)
        return m * (1 - e) / (1 + q / p * e)

    for t in (5, 10, 20):
        assert _check("bass-diffusion", f"adopters-year-{t}").expected == pytest.approx(adopters(t), rel=1e-12)
    t_peak, s_peak = math.log(q / p) / (p + q), m * (p + q) ** 2 / (4 * q)
    assert _check("bass-diffusion", "peak-time").expected == pytest.approx(t_peak, rel=1e-12)
    assert _check("bass-diffusion", "peak-rate").expected == pytest.approx(s_peak, rel=1e-12)
    # Table 2 prints the same two formulas to one decimal (peak sales in millions).
    assert round(t_peak, 1) == _check("bass-diffusion", "table2-peak-time").expected == 8.1
    assert round(s_peak / 1e6, 1) == _check("bass-diffusion", "table2-peak-sales").expected / 1e6 == 1.5


def test_sir_closed_form() -> None:
    from scipy.optimize import brentq

    k = _constants("sir-epidemic")
    n = k["Population"]
    r0 = k["Contact rate"] / k["Recovery rate"]
    s0, i0 = k["Susceptible"] / n, k["Infectious"] / n
    s_inf = brentq(lambda s: math.log(s / s0) - r0 * (s - s0 - i0), 1e-12, s0 - 1e-12)
    assert _check("sir-epidemic", "final-size").expected == pytest.approx(n * (1 - s_inf), rel=1e-9)
    i_max = i0 + s0 - (1 + math.log(r0 * s0)) / r0
    assert _check("sir-epidemic", "peak-prevalence").expected == pytest.approx(n * i_max, rel=1e-12)
    # Kermack & McKendrick's threshold: infections peak when the susceptible fall to l/κ, here N/R₀.
    assert _check("sir-epidemic", "threshold-at-peak").expected == n / r0


def test_lotka_volterra_closed_form() -> None:
    k = _constants("lotka-volterra")
    r, p, e, m = k["Prey growth rate"], k["Predation rate"], k["Conversion efficiency"], k["Predator mortality"]
    x0, y0 = k["Prey"], k["Predators"]
    h0 = m * math.log(x0) - e * p * x0 + r * math.log(y0) - p * y0
    for c in REPS["lotka-volterra"].checks:
        if c.id.startswith("conserved-"):
            assert c.expected == pytest.approx(h0, rel=1e-12), c.id
    assert _check("lotka-volterra", "prey-cycle-mean").expected == pytest.approx(m / (e * p), rel=1e-12)
    assert _check("lotka-volterra", "predator-cycle-mean").expected == pytest.approx(r / p, rel=1e-12)


def test_local_peaks() -> None:
    times = [i * 0.1 for i in range(200)]
    series = [math.sin(t) for t in times]
    peaks = ops._local_peaks(times, series)
    assert peaks[:3] == pytest.approx([math.pi / 2, 5 * math.pi / 2, 9 * math.pi / 2], abs=1e-3)


def _digraph(rep_id: str) -> nx.DiGraph:
    g = nx.DiGraph()
    g.add_nodes_from(f["label"] for f in _spec(rep_id)["factors"])
    g.add_edges_from((link["from"], link["to"]) for link in _spec(rep_id)["links"])
    return g


def _backdoor(g: nx.DiGraph, x: str, y: str, z: set[str]) -> bool:
    if z & nx.descendants(g, x):
        return False
    cut = g.copy()
    cut.remove_edges_from(list(g.out_edges(x)))
    return bool(nx.is_d_separator(cut, {x}, {y}, z))


def test_pearl_by_exhaustive_search() -> None:
    g = _digraph("pearl-backdoor")
    for c in REPS["pearl-backdoor"].checks:
        if c.measure.kind == "dag_adjustment_valid":
            assert _backdoor(g, c.measure.exposure, c.measure.outcome, set(c.measure.adjust_for)) is c.expected, c.id
    set_checks = [c for c in REPS["pearl-backdoor"].checks if c.measure.kind == "dag_adjustment_sets"]
    assert len(set_checks) == 2
    for c in set_checks:
        x, y = c.measure.exposure, c.measure.outcome
        candidates = sorted(set(g) - {x, y} - nx.descendants(g, x))
        valid = [
            set(z) for size in range(len(candidates) + 1)
            for z in itertools.combinations(candidates, size) if _backdoor(g, x, y, set(z))
        ]
        minimal = sorted(sorted(z) for z in valid if not any(other < z for other in valid))
        assert c.expected == minimal, c.id
    # One check has minimal sets of different sizes, so a search that stops at the first size fails it.
    assert any(len({len(s) for s in c.expected}) > 1 for c in set_checks)


def test_sprinkler_by_networkx() -> None:
    g = _digraph("pearl-sprinkler")
    for c in REPS["pearl-sprinkler"].checks:
        got = nx.is_d_separator(g, set(c.measure.x), set(c.measure.y), set(c.measure.given))
        assert got is c.expected, c.id


def test_pearl_1985_blocking_by_networkx() -> None:
    g = _digraph("pearl-1985-blocking")
    for c in REPS["pearl-1985-blocking"].checks:
        got = nx.is_d_separator(g, set(c.measure.x), set(c.measure.y), set(c.measure.given))
        assert got is c.expected, c.id


def test_kosko_by_path_enumeration() -> None:
    """Axelrod's sign rule as Kosko states it, over every simple path; centrality as in his Appendix."""
    spec = _spec("kosko-kissinger")
    sign = {(link["from"], link["to"]): link["polarity"] for link in spec["links"]}
    g = _digraph("kosko-kissinger")
    for c in REPS["kosko-kissinger"].checks:
        if c.measure.kind == "effect_sign":
            signs = {
                "-" if sum(sign[(a, b)] == "-" for a, b in zip(path, path[1:], strict=False)) % 2 else "+"
                for path in nx.all_simple_paths(g, c.measure.source, c.measure.target)
            }
            assert (signs.pop() if len(signs) == 1 else "ambiguous") == c.expected, c.id
        else:
            assert g.in_degree(c.measure.node) + g.out_degree(c.measure.node) == c.expected, c.id


def test_dagitty_examples_by_exhaustive_search() -> None:
    import re

    spec = _spec("dagitty-examples")
    g = _digraph("dagitty-examples")
    assert {link["from"] for link in spec["links"]} | {link["to"] for link in spec["links"]} <= set(g)
    for c in REPS["dagitty-examples"].checks:
        x, y = c.measure.exposure, c.measure.outcome
        part = g.subgraph(next(comp for comp in nx.weakly_connected_components(g) if x in comp))
        cands = sorted(set(part) - {x, y} - nx.descendants(part, x))
        valid = [
            set(z) for k in range(len(cands) + 1) for z in itertools.combinations(cands, k)
            if _backdoor(nx.DiGraph(part), x, y, set(z))
        ]
        assert sorted(sorted(z) for z in valid if not any(o < z for o in valid)) == c.expected, c.id
    assert re.search(r"#84", (ops.REPLICATIONS_DIR / "dagitty-examples" / "replication.yaml").read_text(encoding="utf-8"))


def _chancellor_by_hand() -> dict[str, tuple[float, float]]:
    """The Markov cohort, run by hand from the spec: in each cycle, a strategy's own value for that cycle if it
    has one, else the shared value; the cohort counted at the end of each cycle, discounted from there."""
    import numpy as np

    spec = _spec("chancellor-hiv")["markov"]
    settings = spec["settings"]
    assert settings["count_at"] == "end" and not settings["half_cycle_correction"]
    states = [e["node"] for e in spec["elements"] if e["type"] == "state"]
    idx = {s: i for i, s in enumerate(states)}

    def applies(entry: dict[str, Any], strategy: str, cycle: int) -> bool:
        return entry.get("strategy") in (None, strategy) and (entry.get("from_cycle") or 1) <= cycle <= (
            entry.get("to_cycle") or cycle)

    def value(entries: list[dict[str, Any]], key: str, match: str, strategy: str, cycle: int) -> float | None:
        mine = [e for e in entries if e[key] == match and applies(e, strategy, cycle)]
        own = [e for e in mine if e.get("strategy") == strategy]
        pick = own or [e for e in mine if e.get("strategy") is None]
        return pick[0][field] if pick and (field := ("probability" if key == "link" else "cost")) in pick[0] else None

    results = {}
    for strategy in ("Monotherapy", "Combination therapy"):
        x = np.zeros(len(states))
        x[idx["CD4 200-500"]] = 1.0
        c = ly = 0.0
        for cycle in range(1, settings["num_cycles"] + 1):
            matrix = np.zeros((len(states), len(states)))
            for link in {t["link"] for t in spec["transitions"]}:
                a, b = (s.strip() for s in link.split("->"))
                matrix[idx[a], idx[b]] = value(spec["transitions"], "link", link, strategy, cycle) or 0.0
            for i in range(len(states)):
                matrix[i, i] = 1 - matrix[i].sum()
            x = x @ matrix
            cost = np.array([value(spec["rewards"], "state", s, strategy, cycle) or 0.0 for s in states])
            utility = np.array([next((r["utility"] for r in spec["rewards"] if r["state"] == s and "utility" in r
                                      and r.get("strategy") is None), 0.0) for s in states])
            c += x @ cost / (1 + settings["discount_rate"]) ** cycle
            ly += x @ utility
        results[strategy] = (c, ly)
    return results


def test_chancellor_by_cohort_calculation() -> None:
    (cm, lm), (cc, lc) = _chancellor_by_hand().values()
    for check_id, mine in (("mono-cost", cm), ("mono-ly", lm), ("comb-cost", cc), ("comb-ly", lc),
                           ("icer", (cc - cm) / (lc - lm))):
        assert _check("chancellor-hiv", check_id).expected == pytest.approx(mine, rel=1e-12), check_id
    for check_id, mine in (("mono-ly-published", lm), ("mono-cost-published", cm), ("comb-ly-published", lc),
                           ("icer-published", (cc - cm) / (lc - lm))):
        c = _check("chancellor-hiv", check_id)
        assert abs(mine - c.expected) <= c.abs_tol, check_id  # Briggs's totals, by hand from the same inputs


def _sick_sicker_by_hand() -> tuple[Any, Any, dict[str, tuple[Any, list[float], list[float]]]]:
    """The Sick-Sicker cohort from the paper's published rates (its Table 2 and code), not from the spec: each
    rate r a probability 1 − exp(−r), moves between living states conditional on surviving the year. Returns
    the two transition matrices (states Healthy, Sick, Sicker, Dead), and each strategy's trace, costs and
    utilities."""
    import numpy as np

    p = lambda r: 1 - math.exp(-r)  # noqa: E731
    p_hd, p_hs1, p_s1h, p_s1s2 = p(0.002), p(0.15), p(0.5), p(0.105)
    p_s1d, p_s2d, p_s1s2_b = p(0.002 * 3), p(0.002 * 10), p(0.105 * 0.6)

    def matrix(progression: float) -> Any:
        return np.array([[(1 - p_hd) * (1 - p_hs1), (1 - p_hd) * p_hs1, 0, p_hd],
                         [(1 - p_s1d) * p_s1h, (1 - p_s1d) * (1 - p_s1h - progression), (1 - p_s1d) * progression, p_s1d],
                         [0, 0, 1 - p_s2d, p_s2d],
                         [0, 0, 0, 1]])

    def trace(m: Any) -> Any:
        rows = [np.array([1.0, 0, 0, 0])]
        for _ in range(75):
            rows.append(rows[-1] @ m)
        return np.array(rows)

    soc, b = matrix(p_s1s2), matrix(p_s1s2_b)
    t0, tb = trace(soc), trace(b)
    a_cost, b_cost = 12000, 13000  # treatment B at $13,000 (text and code; Table 2's $12,000 is an erratum)
    return soc, b, {
        "Standard of care": (t0, [2000, 4000, 15000, 0], [1, 0.75, 0.5, 0]),
        "Strategy A": (t0, [2000, 4000 + a_cost, 15000 + a_cost, 0], [1, 0.95, 0.5, 0]),
        "Strategy B": (tb, [2000, 4000 + b_cost, 15000 + b_cost, 0], [1, 0.75, 0.5, 0]),
        "Strategy AB": (tb, [2000, 4000 + a_cost + b_cost, 15000 + a_cost + b_cost, 0], [1, 0.95, 0.5, 0]),
    }


def _icers(strategies: dict[str, Any], weights: Any) -> tuple[int, int]:
    """B against standard of care and AB against B, rounded to the dollar, with each time point's weight."""
    tot = {s: (float(t @ c @ weights), float(t @ u @ weights)) for s, (t, c, u) in strategies.items()}
    (cs, qs), (cb, qb), (cab, qab) = tot["Standard of care"], tot["Strategy B"], tot["Strategy AB"]
    return round((cb - cs) / (qb - qs)), round((cab - cb) / (qab - qb))


def test_sick_sicker_by_cohort_calculation() -> None:
    import numpy as np

    rep = "darth-sick-sicker"
    soc_m, b_m, strategies = _sick_sicker_by_hand()
    order = ["Healthy", "Sick", "Sicker", "Dead"]
    # The spec holds the same probabilities.
    spec = _spec(rep)["markov"]
    for t in spec["transitions"]:
        a, z = (s.strip() for s in t["link"].split("->"))
        m = b_m if t.get("strategy") in ("Strategy B", "Strategy AB") else soc_m
        assert t["probability"] == pytest.approx(m[order.index(a), order.index(z)], rel=1e-12), t["link"]
    # Table 3: the published trace, to three decimals.
    t0 = strategies["Standard of care"][0]
    for c in REPS[rep].checks:
        if (m := re.fullmatch(r"(soc|a)-cycle-(\d)-(\w+)", c.id)):
            assert round(t0[int(m[2]), order.index(m[3].capitalize())], 3) == pytest.approx(c.expected, abs=1e-12), c.id
    # The paper's Table 4, with the weights its code used then (by position: 1/3, 2/3, 4/3, ..., 1/3), to its
    # rounding: this confirms the inputs, though Latris can't count that way.
    t = np.arange(76)
    d = 1.03 ** -t
    w = np.where(t % 2 == 1, 2 / 3, 4 / 3)
    w[0] = w[-1] = 1 / 3
    table_4 = {"Standard of care": (151580, 20.711), "Strategy A": (284805, 21.499),
               "Strategy B": (259100, 22.184), "Strategy AB": (378875, 23.137)}
    for s, (trace, cost, util) in strategies.items():
        assert round(float(trace @ cost @ (d * w))) == table_4[s][0], s
        assert round(float(trace @ util @ (d * w)), 3) == table_4[s][1], s
    assert _icers(strategies, d * w) == (72988, 125764)  # Table 5
    # The authors' corrected weights (their code from v0.3.0: Simpson's 1/3 rule by time over cycles 0-72, the 3/8
    # rule over 72-75) give the before/after table in their NEWS.md, to its rounding.
    w = np.zeros(76)
    w[:73] = np.where(np.arange(73) % 2 == 1, 4 / 3, 2 / 3)
    w[0] = w[72] = 1 / 3
    w[72:] += [3 / 8, 9 / 8, 9 / 8, 3 / 8]
    assert w.sum() == pytest.approx(75)
    fixed = {"Standard of care": (152282, 21.03), "Strategy A": (285889, 21.83),
             "Strategy B": (260222, 22.50), "Strategy AB": (380378, 23.46)}
    for s, (trace, cost, util) in strategies.items():
        assert round(float(trace @ cost @ (d * w))) == fixed[s][0], s
        assert round(float(trace @ util @ (d * w)), 2) == fixed[s][1], s
    assert _icers(strategies, d * w) == (73279, 125302)
    # Latris's counting: half-cycle correction, the mean of each cycle's start and end, discounted at its middle.
    mid = 1.03 ** -(np.arange(1, 76) - 0.5)
    tot = {}
    for s, (trace, cost, util) in strategies.items():
        occ = (trace[:-1] + trace[1:]) / 2
        tot[s] = (float(occ @ cost @ mid), float(occ @ util @ mid))
    for s, tag in (("Standard of care", "soc"), ("Strategy A", "a"), ("Strategy B", "b"), ("Strategy AB", "ab")):
        assert _check(rep, f"{tag}-cost").expected == pytest.approx(tot[s][0], rel=1e-12), s
        assert _check(rep, f"{tag}-qaly").expected == pytest.approx(tot[s][1], rel=1e-12), s
    # The frontier, by hand: A costs more than B for fewer QALYs; B against SoC, AB against B.
    (cs, qs), (ca, qa), (cb, qb), (cab, qab) = tot.values()
    assert cs < cb < cab and qs < qb < qab  # SoC, B, AB: each costs more and gains more than the one before
    assert (cb - cs) / (qb - qs) < (cab - cb) / (qab - qb)  # no extended dominance of B
    assert ca > cb and qa < qb  # A costs more than B for fewer QALYs
    frontier = {"Standard of care": ("frontier", None), "Strategy B": ("frontier", "Standard of care"),
                "Strategy AB": ("frontier", "Strategy B"), "Strategy A": ("dominated", "Strategy B")}
    assert _check(rep, "b-on-frontier").expected == frontier["Strategy B"][0]
    assert _check(rep, "ab-on-frontier").expected == frontier["Strategy AB"][0]
    assert _check(rep, "a-dominated").expected == frontier["Strategy A"][0]
    assert _check(rep, "b-versus-soc").expected == frontier["Strategy B"][1]
    assert _check(rep, "ab-versus-b").expected == frontier["Strategy AB"][1]
    frontier_checks = {c.id for c in REPS[rep].checks if c.measure.kind == "result_value"
                       and c.measure.path.startswith("incremental") and not c.measure.path.endswith(".icer")}
    assert frontier_checks == {"b-on-frontier", "ab-on-frontier", "a-dominated", "b-versus-soc", "ab-versus-b"}
    # Every check of the manifest is one of those recomputed above.
    recomputed = frontier_checks | {"b-icer", "ab-icer"} | {f"{t}-{m}" for t in ("soc", "a", "b", "ab") for m in ("cost", "qaly")}
    trace_checks = {c.id for c in REPS[rep].checks if re.fullmatch(r"(soc|a)-cycle-(\d)-(\w+)", c.id)}
    assert len(trace_checks) == 24 and {c.id for c in REPS[rep].checks} == recomputed | trace_checks
    assert _check(rep, "b-icer").expected == pytest.approx((cb - cs) / (qb - qs), rel=1e-12)
    assert _check(rep, "ab-icer").expected == pytest.approx((cab - cb) / (qab - qb), rel=1e-12)


def test_texaco_pennzoil_by_rollback() -> None:
    court = 0.2 * 10.3 + 0.5 * 5 + 0.3 * 0
    assert _check("texaco-pennzoil", "ev-court").expected == pytest.approx(court)
    assert _check("texaco-pennzoil", "ev-counteroffer").expected == pytest.approx(0.17 * 5 + 0.5 * court + 0.33 * max(3, court))
    assert court > 3 and _check("texaco-pennzoil", "reply").expected == "Refuse"


def _grounded(arguments: set[str], attacks: set[tuple[str, str]]) -> dict[str, str]:
    """Dung's grounded labelling: the least fixed point, by iterating in/out from the unattacked arguments."""
    label: dict[str, str] = {}
    changed = True
    while changed:
        changed = False
        for a in arguments - set(label):
            attackers = {x for x, y in attacks if y == a}
            if all(label.get(x) == "out" for x in attackers):
                label[a], changed = "in", True
            elif any(label.get(x) == "in" for x in attackers):
                label[a], changed = "out", True
    return {a: label.get(a, "undecided") for a in arguments}


@pytest.mark.parametrize("rep_id", ["dung-grounded", "dung-nixon-diamond"])
def test_dung_by_grounded_labelling(rep_id: str) -> None:
    spec = _spec(rep_id)["argument_map"]
    arguments = {e["node"] for e in spec["elements"]}
    attacks = {tuple(x.strip() for x in ln["link"].split("->")) for ln in spec["links"] if ln["relation"] == "attacks"}
    labels = _grounded(arguments, attacks)
    conclusion = next(e["node"] for e in spec["elements"] if e["type"] == "conclusion")
    supports = [ln for ln in spec["links"] if ln["relation"] == "supports"]
    if supports:  # the conclusion rests on its one supporting premise, and is also attacked
        premise = supports[0]["link"].split("->")[0].strip()
        attackers = {x for x, y in attacks if y == conclusion}
        if any(labels[x] == "in" for x in attackers):
            labels[conclusion] = "out"
        elif labels[premise] == "in" and all(labels[x] == "out" for x in attackers):
            labels[conclusion] = "in"
        else:
            labels[conclusion] = "undecided"
    for c in REPS[rep_id].checks:
        m = re.search(r"claims\[claim=(.+)\]\.status", c.measure.path)
        assert labels[m.group(1) if m else conclusion] == c.expected, c.id


def test_pressure_tank_by_enumeration() -> None:
    spec = _spec("nureg-pressure-tank")["ft"]
    p = {e["node"]: e["probability"] for e in spec["probabilities"]}
    t, k2, s, s1, k1, r = (
        "Tank ruptures (primary)", "K2 contacts fail to open", "Pressure switch fails closed", "S1 fails closed",
        "K1 contacts fail to open", "Timer relay fails to time out",
    )
    cuts = [[t], [k2], [s, s1], [s, k1], [s, r]]
    exact = 0.0
    for bits in itertools.product([0, 1], repeat=6):
        world = dict(zip([t, k2, s, s1, k1, r], bits, strict=True))
        pr = math.prod(p[e] if world[e] else 1 - p[e] for e in world)
        if any(all(world[e] for e in c) for c in cuts):
            exact += pr
    assert _check("nureg-pressure-tank", "top-exact").expected == pytest.approx(exact, rel=1e-12)
    assert _check("nureg-pressure-tank", "top-rare-event").expected == pytest.approx(
        sum(math.prod(p[e] for e in c) for c in cuts), rel=1e-12
    )
    assert sorted(map(sorted, _check("nureg-pressure-tank", "minimal-cut-sets").expected)) == sorted(map(sorted, cuts))
    # Fussell-Vesely: the share of P(top) lost when the event can't happen. The handbook's 14% and 86%.
    for check_id, event in (("importance-t", t), ("importance-k2", k2)):
        without = 1 - math.prod(1 - math.prod(p[e] for e in c) for c in cuts if event not in c)
        assert abs((exact - without) / exact - _check("nureg-pressure-tank", check_id).expected) <= 0.005


def _minimal_cut_sets(top: str, gates: dict[str, tuple[str, list[str]]], basics: list[str]) -> list[set[str]]:
    """Every minimal set of basic events that makes ``top`` happen, by enumerating all 2^n states."""

    def happens(node: str, failed: set[str]) -> bool:
        if node not in gates:
            return node in failed
        gate, inputs = gates[node]
        return (all if gate == "and" else any)(happens(i, failed) for i in inputs)

    cuts = [set(c) for n in range(1, len(basics) + 1) for c in itertools.combinations(basics, n)
            if happens(top, set(c))]
    return [c for c in cuts if not any(o < c for o in cuts)]


def test_three_motor_by_enumeration() -> None:
    spec = _spec("nureg-three-motor")
    kinds = {e["node"]: e["type"] for e in spec["ft"]["events"]}
    inputs: dict[str, list[str]] = {}
    for link in spec["links"]:
        inputs.setdefault(link["to"], []).append(link["from"])
    gates = {g["node"]: (g["gate"], inputs[g["node"]]) for g in spec["ft"]["gates"]}
    top = next(n for n, k in kinds.items() if k == "top_event")
    cuts = _minimal_cut_sets(top, gates, [n for n, k in kinds.items() if k == "basic_event"])
    assert sorted(map(sorted, cuts)) == sorted(map(sorted, _check("nureg-three-motor", "minimal-cut-sets").expected))
    assert len(cuts) == _check("nureg-three-motor", "cut-set-count").expected
    assert sum(len(c) == 4 for c in cuts) == _check("nureg-three-motor", "by-order-4").expected


def test_hernan_nhefs_by_least_squares() -> None:
    """Hernán & Robins's outcome regression solved with numpy: the estimate, the HC3 interval (analysis 0) and
    the model-based one (analysis 1, the book's)."""
    import numpy as np
    import pandas as pd
    from scipy.stats import t as student_t

    analysis, model_based = _spec("hernan-nhefs")["analyses"]
    assert model_based["se"] == "model" and {k: v for k, v in model_based.items() if k != "se"} == analysis
    cols = analysis["columns"]
    data = pd.read_csv(ops.data_files("hernan-nhefs")[0]).dropna()
    assert len(data) == _check("hernan-nhefs", "n").expected
    y = data[cols[analysis["outcome"]]].to_numpy(float)

    def fit(terms: list[str]) -> tuple[float, float]:
        X = np.column_stack([np.ones(len(data)), *(data[cols[t]].to_numpy(float) for t in terms)])
        beta = np.linalg.lstsq(X, y, rcond=None)[0]
        bread = np.linalg.inv(X.T @ X)
        h = np.einsum("ij,jk,ik->i", X, bread, X)  # leverages
        meat = X.T @ (X * ((y - X @ beta) / (1 - h))[:, None] ** 2)
        return float(beta[1]), float(np.sqrt((bread @ meat @ bread)[1, 1]))  # HC3 (MacKinnon & White 1985)

    def classical(terms: list[str]) -> tuple[float, float]:
        """The estimate's 95% interval from model-based errors: sigma^2 (X'X)^-1, t on n - k degrees of freedom."""
        X = np.column_stack([np.ones(len(data)), *(data[cols[t]].to_numpy(float) for t in terms)])
        beta = np.linalg.lstsq(X, y, rcond=None)[0]
        dof = len(y) - X.shape[1]
        sigma2 = float(((y - X @ beta) ** 2).sum()) / dof
        half = float(student_t.ppf(0.975, dof)) * math.sqrt(sigma2 * np.linalg.inv(X.T @ X)[1, 1])
        return float(beta[1]) - half, float(beta[1]) + half

    low, high = classical([analysis["treatment"], *analysis["adjust"]])
    assert _check("hernan-nhefs", "model-ci-low-exact").expected == pytest.approx(low, rel=1e-10)
    assert _check("hernan-nhefs", "model-ci-high-exact").expected == pytest.approx(high, rel=1e-10)
    assert (round(low, 1), round(high, 1)) == (_check("hernan-nhefs", "model-ci-low").expected,
                                               _check("hernan-nhefs", "model-ci-high").expected)  # (2.6, 4.3)
    low, high = classical([analysis["treatment"]])
    assert (round(low, 1), round(high, 1)) == (_check("hernan-nhefs", "unadjusted-ci-low").expected,
                                               _check("hernan-nhefs", "unadjusted-ci-high").expected)  # (1.7, 3.4)

    est, se = fit([analysis["treatment"], *analysis["adjust"]])
    assert _check("hernan-nhefs", "effect-exact").expected == pytest.approx(est, rel=1e-10)
    assert _check("hernan-nhefs", "ci-low").expected == pytest.approx(est - 1.959963984540054 * se, rel=1e-6)
    assert _check("hernan-nhefs", "ci-high").expected == pytest.approx(est + 1.959963984540054 * se, rel=1e-6)
    assert round(est, 1) == _check("hernan-nhefs", "effect").expected  # the book's 3.5
    assert round(fit([analysis["treatment"]])[0], 1) == _check("hernan-nhefs", "unadjusted").expected  # its 2.5


def test_ishigami_closed_form() -> None:
    a, b, pi = 7.0, 0.1, math.pi
    v = a * a / 8 + b * pi**4 / 5 + b * b * pi**8 / 18 + 0.5
    v1, v2, v13 = 0.5 * (1 + b * pi**4 / 5) ** 2, a * a / 8, 8 * b * b * pi**8 / 225
    exact = {"s1-x1": v1 / v, "st-x1": (v1 + v13) / v, "s1-x2": v2 / v, "st-x2": v2 / v, "s1-x3": 0.0,
             "st-x3": v13 / v, "mean": a / 2, "variance": v}
    for cid, value in exact.items():
        assert _check("ishigami", cid).expected == pytest.approx(value, rel=1e-12, abs=1e-15), cid
    # The published rounded values (Saltelli et al. 2008): S1 = 0.3139, 0.4424, 0; ST = 0.5576, 0.4424, 0.2437.
    assert [round(exact[k], 4) for k in ("s1-x1", "s1-x2", "st-x1", "st-x3")] == [0.3139, 0.4424, 0.5576, 0.2437]


def test_manning_closed_form() -> None:
    values = {v["node"]: v["value"] for v in _spec("manning-channel")["equation_model"]["values"]}
    area = values["Channel width"] * values["Flow depth"]
    radius = area / (values["Channel width"] + 2 * values["Flow depth"])
    velocity = radius ** (2 / 3) * math.sqrt(values["Bed slope"]) / values["Roughness"]
    assert _check("manning-channel", "velocity").expected == pytest.approx(velocity, rel=1e-12)
    assert _check("manning-channel", "discharge").expected == pytest.approx(velocity * area, rel=1e-12)


def test_van_evera_by_bayes() -> None:
    for t in _spec("van-evera-tests")["toc"]["tests"]:
        ratio = t["p_if_true"] / t["p_if_false"] if t["found"] else (1 - t["p_if_true"]) / (1 - t["p_if_false"])
        slug = t["name"].replace(" ", "-")
        assert _check("van-evera-tests", f"posterior-{slug}").expected == pytest.approx(ratio / (1 + ratio), abs=1e-12)
        certain, unique = t["p_if_true"] >= 0.8, t["p_if_false"] <= 0.2
        kind = {(True, True): "doubly decisive", (True, False): "hoop", (False, True): "smoking gun",
                (False, False): "straw in the wind"}[(certain, unique)]
        assert _check("van-evera-tests", f"type-{slug}").expected == kind == t["name"]


def test_result_value_paths() -> None:
    payload = {"a": {"b": 2}, "rows": [{"k": "x", "v": 1}, {"k": "y", "v": 2}], "sets": [{"e": ["p"]}, {"e": ["q", "r"]}]}
    assert ops._at_path(payload, "a.b") == 2.0
    assert ops._at_path(payload, "rows[k=y].v") == 2.0
    assert ops._at_path(payload, "sets[*].e") == [["p"], ["q", "r"]]
    keyed = {"labels": {"node_1": "Stock A"}, "end": {"node_1": {"mean": 3}}}
    assert ops._at_path(keyed, "end.@stock a.mean") == 3.0
    with pytest.raises(ValueError, match="no factor"):
        ops._at_path(keyed, "end.@Stock B.mean")
    with pytest.raises(ValueError, match="nothing for"):
        ops._at_path({"labels": {"node_2": "Stock B"}, "end": {}}, "end.@Stock B.mean")
    with pytest.raises(ValueError, match="no 'c'"):
        ops._at_path(payload, "a.c")
    with pytest.raises(ValueError, match="0 items"):
        ops._at_path(payload, "rows[k=z].v")


def test_archetype_loops_by_networkx() -> None:
    spec = _spec("system-archetypes")
    sign = {(link["from"], link["to"]): link["polarity"] for link in spec["links"]}
    g = _digraph("system-archetypes")
    components = list(nx.weakly_connected_components(g))
    assert len(components) == 9  # one per archetype
    for c in REPS["system-archetypes"].checks:
        part = next(comp for comp in components if c.measure.component_of in comp)
        counts = {"R": 0, "B": 0}
        for cycle in nx.simple_cycles(g.subgraph(part)):
            negatives = sum(sign[(a, b)] == "-" for a, b in zip(cycle, cycle[1:] + cycle[:1], strict=True))
            counts["B" if negatives % 2 else "R"] += 1
        assert counts[c.measure.polarity] == c.expected, c.id


def test_heuer_by_counting_inconsistencies() -> None:
    """Heuer's matrix scored by hand: I counts 1, II counts 2; the leading hypothesis has the fewest."""
    ratings = _spec("heuer-ach")["ach"]["ratings"]
    weight = {"C": 0, "I": 1, "II": 2}
    score: dict[str, int] = {}
    by_item: dict[str, set[str]] = {}
    for r in ratings:
        score[r["hypothesis"]] = score.get(r["hypothesis"], 0) + weight[r["rating"]]
        by_item.setdefault(r["item"], set()).add(r["rating"])
    for c in REPS["heuer-ach"].checks:
        if c.id.startswith("inconsistency-"):
            hypothesis = c.measure.path.split("=", 1)[1].split("]", 1)[0]
            assert score[hypothesis] == c.expected, c.id
    best = min(score.values())
    assert _check("heuer-ach", "leading").expected == [[h for h, v in score.items() if v == best]]
    assert _check("heuer-ach", "non-diagnostic").expected == [[i for i, v in by_item.items() if len(v) == 1]]


def test_bernal_by_iteratively_reweighted_least_squares() -> None:
    """Bernal et al.'s three models fitted in numpy: Poisson by IRLS, the quasi-Poisson interval scaled by the
    Pearson dispersion, Fourier terms over 12 months."""
    import numpy as np
    import pandas as pd

    data = pd.read_csv(ops.data_files("bernal-its")[0])
    analyses = _spec("bernal-its")["analyses"]
    y = data["aces"].to_numpy(float)
    log_off = np.log(data[analyses[0]["offset"]].to_numpy(float))
    k = np.arange(len(data), dtype=float)
    step = (data["time"] >= analyses[0]["at"]).to_numpy(float)

    def fit(a: dict[str, Any]) -> tuple[float, float, float, float, float]:
        cols = [np.ones_like(k), k, step]
        for j in range(1, (a.get("seasons") or 0) + 1):
            cols += [np.sin(2 * np.pi * j * k / a["period"]), np.cos(2 * np.pi * j * k / a["period"])]
        X = np.column_stack(cols)
        beta = np.zeros(X.shape[1])
        beta[0] = math.log(y.mean()) - log_off.mean()
        for _ in range(100):
            mu = np.exp(X @ beta + log_off)
            step_ = np.linalg.solve(X.T @ (X * mu[:, None]), X.T @ (y - mu))
            beta += step_
            if np.abs(step_).max() < 1e-12:
                break
        mu = np.exp(X @ beta + log_off)
        dispersion = float(((y - mu) ** 2 / mu).sum() / (len(y) - X.shape[1]))
        scale = dispersion if a["family"] == "quasi_poisson" else 1.0
        se = math.sqrt(np.linalg.inv(X.T @ (X * mu[:, None]))[2, 2] * scale)
        z = 1.959963984540054
        p = math.erfc(abs(beta[2] / se) / math.sqrt(2))
        return math.exp(beta[2]), math.exp(beta[2] - z * se), math.exp(beta[2] + z * se), p, dispersion

    results = [fit(a) for a in analyses]
    assert analyses[0]["impact_model"] == "level" and len(data) == _check("bernal-its", "months").expected
    for c in REPS["bernal-its"].checks:
        field = {"effect.estimate": 0, "effect.ci_low": 1, "effect.ci_high": 2, "effect.p": 3,
                 "fit.dispersion": 4}.get(c.measure.path)
        if field is None:
            continue
        mine = results[c.measure.analysis][field]
        if c.basis == "exact":
            assert c.expected == pytest.approx(mine, rel=1e-9), c.id
        else:  # the published figure is what this fit gives, rounded
            assert abs(mine - c.expected) <= max(c.abs_tol, c.rel_tol * abs(c.expected)), c.id


def _alarm_network() -> dict[str, tuple[list[str], list[str], dict[tuple[str, ...], Any]]]:
    """The published ALARM network (bnlearn's alarm.bif, as pgmpy bundles it): per node its states, its parents
    and its table, one distribution per parent-state combination."""
    import gzip
    import os

    import pgmpy
    from pgmpy.readwrite import BIFReader

    path = os.path.join(os.path.dirname(pgmpy.__file__), "utils", "example_models", "alarm.bif.gz")
    model = BIFReader(string=gzip.decompress(Path(path).read_bytes()).decode()).get_model()
    out = {}
    for cpd in model.get_cpds():
        states = cpd.state_names
        parents = list(cpd.variables[1:])
        combos = list(itertools.product(*[states[p] for p in parents])) if parents else [()]
        out[cpd.variable] = (list(states[cpd.variable]), parents,
                             {c: cpd.get_values()[:, j] for j, c in enumerate(combos)})
    return out


def _alarm_sample(net, n: int = 20_000, seed: int = 1989):
    """Forward sampling in numpy: each node in topological order, its state by inverse CDF of one uniform draw."""
    import numpy as np
    import pandas as pd

    order: list[str] = []  # one sweep after another in name order, each node as soon as its parents are in
    while len(order) < len(net):
        for v in sorted(net):
            if v not in order and all(p in order for p in net[v][1]):
                order.append(v)
    rng = np.random.default_rng(seed)
    data: dict[str, Any] = {}
    for v in order:
        states, parents, table = net[v]
        u = rng.random(n)
        keys = list(zip(*(data[p] for p in parents), strict=True)) if parents else [()] * n
        idx = np.empty(n, dtype=int)
        for combo in set(keys):
            rows = np.array([k == combo for k in keys])
            idx[rows] = np.minimum(np.searchsorted(np.cumsum(table[combo]), u[rows], side="right"), len(states) - 1)
        data[v] = np.array(states, dtype=object)[idx]
    return pd.DataFrame({v: data[v] for v in sorted(net)})


def test_alarm_by_counting_a_sample_drawn_again():
    """The shipped cases are the network's own (drawn again here, they match); each published check is the
    network's probability, within its stated tolerance of the sample's frequency; each exact check is that
    frequency."""
    import gzip
    import io

    import pandas as pd

    net = _alarm_network()
    (shipped,) = ops.data_files("alarm-learning")
    data = pd.read_csv(io.BytesIO(gzip.decompress(shipped.read_bytes())), dtype=str, keep_default_na=False)
    pd.testing.assert_frame_equal(data, _alarm_sample(net).astype(str), check_dtype=False)
    spec = _spec("alarm-learning")
    assert {f["label"] for f in spec["factors"]} == set(net)
    assert sorted((lk["from"], lk["to"]) for lk in spec["links"]) == sorted(
        (p, v) for v, (_, ps, _) in net.items() for p in ps)
    assert {s["node"]: s["states"] for s in spec["bn"]["states"]} == {v: net[v][0] for v in net}
    for c in REPS["alarm-learning"].checks:
        given = spec["analyses"][c.measure.analysis].get("evidence", {})
        rows = data
        for node, state in given.items():
            rows = rows[rows[node] == state]
        frequency = float((rows[c.measure.node] == c.measure.state).mean())
        if c.basis == "exact":
            assert c.expected == pytest.approx(frequency, rel=1e-12), c.id
            continue
        states, parents, table = net[c.measure.node]
        assert sorted(given) == sorted(parents), c.id  # the evidence is exactly the node's parents
        true = float(table[tuple(given[p] for p in parents)][states.index(c.measure.state)])
        assert c.expected == pytest.approx(true), c.id
        assert abs(frequency - true) <= c.abs_tol, c.id  # the sample is within the stated tolerance
        assert c.abs_tol >= 4 * math.sqrt(true * (1 - true) / len(rows)) - 1e-12, c.id  # four standard errors


def _lynx_hare_fit() -> tuple[list[str], Any]:
    """The Lotka-Volterra model fitted to the pelts by log-scale least squares with scipy alone."""
    import numpy as np
    import pandas as pd
    from scipy.integrate import solve_ivp
    from scipy.optimize import least_squares

    spec = _spec("lynx-hare-calibration")
    a = spec["analyses"][0]
    eqs = {e["node"]: e["expression"] for e in spec["sd"]["equations"]}
    assert eqs == {"Hare births": "hare_growth_rate * hares", "Hares eaten": "predation_rate * hares * lynx",
                   "Lynx births": "lynx_growth_per_hare * hares * lynx", "Lynx deaths": "lynx_death_rate * lynx"}
    start = {c["node"]: c["value"] for c in spec["sd"]["constants"]} | {
        st["node"]: st["value"] for st in spec["sd"]["stocks"]}
    data = pd.read_csv(ops.data_files("lynx-hare-calibration")[0])
    t = data[a["time"]].to_numpy(float)
    hares, lynx = data[a["columns"]["Hares"]].to_numpy(float), data[a["columns"]["Lynx"]].to_numpy(float)
    names = a["fit"]

    def residuals(x):
        v = dict(zip(names, x, strict=True))
        sol = solve_ivp(lambda _, z: [(v["Hare growth rate"] - v["Predation rate"] * z[1]) * z[0],
                                      (-v["Lynx death rate"] + v["Lynx growth per hare"] * z[0]) * z[1]],
                        (t[0], t[-1]), [v["Hares"], v["Lynx"]], t_eval=t, rtol=1e-11, atol=1e-11)
        return np.concatenate([np.log(sol.y[0]) - np.log(hares), np.log(sol.y[1]) - np.log(lynx)])

    fit = least_squares(residuals, [start[n] for n in names], bounds=(0, np.inf), x_scale="jac", xtol=1e-12,
                        ftol=1e-12, gtol=1e-12)
    se = np.sqrt(np.diag(2 * fit.cost / (len(fit.fun) - len(names)) * np.linalg.inv(fit.jac.T @ fit.jac)))
    return names, (fit.x, se)


def test_lynx_hare_by_least_squares() -> None:
    names, (x, se) = _lynx_hare_fit()
    rep = REPS["lynx-hare-calibration"]
    for name, est, err in zip(names, x, se, strict=True):
        key = name.lower().replace(" ", "-")
        assert _check(rep.id, f"{key}-exact").expected == pytest.approx(est, rel=1e-4), name
        published = _check(rep.id, key)
        assert abs(est - published.expected) <= published.abs_tol, name  # within the posterior's central 80%
        sd = _check(rep.id, f"{key}-se")
        assert err == pytest.approx(sd.expected, rel=sd.rel_tol), name


def _thr_by_hand() -> dict[str, tuple[float, float]]:
    """Briggs's THR cohort run by hand from the spec: the Weibull revision probability each cycle, the other
    transitions by cycle range, counted at each cycle's start."""
    import numpy as np

    spec = _spec("briggs-thr")["markov"]
    st = spec["settings"]
    assert st["count_at"] == "start" and not st["half_cycle_correction"]
    states = sorted(e["node"] for e in spec["elements"] if e["type"] == "state")
    idx = {s_: i for i, s_ in enumerate(states)}

    def value(entries: list[dict[str, Any]], key: str, match: str, strategy: str, cycle: int, field: str):
        hits = [e for e in entries if e[key] == match and e.get("strategy") in (None, strategy) and field in e
                and (e.get("from_cycle") or 1) <= cycle <= (e.get("to_cycle") or cycle)]
        own = [e for e in hits if e.get("strategy") == strategy]
        return (own or hits)[0][field] if hits else None

    out = {}
    for strategy in ("Standard prosthesis", "NP1 prosthesis"):
        x = np.zeros(len(states))
        x[idx["Primary THR"]] = 1.0
        cost = qaly = 0.0
        for cycle in range(1, st["num_cycles"] + 1):
            c = np.array([value(spec["rewards"], "state", s_, strategy, cycle, "cost") or 0 for s_ in states])
            u = np.array([value(spec["rewards"], "state", s_, strategy, cycle, "utility") or 0 for s_ in states])
            cost += x @ c / (1 + st["discount_rate"]) ** (cycle - 1)
            qaly += x @ u / (1 + st["outcome_discount_rate"]) ** (cycle - 1)
            P = np.zeros((len(states), len(states)))
            for link in {t["link"] for t in spec["transitions"]} | {h["link"] for h in spec["hazards"]}:
                a, b = (s_.strip() for s_ in link.split("->"))
                hz = [h for h in spec["hazards"] if h["link"] == link and h.get("strategy") in (None, strategy)]
                if hz:
                    base = next(h for h in hz if h.get("strategy") is None)
                    own = next((h for h in hz if h.get("strategy") == strategy), {})
                    hr = own.get("hazard_ratio", 1.0)  # proportional hazards on the shared Weibull
                    P[idx[a], idx[b]] = 1 - math.exp(hr * base["rate"] * ((cycle - 1) ** base["shape"]
                                                                          - cycle ** base["shape"]))
                else:
                    P[idx[a], idx[b]] = value(spec["transitions"], "link", link, strategy, cycle, "probability") or 0
            for i in range(len(states)):
                P[i, i] = 1 - P[i].sum()
            x = x @ P
        out[strategy] = (cost, qaly)
    return out


def test_briggs_thr_by_hand() -> None:
    (cs, us), (cn, un) = _thr_by_hand().values()
    rep = "briggs-thr"
    for check_id, mine in (("standard-cost", cs), ("standard-qaly", us), ("np1-cost", cn), ("np1-qaly", un),
                           ("icer", (cn - cs) / (un - us))):
        c = _check(rep, check_id)
        assert abs(mine - c.expected) <= c.abs_tol, check_id  # the published figures, by hand
    for check_id, mine in (("standard-cost-exact", cs), ("np1-qaly-exact", un), ("icer-exact", (cn - cs) / (un - us))):
        assert _check(rep, check_id).expected == pytest.approx(mine, rel=1e-12), check_id


def _bc_weibull_aft() -> tuple[Any, Any, Any, Any]:
    """The bc Weibull fitted as survreg fits it — log T = mu + beta·group + sigma·W, W extreme-value — by
    maximum likelihood with censoring; returns (data, estimates, their covariance, log-likelihood)."""
    import numpy as np
    import pandas as pd
    from scipy.optimize import minimize

    a = _spec("flexsurv-bc")["analyses"][0]
    data = pd.read_csv(_fetched("flexsurv-bc")[0])
    t, d = data[a["time"]].to_numpy(float), data[a["event"]].to_numpy(float)
    g = data[a["group"]].to_numpy(str)
    X = np.column_stack([np.ones(len(t)), g == "Medium", g == "Poor"]).astype(float)
    logt = np.log(t)

    def nll(x) -> float:
        sigma = math.exp(x[3])
        w = (logt - X @ x[:3]) / sigma
        return -float((d * (w - math.log(sigma) - logt) - np.exp(w)).sum())  # log f(t) for events, log S else

    x = minimize(nll, [2.0, 0.0, 0.0, 0.0], method="BFGS", options={"gtol": 1e-9}).x
    h, n = 1e-4, len(x)
    H = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            ei, ej = np.eye(n)[i] * h, np.eye(n)[j] * h
            H[i, j] = (nll(x + ei + ej) - nll(x + ei - ej) - nll(x - ei + ej) + nll(x - ei - ej)) / (4 * h * h)
    return data, x, np.linalg.inv(H), -nll(x)


def test_flexsurv_bc_by_survregs_parameterisation() -> None:
    data, x, cov, ll = _bc_weibull_aft()
    rep = "flexsurv-bc"

    def ok(check_id: str, mine: float) -> None:
        c = _check(rep, check_id)
        assert abs(mine - c.expected) <= c.abs_tol, (check_id, mine)

    ok("events", float(data["censrec"].sum()))
    ok("time-at-risk", float(data["recyrs"].sum()))
    shape, se_log_shape = math.exp(-x[3]), math.sqrt(cov[3, 3])
    ok("weibull-shape", shape)
    ok("weibull-shape-ci-low", shape * math.exp(-1.959964 * se_log_shape))
    ok("weibull-shape-ci-high", shape * math.exp(1.959964 * se_log_shape))
    ok("weibull-scale", math.exp(x[0]))
    ok("effect-medium", x[1])
    ok("effect-poor", x[2])
    ok("loglik", ll)
    ok("aic", 2 * 4 - 2 * ll)
    # The PH form from survreg's printed coefficients (Jackson 2016, section 2), and the Markov sums from them.
    mu, sigma = 2.4356168, 0.7248206
    for group, beta in (("medium", -0.6135892), ("poor", -1.2122137)):
        ok(f"hazard-ratio-{group}", math.exp(-beta / sigma))
    for group, beta in (("good", 0.0), ("medium", -0.6135892), ("poor", -1.2122137)):
        years = sum(math.exp(-((k / math.exp(mu + beta)) ** (1 / sigma))) for k in range(10))
        ok(f"{group}-recurrence-free-years", years)
    spec = _spec(rep)
    assert spec["markov"]["settings"]["count_at"] == "start" and spec["markov"]["settings"]["num_cycles"] == 10
    assert spec["markov"]["settings"]["discount_rate"] == 0


def _tank_fcm(memory: bool, steps: int) -> dict[str, float]:
    spec = _spec("tank-process-fcm")
    names = [x["label"] for x in spec["factors"]]
    w = {(e["from"], e["to"]): (-1 if e["polarity"] == "-" else 1) * abs(e["weight"]) for e in spec["links"]}
    a = dict(spec["analyses"][0]["initial"])
    for _ in range(steps):
        a = {j: 1 / (1 + math.exp(-(sum(a[i] * w.get((i, j), 0.0) for i in names) + (a[j] if memory else 0.0))))
             for j in names}
    return a


def test_tank_process_fcm_by_iteration() -> None:
    spec = _spec("tank-process-fcm")
    assert [a.get("memory", False) for a in spec["analyses"]] == [True, False]
    assert len(spec["links"]) == 13  # the non-zero cells of the paper's eq. 9
    names = [x["label"] for x in spec["factors"]]
    ten, fixed, kosko = _tank_fcm(True, 10), _tank_fcm(True, 500), _tank_fcm(False, 500)
    assert fixed == pytest.approx(_tank_fcm(True, 501), abs=1e-14)
    for n, name in enumerate(names, start=1):
        assert _check("tank-process-fcm", f"c{n}-exact").expected == pytest.approx(fixed[name], abs=5e-7)
        if n > 1:  # the paper's ten iterations, to the digits it prints
            printed = _check("tank-process-fcm", f"c{n}").expected
            assert ten[name] == pytest.approx(printed, abs=0.0005) and fixed[name] == pytest.approx(printed, abs=0.0005)
    # The printed C1 (0.6256) is not what the paper's own matrix gives after its ten iterations.
    assert round(ten[names[0]], 4) == 0.6279
    assert _check("tank-process-fcm", "c1-kosko").expected == pytest.approx(kosko[names[0]], abs=5e-7)
    assert _check("tank-process-fcm", "c4-kosko").expected == pytest.approx(kosko[names[3]], abs=5e-7)


def _bacteria(respiration: float, hours: float, h: float = 0.005) -> list[tuple[float, float]]:
    """(bacteria, substrate) every half hour, by a Runge-Kutta of our own on the FME vignette's equations."""
    k = _constants("fme-bacterial-growth")
    gmax, eff, ks, mort = k["Maximum growth rate"], k["Growth efficiency"], k["Half-saturation"], k["Mortality rate"]

    def f(b: float, s: float) -> tuple[float, float]:
        uptake = gmax * s / (s + ks) * b
        return eff * uptake - mort * b - respiration * b, -uptake + mort * b

    b, s, out = k["Bacteria"], k["Substrate"], []
    per = round(0.5 / h)
    for i in range(1, round(hours / h) + 1):
        k1 = f(b, s)
        k2 = f(b + h / 2 * k1[0], s + h / 2 * k1[1])
        k3 = f(b + h / 2 * k2[0], s + h / 2 * k2[1])
        k4 = f(b + h * k3[0], s + h * k3[1])
        b += h / 6 * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0])
        s += h / 6 * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1])
        if i % per == 0:
            out.append((b, s))
    return out


def test_fme_bacterial_growth_by_runge_kutta() -> None:
    rep, k = "fme-bacterial-growth", _constants("fme-bacterial-growth")
    assert (k["Maximum growth rate"], k["Growth efficiency"], k["Half-saturation"]) == (0.5, 0.5, 0.5)
    assert (k["Respiration rate"], k["Mortality rate"], k["Bacteria"], k["Substrate"]) == (0.01, 0.01, 0.1, 100)
    (unc,) = _spec(rep)["sd"]["uncertainty"]
    assert (unc["node"], unc["distribution"]) == ("Respiration rate", "uniform")
    lo, hi = unc["params"]["min"], unc["params"]["max"]
    assert (lo, hi) == (0, 0.02)

    # The vignette's table: sensRange over 50 evenly spaced respiration rates, summarised with R's quantile().
    grid = [_bacteria(lo + (hi - lo) * i / 49, 2.5) for i in range(50)]
    for n, t in enumerate(("0_5", "1_0", "1_5", "2_0", "2_5")):
        col = sorted(run[n][0] for run in grid)

        def q(p: float, col: list[float] = col) -> float:
            at = p * (len(col) - 1)
            return col[int(at)] + (at - int(at)) * (col[min(int(at) + 1, len(col) - 1)] - col[int(at)])

        got = {"mean": sum(col) / 50, "min": col[0], "max": col[-1], "q25": q(0.25), "q50": q(0.5), "q75": q(0.75)}
        for name, value in got.items():
            # The vignette's lsoda (default tolerances) sits about 1.2e-5 above the exact solution throughout.
            assert _check(rep, f"{name}-t{t}").expected == pytest.approx(value, rel=2e-5), (name, t)

    # At 10 hours: bacteria fall as the respiration rate rises, so a quantile of the bacteria is the bacteria at
    # the mirrored quantile of the rate; the mean is the integral over the rate (Simpson's rule).
    at10 = {r: _bacteria(r, 10)[-1] for r in (0.0, 0.005, 0.01, 0.015, 0.02)}
    for check, r in (("end-max", 0.0), ("end-q75", 0.005), ("end-median", 0.01), ("end-q25", 0.015), ("end-min", 0.02)):
        assert _check(rep, check).expected == pytest.approx(at10[r][0], rel=1e-7)
    n = 40
    runs = [_bacteria(lo + (hi - lo) * i / n, 10, h=0.01)[-1] for i in range(n + 1)]
    weights = [1 if i in (0, n) else 4 if i % 2 else 2 for i in range(n + 1)]
    for check, which in (("end-mean", 0), ("end-substrate-mean", 1)):
        mean = sum(w * run[which] for w, run in zip(weights, runs, strict=True)) / (3 * n)
        assert _check(rep, check).expected == pytest.approx(mean, rel=1e-6)


def _bass_loop_shares(final: float) -> dict[float, tuple[float, float]]:
    """(R1, B1) relative loop scores by the end time of each Euler step, from the paper's link-score definition:
    the change in a variable that one input alone would have made, over the change it did make."""
    k = _constants("ltm-bass")
    market, contact, fraction, dt = k["Market size"], k["Contact rate"], k["Adoption fraction"], 0.0625
    adopters, potential = k["Adopters"], k["Potential adopters"]
    prev: tuple[float, float, float] | None = None
    out: dict[float, tuple[float, float]] = {}
    for step in range(round(final / dt) + 1):
        contacts, chance = adopters * contact, potential / market
        meetings = contacts * chance
        if prev:
            contacts0, chance0, meetings0 = prev
            change = meetings - meetings0
            # Every other link in either loop is its target's only input (score 1); each stock has one flow.
            r1, b1 = abs((contacts * chance0 - meetings0) / change), abs((contacts0 * chance - meetings0) / change)
            out[step * dt] = (r1 / (r1 + b1), -b1 / (r1 + b1))
        prev = (contacts, chance, meetings)
        adopters, potential = adopters + meetings * fraction * dt, potential - meetings * fraction * dt
    return out


def test_ltm_bass_by_link_scores() -> None:
    rep, k = "ltm-bass", _constants("ltm-bass")
    assert (k["Market size"], k["Adopters"], k["Potential adopters"]) == (1_000_000, 1, 999_999)
    assert (k["Contact rate"], k["Adoption fraction"]) == (100, 0.015)
    settings = [a["settings"] for a in _spec(rep)["analyses"]]
    assert [(s["final_time"], s["dt"], s["method"]) for s in settings] == [(15, 0.0625, "euler"), (12, 0.0625, "euler")]
    shares = _bass_loop_shares(15)
    assert len(_bass_loop_shares(12)) == 192  # under the 200 points Latris keeps: step n is at index n
    # Table 3, by the paper's column (the start of a step): R1, B1 to three decimals.
    table = {"t1": (1.0, 1.000, 0.000), "t9_5": (9.5, 0.535, -0.465), "t9_5625": (9.5625, 0.512, -0.488),
             "t9_625": (9.625, 0.488, -0.512)}
    for col, (start, r1, b1) in table.items():
        ours = shares[start + 0.0625]
        assert (round(ours[0], 3), round(ours[1], 3)) == (r1, b1)
        assert (_check(rep, f"r1-{col}").expected, _check(rep, f"b1-{col}").expected) == (r1, b1)
        path = _check(rep, f"r1-{col}").measure.path  # type: ignore[union-attr]
        if start > 1:
            assert path.endswith(f".{round((start + 0.0625) / 0.0625)}")
    assert _check(rep, "r1-t1").measure.path.endswith(".14")  # type: ignore[union-attr]  # thinned: 1.0625 is 14th
    last_r1 = max(t for t, (r, _) in shares.items() if r > 0.5)
    assert last_r1 == _check(rep, "dominance-shift").expected == 9.625
    assert all((r > 0.5) == (t <= last_r1) for t, (r, _) in shares.items())
    exact = {"r1-9_5625-exact": shares[9.5625][0], "r1-9_625-exact": shares[9.625][0],
             "b1-9_6875-exact": shares[9.6875][1], "r1-end-exact": shares[15.0][0], "b1-end-exact": shares[15.0][1],
             "r1-average-share": sum(r for r, _ in shares.values()) / len(shares),
             "b1-average-share": sum(-b for _, b in shares.values()) / len(shares)}
    for check, value in exact.items():
        assert _check(rep, check).expected == pytest.approx(value, rel=1e-12)


def test_harsono_lopa_by_products() -> None:
    rep, spec = "harsono-lopa-drainage", _spec("harsono-lopa-drainage")
    freq = {x["node"]: x["frequency"] for x in spec["bowtie"]["frequencies"]}
    pfd = {x["node"]: x["pfd"] for x in spec["bowtie"]["barriers"]}
    assert sorted(freq.values()) == [0.1, 0.1, 0.2, 1] and sorted(pfd.values()) == [0.01, 0.1, 0.1, 0.1]  # Table 4
    # Follow each cause along its links to the top event, then on to the consequence.
    nxt: dict[str, list[str]] = {}
    for link in spec["links"]:
        nxt.setdefault(link["from"], []).append(link["to"])

    def through(start: str, stop: str) -> float:
        product, at = 1.0, start
        while at != stop:
            (at,) = nxt[at]
            product *= pfd.get(at, 1.0)
        return product

    top, consequence = spec["outcome"], "Infection of susceptible animals"
    to_top = {cause: f * through(cause, top) for cause, f in freq.items()}
    mitigated = sorted(v * through(top, consequence) for v in to_top.values())
    assert mitigated == pytest.approx([1e-6, 1e-6, 2e-6, 1e-5], rel=1e-12)  # the table's last column
    assert _check(rep, "top-event-frequency").expected == pytest.approx(sum(to_top.values()), rel=1e-12)
    assert _check(rep, "consequence-frequency").expected == pytest.approx(sum(mitigated), rel=1e-12)
    by_cause = {cause: v * through(top, consequence) for cause, v in to_top.items()}
    for n, cause in enumerate(freq, start=1):  # the spec lists the causes in the table's order
        assert _check(rep, f"cause-{n}-mitigated").expected == pytest.approx(by_cause[cause], rel=1e-12)
        assert cause in _check(rep, f"cause-{n}-mitigated").measure.path
    (target,) = spec["bowtie"]["targets"]
    assert (target["node"], target["frequency"]) == (consequence, 1e-6)  # the paper's target
    needed = target["frequency"] / sum(mitigated)
    assert f"{needed:.2E}" == "7.14E-02"  # the paper's figure for the new safety function
    published = _check(rep, "required-pfd")
    assert published.expected == 7.14e-2 and abs(needed - published.expected) <= published.abs_tol  # type: ignore[operator]
    assert _check(rep, "required-pfd-exact").expected == pytest.approx(needed, rel=1e-12)
    for n, f in enumerate((0.1, 1, 0.1, 0.2), start=1):
        assert _check(rep, f"cause-{n}").expected == f
    assert (_check(rep, "threats").expected, _check(rep, "barriers").expected) == (4, 4)


def test_hse_tank_overfill_lopa_by_products() -> None:
    rep, spec = "hse-tank-overfill-lopa", _spec("hse-tank-overfill-lopa")
    freq = {x["node"]: x["frequency"] for x in spec["bowtie"]["frequencies"]}
    pfd = {x["node"]: x["pfd"] for x in spec["bowtie"]["barriers"]}
    assert list(freq.values()) == [0.05, 0.2, 0.5, 0.2]  # RR716 Table 22; Table 25, row 8
    assert list(pfd.values()) == [0.4, 0.3, 0.42, 0.4, 1.0, 0.2, 0.5]  # section 8.5, then Table 23
    nxt: dict[str, list[str]] = {}
    for link in spec["links"]:
        nxt.setdefault(link["from"], []).append(link["to"])

    def through(start: str, stop: str) -> float:
        product, at = 1.0, start
        while at != stop:
            (at,) = nxt[at]
            product *= pfd.get(at, 1.0)
        return product

    top, consequence = spec["outcome"], "Fatality from fire"
    layers, modifiers = through(next(iter(freq)), top), through(top, consequence)
    # The appendix's own totals for row 8: Table 25 (initiating events), 26 (layers), 24 (modifiers).
    assert sum(freq.values()) == pytest.approx(9.50e-1) and layers == pytest.approx(5.04e-2) and modifiers == pytest.approx(4.00e-2)
    overfill = sum(f * through(cause, top) for cause, f in freq.items())
    mitigated = overfill * modifiers
    unmitigated = sum(freq.values()) * modifiers
    assert f"{unmitigated:.2E}" == "3.80E-02"  # Table 27: 'Freq of Unmitigated Consequence'
    assert _check(rep, "unmitigated-frequency").expected == pytest.approx(unmitigated, rel=1e-12)
    assert f"{mitigated:.2E}" == "1.92E-03"  # Table 27: 'Freq of Mitigated Consequence'
    published = _check(rep, "mitigated-frequency")
    assert published.expected == 1.92e-3 and abs(mitigated - published.expected) <= published.abs_tol  # type: ignore[operator]
    assert _check(rep, "mitigated-frequency-exact").expected == pytest.approx(mitigated, rel=1e-12)
    assert _check(rep, "overfill-frequency").expected == pytest.approx(overfill, rel=1e-12)
    for n, f in enumerate(freq.values(), start=1):
        assert _check(rep, f"initiating-event-{n}").expected == f
    assert (_check(rep, "threats").expected, _check(rep, "barriers").expected) == (4, 7)


def test_ngnp_event_tree_by_products() -> None:
    rep, tree = "ngnp-hx-leak", _spec("ngnp-hx-leak")["event_tree"]
    fail = {p["node"]: 1 - p["p_yes"] for p in tree["probabilities"]}
    assert [round(fail[h], 9) for h in tree["order"]] == [0.1, 1e-6, 3e-3, 1e-6, 0.3, 5e-2]  # Figure 3-8's branches
    f0 = tree["frequency"]["frequency"]
    assert f0 == 0.08

    def frequency(answers: dict[str, str], approximate: bool) -> float:
        """``approximate``: the figure's own arithmetic, every "~1" branch taken as exactly 1."""
        out = f0
        for heading, answer in answers.items():
            near_one = fail[heading] < 0.2  # every heading but the pump-down (0.7 / 0.3)
            out *= fail[heading] if answer == "no" else 1.0 if approximate and near_one else 1 - fail[heading]
        return out

    ours = [frequency(s["answers"], False) for s in tree["sequences"]]
    theirs = [frequency(s["answers"], True) for s in tree["sequences"]]
    assert len(ours) == 14 and sum(ours) == pytest.approx(f0, rel=1e-12)
    assert sum(theirs) == pytest.approx(0.0886, abs=5e-5)  # the figure's sequences overshoot the initiating event

    def one_digit(x: float) -> str:
        return f"{x:.0e}"

    printed = {1: "8e-02", 2: "2e-04", 4: "8e-08", 8: "6e-03", 9: "3e-04", 10: "2e-03", 11: "1e-04"}
    for n, digit in printed.items():
        assert one_digit(theirs[n - 1]) == digit  # the figure's convention gives every digit it prints
    assert {n for n in printed if one_digit(ours[n - 1]) != printed[n]} == {1, 4, 8}  # the three the notes record
    for n in (2, 9, 10, 11):
        check = _check(rep, f"sequence-{n}")
        assert one_digit(check.expected) == printed[n] and abs(ours[n - 1] - check.expected) <= check.abs_tol  # type: ignore[arg-type,operator]
    for n in (3, 5, 6, 7, 12, 13):
        assert ours[n - 1] < 1e-8 and theirs[n - 1] < 1e-8
        assert _check(rep, f"sequence-{n}-below").expected == _check(rep, f"sequence-{n}-below").abs_tol == 5e-9
    # Figure 3-9: eight modules, eight times the frequency, printed to one digit.
    assert (one_digit(8 * ours[4]), one_digit(8 * ours[11])) == ("3e-08", "6e-08")
    assert _check(rep, "sequence-5-eight-modules").expected == 3e-8 / 8
    assert _check(rep, "sequence-12-eight-modules").expected == 6e-8 / 8
    assert one_digit(8 * ours[10]) == "1e-03" and one_digit(8 * 1e-4) == "8e-04"  # its sequence 11 is 8 x the rounded
    for n in (1, 4, 8, 11):
        assert _check(rep, f"sequence-{n}-exact").expected == pytest.approx(ours[n - 1], rel=1e-12)
    assert _check(rep, "undeveloped").expected == pytest.approx(ours[13], rel=1e-12)
    assert _check(rep, "complete").expected == pytest.approx(sum(ours) / f0, rel=1e-12)


def test_angelis_mcda_by_weighted_sum() -> None:
    rep, m = "angelis-colorectal-mcda", _spec("angelis-colorectal-mcda")["mcda"]
    weight = {c["node"]: c["weight"] for c in m["criteria"]}
    assert sum(weight.values()) == pytest.approx(100) and len(weight) == 9
    assert all((c["worst"], c["best"], c["extend"]) == (0, 100, True) for c in m["criteria"])
    table_6 = dict(zip(weight, (29, 13, 5, 23, 6, 2, 3, 7, 12), strict=True))  # its weights, as whole numbers
    assert all(abs(weight[c] - w) <= 0.5 for c, w in table_6.items())
    score: dict[str, dict[str, float]] = {}
    for s in m["scores"]:
        score.setdefault(s["option"], {})[s["criterion"]] = s["value"]
    afl, cet, pan = "Aflibercept with FOLFIRI", "Cetuximab", "Panitumumab"
    assert score[afl]["Grade 4 adverse events"] == -117.9

    def totals(w: dict[str, float]) -> dict[str, float]:
        return {o: sum(w[c] * x for c, x in row.items()) / sum(w.values()) for o, row in score.items()}

    total = totals(weight)
    for option, short in ((afl, "aflibercept"), (cet, "cetuximab"), (pan, "panitumumab")):
        assert _check(rep, f"total-{short}-exact").expected == pytest.approx(total[option], abs=1e-9)
        published = _check(rep, f"total-{short}")
        assert abs(total[option] - published.expected) <= published.abs_tol  # type: ignore[operator]
    assert (round(total[cet], 1), round(total[pan], 1), round(total[afl], 1)) == (45.7, 42.3, 14.3)  # printed 14.4
    whole = totals(table_6)
    assert (round(whole[afl], 1), round(whole[cet], 1), round(whole[pan], 1)) == (14.5, 45.8, 42.7)  # not as printed
    assert [_check(rep, f"rank-{i}").expected for i in (1, 2, 3)] == [45.7, 42.3, 14.4]
    assert _check(rep, "beyond-the-scale").expected == pytest.approx(-117.9 * 23.3 / 100)

    def switch(criterion: str, riser: str, over: str) -> float:
        """The weight of one criterion, the rest keeping their proportions, at which ``riser`` draws level."""
        rest = {c: w for c, w in weight.items() if c != criterion}
        gap_rest = sum(w * (score[riser][c] - score[over][c]) for c, w in rest.items()) / sum(rest.values())
        gap_here = score[riser][criterion] - score[over][criterion]
        return 100 * gap_rest / (gap_rest - gap_here)

    # Every switching weight the paper prints, within what weights rounded to one decimal allow.
    printed = {
        (pan, cet): {"Overall survival": 59.8, "Progression-free survival": 47.7, "Grade 4 adverse events": 7.5,
                     "ATC level 4 novelty": 2.5, "Posology": 11.8, "Medical costs impact": 21.0},
        (afl, cet): {"Overall survival": 60.3, "Progression-free survival": 47.3, "Grade 4 adverse events": 5.6,
                     "Marketing authorisation spill-over": 33.3},
        (afl, pan): {"Overall survival": 60.4, "Progression-free survival": 47.2, "Grade 4 adverse events": 5.4,
                     "ATC level 4 novelty": 26.4, "Phase 3 spill-over": 49.0,
                     "Marketing authorisation spill-over": 24.6},
    }
    for (riser, over), by_criterion in printed.items():
        for criterion, value in by_criterion.items():
            assert switch(criterion, riser, over) == pytest.approx(value, abs=0.6), (riser, over, criterion)
    checked = {"os": "Overall survival", "pfs": "Progression-free survival", "ae": "Grade 4 adverse events",
               "atc": "ATC level 4 novelty", "posology": "Posology", "costs": "Medical costs impact"}
    for key, criterion in checked.items():
        assert _check(rep, f"switch-{key}").expected == pytest.approx(printed[(pan, cet)][criterion] / 100)
    assert _check(rep, "switch-ma").expected == pytest.approx(0.333)


def test_dclg_toaster_by_weighted_sum() -> None:
    rep, m = "dclg-toaster-mcda", _spec("dclg-toaster-mcda")["mcda"]
    crit = {c["node"]: c for c in m["criteria"]}
    weight = {c: x["weight"] for c, x in crit.items()}
    assert weight == {"Price": 30, "Reheat setting": 5, "Warming rack": 15, "Adjustable slot width": 25,
                      "Evenness of toasting": 15, "Drawbacks": 10}  # the 100 points of section 6.2.10
    value: dict[str, dict[str, float]] = {}  # each score on its criterion's 0-100 scale, worst to best
    for s in m["scores"]:
        c = crit[s["criterion"]]
        value.setdefault(s["option"], {})[s["criterion"]] = 100 * (s["value"] - c["worst"]) / (c["best"] - c["worst"])
    boots, k350, ms, mr, philips, k825, tefal = value
    # Table 6.3, as printed: price, reheat, warming rack, slot width, evenness, drawbacks, total.
    table_6_3 = {boots: (100, 0, 0, 0, 0, 50, 35), k350: (25, 100, 100, 100, 0, 80, 61),
                 ms: (42, 100, 100, 0, 100, 50, 53), mr: (67, 0, 0, 0, 0, 100, 30),
                 philips: (67, 100, 0, 0, 100, 90, 49), k825: (0, 0, 0, 0, 0, 90, 9),
                 tefal: (84, 100, 0, 100, 100, 0, 70)}
    for option, row in table_6_3.items():
        ours = [value[option][c] for c in weight]
        assert ours[1:] == list(row[1:6])
        assert abs(ours[0] - row[0]) <= (0.5 if option != tefal else 0.7)  # the Tefal's 83.3 is printed 84
    assert round(value[tefal]["Price"], 1) == 83.3 and round(value[ms]["Price"], 1) == 41.7

    def totals(w: dict[str, float], scores: dict[str, dict[str, float]] = value) -> dict[str, float]:
        return {o: sum(w[c] * row[c] for c in w) / sum(w.values()) for o, row in scores.items()}

    total = totals(weight)
    short = {tefal: "tefal", k350: "kenwood-350", ms: "marks-spencer", philips: "philips", boots: "boots",
             mr: "morphy-richards", k825: "kenwood-825"}
    for option, key in short.items():
        check = _check(rep, f"total-{key}")
        assert check.expected == table_6_3[option][6] and abs(total[option] - check.expected) <= check.abs_tol  # type: ignore[operator]
    # From the manual's own whole-number price scores, every total rounds to the one it prints.
    printed = {o: dict(zip(weight, row[:6], strict=True)) for o, row in table_6_3.items()}
    assert {o: math.floor(x + 0.5) for o, x in totals(weight, printed).items()} == {o: r[6] for o, r in table_6_3.items()}
    order = sorted(total, key=lambda o: -total[o])
    assert order[:3] == [tefal, k350, ms]
    assert [_check(rep, f"rank-{i}").expected for i in (1, 2, 3)] == [70, 61, 53]
    assert _check(rep, "margin").expected == pytest.approx(total[tefal] - total[k350])
    assert _check(rep, "price-scale-tefal").expected == pytest.approx(0.30 * value[tefal]["Price"])
    assert _check(rep, "price-scale-marks-spencer").expected == pytest.approx(0.30 * value[ms]["Price"])

    def dominates(a: str, b: str) -> bool:
        return all(value[a][c] >= value[b][c] for c in weight) and any(value[a][c] > value[b][c] for c in weight)

    dominated = {b: [a for a in value if dominates(a, b)] for b in value}
    assert {b: by for b, by in dominated.items() if by} == {k825: [mr, philips]}  # section 6.2.12 names the Philips
    assert sum(value[philips][c] > value[k825][c] for c in weight) == 3  # "on three criteria better"
    assert _check(rep, "dominated").expected == mr

    def switch(criterion: str, riser: str, over: str) -> float:
        rest = {c: w for c, w in weight.items() if c != criterion}
        gap_rest = sum(w * (value[riser][c] - value[over][c]) for c, w in rest.items()) / sum(rest.values())
        return gap_rest / (gap_rest - (value[riser][criterion] - value[over][criterion]))

    assert _check(rep, "switch-price-up").expected == pytest.approx(switch("Price", boots, tefal), abs=1e-12)
    assert _check(rep, "switch-price-down").expected == pytest.approx(switch("Price", k350, tefal), abs=1e-12)
    # Section 6.2.14: doubling the weight on evenness lifts the Philips, and the Tefal with it.
    doubled = totals({**weight, "Evenness of toasting": 30})
    assert doubled[philips] > total[philips] and doubled[tefal] > total[tefal] and max(doubled, key=doubled.get) == tefal  # type: ignore[arg-type]
    assert all(value[tefal]["Evenness of toasting"] >= value[o]["Evenness of toasting"] for o in value)
    assert _check(rep, "evenness-cannot-displace").expected == 1.0
    # The two graphs of benefit against cost: the Tefal "dominates" a toaster with less benefit at a higher price.
    price = {s["option"]: s["value"] for s in m["scores"] if s["criterion"] == "Price"}

    def beaten(w: dict[str, float]) -> set[str]:
        benefit = totals({c: x for c, x in w.items() if c != "Price"})
        return {o for o in value if benefit[o] < benefit[tefal] and price[o] > price[tefal]}

    assert beaten(weight) == {ms, mr, philips, k825}  # "the remaining four" (p. 68)
    assert beaten({**weight, "Evenness of toasting": 30}) == set(value) - {tefal, boots}  # "all ... except the Boots"


def test_nasa_lunar_base_by_products() -> None:
    rep, tree = "nasa-lunar-base-smoldering", _spec("nasa-lunar-base-smoldering")["event_tree"]
    fail = {p["node"]: 1 - p["p_yes"] for p in tree["probabilities"]}
    tr, td, cu, sd, ce, ee = tree["order"]
    # Tables D-5, D-7 and D-8: two air filters (0.05 each), the mass spectrometer, crew injury, shorts, critical
    # equipment, escape.
    assert [round(fail[h], 9) for h in tree["order"]] == [0.05 + 0.05, 0.1, 0.5, 0.2, 0.3, 0.01]
    f0 = tree["frequency"]["frequency"]
    assert f0 == 2.0

    def frequency(answers: dict[str, str], cut_set: bool = False) -> float:
        """``cut_set``: failures only, as SAPHIRE's cut sets multiply them."""
        out = f0
        for heading, answer in answers.items():
            out *= fail[heading] if answer == "no" else 1.0 if cut_set else 1 - fail[heading]
        return out

    seqs = tree["sequences"]
    ours = [frequency(s["answers"]) for s in seqs]
    assert len(ours) == 13 and sum(ours) == pytest.approx(f0, rel=1e-12)
    assert [s["end_state"] for s in seqs] == ["OK", "OK", "Loss of mission", "Loss of crew"] * 3 + ["Loss of crew"]
    by_end: dict[str, float] = {}
    for s, f in zip(seqs, ours, strict=True):
        by_end[s["end_state"]] = by_end.get(s["end_state"], 0.0) + f
    # Table D-7: sequence 4's cut set, 1.200E-003; Table D-8: the filters' two cut sets, 5.000E-003 each.
    assert frequency(seqs[3]["answers"], cut_set=True) == pytest.approx(1.2e-3, rel=1e-12)
    assert ours[3] == pytest.approx(0.9 * 1.2e-3, rel=1e-12)
    assert f0 * 0.05 * fail[td] * fail[cu] == pytest.approx(5e-3, rel=1e-12)
    published = 5e-3 + 5e-3 + 1.2e-3
    assert ours[3] + ours[7] + ours[11] == pytest.approx(1.2e-3 * 0.995, rel=1e-12)  # the third cut set's sequences
    check = _check(rep, "loss-of-crew")
    assert check.expected == pytest.approx(published) and abs(by_end["Loss of crew"] / published - 1) < check.rel_tol  # type: ignore[operator]
    assert _check(rep, "sequence-13").expected == pytest.approx(ours[12], rel=1e-12) == pytest.approx(1e-2)
    for n in (4, 8, 12):
        assert _check(rep, f"sequence-{n}-exact").expected == pytest.approx(ours[n - 1], rel=1e-12)
    assert _check(rep, "loss-of-mission-exact").expected == pytest.approx(by_end["Loss of mission"], rel=1e-12)
    assert _check(rep, "ok-exact").expected == pytest.approx(by_end["OK"] / f0, rel=1e-12)
    assert _check(rep, "complete").expected == pytest.approx(sum(ours) / f0, rel=1e-12)
    assert pytest.approx(0.0975) == 1 - 0.95**2  # at least one of two filters, against the cut sets' 0.1


def test_every_replication_is_recomputed_here() -> None:
    """A new replication needs its own recomputation above (and its id here)."""
    assert set(REPS) == {
        "alarm-learning", "angelis-colorectal-mcda", "asia", "bass-diffusion", "bernal-its", "briggs-thr", "chancellor-hiv", "dagitty-examples", "darth-sick-sicker", "dclg-toaster-mcda", "dung-grounded", "dung-nixon-diamond",
        "flexsurv-bc", "fme-bacterial-growth", "ltm-bass", "tank-process-fcm",
        "harsono-lopa-drainage", "hernan-nhefs", "heuer-ach", "hse-tank-overfill-lopa", "ishigami", "kn-cancer", "kn-earthquake", "kosko-kissinger", "lotka-volterra", "lynx-hare-calibration", "manning-channel",
        "nasa-lunar-base-smoldering", "ngnp-hx-leak", "nureg-pressure-tank", "nureg-three-motor", "texaco-pennzoil", "van-evera-tests",
        "pearl-1985-blocking", "pearl-1985-detectors", "pearl-1985-holmes", "pearl-backdoor", "pearl-front-door",
        "pearl-sprinkler", "sir-epidemic", "system-archetypes",
    }


def test_replications_doc_lists_every_replication() -> None:
    """docs/engineering/REPLICATIONS.md records each replication's source; a new one must be added there."""
    doc = (Path(__file__).parents[2] / "docs" / "engineering" / "REPLICATIONS.md").read_text(encoding="utf-8")
    table = doc.split("## Sources and how each was checked", 1)[1].split("\n## ", 1)[0]
    listed = set(re.findall(r"`([a-z0-9-]+)`", table))
    assert set(REPS) <= listed, f"not in REPLICATIONS.md: {sorted(set(REPS) - listed)}"
    assert listed <= set(REPS), f"in REPLICATIONS.md but not shipped: {sorted(listed - set(REPS))}"


def test_listing_is_schema_models() -> None:
    assert all(isinstance(r, Replication) for r in REPS.values())


@pytest.mark.parametrize("rep_id", sorted(REPS))
def test_link_sourcing_counts_the_spec(rep_id: str) -> None:
    """The counts agree with the spec's JSON read directly, without the build spec's schema."""
    links = _spec(rep_id).get("links", [])

    def quoted(c: Any) -> bool:
        check = c.get("check") if isinstance(c, dict) else None
        return bool(check) and check.get("verdict") == "supports" and bool((check.get("quote") or "").strip())

    got = ops.link_sourcing(rep_id)
    assert (got.links, got.cited, got.quote_checked, got.person_checked) == (
        len(links),
        sum(1 for link in links if link.get("sources")),
        sum(1 for link in links if any(quoted(c) for c in link.get("sources", []))),
        sum(1 for link in links if link.get("checked")),
    )


def test_link_sourcing_counts_quotes_and_a_persons_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A quote counts only when its check says the source supports the link; a person's check is ``checked``."""
    spec = {
        "model_type": "cld",
        "factors": [{"label": x} for x in "ABCDE"],
        "sources": [{"key": "s", "title": "S", "extract": "A raises B. C lowers D."}],
        "links": [
            {"from": "A", "to": "B", "polarity": "+",
             "sources": [{"key": "s", "check": {"verdict": "supports", "quote": "A raises B."}}],
             "checked": {"by": "R. Haddad", "at": "2026-11-02T00:00:00Z"}},
            {"from": "C", "to": "D", "polarity": "-",
             "sources": [{"key": "s", "check": {"verdict": "supports", "quote": "C lowers D."}}]},
            {"from": "D", "to": "E", "polarity": "+",
             "sources": [{"key": "s", "check": {"verdict": "contradicts", "quote": "C lowers D."}}]},
            {"from": "B", "to": "E", "polarity": "+", "sources": [{"key": "s", "check": {"verdict": "supports"}}]},
            {"from": "A", "to": "E", "polarity": "+"},
        ],
    }
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.setattr(ops, "spec_path", lambda rep_id: path)
    got = ops.link_sourcing("made-up")
    assert (got.links, got.cited, got.quote_checked, got.person_checked) == (5, 4, 2, 1)


def test_link_sourcing_table_is_current() -> None:
    """REPLICATIONS.md's link-sourcing table is generated; regenerate it when a spec's links change."""
    import importlib.util

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("gen_link_sourcing", root / "scripts" / "gen_link_sourcing.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    text = gen.DOC.read_text(encoding="utf-8")
    assert ops.SOURCING_START in text and ops.SOURCING_END in text
    assert gen.render(text) == text, "REPLICATIONS.md's link-sourcing table is stale: run python scripts/gen_link_sourcing.py"
