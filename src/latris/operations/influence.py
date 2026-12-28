"""Influence and dependence of each factor of a map, and its class from the two (structural analysis by a
cross-impact matrix: Godet's MICMAC).

The map is read as a matrix ``M``: ``M[i][j] = 1`` where a link runs from factor i to factor j, else 0. A
link counts once whatever it carries (its sign, weight or kind is not read), and a factor's link to itself
is left out.

- **direct influence** of i is its row sum (how many factors it acts on), **direct dependence** its column
  sum (how many act on it).
- **indirect** influence and dependence are the row and column sums of ``M`` raised to a power ``k``: the
  number of chains of exactly k links leaving and reaching the factor. ``k`` is a setting. Left out, the
  matrix is multiplied by itself until the order of the factors by influence and by dependence is the same
  at two powers running ("the ranking is stable"), up to ``CAP``; a map with feedback may never settle (the
  order can alternate for ever), and then the figures are those at the cap and the result says so
  (``settled`` false).
- **a map without feedback** has no chain longer than its longest path, so its powers run out: there the
  default counts every chain, of any length (the sum of the powers, which is finite), and the result gives
  the longest (``longest_chain``). Asking such a map for a power it has no chain of is refused.
- **the four classes**, from the two figures against their mean (the two means are equal: each is the
  number of chains over the number of factors): above the mean on influence only, **influential**; on
  both, **relay**; on dependence only, **dependent**; on neither, **autonomous**.

Indirect figures are kept as shares of the total (chain counts outgrow a float), and compared exactly.
The mean as the dividing line, the 0/1 matrix and the stability rule are Latris's reading of the method;
``docs/engineering/FOUNDATIONS.md`` says which part is the source's.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

Class = Literal["influential", "relay", "dependent", "autonomous"]
CLASSES: tuple[Class, ...] = ("influential", "relay", "dependent", "autonomous")
CAP = 20
# The most a power can be asked for. Each power is one more multiplication of the whole matrix, so a power
# with no limit is a request with no limit; where a ranking settles it does so within a few powers, and
# this is well past the cap the default stops at.
MAX_POWER = 50

Matrix = list[list[int]]


def direct_matrix(ids: list[str], links: Iterable[tuple[str, str]]) -> Matrix:
    """The 0/1 matrix of the map with factors ``ids`` and ``links`` as (from, to)."""
    at = {i: n for n, i in enumerate(ids)}
    m = [[0] * len(ids) for _ in ids]
    for source, target in links:
        if source in at and target in at and source != target:
            m[at[source]][at[target]] = 1
    return m


def multiply(a: Matrix, b: Matrix) -> Matrix:
    n = len(a)
    cols = [[b[k][j] for k in range(n)] for j in range(n)]
    return [[sum(x * y for x, y in zip(row, col, strict=True) if x) for col in cols] for row in a]


def sums(m: Matrix) -> tuple[list[int], list[int]]:
    """Row sums (influence) and column sums (dependence)."""
    return [sum(row) for row in m], [sum(row[j] for row in m) for j in range(len(m))]


def ranking(values: list[int]) -> tuple[int, ...]:
    """Each factor's place by ``values``, largest first; equal values share a place."""
    place = {v: n for n, v in enumerate(sorted(set(values), reverse=True))}
    return tuple(place[v] for v in values)


def classify(influence: int, dependence: int, total: int, n: int) -> Class:
    """The class of a factor from its two figures against their mean, ``total / n``."""
    high_i, high_d = influence * n > total, dependence * n > total
    if high_i and high_d:
        return "relay"
    if high_i:
        return "influential"
    return "dependent" if high_d else "autonomous"


def has_feedback(m: Matrix) -> bool:
    """Whether some chain of links comes back to where it started."""
    n = len(m)
    waiting = [sum(row[j] for row in m) for j in range(n)]
    free = [j for j in range(n) if not waiting[j]]
    done = 0
    while free:
        i = free.pop()
        done += 1
        for j in range(n):
            if m[i][j]:
                waiting[j] -= 1
                if not waiting[j]:
                    free.append(j)
    return done < n


def _every_chain(m: Matrix) -> tuple[Matrix, int]:
    """In a map without feedback: how many chains of any length run from each factor to each other, and the
    length of the longest."""
    total, current, k = m, m, 1
    while True:
        current = multiply(current, m)
        if not any(map(any, current)):
            return total, k
        total = [[a + b for a, b in zip(x, y, strict=True)] for x, y in zip(total, current, strict=True)]
        k += 1


def _at(m: Matrix, power: int) -> Matrix:
    current = m
    for k in range(1, power):
        current = multiply(current, m)
        if not any(map(any, current)):
            raise ValueError(f"no chain in the map has {power} links: the longest has {k}")
    return current


def _stable(m: Matrix, cap: int) -> tuple[Matrix, int, bool]:
    """``M`` raised until the factors' order by influence and by dependence is the same at two powers
    running: the matrix, its power, and whether it got there by ``cap``."""
    current = m
    last = tuple(map(ranking, sums(m)))
    for k in range(2, cap + 1):
        current = multiply(current, m)
        now = tuple(map(ranking, sums(current)))
        if now == last:
            return current, k, True
        last = now
    return current, max(cap, 1), False


