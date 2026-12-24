"""The structural indices of a fuzzy cognitive map (Özesmi & Özesmi 2004): what an FCM study reports about
the map's shape before any inference is run.

Read from the weights alone. With ``a[i][j]`` the weight of the link from factor i to factor j (0 where
there is none) and N factors:

- **outdegree** ``od(i) = Σ_j |a[i][j]|`` and **indegree** ``id(i) = Σ_j |a[j][i]|``: the summed strength of
  what a factor sends and receives; **centrality** ``c(i) = od(i) + id(i)``.
- a **transmitter** sends and receives nothing (od > 0, id = 0), a **receiver** the reverse, an
  **ordinary** factor does both; a factor with no weighted link is none of them.
- **density** ``D = C / (N(N − 1))``: the links there are, of those there could be between different
  factors. The source gives ``C / N²`` as well, for maps where a factor can act on itself; Latris draws no
  such link, so it uses the first.
- **complexity** ``R / T``: receivers per transmitter (undefined with no transmitter).
- **hierarchy index** (MacDonald 1983) ``h = 12 / ((N − 1) N (N + 1)) · Σ_i (od(i) − mean od)²``:
  0 for a fully democratic map (every factor sends the same), 1 for a fully hierarchical one (outdegrees
  0, 1, …, N − 1).

A link with no weight set is counted as a connection and reported, and adds nothing to a degree.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

Role = Literal["transmitter", "receiver", "ordinary", "unconnected"]


def role(outdegree: float, indegree: float) -> Role:
    if outdegree > 0 and indegree > 0:
        return "ordinary"
    if outdegree > 0:
        return "transmitter"
    if indegree > 0:
        return "receiver"
    return "unconnected"


def hierarchy_index(outdegrees: list[float]) -> float | None:
    """MacDonald's hierarchy index of the outdegrees; None for fewer than two factors."""
    n = len(outdegrees)
    if n < 2:
        return None
    mean = sum(outdegrees) / n
    return 12 / ((n - 1) * n * (n + 1)) * sum((od - mean) ** 2 for od in outdegrees)


def fcm_indices(ids: list[str], links: Iterable[tuple[str, str, str]],
                weights: Mapping[str, float]) -> dict[str, Any]:
    """The indices of the map with factors ``ids`` and ``links`` as (link id, from, to); ``weights`` by
    link id. Factors come back in the order given."""
    out = dict.fromkeys(ids, 0.0)
    into = dict.fromkeys(ids, 0.0)
    connections, unweighted = 0, []
    for link_id, source, target in links:
        if source not in out or target not in out:
            continue
        connections += 1
        weight = weights.get(link_id)
        if weight is None:
            unweighted.append(link_id)
            continue
        out[source] += abs(weight)
        into[target] += abs(weight)
    n = len(ids)
    factors = [{"id": i, "outdegree": out[i], "indegree": into[i], "centrality": out[i] + into[i],
                "role": role(out[i], into[i])} for i in ids]
    count = {r: sum(1 for f in factors if f["role"] == r) for r in ("transmitter", "receiver", "ordinary",
                                                                    "unconnected")}
    return {
        "factors": n, "connections": connections,
        "density": connections / (n * (n - 1)) if n > 1 else None,
        "connections_per_factor": connections / n if n else None,
        "transmitters": count["transmitter"], "receivers": count["receiver"], "ordinary": count["ordinary"],
        "unconnected": count["unconnected"],
        "complexity": count["receiver"] / count["transmitter"] if count["transmitter"] else None,
        "hierarchy": hierarchy_index([out[i] for i in ids]),
        "unweighted": unweighted,
        "by_factor": factors,
    }


# ── on a project ──────────────────────────────────────────────────────────────────────────────────────


def project_indices(root: Any = None) -> dict[str, Any]:
    """The project's map's indices as a result: factors named by label, most central first."""
    from latris.operations import formalisms
    from latris.operations.membership import without_left_out
    from latris.repo.project import require_project
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    paths = require_project(root)
    # the fuzzy cognitive map as its check reads it: without what a person left out of it
    substrate = without_left_out(paths, "fcm", load_model(Substrate, paths.conceptual_yaml))
    label = {e.id: e.label for e in substrate.entities}
    weights = {e.target_id: e.value for e in formalisms.link_values(paths, "weight").entries}
    payload = fcm_indices([e.id for e in substrate.entities],
                          [(e.id, e.from_id, e.to_id) for e in substrate.edges], weights)
    link = {e.id: f"{label[e.from_id]} -> {label[e.to_id]}" for e in substrate.edges}
    payload["unweighted"] = [link[i] for i in payload["unweighted"]]
    for row in payload["by_factor"]:
        row["label"] = label[row["id"]]
    payload["by_factor"].sort(key=lambda r: -r["centrality"])
    return payload


def describe(p: dict[str, Any]) -> str:
    most = p["by_factor"][0]["label"] if p["by_factor"] and p["by_factor"][0]["centrality"] > 0 else None
    return (f"Fuzzy cognitive map structure: {p['factors']} factors, {p['connections']} links"
            + (f", density {p['density']:.3f}" if p["density"] is not None else "")
            + f"; {p['transmitters']} transmitter(s), {p['receivers']} receiver(s), {p['ordinary']} ordinary"
            + (f"; most central: {most}" if most else ""))


def record(payload: dict[str, Any], *, root: Any = None) -> tuple[str, str]:
    """Record the indices for the report: one result, replaced when run again."""
    from latris.operations.analysis_results import record_result

    sha, run = record_result(
        kind="fcm-indices", key="fcm-indices", payload=payload, purpose="other",
        algorithm="FCM structural indices (Özesmi & Özesmi 2004)", library_version="latris",
        summary=describe(payload), model_type="fcm", root=root,
    )
    return sha, run.id
