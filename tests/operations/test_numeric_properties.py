"""Properties of the numeric kernels: rules that hold for every input, checked on generated inputs.

The example-based tests and the replications say "this model gives this number". These say what must be
true of *any* model: a probability stays in [0, 1], a distribution sums to 1, a cohort is conserved, the
exact method agrees with enumeration. Each works on a pure kernel (no project, no git), so hundreds of
generated models cost about what one project fixture does. Settings: ``tests/properties.py``.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from latris.operations import _ft_engine as ft
from latris.operations import _sampling, mcda
from latris.operations import decision_tree as dt
from latris.operations import influence as inf
from latris.operations import markov as mk
from latris.operations import network_measures as nm
from latris.operations.fcm_inference import fcm_infer
from latris.schema.attributes import ParameterUncertainty
from latris.schema.decision_tree import DTBranchEntry, DTPayoffEntry, DTSettings
from latris.schema.settings import FCMSettings
from tests.properties import PROPERTY, PROPERTY_FEW

probabilities = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
amounts = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False)


# ── fault trees ──────────────────────────────────────────────────────


@st.composite
def fault_trees(draw) -> tuple[str, ft.Gates, dict[str, float]]:
    """A small coherent tree (and / or / at-least-k gates) whose gates may share events, with a probability
    for every leaf. Gate ``g0`` is the top; a gate takes leaves and later gates as inputs, so there is no
    cycle."""
    n_leaves = draw(st.integers(1, 6))
    n_gates = draw(st.integers(1, 4))
    leaves = [f"e{i}" for i in range(n_leaves)]
    gates: ft.Gates = {}
    for g in reversed(range(n_gates)):
        pool = leaves + [f"g{j}" for j in range(g + 1, n_gates)]
        inputs = draw(st.lists(st.sampled_from(pool), min_size=1, max_size=4, unique=True))
        kind = draw(st.sampled_from(["and", "or", "vote"]))
        k = draw(st.integers(1, len(inputs))) if kind == "vote" else None
        gates[f"g{g}"] = (kind, k, inputs)
    p = {e: draw(probabilities) for e in leaves}
    return "g0", gates, p


@PROPERTY
@given(fault_trees())
def test_fault_tree_exact_probability_agrees_with_enumeration(tree) -> None:
    top, gates, p = tree
    bdd, root = ft.build_bdd(top, gates)
    exact = bdd.probability(root, p)
    assert -1e-12 <= exact <= 1 + 1e-12
    assert exact == pytest.approx(ft.brute_force_probability(top, gates, p), abs=1e-9)


@PROPERTY
@given(fault_trees(), st.data())
def test_fault_tree_top_event_never_falls_when_an_event_gets_likelier(tree, data) -> None:
    """A tree of and / or / at-least-k gates is coherent: making a basic event more likely can't make the
    top event less likely. So Birnbaum importance is never negative."""
    top, gates, p = tree
    bdd, root = ft.build_bdd(top, gates)
    event = data.draw(st.sampled_from(bdd.order))
    lower, higher = sorted([data.draw(probabilities), data.draw(probabilities)])
    assert bdd.probability(root, {**p, event: lower}) <= bdd.probability(root, {**p, event: higher}) + 1e-12
    for imp in ft.quantify(top, gates, p, ft.minimal_cut_sets(top, gates)).importance:
        assert imp.birnbaum >= -1e-12


@PROPERTY
@given(fault_trees())
def test_fault_tree_cut_sets_are_minimal_and_bound_the_top_event(tree) -> None:
    top, gates, p = tree
    cuts = ft.minimal_cut_sets(top, gates)
    for a in cuts:
        assert not any(b < a for b in cuts), "a cut set contains another: not minimal"
        # every event of a cut set occurring is enough for the top event
        assert ft.brute_force_probability(top, gates, {e: 1.0 if e in a else 0.0 for e in p}) == pytest.approx(1.0)
    q = ft.quantify(top, gates, p, cuts)
    # exact ≤ min-cut upper bound ≤ rare-event sum (Vesely et al. 1981)
    assert q.top_probability <= q.min_cut_upper_bound + 1e-9
    assert q.min_cut_upper_bound <= q.rare_event + 1e-9


# ── MCDA ─────────────────────────────────────────────────────────────


@st.composite
def mcda_problems(draw):
    options = [f"o{i}" for i in range(draw(st.integers(2, 5)))]
    criteria = [f"c{i}" for i in range(draw(st.integers(1, 4)))]
    scores = {(o, c): draw(st.floats(-1e3, 1e3, allow_nan=False)) for o in options for c in criteria}
    direction = {c: draw(st.sampled_from(["higher", "lower"])) for c in criteria}
    return options, criteria, scores, direction


@PROPERTY
@given(mcda_problems())
def test_mcda_local_values_run_from_worst_to_best(problem) -> None:
    """On a scale taken from the options themselves, every partial value is in [0, 1], the best option on a
    criterion gets 1 and the worst 0, and a better score never gets a lower value."""
    options, criteria, scores, direction = problem
    v, used, notes = mcda.values(scores, options, criteria, direction, dict.fromkeys(criteria))
    for c in criteria:
        vs = [v[(o, c)] for o in options]
        assert all(0.0 <= x <= 1.0 for x in vs)
        if f"flat:{c}" in notes:
            continue
        assert max(vs) == pytest.approx(1.0) and min(vs) == pytest.approx(0.0)
        sign = 1 if direction[c] == "higher" else -1
        for a in options:
            for b in options:
                if sign * scores[(a, c)] > sign * scores[(b, c)]:
                    assert v[(a, c)] >= v[(b, c)]


@PROPERTY
@given(mcda_problems(), st.floats(0.01, 1e3), st.floats(-1e3, 1e3))
def test_mcda_values_ignore_the_units_of_a_criterion(problem, factor, shift) -> None:
    """Rescaling a criterion's scores (other units, another zero) changes no partial value."""
    options, criteria, scores, direction = problem
    scale = dict.fromkeys(criteria)
    v, _, _ = mcda.values(scores, options, criteria, direction, scale)
    moved = {k: x * factor + shift for k, x in scores.items()}
    # skip criteria whose spread the rescaling would push under floating-point resolution
    for c in criteria:
        xs = [scores[(o, c)] for o in options]
        assume(max(xs) == min(xs) or (max(xs) - min(xs)) * factor > 1e-6 * (abs(shift) + 1))
    v2, _, _ = mcda.values(moved, options, criteria, direction, scale)
    for key in v:
        assert v2[key] == pytest.approx(v[key], abs=1e-6)