def influence_dependence(ids: list[str], links: Iterable[tuple[str, str]], *, power: int | None = None,
                         cap: int = CAP) -> dict[str, Any]:
    """Each factor's direct and indirect influence and dependence, and its class from each.

    ``power``: the power of the matrix the indirect figures are read from (1 is the direct matrix itself);
    None multiplies until the ranking is stable, to ``cap`` at most, or in a map without feedback counts
    every chain. Factors come back in the order given.
    """
    if power is not None and power < 1:
        raise ValueError("the power is 1 (direct only) or more")
    if power is not None and power > MAX_POWER:
        raise ValueError(f"the power is {MAX_POWER} at most")
    n = len(ids)
    m = direct_matrix(ids, links)
    d_inf, d_dep = sums(m)
    total = sum(d_inf)
    if n < 2 or not total:
        raise ValueError("influence and dependence need a map of two factors or more with a link between them")
    settled: bool | None = None
    longest: int | None = None
    if power is not None:
        reached, k = _at(m, power), power
    elif has_feedback(m):
        reached, k, settled = _stable(m, cap)
    else:
        reached, longest = _every_chain(m)
        k = longest
    i_inf, i_dep = sums(reached)
    chains = sum(i_inf)
    rows = []
    for x, factor in enumerate(ids):
        direct = classify(d_inf[x], d_dep[x], total, n)
        indirect = classify(i_inf[x], i_dep[x], chains, n)
        rows.append({"id": factor, "direct_influence": d_inf[x], "direct_dependence": d_dep[x],
                     "direct_class": direct, "influence": round(i_inf[x] / chains, 6),
                     "dependence": round(i_dep[x] / chains, 6), "class": indirect, "moved": direct != indirect})
    return {
        "factors": n, "links": total, "power": k, "power_asked": power, "cap": cap, "settled": settled,
        "longest_chain": longest, "mean_direct": round(total / n, 6), "mean_share": round(1 / n, 6),
        "classes": {c: sum(1 for r in rows if r["class"] == c) for c in CLASSES},
        "by_factor": rows,
    }


# ── on a project ──────────────────────────────────────────────────────────────────────────────────────


# The types this is for: each whose model is the project's whole map. The model types say which, as they
# load (``operations/formalisms/influence.py`` declares each one); this module imports nothing of them,
# so the two don't import each other.
_TYPES: list[str] = []


def declare(model_type: str) -> None:
    if model_type not in _TYPES:
        _TYPES.append(model_type)


def model_types() -> list[str]:
    """The types this is for, as far as the model types that have loaded have declared them. For the
    answer whatever has loaded, ask ``operations.formalisms.influence.model_types``."""
    return list(_TYPES)


def kind(model_type: str) -> str:
    return f"{model_type}-influence"


def analyse(model_type: str, *, power: int | None = None, root: Any = None) -> dict[str, Any]:
    """The project's map as ``model_type`` reads it (without what a person left out of it,
    ``operations/membership.py``), as a result: factors named by label, the most influential first.

    Which types it is for is the model types' to say (``operations/formalisms/influence.py`` has
    ``model_types`` and an ``analyse`` that refuses any other): this module imports nothing of them.
    """
    from latris.repo.project import require_project
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    paths = require_project(root)
    from latris.operations.membership import without_left_out

    substrate = without_left_out(paths, model_type, load_model(Substrate, paths.conceptual_yaml))
    label = {e.id: e.label for e in substrate.entities}
    payload = influence_dependence([e.id for e in substrate.entities],
                                   [(e.from_id, e.to_id) for e in substrate.edges], power=power)
    for row in payload["by_factor"]:
        row["label"] = label[row["id"]]
    payload["by_factor"].sort(key=lambda r: (-r["influence"], r["dependence"], r["label"]))
    return {"model_type": model_type, **payload}


def counted(p: dict[str, Any]) -> str:
    """What the indirect figures count."""
    if p["longest_chain"] is not None:
        return f"every chain of links, of any length (the longest has {p['longest_chain']})"
    return "the links themselves" if p["power"] == 1 else f"chains of {p['power']} links"


def how_far(p: dict[str, Any]) -> str:
    """What the indirect figures count, and why."""
    if p["longest_chain"] is not None:
        return f"the map has no feedback, so the indirect figures count {counted(p)}"
    if p["settled"]:
        return f"the ranking was stable at power {p['power']}, so the indirect figures count {counted(p)}"
    if p["settled"] is False:
        return (f"the ranking had not settled by power {p['cap']} (a map with feedback may never), so the "
                f"indirect figures count {counted(p)} and can change at another power")
    return f"the indirect figures count {counted(p)} (the power asked for)"


def describe(p: dict[str, Any]) -> str:
    c = p["classes"]
    moved = sum(1 for r in p["by_factor"] if r["moved"])
    return (f"Influence and dependence of {p['factors']} factors: {c['influential']} influential, {c['relay']} "
            f"relay, {c['dependent']} dependent, {c['autonomous']} autonomous; {how_far(p)}"
            + (f"; {moved} factor(s) change class once indirect links count" if moved else ""))


def record(payload: dict[str, Any], *, root: Any = None) -> tuple[str, str]:
    """Record the classification for the report: one result per type, replaced when run again."""
    from latris.operations.analysis_results import record_result

    k = kind(payload["model_type"])
    sha, run = record_result(
        kind=k, key=k, payload=payload, purpose="other",
        algorithm="influence and dependence by cross-impact matrix multiplication (Godet's MICMAC)",
        library_version="latris", summary=describe(payload), model_type=payload["model_type"],
        hyperparameters={"power": payload["power"], "power_asked": payload["power_asked"]},
        commit_subject="Analysis: influence and dependence", root=root,
    )
    return sha, run.id
