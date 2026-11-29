"""Replications: every shipped model reproduces its expected results, and each expected value is recomputed
here without Latris — so a typo in a manifest or a regression in an engine fails, not just a mismatch
between the two."""

from __future__ import annotations

import itertools
import json
import math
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


@pytest.mark.parametrize("rep_id", sorted(REPS))
def test_reproduces(rep_id: str, git_identity: tuple[str, str]) -> None:
    report = ops.check_replication(rep_id)
    failed = [(o.id, o.expected, o.actual) for o in report.outcomes if not o.passed]
    assert report.passed, f"{rep_id}: {failed}"
    assert len(report.outcomes) == len(REPS[rep_id].checks)
    assert report.root is None


def test_keep_builds_a_project(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    report = ops.check_replication("system-archetypes", root=tmp_path / "arch")
    assert report.passed and report.root == str(tmp_path / "arch")
    assert (tmp_path / "arch" / "project.yaml").is_file()


def test_unknown_replication() -> None:
    with pytest.raises(NotFoundError, match="known: "):
        ops.get_replication("nope")


def test_a_wrong_expectation_fails(monkeypatch: pytest.MonkeyPatch, git_identity: tuple[str, str]) -> None:
    rep = REPS["system-archetypes"]
    check = rep.checks[0]
    wrong = rep.model_copy(update={"checks": [check.model_copy(update={"expected": check.expected + 3})]})
    monkeypatch.setattr(ops, "get_replication", lambda _id: wrong)
    report = ops.check_replication("system-archetypes")
    assert not report.passed
    assert report.outcomes[0].actual == check.expected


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
    assert re.search(r"#84", (ops.REPLICATIONS_DIR / "dagitty-examples" / "replication.yaml").read_text())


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


def test_every_replication_is_recomputed_here() -> None:
    """A new replication needs its own recomputation above (and its id here)."""
    assert set(REPS) == {
        "asia", "bass-diffusion", "dagitty-examples", "kn-cancer", "kn-earthquake", "kosko-kissinger",
        "lotka-volterra",
        "pearl-1985-blocking", "pearl-1985-detectors", "pearl-1985-holmes", "pearl-backdoor", "pearl-front-door",
        "pearl-sprinkler", "sir-epidemic", "system-archetypes",
    }


def test_listing_is_schema_models() -> None:
    assert all(isinstance(r, Replication) for r in REPS.values())