@PROPERTY
@given(mcda_problems(), st.data())
def test_mcda_rank_reversal_weights_are_real_crossings(problem, data) -> None:
    """Where the analysis says the top option changes at a weight, the two options do tie there, and the
    weight lies on the stated side of the current one."""
    options, criteria, scores, direction = problem
    assume(len(criteria) >= 2)
    raw = [data.draw(st.floats(0.05, 1.0)) for _ in criteria]
    w = {c: x / sum(raw) for c, x in zip(criteria, raw, strict=True)}
    v, _, _ = mcda.values(scores, options, criteria, direction, dict.fromkeys(criteria))
    total = {o: sum(w[c] * v[(o, c)] for c in criteria) for o in options}
    best = max(options, key=lambda o: (total[o], -options.index(o)))
    out = mcda.rank_reversal(v, options, criteria, w)
    for c, row in out.items():
        assert row["weight"] == pytest.approx(w[c])
        for side in ("up", "down"):
            hit = row[side]
            if hit is None:
                continue
            t = hit["weight"]
            assert 0.0 <= t <= 1.0
            assert t > w[c] if side == "up" else t < w[c]
            # others keep their relative weights as c's weight moves to t
            others = {o: sum(w[k] * v[(o, k)] for k in criteria if k != c) / (1 - w[c]) for o in options}
            at = {o: t * v[(o, c)] + (1 - t) * others[o] for o in options}
            assert at[hit["option"]] == pytest.approx(at[best], abs=1e-6)


# ── decision trees ───────────────────────────────────────────────────


@st.composite
def decision_trees(draw, depth: int = 3):
    """A tree of decision and chance nodes over terminal payoffs; chance probabilities sum to 1."""
    kind: dict[str, str] = {}
    children: dict[str, list[tuple[str, str]]] = {}
    branches: dict[str, DTBranchEntry] = {}
    payoffs: dict[str, DTPayoffEntry] = {}
    uncertainty: dict[str, str] = {}
    counter = iter(range(10_000))

    def node(level: int) -> str:
        n = f"n{next(counter)}"
        k = "terminal" if level == 0 else draw(st.sampled_from(["terminal", "decision", "chance"]))
        kind[n] = k
        if k == "terminal":
            payoffs[n] = DTPayoffEntry(target_id=n, value=draw(amounts))
            return n
        kids = [node(level - 1) for _ in range(draw(st.integers(1, 3)))]
        ps: list[float | None] = [None] * len(kids)
        if k == "chance":
            raw = [draw(st.floats(0.01, 1.0)) for _ in kids]
            ps = [x / sum(raw) for x in raw]
            uncertainty[n] = f"u-{n}"
        children[n] = []
        for i, (kid, p) in enumerate(zip(kids, ps, strict=True)):
            e = f"{n}>{kid}"
            branches[e] = DTBranchEntry(target_id=e, label=f"b{i}", probability=p, value=draw(amounts))
            children[n].append((e, kid))
        return n

    root = node(depth)
    objective = draw(st.sampled_from(["maximise", "minimise"]))
    return dt.Tree(labels={n: n for n in kind}, kind=kind, children=children, branches=branches,
                   payoffs=payoffs, uncertainty=uncertainty, settings=DTSettings(objective=objective), root=root)


@PROPERTY
@given(decision_trees())
def test_decision_tree_rollback_is_optimal_and_within_its_branches(tree) -> None:
    ev, choice = dt.rollback(tree)
    for n, kids in tree.children.items():
        along = [tree.branches[e].value + ev[c] for e, c in kids]
        tol = 1e-6 * (1 + max(abs(x) for x in along))
        if tree.kind[n] == "decision":
            best = max(along) if tree.settings.objective == "maximise" else min(along)
            assert ev[n] == pytest.approx(best, abs=tol)
            assert choice[n] in [e for e, _ in kids]
        else:  # an expectation lies between its lowest and highest branch
            assert min(along) - tol <= ev[n] <= max(along) + tol


