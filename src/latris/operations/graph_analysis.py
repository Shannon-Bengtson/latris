"""Graph analysis algorithms for CLD and DAG formalisms.

Pure functions — no file I/O, no commits.  Callers load the substrate
and pass it in.  Each function works on edge lists and optional attribute
data, never on file paths.
"""

from __future__ import annotations

import hashlib
import itertools
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, TypeVar

from latris.schema.substrate import MECHANISM_EDGE_KINDS

# ── Protocols ────────────────────────────────────────────────────────────


class _HasDirection(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def from_id(self) -> str: ...

    @property
    def to_id(self) -> str: ...


class _HasId(Protocol):
    @property
    def id(self) -> str: ...


class _HasKind(Protocol):
    @property
    def kind(self) -> str: ...


_EdgeT = TypeVar("_EdgeT", bound=_HasKind)


def causal_edges(edges: Iterable[_EdgeT]) -> list[_EdgeT]:
    """Filter to edges representing mechanisms: causal links, a formula's ``dependency`` links, and
    general (``relation``) links, which a model type reads as its own (``schema.substrate``).

    Loop counts, centrality, and acyclicity checks must use this.
    Non-causal kinds (decision_rule, governance, flow, support, ...)
    represent policy, accountability, or information availability —
    they look like arrows in prose but are not feedback-bearing
    mechanism. Counting them as such was the capability-run inflation
    bug the AI interrogation layer is built to fix.
    """
    return [e for e in edges if e.kind in MECHANISM_EDGE_KINDS]


# ── Result dataclasses ───────────────────────────────────────────────────


@dataclass(frozen=True)
class Loop:
    """An elementary circuit in the graph."""

    node_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    classification: Literal["R", "B", "unknown"] = "unknown"


@dataclass(frozen=True)
class PropagationEffect:
    """Qualitative effect at one node during polarity propagation."""

    entity_id: str
    effect: Literal["+", "-", "ambiguous"]
    paths_positive: int = 0
    paths_negative: int = 0
    # The sign along the shortest route(s) — the first-order effect, before feedback brings it back
    # round. "ambiguous" only when equally short routes disagree. ``None`` when not computed.
    direct_effect: Literal["+", "-", "ambiguous"] | None = None
    direct_steps: int | None = None


@dataclass(frozen=True)
class CentralityResult:
    """Centrality metrics for a single entity."""

    entity_id: str
    degree_in: int
    degree_out: int
    degree_total: int
    betweenness: float


@dataclass(frozen=True)
class LoopParticipation:
    """Loop membership counts for a single entity."""

    entity_id: str
    loop_count: int
    reinforcing_count: int
    balancing_count: int


@dataclass(frozen=True)
class PathNode:
    """A node on a path with its structural classification."""

    entity_id: str
    classification: Literal["chain", "fork", "collider", "endpoint"]


@dataclass(frozen=True)
class GraphPath:
    """An undirected path between two nodes with structural info."""

    nodes: tuple[PathNode, ...]
    is_directed: bool  # True if all edges point in the same direction


# ── Helpers ──────────────────────────────────────────────────────────────


def _build_adj(edges: Sequence[_HasDirection]) -> dict[str, list[tuple[str, str]]]:
    """Build adjacency list: node → [(neighbour, edge_id), ...]."""
    adj: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for e in edges:
        adj[e.from_id].append((e.to_id, e.id))
    return adj


def _build_edge_lookup(edges: Sequence[_HasDirection]) -> dict[tuple[str, str], str]:
    """Build (from_id, to_id) → edge_id lookup."""
    lookup: dict[tuple[str, str], str] = {}
    for e in edges:
        lookup[(e.from_id, e.to_id)] = e.id
    return lookup


def _all_nodes(edges: Sequence[_HasDirection]) -> set[str]:
    """Collect all node IDs referenced by edges."""
    nodes: set[str] = set()
    for e in edges:
        nodes.add(e.from_id)
        nodes.add(e.to_id)
    return nodes


def weakly_connected_components(
    node_ids: list[str], edges: Sequence[_HasDirection]
) -> list[set[str]]:
    """Connected components over the UNDIRECTED projection of the graph.

    Edge direction is ignored. Isolated nodes (no incident edge) come back
    as singleton components, so this doubles as orphan detection: a single
    returned component means the graph is weakly connected with no orphans.
    """
    adj: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        adj[e.from_id].add(e.to_id)
        adj[e.to_id].add(e.from_id)

    seen: set[str] = set()
    components: list[set[str]] = []
    for start in node_ids:
        if start in seen:
            continue
        comp: set[str] = set()
        stack = [start]
        while stack:
            n = stack.pop()
            if n in seen:
                continue
            seen.add(n)
            comp.add(n)
            stack.extend(nb for nb in adj[n] if nb not in seen)
        components.append(comp)
    return components


# ═══════════════════════════════════════════════════════════════════════
# CLD ANALYSIS
# ═══════════════════════════════════════════════════════════════════════


class TooManyLoops(ValueError):
    """More elementary circuits than the caller's ``max_loops``; ``found`` holds those found by then."""

    def __init__(self, message: str, found: list | None = None) -> None:
        super().__init__(message)
        self.found = found or []


LOOP_CAP = 1000  # loops listed before enumeration stops: the count grows exponentially with how densely a map links


class Loops(list):
    """The feedback loops found, at most :data:`LOOP_CAP` of them; ``complete`` is False when there are more
    and the list stopped at the cap (#193)."""

    complete: bool = True

    def count_text(self) -> str:
        """How many, for a sentence: ``"12"``, or ``"more than 1000"`` when the list stopped at the cap."""
        return str(len(self)) if self.complete else f"more than {len(self)}"


def find_loops(edges: Sequence[_HasDirection], *, cap: int = LOOP_CAP) -> Loops:
    """The elementary circuits, at most ``cap`` of them: enumeration stops there rather than run on (or
    raise), and the result says so (``Loops.complete``). What every caller that lists loops uses."""
    try:
        found = find_all_loops(edges, max_loops=cap)
        complete = True
    except TooManyLoops as stopped:
        found, complete = stopped.found, False
    out = Loops(found[:cap])
    out.complete = complete
    return out


def has_loop(edges: Sequence[_HasDirection]) -> bool:
    """Whether there is any feedback loop: a depth-first search for a back edge, linear in the links, where
    listing every loop can take exponential time."""
    adj: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        adj[e.from_id].append(e.to_id)
    state: dict[str, int] = {}  # 1 on the current path, 2 done
    for start in list(adj):
        if start in state:
            continue
        state[start] = 1
        stack = [(start, iter(adj[start]))]
        while stack:
            node, nxt = stack[-1]
            child = next(nxt, None)
            if child is None:
                state[node] = 2
                stack.pop()
            elif state.get(child) == 1:
                return True
            elif child not in state:
                state[child] = 1
                stack.append((child, iter(adj.get(child, ()))))
    return False


def find_all_loops(edges: Sequence[_HasDirection], *, max_loops: int | None = None) -> list[Loop]:
    """Find all elementary circuits using Johnson's algorithm.

    ``max_loops`` stops enumeration (raising :class:`TooManyLoops`, which carries the loops found) once
    more circuits than that are found — loop counts can grow factorially. Use :func:`find_loops`, which
    caps them, or :func:`has_loop` to know whether there is one.

    Based on Donald B. Johnson, "Finding all the elementary circuits
    of a directed graph", SIAM J. Computing, 4(1), 1975, pp. 77–84.

    Returns loops with classification="unknown" — call classify_loop
    to assign R/B based on polarity.
    """
    # Build adjacency as node → [node, ...]
    adj: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        if e.to_id not in adj[e.from_id]:  # parallel links (a flow and a causal link) are one step
            adj[e.from_id].append(e.to_id)

    edge_lookup = _build_edge_lookup(edges)
    nodes = sorted(_all_nodes(edges))
    result: list[Loop] = []

    # Johnson's algorithm
    def _unblock(u: str) -> None:
        blocked_set.discard(u)
        while b_lists[u]:
            w = b_lists[u].pop()
            if w in blocked_set:
                _unblock(w)

    def _circuit(v: str, s: str) -> bool:
        found = False
        stack.append(v)
        blocked_set.add(v)

        for w in adj.get(v, []):
            if w not in node_subset:
                continue
            if w == s:
                # Found a circuit: stack contains the cycle path
                cycle_nodes = tuple(stack)
                cycle_edges: list[str] = []
                for i in range(len(cycle_nodes)):
                    from_n = cycle_nodes[i]
                    to_n = cycle_nodes[(i + 1) % len(cycle_nodes)]
                    eid = edge_lookup.get((from_n, to_n), "")
                    cycle_edges.append(eid)
                result.append(
                    Loop(
                        node_ids=cycle_nodes,
                        edge_ids=tuple(cycle_edges),
                    )
                )
                if max_loops is not None and len(result) > max_loops:
                    raise TooManyLoops(f"more than {max_loops} feedback loops", result)
                found = True
            elif w not in blocked_set and _circuit(w, s):
                found = True

        if found:
            _unblock(v)
        else:
            for w in adj.get(v, []):
                if w in node_subset and v not in b_lists[w]:
                    b_lists[w].add(v)

        stack.pop()
        return found

    for i, s in enumerate(nodes):
        # Only consider the subgraph induced by nodes[i:]
        node_subset = set(nodes[i:])
        blocked_set: set[str] = set()
        b_lists: dict[str, set[str]] = defaultdict(set)
        stack: list[str] = []
        _circuit(s, s)

    return result


def classify_loop(
    loop: Loop,
    polarity_map: dict[str, str],
) -> Loop:
    """Classify a loop as Reinforcing (R) or Balancing (B).

    A loop is Balancing if it contains an odd number of negative ("−")
    edges; Reinforcing if the count is even (including zero).  If any
    edge is missing polarity OR carries the ambiguous polarity "~",
    classification is "unknown" — an ambiguous edge cannot contribute a
    determinate sign to the loop's net effect.
    """
    neg_count = 0
    for eid in loop.edge_ids:
        pol = polarity_map.get(eid)
        if pol is None or pol == "~":
            return Loop(
                node_ids=loop.node_ids,
                edge_ids=loop.edge_ids,
                classification="unknown",
            )
        if pol == "-":
            neg_count += 1

    classification: Literal["R", "B"] = "B" if neg_count % 2 == 1 else "R"
    return Loop(
        node_ids=loop.node_ids,
        edge_ids=loop.edge_ids,
        classification=classification,
    )


def group_loop_mechanisms(loops: list[Loop]) -> list[list[Loop]]:
    """Group elementary cycles that are one feedback mechanism.

    Johnson's algorithm counts every distinct path, so a mechanism with two
    alternative routes through one step (A→B→C→A and A→D→C→A) shows up as
    two loops. Two cycles are merged when they have the same classification,
    share at least two nodes, and differ by at most one alternative step
    (symmetric difference of their node sets ≤ 2). Grouping is transitive.
    """
    parent = list(range(len(loops)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        parent[find(i)] = find(j)

    # Pairs to merge, found without comparing every pair (loop counts run to
    # thousands). Two sets with |a ^ b| <= 2 come down to their common part
    # a & b by dropping r_a elements from a and r_b from b, r_a + r_b <= 2.
    # So index every loop under each "core" left by dropping 0, 1 or 2 of its
    # nodes; two loops pair exactly when they share a core of size >= 2 (that
    # is the |a & b| >= 2 condition) with drop counts summing to <= 2.
    # A core is indexed by an O(1) hash of its nodes (XOR and sum of per-node
    # hashes, updated by subtraction); the real node set is built only for
    # buckets holding more than one loop, so a hash collision can't merge.
    node_sets = [frozenset(loop.node_ids) for loop in loops]
    node_hash: dict[str, int] = {}

    def h(node: str) -> int:
        if node not in node_hash:
            node_hash[node] = int.from_bytes(hashlib.blake2b(node.encode(), digest_size=8).digest(), "big")
        return node_hash[node]

    mask = (1 << 64) - 1
    # key -> [(loop index, dropped nodes)]
    buckets: dict[tuple[str, int, int, int], list[tuple[int, tuple[str, ...]]]] = defaultdict(list)
    hashed: list[tuple[str, list[str], list[int], int, int]] = []
    for idx, nodes in enumerate(node_sets):
        cls = loops[idx].classification
        members = sorted(nodes)
        hs = [h(x) for x in members]
        x_all, s_all, n = 0, 0, len(members)
        for v in hs:
            x_all ^= v
            s_all = (s_all + v) & mask
        hashed.append((cls, members, hs, x_all, s_all))
        if n >= 2:
            buckets[(cls, n, x_all, s_all)].append((idx, ()))
        if n - 1 >= 2:
            for i in range(n):
                buckets[(cls, n - 1, x_all ^ hs[i], (s_all - hs[i]) & mask)].append((idx, (members[i],)))
    # Dropping two nodes only ever pairs with a loop that *is* that core, so
    # those keys are looked up, not stored.
    for idx, (cls, members, hs, x_all, s_all) in enumerate(hashed):
        n = len(members)
        if n - 2 < 2:
            continue
        for i in range(n):
            xi, si = x_all ^ hs[i], (s_all - hs[i]) & mask
            for j in range(i + 1, n):
                key = (cls, n - 2, xi ^ hs[j], (si - hs[j]) & mask)
                if key in buckets:
                    buckets[key].append((idx, (members[i], members[j])))

    for entries in buckets.values():
        if len(entries) < 2:
            continue
        # Split the bucket by its real core (almost always one), and by how
        # many nodes each loop dropped to reach it.
        by_core: dict[frozenset[str], tuple[list[int], list[int], list[int]]] = {}
        for idx, dropped in entries:
            by_core.setdefault(node_sets[idx].difference(dropped), ([], [], []))[len(dropped)].append(idx)
        for whole, one, two in by_core.values():
            if whole:
                # A loop that is the whole core pairs with every loop here.
                for idx in whole[1:] + one + two:
                    union(whole[0], idx)
            else:
                # Each has one node beyond the core: one step apart. (Two loops
                # that each dropped two nodes differ by four: not a pair.)
                for idx in one[1:]:
                    union(one[0], idx)

    groups: dict[int, list[Loop]] = defaultdict(list)
    for i, loop in enumerate(loops):
        groups[find(i)].append(loop)
    return list(groups.values())


def loop_mechanism_summary(loops: list[Loop]) -> str:
    """One phrase counting loops by class, e.g. ``"3 reinforcing, 1 balancing"``.

    Counts mechanisms (see :func:`group_loop_mechanisms`) and notes the raw
    cycle count when they differ, so the figure matches what a reader sees
    in the diagram.
    """
    groups = group_loop_mechanisms(loops)
    parts = []
    for cls, word in (("R", "reinforcing"), ("B", "balancing"), ("unknown", "unclassified")):
        n_groups = sum(1 for g in groups if g[0].classification == cls)
        n_loops = sum(1 for loop in loops if loop.classification == cls)
        if not n_groups:
            continue
        cycles = f" ({n_loops} loops)" if n_loops != n_groups else ""
        parts.append(f"{n_groups} {word}{cycles}")
    return ", ".join(parts)


def propagate_polarity(
    from_id: str,
    edges: Sequence[_HasDirection],
    polarity_map: dict[str, str],
) -> list[PropagationEffect]:
    """Trace qualitative effect from a variable through the graph.

    Follows directed edges downstream, composing polarity along each
    path.  If multiple paths reach the same node with conflicting net
    effects, the effect is "ambiguous".

    Returns one PropagationEffect per reachable node (excluding from_id).
    """
    adj = _build_adj(edges)

    # For each reachable node, track counts of positive and negative paths
    pos_paths: dict[str, int] = defaultdict(int)
    neg_paths: dict[str, int] = defaultdict(int)

    # BFS with sign tracking
    # Queue: (current_node, cumulative_sign)  where sign is +1 or -1
    queue: list[tuple[str, int]] = [(from_id, 1)]  # start with positive
    depth: dict[tuple[str, int], int] = {(from_id, 1): 0}
    first: dict[str, tuple[int, set[int]]] = {}  # node → (shortest steps, signs at that length)

    # Use BFS but track all paths (allow revisiting via different edges)
    # To avoid infinite loops in cyclic graphs, track visited (node, sign) pairs
    seen: set[tuple[str, int]] = {(from_id, 1)}

    while queue:
        current, current_sign = queue.pop(0)
        for neighbour, eid in adj.get(current, []):
            pol = polarity_map.get(eid)
            if pol is None or pol == "~":
                # Unknown or ambiguous polarity — can't propagate a
                # determinate sign through this edge.
                continue
            edge_sign = 1 if pol == "+" else -1
            next_sign = current_sign * edge_sign

            if next_sign == 1:
                pos_paths[neighbour] += 1
            else:
                neg_paths[neighbour] += 1

            steps = depth[(current, current_sign)] + 1
            best = first.get(neighbour)
            if best is None or steps < best[0]:
                first[neighbour] = (steps, {next_sign})
            elif steps == best[0]:
                best[1].add(next_sign)

            state = (neighbour, next_sign)
            if state not in seen:
                seen.add(state)
                depth[state] = steps
                queue.append((neighbour, next_sign))

    # Build results
    all_reached = set(pos_paths.keys()) | set(neg_paths.keys())
    results: list[PropagationEffect] = []
    for nid in sorted(all_reached):
        p = pos_paths.get(nid, 0)
        n = neg_paths.get(nid, 0)
        if p > 0 and n > 0:
            effect: Literal["+", "-", "ambiguous"] = "ambiguous"
        elif p > 0:
            effect = "+"
        else:
            effect = "-"
        steps, signs = first.get(nid, (None, set()))
        direct: Literal["+", "-", "ambiguous"] | None = (
            "ambiguous" if len(signs) > 1 else "+" if signs == {1} else "-" if signs == {-1} else None
        )
        results.append(
            PropagationEffect(
                entity_id=nid,
                effect=effect,
                paths_positive=p,
                paths_negative=n,
                direct_effect=direct,
                direct_steps=steps,
            )
        )
    return results


def compute_centrality(
    entities: list[_HasId],
    edges: Sequence[_HasDirection],
) -> list[CentralityResult]:
    """Compute degree and betweenness centrality for all entities.

    Betweenness uses Brandes' algorithm adapted for directed graphs.
    """
    entity_ids = [e.id for e in entities]
    entity_set = set(entity_ids)

    # Degree
    in_deg: dict[str, int] = defaultdict(int)
    out_deg: dict[str, int] = defaultdict(int)
    for e in edges:
        if e.from_id in entity_set:
            out_deg[e.from_id] += 1
        if e.to_id in entity_set:
            in_deg[e.to_id] += 1

    # Betweenness centrality — Brandes' algorithm (directed)
    adj: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        adj[e.from_id].append(e.to_id)

    betweenness: dict[str, float] = {eid: 0.0 for eid in entity_ids}

    for s in entity_ids:
        # BFS from s
        stack: list[str] = []
        predecessors: dict[str, list[str]] = {v: [] for v in entity_ids}
        sigma: dict[str, int] = {v: 0 for v in entity_ids}
        sigma[s] = 1
        dist: dict[str, int] = {v: -1 for v in entity_ids}
        dist[s] = 0
        queue: list[str] = [s]

        while queue:
            v = queue.pop(0)
            stack.append(v)
            for w in adj.get(v, []):
                if w not in entity_set:
                    continue
                if dist[w] < 0:
                    dist[w] = dist[v] + 1
                    queue.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    predecessors[w].append(v)

        # Back-propagation
        delta: dict[str, float] = {v: 0.0 for v in entity_ids}
        while stack:
            w = stack.pop()
            for v in predecessors[w]:
                if sigma[w] > 0:
                    delta[v] += (sigma[v] / sigma[w]) * (1 + delta[w])
            if w != s:
                betweenness[w] += delta[w]

    # Normalise betweenness (for directed graphs: divide by (n-1)(n-2))
    n = len(entity_ids)
    norm = (n - 1) * (n - 2) if n > 2 else 1

    return [
        CentralityResult(
            entity_id=eid,
            degree_in=in_deg.get(eid, 0),
            degree_out=out_deg.get(eid, 0),
            degree_total=in_deg.get(eid, 0) + out_deg.get(eid, 0),
            betweenness=betweenness.get(eid, 0.0) / norm if norm > 0 else 0.0,
        )
        for eid in entity_ids
    ]


def compute_loop_participation(
    entities: list[_HasId],
    loops: list[Loop],
) -> list[LoopParticipation]:
    """Count how many loops each entity participates in."""
    counts: dict[str, int] = defaultdict(int)
    r_counts: dict[str, int] = defaultdict(int)
    b_counts: dict[str, int] = defaultdict(int)

    for loop in loops:
        for nid in loop.node_ids:
            counts[nid] += 1
            if loop.classification == "R":
                r_counts[nid] += 1
            elif loop.classification == "B":
                b_counts[nid] += 1

    return [
        LoopParticipation(
            entity_id=e.id,
            loop_count=counts.get(e.id, 0),
            reinforcing_count=r_counts.get(e.id, 0),
            balancing_count=b_counts.get(e.id, 0),
        )
        for e in entities
    ]


# ═══════════════════════════════════════════════════════════════════════
# DAG ANALYSIS
# ═══════════════════════════════════════════════════════════════════════


def topological_sort(edges: Sequence[_HasDirection]) -> list[str]:
    """Kahn's algorithm for topological ordering.

    Raises ValueError if the graph has cycles.
    Returns a list of node IDs in topological order.
    """
    in_degree: dict[str, int] = defaultdict(int)
    adj: dict[str, list[str]] = defaultdict(list)
    all_node_ids = _all_nodes(edges)

    for nid in all_node_ids:
        in_degree.setdefault(nid, 0)

    for e in edges:
        adj[e.from_id].append(e.to_id)
        in_degree[e.to_id] += 1

    queue = sorted(nid for nid in all_node_ids if in_degree[nid] == 0)
    result: list[str] = []

    while queue:
        node = queue.pop(0)
        result.append(node)
        for neighbour in adj.get(node, []):
            in_degree[neighbour] -= 1
            if in_degree[neighbour] == 0:
                queue.append(neighbour)

    if len(result) != len(all_node_ids):
        raise ValueError("Graph contains a cycle — topological sort is impossible.")
    return result


def d_separation(
    edges: Sequence[_HasDirection],
    x_ids: set[str],
    y_ids: set[str],
    z_ids: set[str],
) -> bool:
    """Test d-separation using the Bayes-Ball algorithm.

    Returns True if X and Y are d-separated given Z.

    Implementation follows Shachter (1998): start from X nodes,
    propagate through the graph following active-path rules, and
    check if any Y node is reached.
    """
    # Build parent and child adjacency
    children: dict[str, list[str]] = defaultdict(list)
    parents: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        children[e.from_id].append(e.to_id)
        parents[e.to_id].append(e.from_id)

    # Ancestors of Z (needed for collider activation)
    z_ancestors: set[str] = set(z_ids)
    queue = list(z_ids)
    while queue:
        node = queue.pop(0)
        for p in parents.get(node, []):
            if p not in z_ancestors:
                z_ancestors.add(p)
                queue.append(p)

    # Bayes-Ball: track (node, direction) pairs
    # direction = "up" means we arrived from a child (going toward parents)
    # direction = "down" means we arrived from a parent (going toward children)
    visited: set[tuple[str, str]] = set()
    reachable: set[str] = set()
    ball_queue: list[tuple[str, str]] = []

    # Start from X nodes — send the ball in both directions
    for x in x_ids:
        ball_queue.append((x, "up"))
        ball_queue.append((x, "down"))

    while ball_queue:
        node, direction = ball_queue.pop(0)
        if (node, direction) in visited:
            continue
        visited.add((node, direction))

        if node not in z_ids:
            reachable.add(node)

        if direction == "up" and node not in z_ids:
            # Arrived from child, node is NOT conditioned on.
            # Non-collider: pass through to parents and to children.
            for p in parents.get(node, []):
                ball_queue.append((p, "up"))
            for c in children.get(node, []):
                ball_queue.append((c, "down"))

        elif direction == "down" and node not in z_ids:
            # Arrived from parent, node is NOT conditioned on.
            # If node is an ancestor of Z (or in Z), collider path
            # can activate — but since node is NOT in Z, only pass
            # downstream (chain behaviour).
            for c in children.get(node, []):
                ball_queue.append((c, "down"))
            # Also: if this node is an ancestor of Z, a collider
            # at this node is activated. We handle this by checking
            # z_ancestors: if the ball arrived "down" and the node
            # is in z_ancestors, pass "up" to parents too.
            if node in z_ancestors:
                for p in parents.get(node, []):
                    ball_queue.append((p, "up"))

        elif direction == "up" and node in z_ids:
            # Arrived from a child, node IS conditioned on: the ball stops.
            # On any path leaving through a child the node is a chain
            # (parent → node → child) or a fork (child ← node → child),
            # and conditioning on it blocks both.
            continue

        elif direction == "down" and node in z_ids:
            # Arrived from a parent, node IS conditioned on.
            # Onward to a child it is a chain: blocked. Back up to another
            # parent it is a collider (parent → node ← parent), which
            # conditioning opens: pass to parents.
            for p in parents.get(node, []):
                ball_queue.append((p, "up"))

    # X and Y are d-separated if no Y node is reachable
    return not bool(y_ids & reachable)


def markov_blanket(
    entity_id: str,
    edges: Sequence[_HasDirection],
) -> set[str]:
    """Compute the Markov blanket of an entity in a DAG.

    The Markov blanket = parents ∪ children ∪ co-parents
    (other parents of this entity's children).
    """
    parent_ids: set[str] = set()
    child_ids: set[str] = set()

    for e in edges:
        if e.to_id == entity_id:
            parent_ids.add(e.from_id)
        if e.from_id == entity_id:
            child_ids.add(e.to_id)

    # Co-parents: other parents of this entity's children
    co_parent_ids: set[str] = set()
    for e in edges:
        if e.to_id in child_ids and e.from_id != entity_id:
            co_parent_ids.add(e.from_id)

    return parent_ids | child_ids | co_parent_ids


def enumerate_paths(
    from_id: str,
    to_id: str,
    edges: Sequence[_HasDirection],
) -> list[GraphPath]:
    """Find all undirected paths between two nodes.

    Each intermediate node is classified as chain, fork, or collider
    based on edge directions relative to the path.

    Operates on the undirected skeleton of the graph.
    """
    # Build undirected adjacency with edge direction info
    # For each pair, track whether the original edge is from→to or to→from
    undirected: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    # Each entry: (neighbour, edge_id, direction) where direction is
    # "forward" if edge goes current→neighbour, "backward" if neighbour→current
    for e in edges:
        undirected[e.from_id].append((e.to_id, e.id, "forward"))
        undirected[e.to_id].append((e.from_id, e.id, "backward"))

    # DFS to find all simple paths
    raw_paths: list[list[tuple[str, str, str]]] = []
    # Each path element: (node_id, edge_id_used_to_arrive, arrival_direction)

    def _dfs(
        current: str,
        path: list[tuple[str, str, str]],
        visited: set[str],
    ) -> None:
        if current == to_id:
            raw_paths.append(list(path))
            return
        for neighbour, eid, direction in undirected.get(current, []):
            if neighbour not in visited:
                visited.add(neighbour)
                path.append((neighbour, eid, direction))
                _dfs(neighbour, path, visited)
                path.pop()
                visited.discard(neighbour)

    _dfs(from_id, [(from_id, "", "start")], {from_id})

    # Classify nodes on each path
    result: list[GraphPath] = []
    for raw in raw_paths:
        nodes: list[PathNode] = []
        is_directed = True

        for i, (nid, _eid, direction) in enumerate(raw):
            if i == 0 or i == len(raw) - 1:
                nodes.append(PathNode(entity_id=nid, classification="endpoint"))
            else:
                # Classify based on edge directions relative to this node
                # arrival_direction: how we got TO this node
                # departure_direction: how we LEAVE this node
                arrival_dir = raw[i][2]  # direction of edge bringing us here
                departure_dir = raw[i + 1][2]  # direction of edge leaving here

                # "forward" arrival means edge points INTO this node
                # "backward" arrival means edge points AWAY from this node
                # For classification:
                # chain: one in, one out (→ X →)
                # fork: both out (← X →)
                # collider: both in (→ X ←)
                incoming_from_prev = arrival_dir == "forward"
                incoming_from_next = departure_dir == "backward"

                if incoming_from_prev and incoming_from_next:
                    cls = "collider"
                elif not incoming_from_prev and not incoming_from_next:
                    cls = "fork"
                else:
                    cls = "chain"

                nodes.append(PathNode(entity_id=nid, classification=cls))

            # Track if path is fully directed (all edges forward)
            if direction not in ("start", "forward"):
                is_directed = False

        result.append(
            GraphPath(
                nodes=tuple(nodes),
                is_directed=is_directed,
            )
        )

    return result


#: How far the minimal-adjustment-set search goes before it stops and says so.
ADJUSTMENT_MAX_SIZE = 10
ADJUSTMENT_MAX_CHECKS = 50_000


@dataclass(frozen=True)
class AdjustmentSearch:
    """Every minimal back-door adjustment set the search found, and whether it looked everywhere.

    ``complete`` is False when the search stopped at ``max_size`` factors or ``max_checks`` candidate sets
    (tested, or skipped as supersets of a set already found) before going through every one; a larger minimal
    set may then exist. ``searched_to`` is the
    largest set size tried in full (None if no search was needed).
    """

    sets: list[set[str]]
    complete: bool
    searched_to: int | None
    max_size: int
    max_checks: int


def _ancestors(nodes: set[str], edges: Sequence[_HasDirection]) -> set[str]:
    parents: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        parents[e.to_id].append(e.from_id)
    out: set[str] = set()
    stack = [p for n in nodes for p in parents.get(n, [])]
    while stack:
        n = stack.pop()
        if n not in out:
            out.add(n)
            stack.extend(parents.get(n, []))
    return out


def find_adjustment_sets(
    exposure_id: str,
    outcome_id: str,
    edges: Sequence[_HasDirection],
    *,
    max_size: int = ADJUSTMENT_MAX_SIZE,
    max_checks: int = ADJUSTMENT_MAX_CHECKS,
) -> AdjustmentSearch:
    """Every minimal sufficient adjustment set for exposure → outcome, by the back-door criterion.

    A set Z is valid if no node in Z is a descendant of the exposure and Z d-separates exposure and
    outcome in the graph with the exposure's outgoing edges removed. It is minimal if no proper subset
    is valid. Minimal sets can differ in size ({C} and {D, E} can both be minimal), so the search runs
    through every size, skipping supersets of sets already found (a factor sufficient alone drops out of
    the later sizes altogether), until it runs out of candidates or reaches ``max_size`` factors or
    ``max_checks`` candidate sets looked at; the result says which.

    Candidates are restricted to ancestors of the exposure or outcome in the manipulated graph: a
    minimal d-separator always lies among them (Tian, Paz & Pearl 1998, Theorem 2).
    """
    manipulated = [e for e in edges if e.from_id != exposure_id]
    if d_separation(manipulated, {exposure_id}, {outcome_id}, set()):
        return AdjustmentSearch([set()], True, None, max_size, max_checks)

    children_adj: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        children_adj[e.from_id].append(e.to_id)
    desc_of_exposure: set[str] = set()
    queue = list(children_adj.get(exposure_id, []))
    while queue:
        node = queue.pop()
        if node not in desc_of_exposure:
            desc_of_exposure.add(node)
            queue.extend(children_adj.get(node, []))

    candidates = sorted(
        _ancestors({exposure_id, outcome_id}, manipulated) - desc_of_exposure - {exposure_id, outcome_id}
    )
    # ``pool``: the candidates a further minimal set could still be made of. A factor that is sufficient alone
    # leaves it, since every larger set holding it is a superset of a set already found.
    pool = list(candidates)
    found: list[set[str]] = []
    checks = 0  # combinations looked at, tested or skipped: enumerating them is what takes the time
    searched_to = 0
    size = 1
    while size <= min(max_size, len(pool)):
        for combo in itertools.combinations(pool, size):
            checks += 1
            if checks > max_checks:
                return AdjustmentSearch(_sorted_sets(found), False, searched_to, max_size, max_checks)
            z = set(combo)
            if any(m <= z for m in found):
                continue
            if d_separation(manipulated, {exposure_id}, {outcome_id}, z):
                found.append(z)
        searched_to = size
        if size == 1:
            pool = [c for c in pool if {c} not in found]
        size += 1
    return AdjustmentSearch(_sorted_sets(found), searched_to >= len(pool), searched_to, max_size, max_checks)


def _sorted_sets(sets: list[set[str]]) -> list[set[str]]:
    return sorted(sets, key=lambda s: (len(s), sorted(s)))


def adjustment_sets(
    exposure_id: str,
    outcome_id: str,
    edges: Sequence[_HasDirection],
    *,
    max_size: int = ADJUSTMENT_MAX_SIZE,
) -> list[set[str]]:
    """The minimal sufficient adjustment sets (see :func:`find_adjustment_sets`, which also says
    whether the search was complete). ``[set()]`` if no adjustment is needed, ``[]`` if none was found."""
    return find_adjustment_sets(exposure_id, outcome_id, edges, max_size=max_size).sets


