"""Tests for graph analysis algorithms (CLD loops + DAG structural)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from latris.operations.graph_analysis import (
    Loop,
    adjustment_sets,
    classify_loop,
    compute_centrality,
    compute_loop_participation,
    d_separation,
    enumerate_paths,
    find_adjustment_sets,
    find_all_loops,
    markov_blanket,
    propagate_polarity,
    topological_sort,
    weakly_connected_components,
)


@dataclass
class E:
    """Minimal edge for testing."""

    id: str
    from_id: str
    to_id: str


@dataclass
class N:
    """Minimal entity for testing."""

    id: str


# ═══════════════════════════════════════════════════════════════════════
# weakly_connected_components (Build→Formalise gate)
# ═══════════════════════════════════════════════════════════════════════


class TestWeaklyConnectedComponents:
    def test_single_chain_is_one_component(self):
        comps = weakly_connected_components(["a", "b", "c"], [E("e1", "a", "b"), E("e2", "b", "c")])
        assert len(comps) == 1
        assert comps[0] == {"a", "b", "c"}

    def test_direction_is_ignored(self):
        # b→a and b→c still connect all three via the undirected projection.
        comps = weakly_connected_components(["a", "b", "c"], [E("e1", "b", "a"), E("e2", "b", "c")])
        assert len(comps) == 1

    def test_orphan_node_is_its_own_component(self):
        comps = weakly_connected_components(["a", "b", "c"], [E("e1", "a", "b")])
        assert len(comps) == 2
        assert {"c"} in comps

    def test_no_edges_all_singletons(self):
        comps = weakly_connected_components(["a", "b", "c"], [])
        assert len(comps) == 3
        assert all(len(c) == 1 for c in comps)

    def test_two_disjoint_subgraphs(self):
        comps = weakly_connected_components(
            ["a", "b", "c", "d"], [E("e1", "a", "b"), E("e2", "c", "d")]
        )
        assert len(comps) == 2


# ═══════════════════════════════════════════════════════════════════════
# CLD: find_all_loops
# ═══════════════════════════════════════════════════════════════════════


class TestFindAllLoops:
    def test_empty_graph(self):
        assert find_all_loops([]) == []

    def test_no_loops(self):
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        assert find_all_loops(edges) == []

    def test_single_self_loop(self):
        edges = [E("e1", "a", "a")]
        loops = find_all_loops(edges)
        assert len(loops) == 1
        assert loops[0].node_ids == ("a",)

    def test_triangle(self):
        edges = [E("e1", "a", "b"), E("e2", "b", "c"), E("e3", "c", "a")]
        loops = find_all_loops(edges)
        assert len(loops) == 1
        assert set(loops[0].node_ids) == {"a", "b", "c"}

    def test_figure_eight(self):
        """Two loops sharing a node."""
        edges = [
            E("e1", "a", "b"),
            E("e2", "b", "a"),  # loop 1: a-b
            E("e3", "a", "c"),
            E("e4", "c", "a"),  # loop 2: a-c
        ]
        loops = find_all_loops(edges)
        assert len(loops) == 2

    def test_diamond_no_extra_loops(self):
        """a→b, a→c, b→d, c→d — no loops (DAG)."""
        edges = [
            E("e1", "a", "b"),
            E("e2", "a", "c"),
            E("e3", "b", "d"),
            E("e4", "c", "d"),
        ]
        assert find_all_loops(edges) == []

    def test_loop_edge_ids_populated(self):
        edges = [E("e1", "a", "b"), E("e2", "b", "a")]
        loops = find_all_loops(edges)
        assert len(loops) == 1
        assert set(loops[0].edge_ids) == {"e1", "e2"}


# ═══════════════════════════════════════════════════════════════════════
# CLD: classify_loop
# ═══════════════════════════════════════════════════════════════════════


class TestClassifyLoop:
    def test_all_positive_is_reinforcing(self):
        loop = Loop(node_ids=("a", "b", "c"), edge_ids=("e1", "e2", "e3"))
        pol = {"e1": "+", "e2": "+", "e3": "+"}
        result = classify_loop(loop, pol)
        assert result.classification == "R"

    def test_one_negative_is_balancing(self):
        loop = Loop(node_ids=("a", "b", "c"), edge_ids=("e1", "e2", "e3"))
        pol = {"e1": "+", "e2": "-", "e3": "+"}
        result = classify_loop(loop, pol)
        assert result.classification == "B"

    def test_two_negatives_is_reinforcing(self):
        loop = Loop(node_ids=("a", "b"), edge_ids=("e1", "e2"))
        pol = {"e1": "-", "e2": "-"}
        result = classify_loop(loop, pol)
        assert result.classification == "R"

    def test_missing_polarity_is_unknown(self):
        loop = Loop(node_ids=("a", "b"), edge_ids=("e1", "e2"))
        pol = {"e1": "+"}  # e2 missing
        result = classify_loop(loop, pol)
        assert result.classification == "unknown"

    def test_ambiguous_polarity_is_unknown(self):
        """An ambiguous edge ("~") cannot contribute a determinate sign,
        so any loop containing one is classified unknown."""
        loop = Loop(node_ids=("a", "b"), edge_ids=("e1", "e2"))
        pol = {"e1": "+", "e2": "~"}
        result = classify_loop(loop, pol)
        assert result.classification == "unknown"


# ═══════════════════════════════════════════════════════════════════════
# CLD: propagate_polarity
# ═══════════════════════════════════════════════════════════════════════


class TestPropagatePolarity:
    def test_simple_chain_positive(self):
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        pol = {"e1": "+", "e2": "+"}
        effects = propagate_polarity("a", edges, pol)
        effect_map = {e.entity_id: e.effect for e in effects}
        assert effect_map["b"] == "+"
        assert effect_map["c"] == "+"

    def test_chain_with_negative(self):
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        pol = {"e1": "+", "e2": "-"}
        effects = propagate_polarity("a", edges, pol)
        effect_map = {e.entity_id: e.effect for e in effects}
        assert effect_map["b"] == "+"
        assert effect_map["c"] == "-"

    def test_ambiguous_via_two_paths(self):
        """a→b (+), a→c (-), b→d (+), c→d (+).
        Path a→b→d: net +. Path a→c→d: net -.  d should be ambiguous.
        """
        edges = [
            E("e1", "a", "b"),
            E("e2", "a", "c"),
            E("e3", "b", "d"),
            E("e4", "c", "d"),
        ]
        pol = {"e1": "+", "e2": "-", "e3": "+", "e4": "+"}
        effects = propagate_polarity("a", edges, pol)
        effect_map = {e.entity_id: e.effect for e in effects}
        assert effect_map["d"] == "ambiguous"

    def test_no_reachable_nodes(self):
        edges = [E("e1", "b", "c")]
        pol = {"e1": "+"}
        effects = propagate_polarity("a", edges, pol)
        assert effects == []


# ═══════════════════════════════════════════════════════════════════════
# CLD: centrality
# ═══════════════════════════════════════════════════════════════════════


class TestCentrality:
    def test_chain(self):
        entities = [N("a"), N("b"), N("c")]
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        results = compute_centrality(entities, edges)
        result_map = {r.entity_id: r for r in results}
        assert result_map["b"].degree_in == 1
        assert result_map["b"].degree_out == 1
        assert result_map["a"].degree_in == 0
        assert result_map["c"].degree_out == 0

    def test_star_center_has_high_betweenness(self):
        """Center of star graph should have highest betweenness."""
        entities = [N("center"), N("a"), N("b"), N("c")]
        edges = [
            E("e1", "a", "center"),
            E("e2", "center", "b"),
            E("e3", "center", "c"),
        ]
        results = compute_centrality(entities, edges)
        result_map = {r.entity_id: r for r in results}
        assert result_map["center"].betweenness > result_map["a"].betweenness


class TestLoopParticipation:
    def test_no_loops(self):
        entities = [N("a"), N("b")]
        result = compute_loop_participation(entities, [])
        assert all(lp.loop_count == 0 for lp in result)

    def test_one_loop(self):
        entities = [N("a"), N("b"), N("c")]
        loops = [Loop(("a", "b"), ("e1", "e2"), "R")]
        result = compute_loop_participation(entities, loops)
        result_map = {lp.entity_id: lp for lp in result}
        assert result_map["a"].loop_count == 1
        assert result_map["a"].reinforcing_count == 1
        assert result_map["c"].loop_count == 0


# ═══════════════════════════════════════════════════════════════════════
# DAG: topological_sort
# ═══════════════════════════════════════════════════════════════════════


class TestTopologicalSort:
    def test_chain(self):
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        order = topological_sort(edges)
        assert order.index("a") < order.index("b") < order.index("c")

    def test_diamond(self):
        edges = [
            E("e1", "a", "b"),
            E("e2", "a", "c"),
            E("e3", "b", "d"),
            E("e4", "c", "d"),
        ]
        order = topological_sort(edges)
        assert order.index("a") < order.index("b")
        assert order.index("a") < order.index("c")
        assert order.index("b") < order.index("d")
        assert order.index("c") < order.index("d")

    def test_cycle_raises(self):
        edges = [E("e1", "a", "b"), E("e2", "b", "a")]
        with pytest.raises(ValueError, match="cycle"):
            topological_sort(edges)


# ═══════════════════════════════════════════════════════════════════════
# DAG: d_separation
# ═══════════════════════════════════════════════════════════════════════


class TestDSeparation:
    def test_chain_unconditional(self):
        """a → b → c: a and c are NOT d-separated (active chain)."""
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        assert d_separation(edges, {"a"}, {"c"}, set()) is False

    def test_chain_conditioned_on_middle(self):
        """a → b → c: a and c ARE d-separated given b."""
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        assert d_separation(edges, {"a"}, {"c"}, {"b"}) is True

    def test_fork_unconditional(self):
        """a ← b → c: a and c are NOT d-separated (active fork)."""
        edges = [E("e1", "b", "a"), E("e2", "b", "c")]
        assert d_separation(edges, {"a"}, {"c"}, set()) is False

    def test_fork_conditioned_on_center(self):
        """a ← b → c: a and c ARE d-separated given b."""
        edges = [E("e1", "b", "a"), E("e2", "b", "c")]
        assert d_separation(edges, {"a"}, {"c"}, {"b"}) is True

    def test_collider_unconditional(self):
        """a → b ← c: a and c ARE d-separated (inactive collider)."""
        edges = [E("e1", "a", "b"), E("e2", "c", "b")]
        assert d_separation(edges, {"a"}, {"c"}, set()) is True

    def test_collider_conditioned_on_collider(self):
        """a → b ← c: a and c are NOT d-separated given b (activated)."""
        edges = [E("e1", "a", "b"), E("e2", "c", "b")]
        assert d_separation(edges, {"a"}, {"c"}, {"b"}) is False

    def test_collider_conditioned_on_descendant(self):
        """a → b ← c, b → d: a and c NOT d-sep given d (collider
        activated via descendant)."""
        edges = [E("e1", "a", "b"), E("e2", "c", "b"), E("e3", "b", "d")]
        assert d_separation(edges, {"a"}, {"c"}, {"d"}) is False

    def test_disconnected_nodes(self):
        """a → b, c → d: a and c ARE d-separated (no path)."""
        edges = [E("e1", "a", "b"), E("e2", "c", "d")]
        assert d_separation(edges, {"a"}, {"c"}, set()) is True

    def test_conditioned_node_reached_from_its_child_stops_the_ball(self):
        """x ← m ← a → y: m blocks the path. The walk reaches m from its child x, and m is a chain
        there (a → m → x), so the ball must stop — it used to be passed on up to a."""
        edges = [E("e1", "a", "m"), E("e2", "m", "x"), E("e3", "a", "y")]
        assert d_separation(edges, {"x"}, {"y"}, set()) is False
        assert d_separation(edges, {"x"}, {"y"}, {"m"}) is True
        assert d_separation(edges, {"x"}, {"y"}, {"a"}) is True
        # ...while a conditioned collider reached from a parent still opens: x → c ← y.
        assert d_separation([E("e1", "x", "c"), E("e2", "y", "c")], {"x"}, {"y"}, {"c"}) is False

    def test_agrees_with_networkx_on_random_dags(self):
        import itertools
        import random

        nx = pytest.importorskip("networkx")
        rng = random.Random(7)
        checked = 0
        for _ in range(150):
            names = [f"n{i}" for i in range(rng.randint(3, 7))]
            pairs = [(a, b) for a, b in itertools.combinations(names, 2) if rng.random() < 0.4]
            edges = [E(f"e{i}", a, b) for i, (a, b) in enumerate(pairs)]
            graph = nx.DiGraph(pairs)
            graph.add_nodes_from(names)
            for x, y in itertools.combinations(names, 2):
                z = {v for v in names if v not in (x, y) and rng.random() < 0.4}
                assert d_separation(edges, {x}, {y}, z) is nx.is_d_separator(graph, {x}, {y}, z), (pairs, x, y, z)
                checked += 1
        assert checked > 1000


# ═══════════════════════════════════════════════════════════════════════
# DAG: markov_blanket
# ═══════════════════════════════════════════════════════════════════════


class TestMarkovBlanket:
    def test_middle_of_chain(self):
        """a → b → c: blanket of b = {a, c}."""
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        assert markov_blanket("b", edges) == {"a", "c"}

    def test_root_node(self):
        """a → b, a → c: blanket of a = {b, c}."""
        edges = [E("e1", "a", "b"), E("e2", "a", "c")]
        assert markov_blanket("a", edges) == {"b", "c"}

    def test_leaf_node(self):
        """a → c, b → c: blanket of c = {a, b}."""
        edges = [E("e1", "a", "c"), E("e2", "b", "c")]
        assert markov_blanket("c", edges) == {"a", "b"}

    def test_co_parents(self):
        """a → c, b → c, c → d: blanket of a = {c, b, d}?
        No: blanket of a = children(a) ∪ parents(a) ∪ co-parents.
        children(a) = {c}, parents(a) = {}, co-parents = other parents
        of a's children = {b}. So blanket = {c, b}.
        """
        edges = [E("e1", "a", "c"), E("e2", "b", "c"), E("e3", "c", "d")]
        assert markov_blanket("a", edges) == {"c", "b"}

    def test_isolated_node(self):
        """No edges involving 'x'."""
        edges = [E("e1", "a", "b")]
        assert markov_blanket("x", edges) == set()


# ═══════════════════════════════════════════════════════════════════════
# DAG: enumerate_paths
# ═══════════════════════════════════════════════════════════════════════


class TestEnumeratePaths:
    def test_single_path(self):
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        paths = enumerate_paths("a", "c", edges)
        assert len(paths) == 1
        assert len(paths[0].nodes) == 3

    def test_no_path(self):
        edges = [E("e1", "a", "b")]
        paths = enumerate_paths("a", "c", edges)
        assert paths == []

    def test_two_paths(self):
        """a→b→d, a→c→d: two paths from a to d."""
        edges = [
            E("e1", "a", "b"),
            E("e2", "b", "d"),
            E("e3", "a", "c"),
            E("e4", "c", "d"),
        ]
        paths = enumerate_paths("a", "d", edges)
        assert len(paths) == 2

    def test_collider_classification(self):
        """a → b ← c: path from a to c through collider b."""
        edges = [E("e1", "a", "b"), E("e2", "c", "b")]
        paths = enumerate_paths("a", "c", edges)
        assert len(paths) == 1
        # Middle node should be classified as collider
        assert paths[0].nodes[1].classification == "collider"


# ═══════════════════════════════════════════════════════════════════════
# DAG: adjustment_sets
# ═══════════════════════════════════════════════════════════════════════


class TestAdjustmentSets:
    def test_single_confounder(self):
        """x ← z → y, x → y: adjust for z."""
        edges = [
            E("e1", "z", "x"),
            E("e2", "z", "y"),
            E("e3", "x", "y"),
        ]
        sets = adjustment_sets("x", "y", edges)
        assert any({"z"} == s for s in sets)

    def test_no_confounding(self):
        """x → y only: no backdoor paths, empty set valid."""
        edges = [E("e1", "x", "y")]
        sets = adjustment_sets("x", "y", edges)
        assert set() in sets

    def test_mediator_not_in_set(self):
        """x → m → y: m is a descendant of x, should not be adjusted for."""
        edges = [E("e1", "x", "m"), E("e2", "m", "y")]
        sets = adjustment_sets("x", "y", edges)
        # Should find the empty set (no confounding)
        assert set() in sets
        # m should not appear in any valid adjustment set
        assert not any("m" in s for s in sets)

    def test_a_factor_between_the_confounder_and_the_cause_is_a_valid_set(self):
        """a → m → x, a → y, x → y: the backdoor path x ← m ← a → y is blocked by m as well as by a."""
        edges = [E("e1", "a", "m"), E("e2", "m", "x"), E("e3", "a", "y"), E("e4", "x", "y")]
        sets = adjustment_sets("x", "y", edges)
        assert {"m"} in sets and {"a"} in sets and len(sets) == 2

    def test_minimal_sets_of_different_sizes_are_all_found(self):
        """C → X, C → D → Y, C → E → Y, X → Y: {C} and {D, E} are both minimal (issue #84)."""
        edges = [E("e1", "c", "x"), E("e2", "c", "d"), E("e3", "d", "y"), E("e4", "c", "e"),
                 E("e5", "e", "y"), E("e6", "x", "y")]
        search = find_adjustment_sets("x", "y", edges)
        assert search.sets == [{"c"}, {"d", "e"}]
        assert search.complete

    def test_sets_larger_than_three_are_found(self):
        """Four separate confounding paths, each through a different factor: only all four block them."""
        edges = [E("x1", "x", "y")]
        for i in range(4):
            edges += [E(f"a{i}", f"c{i}", "x"), E(f"b{i}", f"c{i}", "y")]
        assert adjustment_sets("x", "y", edges) == [{"c0", "c1", "c2", "c3"}]

    def test_the_limit_is_reported(self):
        edges = [E("x1", "x", "y")]
        for i in range(4):
            edges += [E(f"a{i}", f"c{i}", "x"), E(f"b{i}", f"c{i}", "y")]
        search = find_adjustment_sets("x", "y", edges, max_size=3)
        assert search.sets == [] and not search.complete and search.searched_to == 3
        search = find_adjustment_sets("x", "y", edges, max_checks=5)
        assert not search.complete

    def test_many_factors_each_sufficient_alone_end_the_search_at_once(self):
        """X ← a1 ← … ← aN → Y: every a blocks the path alone, so no larger set is minimal. The search stops
        after the single factors, complete, instead of enumerating every combination of them (#111)."""
        import time

        n = 40
        edges = [E("x0", "a1", "x"), E("y0", f"a{n}", "y")]
        edges += [E(f"c{i}", f"a{i + 1}", f"a{i}") for i in range(1, n)]
        started = time.monotonic()
        search = find_adjustment_sets("x", "y", edges)
        assert time.monotonic() - started < 5
        assert search.sets == [{f"a{i}"} for i in sorted(range(1, n + 1), key=lambda i: f"a{i}")]
        assert search.complete and search.searched_to == 1

    def test_the_check_limit_counts_skipped_supersets(self):
        """Two confounders that each need a partner ({c, d} and {e, f} minimal), among spare ancestors: the
        combinations skipped as supersets count towards the limit, so the limit bounds the work."""
        edges = [E("x1", "x", "y")]
        for a, b in (("c", "d"), ("e", "f")):
            edges += [E(f"{a}x", a, "x"), E(f"{a}{b}", a, b), E(f"{b}y", b, "y"),
                      E(f"{b}x", b, "x"), E(f"{a}y", a, "y")]
        full = find_adjustment_sets("x", "y", edges)
        assert full.complete and full.sets == [{"c", "d", "e", "f"}]
        # 4 candidates: 4 + 6 + 4 + 1 = 15 combinations in all.
        assert find_adjustment_sets("x", "y", edges, max_checks=15).complete
        capped = find_adjustment_sets("x", "y", edges, max_checks=14)
        assert not capped.complete and capped.searched_to == 3

    def test_factors_off_every_backdoor_path_are_not_candidates(self):
        """A descendant of the outcome is never needed, and never makes a set minimal."""
        edges = [E("e1", "z", "x"), E("e2", "z", "y"), E("e3", "x", "y"), E("e4", "y", "w")]
        assert adjustment_sets("x", "y", edges) == [{"z"}]


# ── Loop mechanisms ──────────────────────────────────────────────────────


def test_parallel_routes_are_one_mechanism():
    from latris.operations.graph_analysis import Loop, group_loop_mechanisms, loop_mechanism_summary

    # A→B→C→A and A→D→C→A: one mechanism with two routes through one step.
    a = Loop(node_ids=("A", "B", "C"), edge_ids=("1", "2", "3"), classification="R")
    b = Loop(node_ids=("A", "D", "C"), edge_ids=("4", "5", "3"), classification="R")
    # A separate balancing loop.
    c = Loop(node_ids=("X", "Y"), edge_ids=("6", "7"), classification="B")
    assert len(group_loop_mechanisms([a, b, c])) == 2
    assert loop_mechanism_summary([a, b, c]) == "1 reinforcing (2 loops), 1 balancing"


def test_loops_sharing_one_hub_stay_separate():
    from latris.operations.graph_analysis import Loop, group_loop_mechanisms

    # A↔B and A↔C share only A — two mechanisms.
    a = Loop(node_ids=("A", "B"), edge_ids=("1", "2"), classification="B")
    b = Loop(node_ids=("A", "C"), edge_ids=("3", "4"), classification="B")
    assert len(group_loop_mechanisms([a, b])) == 2


def _group_loop_mechanisms_by_pairs(loops: list[Loop]) -> list[list[Loop]]:
    """The definition, comparing every pair — what the indexed version must match."""
    parent = list(range(len(loops)))

    def find(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    sets = [set(loop.node_ids) for loop in loops]
    for i in range(len(loops)):
        for j in range(i + 1, len(loops)):
            same = loops[i].classification == loops[j].classification
            if same and len(sets[i] & sets[j]) >= 2 and len(sets[i] ^ sets[j]) <= 2:
                parent[find(i)] = find(j)
    groups: dict[int, list[Loop]] = {}
    for i, loop in enumerate(loops):
        groups.setdefault(find(i), []).append(loop)
    return list(groups.values())


def test_group_loop_mechanisms_matches_the_pairwise_definition() -> None:
    import random

    from latris.operations.graph_analysis import group_loop_mechanisms

    rnd = random.Random(7)
    for trial in range(300):
        pool = [f"n{i}" for i in range(rnd.randint(3, 9))]
        loops = []
        for k in range(rnd.randint(1, 40)):
            nodes = rnd.sample(pool, rnd.randint(1, len(pool)))
            loops.append(Loop(node_ids=nodes, edge_ids=[f"e{trial}_{k}"], classification=rnd.choice("RB")))
        assert group_loop_mechanisms(loops) == _group_loop_mechanisms_by_pairs(loops), trial


def test_adjustment_sets_match_an_exhaustive_search_on_random_dags():
    """Every minimal back-door set, by brute force over every subset in networkx, on random small DAGs."""
    import itertools
    import random

    import networkx as nx

    rng = random.Random(84)
    for _ in range(150):
        n = rng.randint(4, 8)
        nodes = [f"n{i}" for i in range(n)]
        pairs = [(a, b) for i, a in enumerate(nodes) for b in nodes[i + 1:] if rng.random() < 0.35]
        g = nx.DiGraph(pairs)
        g.add_nodes_from(nodes)
        x, y = rng.sample(nodes, 2)
        if nodes.index(x) > nodes.index(y):
            x, y = y, x
        cut = g.copy()
        cut.remove_edges_from(list(g.out_edges(x)))
        candidates = sorted(set(g) - {x, y} - nx.descendants(g, x))
        valid = [set(z) for k in range(len(candidates) + 1) for z in itertools.combinations(candidates, k)
                 if nx.is_d_separator(cut, {x}, {y}, set(z))]
        expected = sorted(sorted(z) for z in valid if not any(o < z for o in valid))
        edges = [E(f"{a}>{b}", a, b) for a, b in pairs]
        search = find_adjustment_sets(x, y, edges)
        assert search.complete
        assert sorted(sorted(s) for s in search.sets) == expected, (pairs, x, y)