@PROPERTY
@given(decision_trees())
def test_decision_tree_perfect_information_is_never_worth_less_than_nothing(tree) -> None:
    """EVPI ≥ 0, and knowing everything is worth at least as much as knowing any one thing."""
    out = dt.evpi(tree)
    scale = 1e-6 * (1 + max(abs(p.value) for p in tree.payoffs.values()) + sum(abs(b.value) for b in tree.branches.values()))
    for row in out["per_uncertainty"]:
        assert row["evpi"] >= 0.0
        assert sum(row["states"].values()) == pytest.approx(1.0)
        if out["all"] is not None:
            assert out["all"]["evpi"] >= row["evpi"] - scale


# ── Markov cohorts ───────────────────────────────────────────────────


@dataclass
class _Settings:
    num_cycles: int


@dataclass
class _Cohort:
    """What ``markov._trace`` reads of a model."""

    states: list[str]
    start: dict[str, float]
    settings: _Settings


@st.composite
def leaving_probabilities(draw):
    """An n × n table of probabilities of moving between states; a row may leave more than 1 in all."""
    import numpy as np

    n = draw(st.integers(1, 5))
    return np.array([[draw(st.floats(0.0, 0.6)) for _ in range(n)] for _ in range(n)])


@PROPERTY
@given(leaving_probabilities())
def test_markov_matrix_rows_are_distributions(P) -> None:
    """Whatever doesn't leave a state stays in it: every row sums to 1 with nothing negative. Rows that
    leave more than 1 are refused, or scaled down when asked."""
    import numpy as np

    leave = P.copy()
    np.fill_diagonal(leave, 0.0)
    over = bool((leave.sum(axis=1) > 1.0 + 1e-12).any())
    if over:
        with pytest.raises(ValueError, match="more than 1"):
            mk._close_rows(P.copy(), False)
    closed, rescaled = mk._close_rows(P.copy(), True)
    assert rescaled == over
    assert (closed >= -1e-12).all()
    assert closed.sum(axis=1) == pytest.approx(np.ones(len(P)))


@PROPERTY
@given(leaving_probabilities(), st.integers(0, 40), st.data())
def test_markov_cohort_is_conserved(P, cycles, data) -> None:
    """Nobody joins or leaves: the cohort sums to its starting size in every cycle."""
    closed, _ = mk._close_rows(P.copy(), True)
    states = [f"s{i}" for i in range(len(P))]
    raw = [data.draw(st.floats(0.0, 1.0)) for _ in states]
    assume(sum(raw) > 0)
    start = {s: x / sum(raw) for s, x in zip(states, raw, strict=True)}
    trace = mk._trace(_Cohort(states, start, _Settings(cycles)), closed)  # type: ignore[arg-type]
    assert trace.shape == (cycles + 1, len(states))
    assert (trace >= -1e-12).all()
    assert trace.sum(axis=1) == pytest.approx([1.0] * (cycles + 1))


# ── fuzzy cognitive maps ─────────────────────────────────────────────


@dataclass(frozen=True)
class _Link:
    id: str
    from_id: str
    to_id: str


@PROPERTY
@given(st.data())
def test_fcm_activations_stay_between_zero_and_one(data) -> None:
    ids = [f"n{i}" for i in range(data.draw(st.integers(1, 6)))]
    pairs = data.draw(st.lists(st.tuples(st.sampled_from(ids), st.sampled_from(ids)), max_size=12, unique=True))
    edges = [_Link(f"l{i}", a, b) for i, (a, b) in enumerate(pairs)]
    weights = {e.id: data.draw(st.floats(-1.0, 1.0)) for e in edges}
    settings = FCMSettings(
        transfer_function=data.draw(st.sampled_from(["sigmoid", "tanh", "step"])),
        lambda_steepness=data.draw(st.floats(0.1, 10.0)),
        memory=data.draw(st.booleans()),
        max_iterations=30,
    )
    clamped = {n: data.draw(probabilities) for n in data.draw(st.lists(st.sampled_from(ids), max_size=2, unique=True))}
    out = fcm_infer(edges, weights, ids, initial_activations={n: data.draw(probabilities) for n in ids},
                    clamped=clamped, settings=settings)
    assert set(out.activations) == set(ids)
    assert all(0.0 <= x <= 1.0 for x in out.activations.values())
    assert 1 <= out.iterations <= 30 and len(out.history) == out.iterations + 1
    for n, level in clamped.items():  # a clamped factor keeps its level at every step
        assert all(step[n] == level for step in out.history)


# ── sampling ─────────────────────────────────────────────────────────


@st.composite
def distributions(draw) -> ParameterUncertainty:
    name = draw(st.sampled_from(["uniform", "triangular", "normal", "lognormal", "beta", "gamma"]))
    lo = draw(st.floats(-100.0, 100.0))
    width = draw(st.floats(0.5, 100.0))
    pos_mean, sd = draw(st.floats(0.5, 100.0)), draw(st.floats(0.1, 20.0))
    params = {
        "uniform": {"min": lo, "max": lo + width},
        "triangular": {"min": lo, "mode": lo + width * draw(probabilities), "max": lo + width},
        "normal": {"mean": lo, "sd": sd},
        "lognormal": {"mean": pos_mean, "sd": sd},
        "beta": {"alpha": draw(st.floats(0.5, 20.0)), "beta": draw(st.floats(0.5, 20.0))},
        "gamma": {"shape": draw(st.floats(0.5, 20.0)), "scale": draw(st.floats(0.1, 20.0))},
    }[name]
    return ParameterUncertainty(target_id="x", distribution=name, params=params)


