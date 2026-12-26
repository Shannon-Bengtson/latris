"""Network measures of a map: for each factor its degrees, betweenness, closeness, eigenvector centrality,
reach and community; what drives a factor, upstream; and the shortest directed path between two.

The measures are not defined the same way on every graph, so each is given here as computed, and the
result carries these sentences (``DEFINITIONS``) with its figures:

- a link from a factor to itself is left out, and two links between the same pair the same way count once;
- **direction** is followed by the degrees, betweenness, closeness, reach and the paths, and ignored by
  eigenvector centrality and the communities (a map with no feedback has no eigenvector centrality worth
  the name when direction is followed: every factor nothing reaches would score 0);
- **a link's sign** is never read: a link counts whether it raises or lowers;
- **weights** enter the weighted degrees alone, by their size (a weight of −0.6 adds 0.6);
- **a map in several unconnected parts**: betweenness and reach need no change (an unreachable pair
  contributes nothing); closeness is Wasserman and Faust's, which scales by the share of the map reached;
  eigenvector centrality is worked out inside each part and scaled so the part's highest is 1, so it is
  compared within a part and not across parts; communities never span parts.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from typing import Any

DEFINITIONS: dict[str, str] = {
    "degree": "In-degree: the factors that act on it. Out-degree: the factors it acts on. Direction followed; "
              "a link counts once whatever its sign.",
    "weighted degree": "The summed sizes of the weights on the links in and out (a weight of −0.6 adds 0.6); a "
                       "link with no weight adds nothing. Only where the links carry numbers.",
    "betweenness": "The share of shortest directed paths between other pairs of factors that pass through it "
                   "(Brandes' algorithm), divided by (N − 1)(N − 2). A pair with no directed path adds "
                   "nothing. Sign and weight not read.",
    "closeness": "Outward, along directed links: with r factors reachable and S the summed steps to them, "
                 "(r / (N − 1)) × (r / S) (Wasserman & Faust), so reaching little of the map scores low; 0 "
                 "when it reaches nothing.",
    "eigenvector": "Direction, sign and weight ignored: a factor scores high when its neighbours do. Worked "
                   "out inside each connected part and scaled so the part's highest is 1: compare within a "
                   "part, not across parts. 0 for a factor with no link.",
    "reach": "Reach: the factors a chain of directed links leads to from it. Reached by: the factors with a "
             "chain to it. Outcomes reached: how many of the model's outcomes are in its reach.",
    "community": "Groups with more links inside than expected by chance: greedy modularity (Clauset, Newman & "
                 "Moore), direction, sign and weight ignored. A community never spans unconnected parts; a "
                 "factor with no link is its own.",
}


def _clean(ids: list[str], links: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    known = set(ids)
    return list(dict.fromkeys((a, b) for a, b in links if a in known and b in known and a != b))


def _distances(start: str, adj: Mapping[str, list[str]]) -> dict[str, int]:
    """Steps from ``start`` to each factor it reaches (itself excluded)."""
    dist = {start: 0}
    queue = deque([start])
    while queue:
        v = queue.popleft()
        for w in adj.get(v, []):
            if w not in dist:
                dist[w] = dist[v] + 1
                queue.append(w)
    del dist[start]
    return dist


def betweenness(ids: list[str], adj: Mapping[str, list[str]]) -> dict[str, float]:
    """Brandes' algorithm on directed shortest paths, divided by (N − 1)(N − 2)."""
    score = dict.fromkeys(ids, 0.0)
    for s in ids:
        order: list[str] = []
        before: dict[str, list[str]] = {v: [] for v in ids}
        ways = dict.fromkeys(ids, 0)
        ways[s] = 1
        dist = {s: 0}
        queue = deque([s])
        while queue:
            v = queue.popleft()
            order.append(v)
            for w in adj.get(v, []):
                if w not in dist:
                    dist[w] = dist[v] + 1
                    queue.append(w)
                if dist[w] == dist[v] + 1:
                    ways[w] += ways[v]
                    before[w].append(v)
        credit = dict.fromkeys(ids, 0.0)
        for w in reversed(order):
            for v in before[w]:
                credit[v] += ways[v] / ways[w] * (1 + credit[w])
            if w != s:
                score[w] += credit[w]
    n = len(ids)
    norm = (n - 1) * (n - 2)
    return {i: (score[i] / norm if norm > 0 else 0.0) for i in ids}