@PROPERTY
@given(distributions(), st.lists(st.floats(0.001, 0.999), min_size=2, max_size=6))
def test_quantiles_rise_with_probability_and_stay_in_range(spec, us) -> None:
    sampler = _sampling.Sampler(spec)
    qs = [sampler.ppf(u) for u in sorted(us)]
    assert all(math.isfinite(q) for q in qs)
    assert all(a <= b + 1e-9 * (1 + abs(b)) for a, b in zip(qs, qs[1:], strict=False))
    if spec.distribution in ("uniform", "triangular"):
        assert all(spec.params["min"] - 1e-9 <= q <= spec.params["max"] + 1e-9 for q in qs)
    if spec.distribution in ("lognormal", "gamma"):
        assert all(q >= 0 for q in qs)
    if spec.distribution == "beta":
        assert all(0.0 <= q <= 1.0 for q in qs)


@PROPERTY
@given(distributions(), st.integers(1, 40), st.integers(0, 2**31), st.sampled_from(["lhs", "random"]))
def test_sampling_is_repeatable_and_latin_hypercube_fills_every_stratum(spec, n, seed, method) -> None:
    draws = _sampling.sample({"x": spec}, n, seed=seed, method=method)
    assert draws == _sampling.sample({"x": spec}, n, seed=seed, method=method)
    assert len(draws) == n
    if method == "lhs" and n > 1:
        # one draw from each of n equal-probability strata: between consecutive quantile cuts
        sampler = _sampling.Sampler(spec)
        cuts = [sampler.ppf(i / n) for i in range(1, n)]
        xs = sorted(d["x"] for d in draws)
        for i, x in enumerate(xs):
            tol = 1e-7 * (1 + abs(x))
            assert i == 0 or x >= cuts[i - 1] - tol
            assert i == n - 1 or x <= cuts[i] + tol


@PROPERTY
@given(st.sampled_from(["beta", "gamma"]), st.floats(0.01, 0.99), st.floats(0.001, 5.0))
def test_moments_give_back_the_mean_and_sd_they_were_made_from(name, mean, sd) -> None:
    if name == "beta":
        assume(sd * sd < mean * (1 - mean) * 0.999)
        p = _sampling.moments("beta", mean, sd)
        a, b = p["alpha"], p["beta"]
        assert a > 0 and b > 0
        got_mean, got_var = a / (a + b), a * b / ((a + b) ** 2 * (a + b + 1))
    else:
        p = _sampling.moments("gamma", mean, sd)
        got_mean, got_var = p["shape"] * p["scale"], p["shape"] * p["scale"] ** 2
    assert got_mean == pytest.approx(mean, rel=1e-9)
    assert math.sqrt(got_var) == pytest.approx(sd, rel=1e-6)


@PROPERTY
@given(st.lists(st.floats(-1e6, 1e6), min_size=1, max_size=30), st.floats(0.0, 100.0), st.floats(0.0, 100.0))
def test_percentiles_lie_within_the_values_and_rise(values, a, b) -> None:
    xs = sorted(values)
    lo, hi = sorted([a, b])
    p_lo, p_hi = _sampling.percentile(xs, lo), _sampling.percentile(xs, hi)
    tol = 1e-9 * (1 + abs(xs[0]) + abs(xs[-1]))
    assert xs[0] - tol <= p_lo <= p_hi + tol <= xs[-1] + 2 * tol
    assert _sampling.percentile(xs, 0.0) == xs[0] and _sampling.percentile(xs, 100.0) == xs[-1]


@PROPERTY
@given(st.lists(st.tuples(st.floats(-1e3, 1e3), st.floats(-1e3, 1e3)), min_size=3, max_size=25))
def test_spearman_is_a_correlation(pairs) -> None:
    x, y = [a for a, _ in pairs], [b for _, b in pairs]
    rho = _sampling.spearman(x, y)
    if len(set(x)) == 1 or len(set(y)) == 1:
        assert rho is None
        return
    assert rho is not None and -1.0 - 1e-9 <= rho <= 1.0 + 1e-9
    assert _sampling.spearman(y, x) == pytest.approx(rho)
    assert _sampling.spearman(x, x) == pytest.approx(1.0)
    assert _sampling.spearman(x, [-b for b in y]) == pytest.approx(-rho)
    # ranks only: a change of units leaves it alone (doubling is exact in floating point, so no ties appear)
    assert _sampling.spearman([a * 2 for a in x], y) == pytest.approx(rho)


@PROPERTY
@given(st.lists(probabilities, min_size=1, max_size=6), st.floats(0.5, 500.0), st.integers(0, 2**31))
def test_dirichlet_draws_a_distribution_and_keeps_impossible_cells_impossible(raw, n, seed) -> None:
    assume(sum(raw) > 0)
    probs = [x / sum(raw) for x in raw]
    row = _sampling.dirichlet(random.Random(seed), probs, n)
    assert len(row) == len(probs)
    assert all(x >= 0 for x in row) and sum(row) == pytest.approx(1.0)
    assert all(x == 0.0 for x, p in zip(row, probs, strict=True) if p == 0.0)


# ── Bayesian networks ────────────────────────────────────────────────


@st.composite
def bayesian_networks(draw):
    """A small discrete network: node i may have any earlier nodes as parents; each row a distribution."""
    from itertools import product

    from latris.schema.bn import CPTEntry, CPTRow

    nodes = [f"x{i}" for i in range(draw(st.integers(1, 4)))]
    spaces = {n: [f"s{j}" for j in range(draw(st.integers(2, 3)))] for n in nodes}
    cpts = {}
    for i, n in enumerate(nodes):
        parents = draw(st.lists(st.sampled_from(nodes[:i]), max_size=2, unique=True)) if i else []
        rows = []
        for combo in product(*(spaces[p] for p in parents)):
            raw = [draw(st.floats(0.05, 1.0)) for _ in spaces[n]]
            rows.append(CPTRow(parent_states=dict(zip(parents, combo, strict=True)), p=[x / sum(raw) for x in raw]))
        cpts[n] = CPTEntry(target_id=n, parents=parents, states=spaces[n], rows=rows)
    return nodes, spaces, cpts


@PROPERTY_FEW
@given(bayesian_networks(), st.data())
def test_bn_posteriors_are_distributions_and_average_back_to_the_prior(net, data) -> None:
    """Every posterior sums to 1; evidence fixes its own node; and the posteriors of a node, weighted by how
    likely each piece of evidence is, give its prior back (the law of total probability)."""
    pytest.importorskip("pgmpy")
    from latris.operations import _bn_engine

    nodes, spaces, cpts = net
    network = _bn_engine.build_network(spaces, cpts)
    prior = _bn_engine.query_marginals(network, nodes, {})
    for n in nodes:
        assert set(prior[n]) == set(spaces[n])
        assert all(-1e-12 <= x <= 1 + 1e-12 for x in prior[n].values())
        assert sum(prior[n].values()) == pytest.approx(1.0)
    if len(nodes) < 2:
        return
    seen = data.draw(st.sampled_from(nodes))
    target = data.draw(st.sampled_from([n for n in nodes if n != seen]))
    mixed = dict.fromkeys(spaces[target], 0.0)
    for state in spaces[seen]:
        post = _bn_engine.query_marginals(network, [target], {seen: state})
        assert sum(post[target].values()) == pytest.approx(1.0)
        for s, x in post[target].items():
            mixed[s] += prior[seen][state] * x
    for s in spaces[target]:
        assert mixed[s] == pytest.approx(prior[target][s], abs=1e-9)


@PROPERTY
@given(distributions(), st.floats(0.01, 0.99))
def test_the_fallback_without_scipy_gives_the_same_quantiles(spec, u) -> None:
    """Uniform, triangular, normal and lognormal sample without scipy; the answer is the same either way,
    and the fallback's CDF undoes its quantile."""
    assume(spec.distribution in ("uniform", "triangular", "normal", "lognormal"))
    with_scipy = _sampling.Sampler(spec).ppf(u)
    pure = _sampling._pure_ppf(spec, u)
    assert pure == pytest.approx(with_scipy, rel=1e-6, abs=1e-6)
    assert _sampling._pure_cdf(spec, pure) == pytest.approx(u, abs=1e-6)


@PROPERTY
@given(st.sampled_from(["beta", "gamma"]), st.floats(0.05, 0.95), st.floats(0.01, 0.2), st.text(max_size=8))
def test_a_mean_and_sd_become_the_distributions_own_parameters(name, mean, sd, reason) -> None:
    params, why = _sampling.from_mean_sd(name, {"mean": mean, "sd": sd}, reason)
    assert params == _sampling.moments(name, mean, sd)
    assert why.startswith(f"mean {mean:g}, sd {sd:g}") and why.endswith(reason)
    # on a range, a beta's mean and sd are taken on that range; the range itself is kept
    if name == "beta":
        lo, hi = -3.0, 7.0
        scaled, _ = _sampling.from_mean_sd("beta", {"mean": lo + mean * (hi - lo), "sd": sd * (hi - lo),
                                                    "min": lo, "max": hi})
        assert scaled["min"] == lo and scaled["max"] == hi
        assert scaled["alpha"] == pytest.approx(params["alpha"]) and scaled["beta"] == pytest.approx(params["beta"])
        with pytest.raises(ValueError, match="min must be less than max"):
            _sampling.from_mean_sd("beta", {"mean": mean, "sd": sd, "min": 1.0, "max": 1.0})
    # anything else comes back as it was
    assert _sampling.from_mean_sd("normal", {"mean": mean, "sd": sd}, reason) == ({"mean": mean, "sd": sd}, reason)
    assert _sampling.from_mean_sd(name, {"alpha": 2.0}, reason) == ({"alpha": 2.0}, reason)


@PROPERTY
@given(st.floats(-0.95, 0.95), st.integers(40, 200), st.integers(0, 2**31))
def test_induced_correlation_keeps_every_value_and_reaches_the_target(rho, n, seed) -> None:
    """Iman & Conover: only the pairing changes. Each column keeps exactly its values, a column that isn't
    correlated isn't touched, and the rank correlation lands near the target."""
    rng = random.Random(seed)
    columns = {k: [rng.random() for _ in range(n)] for k in ("a", "b", "c")}
    out = _sampling.induce_correlation(columns, {("a", "b"): rho}, seed=seed)
    assert out == _sampling.induce_correlation(columns, {("a", "b"): rho}, seed=seed)
    for k in columns:
        assert sorted(out[k]) == sorted(columns[k])
    assert out["c"] == columns["c"]
    got = _sampling.spearman(out["a"], out["b"])
    assert got == pytest.approx(rho, abs=0.25 if n < 80 else 0.15)
    # nothing to correlate: the same columns back
    assert _sampling.induce_correlation(columns, {}, seed=seed) is columns
    assert _sampling.induce_correlation(columns, {("a", "missing"): rho}, seed=seed) is columns