def closeness(reached: Mapping[str, int], n: int) -> float:
    """Wasserman & Faust's closeness from the steps to each factor reached, in a map of ``n``."""
    r, total = len(reached), sum(reached.values())
    return (r / (n - 1)) * (r / total) if r and n > 1 else 0.0


def parts(ids: list[str], neighbours: Mapping[str, set[str]]) -> list[list[str]]:
    """The connected parts (direction ignored), each in the order given, the largest first."""
    seen: set[str] = set()
    out: list[list[str]] = []
    for i in ids:
        if i in seen:
            continue
        group, queue = {i}, deque([i])
        while queue:
            for w in neighbours[queue.popleft()]:
                if w not in group:
                    group.add(w)
                    queue.append(w)
        seen |= group
        out.append([x for x in ids if x in group])
    return sorted(out, key=len, reverse=True)


# Eigenvector centrality is found by repeating one step until the values stop moving. A long, thin part
# (a chain of fifty factors) takes thousands of steps where a well-linked one takes dozens, so the limit is
# on the work, a step costing a part's factors plus twice its links, and not on the steps.
EIGEN_WORK = 3_000_000
EIGEN_TOLERANCE = 1e-12
NOT_SETTLED = ("Eigenvector centrality had not settled in every part of this map when its limit on work was "
               "reached (a long, thin part settles slowly): read those values as approximate.")