@PROPERTY
@given(st.floats(-0.99, 0.99), st.floats(-0.99, 0.99), st.floats(-0.99, 0.99))
def test_correlation_matrix_is_symmetric_or_refused(ab, bc, ac) -> None:
    import numpy as np

    keys = ["a", "b", "c"]
    wanted = {("a", "b"): ab, ("b", "c"): bc, ("c", "a"): ac}
    full = np.array([[1, ab, ac], [ab, 1, bc], [ac, bc, 1]])
    possible = float(np.min(np.linalg.eigvalsh(full))) > 1e-9
    if not possible:
        with pytest.raises(ValueError, match="can't all hold at once"):
            _sampling.correlation_matrix(keys, wanted)
        return
    c = _sampling.correlation_matrix(keys, wanted)
    assert (c == c.T).all() and (np.diag(c) == 1.0).all()
    assert c[0, 1] == ab and c[1, 2] == bc and c[0, 2] == ac


@PROPERTY
@given(probabilities, st.floats(1.0, 500.0), st.integers(0, 2**31))
def test_a_probability_drawn_around_another_is_a_probability(p, n, seed) -> None:
    drawn = _sampling.beta_around(random.Random(seed), p, n)
    assert 0.0 <= drawn <= 1.0
    if p in (0.0, 1.0):  # the impossible and the certain stay put
        assert drawn == p
    else:
        assert drawn == random.Random(seed).betavariate(n * p, n * (1 - p))


# ── truncated sampling (#177: nothing held the min/max truncation in place) ───────────────────────────


@st.composite
def truncated(draw) -> tuple[ParameterUncertainty, float | None, float | None]:
    """A normal, lognormal or gamma cut off below, above or both, with the cut-offs inside its bulk."""
    name = draw(st.sampled_from(["normal", "lognormal", "gamma"]))
    params = {
        "normal": {"mean": draw(st.floats(-50.0, 50.0)), "sd": draw(st.floats(0.5, 10.0))},
        "lognormal": {"mean": draw(st.floats(1.0, 50.0)), "sd": draw(st.floats(0.5, 10.0))},
        "gamma": {"shape": draw(st.floats(1.0, 10.0)), "scale": draw(st.floats(0.5, 5.0))},
    }[name]
    whole = _sampling.Sampler(ParameterUncertainty(target_id="x", distribution=name, params=params))
    a, b = sorted((draw(st.floats(0.05, 0.95)), draw(st.floats(0.05, 0.95))))
    assume(b - a > 0.05)
    lo, hi = whole.ppf(a), whole.ppf(b)
    side = draw(st.sampled_from(["both", "min", "max"]))
    lo, hi = (lo if side != "max" else None), (hi if side != "min" else None)
    cut = params | ({"min": lo} if lo is not None else {}) | ({"max": hi} if hi is not None else {})
    return ParameterUncertainty(target_id="x", distribution=name, params=cut), lo, hi


@PROPERTY
@given(truncated(), st.floats(0.001, 0.999))
def test_a_truncated_distribution_stays_within_its_cut_offs_and_keeps_its_shape(case, u) -> None:
    """Every draw lies between min and max, and the quantile at u is the whole distribution's quantile at
    F(min) + u·(F(max) − F(min)): the distribution conditioned on the range, not clipped to it."""
    spec, lo, hi = case
    whole = _sampling.Sampler(spec.model_copy(update={"params": {k: v for k, v in spec.params.items()
                                                                 if k not in ("min", "max")}}))
    cut = _sampling.Sampler(spec)
    q = cut.ppf(u)
    tol = 1e-6 * (1 + abs(q))
    assert (lo is None or q >= lo - tol) and (hi is None or q <= hi + tol)
    f_lo = whole._cdf(lo) if lo is not None else 0.0
    f_hi = whole._cdf(hi) if hi is not None else 1.0
    assert (cut._u_lo, cut._u_hi) == (pytest.approx(f_lo), pytest.approx(f_hi))
    assert q == pytest.approx(whole.ppf(f_lo + u * (f_hi - f_lo)), rel=1e-9, abs=1e-9)
    assert cut.quantile(u) == q
    assert whole._cdf(q) == pytest.approx(f_lo + u * (f_hi - f_lo), abs=1e-6)