def eigenvector(part: list[str], neighbours: Mapping[str, set[str]], *, work: int | None = None,
                tolerance: float = EIGEN_TOLERANCE) -> tuple[dict[str, float], bool]:
    """Eigenvector centrality inside one connected part, the highest scaled to 1, and whether it settled.

    Power iteration on the adjacency plus the identity, which has the same leading vector and settles on a
    part that would otherwise alternate (a chain, a star). It stops when no value moves by ``tolerance`` in
    a step: what is then left of the error is that movement over the share of it a step removes, well
    inside the six decimals reported. A part that has not got there within ``work`` (``EIGEN_WORK`` unless
    given) comes back as it stands, marked not settled, and the result says so."""
    if len(part) < 2:
        return dict.fromkeys(part, 0.0), True
    x = dict.fromkeys(part, 1.0)
    step = len(part) + sum(len(neighbours[i]) for i in part)
    for _ in range(max((EIGEN_WORK if work is None else work) // step, 1)):
        nxt = {i: x[i] + sum(x[j] for j in neighbours[i]) for i in part}
        top = max(nxt.values())
        nxt = {i: v / top for i, v in nxt.items()}
        moved = max(abs(nxt[i] - x[i]) for i in part)
        x = nxt
        if moved < tolerance:
            return x, True
    return x, False


def communities(ids: list[str], neighbours: Mapping[str, set[str]]) -> tuple[list[list[str]], float]:
    """Greedy modularity (Clauset, Newman & Moore): start with each factor alone and keep joining the two
    linked groups whose union raises modularity most, until none does. Ties go to the pair that comes
    first in the order given, so the same map always gives the same groups. Returns the groups, the
    largest first, and their modularity."""
    m = sum(len(neighbours[i]) for i in ids) / 2
    if not m:
        return [[i] for i in ids], 0.0
    group = {i: n for n, i in enumerate(ids)}
    members: dict[int, list[str]] = {n: [i] for n, i in enumerate(ids)}
    degree = {n: float(len(neighbours[i])) for n, i in enumerate(ids)}
    between: dict[tuple[int, int], float] = {}
    for i in ids:
        for j in neighbours[i]:
            a, b = group[i], group[j]
            if a < b:
                between[(a, b)] = between.get((a, b), 0.0) + 1
    while between:
        gain, pair = max(((links / m - degree[a] * degree[b] / (2 * m * m), (-a, -b))
                          for (a, b), links in between.items()), key=lambda t: t)
        if gain <= 1e-12:
            break
        a, b = -pair[0], -pair[1]
        members[a] += members.pop(b)
        degree[a] += degree.pop(b)
        merged: dict[tuple[int, int], float] = {}
        for (p, q), links in between.items():
            p, q = (a if p == b else p), (a if q == b else q)
            if p != q:
                key = (min(p, q), max(p, q))
                merged[key] = merged.get(key, 0.0) + links
        between = merged
    order = {i: n for n, i in enumerate(ids)}
    groups = sorted((sorted(g, key=order.__getitem__) for g in members.values()),
                    key=lambda g: (-len(g), order[g[0]]))
    home = {i: n for n, g in enumerate(groups) for i in g}
    inside = [0.0] * len(groups)
    ends = [0.0] * len(groups)
    for i in ids:
        ends[home[i]] += len(neighbours[i])
        inside[home[i]] += len([j for j in neighbours[i] if home[j] == home[i]]) / 2
    quality = sum(inside[k] / m - (ends[k] / (2 * m)) ** 2 for k in range(len(groups)))
    return groups, quality


def measures(ids: list[str], links: Iterable[tuple[str, str]], *,
             weights: Mapping[tuple[str, str], float | None] | None = None,
             outcomes: Iterable[str] = ()) -> dict[str, Any]:
    """Every measure for the map with factors ``ids`` and ``links`` as (from, to).

    ``weights``: by (from, to), where the links carry numbers (None: they don't, and there is no weighted
    degree). ``outcomes``: the factors that are outcomes. Factors come back in the order given.
    """
    edges = _clean(ids, links)
    n = len(ids)
    out_adj: dict[str, list[str]] = {i: [] for i in ids}
    in_adj: dict[str, list[str]] = {i: [] for i in ids}
    both: dict[str, set[str]] = {i: set() for i in ids}
    for a, b in edges:
        out_adj[a].append(b)
        in_adj[b].append(a)
        both[a].add(b)
        both[b].add(a)
    between = betweenness(ids, out_adj)
    groups, modularity = communities(ids, both)
    community = {i: k for k, g in enumerate(groups) for i in g}
    pieces = parts(ids, both)
    piece = {i: k for k, g in enumerate(pieces) for i in g}
    eigen: dict[str, float] = {}
    eigen_settled = True
    for g in pieces:
        values, settled = eigenvector(g, both)
        eigen.update(values)
        eigen_settled = eigen_settled and settled
    wanted = set(outcomes) & set(ids)
    unweighted = [(a, b) for a, b in edges if weights is not None and weights.get((a, b)) is None]
    rows = []
    for i in ids:
        down = _distances(i, out_adj)
        row: dict[str, Any] = {
            "id": i, "in_degree": len(in_adj[i]), "out_degree": len(out_adj[i]),
            "weighted_in": None, "weighted_out": None,
            "betweenness": round(between[i], 6), "closeness": round(closeness(down, n), 6),
            "eigenvector": round(eigen[i], 6), "reach": len(down), "reached_by": len(_distances(i, in_adj)),
            "outcomes_reached": len(wanted & set(down)), "part": piece[i] + 1, "community": community[i] + 1,
        }
        if weights is not None:
            row["weighted_in"] = round(sum(abs(weights.get((a, i)) or 0.0) for a in in_adj[i]), 6)
            row["weighted_out"] = round(sum(abs(weights.get((i, b)) or 0.0) for b in out_adj[i]), 6)
        rows.append(row)
    return {
        "factors": n, "links": len(edges), "parts": len(pieces), "communities": len(groups),
        "modularity": round(modularity, 6), "weighted": weights is not None, "unweighted": unweighted,
        "eigenvector_settled": eigen_settled,
        "outcomes": [i for i in ids if i in wanted], "by_factor": rows,
    }


def drivers(ids: list[str], links: Iterable[tuple[str, str]], target: str, *,
            steps: int | None = None) -> list[dict[str, Any]]:
    """What drives ``target``: each factor with a chain of directed links to it, how many steps away by the
    shortest, how many shortest chains there are, and the factor that chain goes through next. ``steps``
    keeps those within that many. Nearest first."""
    if steps is not None and steps < 1:
        raise ValueError("steps is 1 or more")
    into: dict[str, list[str]] = {i: [] for i in ids}
    for a, b in _clean(ids, links):
        into[b].append(a)
    dist = {target: 0}
    ways = {target: 1}
    via: dict[str, str] = {}
    queue = deque([target])
    while queue:
        v = queue.popleft()
        if steps is not None and dist[v] >= steps:
            continue
        for w in into[v]:
            if w not in dist:
                dist[w], ways[w], via[w] = dist[v] + 1, 0, v
                queue.append(w)
            if dist[w] == dist[v] + 1:
                ways[w] += ways[v]
    order = {i: n for n, i in enumerate(ids)}
    return [{"id": i, "steps": dist[i], "shortest_chains": ways[i], "next": via[i]}
            for i in sorted(via, key=lambda i: (dist[i], order[i]))]


def shortest_path(ids: list[str], links: Iterable[tuple[str, str]], source: str,
                  target: str) -> dict[str, Any] | None:
    """The shortest chain of directed links from ``source`` to ``target``: its factors in order, its length,
    and how many chains are that short (the one given is the first in the map's order). None when there is
    no directed chain."""
    out: dict[str, list[str]] = {i: [] for i in ids}
    for a, b in _clean(ids, links):
        out[a].append(b)
    dist = {source: 0}
    ways = {source: 1}
    came: dict[str, str] = {}
    queue = deque([source])
    while queue:
        v = queue.popleft()
        for w in out[v]:
            if w not in dist:
                dist[w], ways[w], came[w] = dist[v] + 1, 0, v
                queue.append(w)
            if dist[w] == dist[v] + 1:
                ways[w] += ways[v]
    if source == target or target not in dist:
        return None
    path = [target]
    while path[-1] != source:
        path.append(came[path[-1]])
    return {"path": path[::-1], "steps": dist[target], "shortest_chains": ways[target]}


# ── on a project ──────────────────────────────────────────────────────────────────────────────────────


def kind(model_type: str) -> str:
    return f"{model_type}-network"


def _map(root: Any, model_type: str | None = None) -> tuple[
        Any, list[str], list[tuple[str, str]], dict[str, str]]:
    """The project's map as ids, links and labels. With ``model_type``: as that type reads it, without
    what a person left out of it (``operations/membership.py``), since the measures are that type's."""
    from latris.repo.project import require_project
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    if model_type:
        from latris.operations.membership import without_left_out

        substrate = without_left_out(paths, model_type, substrate)
    return (paths, [e.id for e in substrate.entities], [(e.from_id, e.to_id) for e in substrate.edges],
            {e.id: e.label for e in substrate.entities})


def analyse(model_type: str, *, weights: dict[tuple[str, str], float | None] | None = None,
            outcomes: Iterable[str] = (), root: Any = None) -> dict[str, Any]:
    """The project's map as ``model_type`` reads it (without what was left out of it), as a result:
    factors named by label, those most paths run through first.

    ``weights`` (the numbers the type's links carry) and ``outcomes`` are the model type's to give:
    ``operations/formalisms/network_measures.analyse`` reads them, refuses a type that isn't a whole
    map, and calls this. This module imports nothing of the model types.
    """
    _, ids, links, label = _map(root, model_type)
    if not ids:
        raise ValueError("the map has no factors yet")
    payload = measures(ids, links, weights=weights, outcomes=outcomes)
    for row in payload["by_factor"]:
        row["label"] = label[row["id"]]
    payload["by_factor"].sort(key=lambda r: (-r["betweenness"], -(r["in_degree"] + r["out_degree"]), r["label"]))
    payload["unweighted"] = [f"{label[a]} -> {label[b]}" for a, b in payload["unweighted"]]
    payload["outcomes"] = [label[i] for i in payload["outcomes"]]
    used = [k for k in DEFINITIONS if k != "weighted degree" or payload["weighted"]]
    return {"model_type": model_type, **payload, "definitions": {k: DEFINITIONS[k] for k in used}}


def project_shortest_path(source_id: str, target_id: str, *, root: Any = None) -> dict[str, Any] | None:
    _, ids, links, label = _map(root)
    found = shortest_path(ids, links, source_id, target_id)
    return found and {**found, "labels": [label[i] for i in found["path"]]}


def describe(p: dict[str, Any]) -> str:
    top = [r["label"] for r in p["by_factor"][:3] if r["betweenness"] > 0]
    reach = max(p["by_factor"], key=lambda r: (r["outcomes_reached"], r["reach"]), default=None)
    out = (f"Network measures of {p['factors']} factors and {p['links']} links: {p['parts']} connected "
           f"part(s), {p['communities']} communities (modularity {p['modularity']:.2f})")
    if top:
        out += f"; most paths run through {', '.join(top)}"
    if reach and p["outcomes"] and reach["outcomes_reached"]:
        out += (f"; {reach['label']} reaches the most outcomes ({reach['outcomes_reached']} of "
                f"{len(p['outcomes'])})")
    return out


def record(payload: dict[str, Any], *, root: Any = None) -> tuple[str, str]:
    """Record the measures for the report: one result per type, replaced when run again."""
    from latris.operations.analysis_results import record_result

    k = kind(payload["model_type"])
    sha, run = record_result(
        kind=k, key=k, payload=payload, purpose="other",
        algorithm="network measures: degree, betweenness (Brandes), closeness (Wasserman & Faust), eigenvector "
                  "centrality, reach, greedy-modularity communities",
        library_version="latris", summary=describe(payload), model_type=payload["model_type"],
        commit_subject="Analysis: network measures", root=root,
    )
    return sha, run.id