def test_truncation_by_hand_and_where_it_does_not_apply() -> None:
    def sampler(name: str, **params: float) -> _sampling.Sampler:
        return _sampling.Sampler(ParameterUncertainty(target_id="x", distribution=name, params=params))

    # A standard normal kept above 0 is the half-normal: its median is the whole's 75th percentile.
    half = sampler("normal", mean=0.0, sd=1.0, min=0.0)
    assert (half._u_lo, half._u_hi) == (pytest.approx(0.5), 1.0)
    assert half.ppf(0.5) == pytest.approx(0.6744897501960817)
    below = sampler("normal", mean=0.0, sd=1.0, max=0.0)
    assert (below._u_lo, below._u_hi) == (0.0, pytest.approx(0.5))
    assert below.ppf(0.5) == pytest.approx(-0.6744897501960817)
    both = sampler("normal", mean=0.0, sd=1.0, min=-1.0, max=1.0)
    assert both.ppf(0.5) == pytest.approx(0.0, abs=1e-12) and both.ppf(0.0) == pytest.approx(-1.0, abs=1e-6)
    assert both.ppf(1.0) == pytest.approx(1.0, abs=1e-6)
    # For a uniform, triangular or beta, min and max are the range itself, not a truncation.
    for plain in (sampler("uniform", min=2.0, max=4.0), sampler("triangular", min=2.0, mode=3.0, max=4.0),
                  sampler("beta", alpha=2.0, beta=2.0, min=2.0, max=4.0)):
        assert (plain._u_lo, plain._u_hi) == (0.0, 1.0) and plain.ppf(0.5) == pytest.approx(3.0)
    # A cut that leaves nothing, and a distribution not yet chosen, are refused.
    with pytest.raises(ValueError, match="no probability mass"):
        sampler("normal", mean=0.0, sd=1.0, min=50.0)
    with pytest.raises(ValueError, match="no probability mass"):
        sampler("normal", mean=0.0, sd=1.0, min=8.0, max=9.0)
    with pytest.raises(ValueError, match="unknown"):
        sampler("unknown")
    # The quantile is clamped away from 0 and 1, where an unbounded distribution has no value.
    whole = sampler("normal", mean=0.0, sd=1.0)
    assert whole.ppf(0.0) == pytest.approx(whole.ppf(1e-12)) and math.isfinite(whole.ppf(1.0))
    assert whole.ppf(1.0) == pytest.approx(-whole.ppf(0.0))


def test_truncation_without_scipy_matches_with_it(monkeypatch) -> None:
    """The pure-Python fallback truncates a normal and a lognormal the same way."""
    specs = [ParameterUncertainty(target_id="x", distribution="normal", params={"mean": 3.0, "sd": 2.0, "min": 1.0,
                                                                              "max": 6.0}),
             ParameterUncertainty(target_id="x", distribution="lognormal", params={"mean": 3.0, "sd": 2.0,
                                                                                 "min": 1.0})]
    with_scipy = [[_sampling.Sampler(s).ppf(u) for u in (0.1, 0.5, 0.9)] for s in specs]
    monkeypatch.setattr(_sampling, "_scipy_dist", lambda spec: None)
    for spec, want in zip(specs, with_scipy, strict=True):
        pure = _sampling.Sampler(spec)
        assert pure._dist is None
        assert [pure.ppf(u) for u in (0.1, 0.5, 0.9)] == pytest.approx(want, rel=1e-6)
    assert _sampling._pure_cdf(specs[1], 0.0) == 0.0 and _sampling._pure_cdf(specs[1], -1.0) == 0.0


def test_moments_and_error_factor_at_their_edges() -> None:
    """The refusals at each boundary, in words, and the conversions by hand (#177)."""
    with pytest.raises(ValueError, match="^the standard deviation must be positive$"):
        _sampling.moments("gamma", 1.0, 0.0)
    for mean in (0.0, 1.0):
        with pytest.raises(ValueError, match="^a beta's mean must lie strictly between 0 and 1$"):
            _sampling.moments("beta", mean, 0.1)
    # A beta's variance must be below mean·(1 − mean): at 0.5 that is an sd below 0.5.
    with pytest.raises(ValueError, match=r"^a beta with mean 0\.5 needs a standard deviation below 0\.5$"):
        _sampling.moments("beta", 0.5, 0.5)
    with pytest.raises(ValueError, match=r"needs a standard deviation below 0\.4$"):
        _sampling.moments("beta", 0.2, 0.45)
    assert _sampling.moments("beta", 0.5, 0.25) == pytest.approx({"alpha": 1.5, "beta": 1.5})
    with pytest.raises(ValueError, match="^a gamma's mean must be positive$"):
        _sampling.moments("gamma", 0.0, 1.0)
    assert _sampling.moments("gamma", 2.0, 1.0) == pytest.approx({"shape": 4.0, "scale": 0.5})
    with pytest.raises(ValueError, match="convert for beta or gamma; a normal or lognormal takes them as they are$"):
        _sampling.moments("normal", 1.0, 1.0)

    # An error factor of e^z95 is a log-sd of 1: mean = median·e^½, sd = mean·√(e − 1).
    ef = math.exp(_sampling.Z95)
    got = _sampling.error_factor_lognormal(2.0, ef)
    assert got == pytest.approx({"mean": 2.0 * math.exp(0.5), "sd": 2.0 * math.exp(0.5) * math.sqrt(math.e - 1)})
    spec = ParameterUncertainty(target_id="x", distribution="lognormal", params=got)
    sampler = _sampling.Sampler(spec)
    assert sampler.ppf(0.5) == pytest.approx(2.0) and sampler.ppf(0.95) == pytest.approx(2.0 * ef)
    with pytest.raises(ValueError, match="^the median must be positive$"):
        _sampling.error_factor_lognormal(0.0, 3.0)
    with pytest.raises(ValueError, match=r"^the error factor \(95th percentile over the median\) must be greater "
                                         "than 1$"):
        _sampling.error_factor_lognormal(1.0, 1.0)


# ── a threshold on options compared on the same draws ────────────────


@PROPERTY
@given(st.lists(st.tuples(amounts, amounts), min_size=1, max_size=60), st.sampled_from(["<", "<=", ">", ">="]),
       amounts)
def test_option_threshold_shares_and_paired_differences(pairs, op, line) -> None:
    """Each option's share agrees with a count by hand, its error is the binomial one, and the paired
    difference is the difference of the two shares with an error no larger than 1/√n; an option measured
    against itself differs by nothing."""
    from latris.operations.sd_montecarlo import _option_thresholds

    meets = {"<": float.__lt__, "<=": float.__le__, ">": float.__gt__, ">=": float.__ge__}[op]
    asked = [{"asked": "x", "variable": "x", "op": op, "value": line, "index": 0}]
    mine = [{"thresholds": [a]} for a, _ in pairs]
    ref = [{"thresholds": [b]} for _, b in pairs]
    n = len(pairs)
    [row] = _option_thresholds(asked, mine, ref, [0.0])
    met = sum(meets(float(a), line) for a, _ in pairs)
    share = met / n
    assert (row["met"], row["runs"]) == (met, n)
    assert 0.0 <= row["share"] <= 1.0 and row["share"] == pytest.approx(share, rel=1e-3)
    assert row["se"] == pytest.approx(math.sqrt(share * (1 - share) / n), rel=1e-3, abs=1e-12)
    ref_share = sum(meets(float(b), line) for _, b in pairs) / n
    assert row["difference"] == pytest.approx(share - ref_share, rel=1e-3, abs=1e-12)
    assert 0.0 <= row["difference_se"] <= 1 / math.sqrt(n) * (1 + 1e-3)
    [alone] = _option_thresholds(asked, mine, mine, [0.0])
    assert alone["difference"] == 0 and alone["difference_se"] == 0
    assert "difference" not in _option_thresholds(asked, mine, None, [0.0])[0]


# ── influence and dependence ─────────────────────────────────────────────────────────────────────────


@PROPERTY
@given(st.integers(2, 7).flatmap(lambda n: st.tuples(st.just(n), st.sets(
    st.tuples(st.integers(0, n - 1), st.integers(0, n - 1)).filter(lambda e: e[0] != e[1]), min_size=1))),
    st.sampled_from([None, 1, 2, 3]))
def test_rules_that_hold_for_every_map(shape, power) -> None:
    n, edges = shape
    ids = [str(i) for i in range(n)]
    links = [(str(a), str(b)) for a, b in edges]
    try:
        p = inf.influence_dependence(ids, links, power=power)
    except ValueError as e:  # a power the map has no chain of
        assert power and "no chain in the map has" in str(e)
        return
    rows = p["by_factor"]
    assert sum(r["direct_influence"] for r in rows) == sum(r["direct_dependence"] for r in rows) == len(edges)
    assert sum(r["influence"] for r in rows) == pytest.approx(1.0, abs=1e-5)
    assert sum(r["dependence"] for r in rows) == pytest.approx(1.0, abs=1e-5)
    assert sum(p["classes"].values()) == n and all(r["moved"] == (r["class"] != r["direct_class"]) for r in rows)
    # Nothing that sends nothing is influential, and nothing that receives nothing depends.
    assert all(r["class"] in ("dependent", "autonomous") for r in rows if not r["direct_influence"])
    assert all(r["class"] in ("influential", "autonomous") for r in rows if not r["direct_dependence"])
    if power == 1:
        assert all(r["class"] == r["direct_class"] for r in rows)
    if power is None:
        assert (p["longest_chain"] is None) == inf.has_feedback(inf.direct_matrix(ids, links))
        assert p["power"] <= max(inf.CAP, n)


# ── on a project ──────────────────────────────────────────────────────────────────────────────────────


# ── network measures ─────────────────────────────────────────────────────────────────────────────────


@PROPERTY
@given(st.integers(1, 7).flatmap(lambda n: st.tuples(st.just(n), st.sets(
    st.tuples(st.integers(0, n - 1), st.integers(0, n - 1)).filter(lambda e: e[0] != e[1])))))
def test_network_measures_keep_their_rules_for_every_map(shape) -> None:
    n, edges = shape
    ids = [str(i) for i in range(n)]
    links = [(str(a), str(b)) for a, b in edges]
    p = nm.measures(ids, links)
    rows = p["by_factor"]
    assert sum(r["in_degree"] for r in rows) == sum(r["out_degree"] for r in rows) == len(edges)
    assert all(0 <= r[m] <= 1 + 1e-9 for r in rows for m in ("betweenness", "closeness", "eigenvector"))
    assert all(r["reach"] >= r["out_degree"] and r["reached_by"] >= r["in_degree"] for r in rows)
    assert {r["part"] for r in rows} == set(range(1, p["parts"] + 1))
    assert {r["community"] for r in rows} == set(range(1, p["communities"] + 1))
    assert -0.5 <= p["modularity"] <= 1
    by = {r["id"]: r for r in rows}
    home: dict[int, set[int]] = {}
    for r in rows:
        home.setdefault(r["community"], set()).add(r["part"])
        assert (r["eigenvector"] == 0) == (r["in_degree"] + r["out_degree"] == 0)
    assert all(len(v) == 1 for v in home.values())  # a community never spans parts
    for a, b in links:
        assert by[a]["part"] == by[b]["part"]
        assert any(d["id"] == a and d["steps"] == 1 for d in nm.drivers(ids, links, b))
        assert nm.shortest_path(ids, links, a, b)["steps"] == 1
    for r in rows:  # upstream and downstream agree
        assert len(nm.drivers(ids, links, r["id"])) == r["reached_by"]
