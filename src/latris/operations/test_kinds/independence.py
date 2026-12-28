"""An independence the model's structure implies, tested against a dataset.

A causal DAG says more than which factor causes which: two factors that no open path connects, once a
set of others is held fixed, should be independent in data given that set (d-separation). ``implied-
independence`` takes one such claim and measures it: the partial correlation of the two factors' columns
given the others', with its interval and the number of rows. A clear dependence where the structure
implies none says the structure is wrong, before any effect is estimated from it (Textor et al. 2016).

The criterion is the person's: how large a partial correlation still counts as none. Latris ships no
threshold. The measure is linear by default: it can miss a dependence that isn't a straight line, and
the outcome says so. ``rank`` measures the same on the columns' ranks (Spearman): it sees any dependence
that only rises or only falls, and can still miss one that rises and then falls. A model type can have
these when it declares ``Formalism.implies_independences``. Design:
``docs/engineering/MODEL_TESTING.md`` → "Tests against data".
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from latris.operations import formalisms
from latris.operations.test_kinds import Kind, Measured, Options, register
from latris.operations.test_kinds.behaviour import number
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import Independence, ModelTest

STEP = "test.data"
_Z95 = 1.959964  # the normal quantile behind a 95% interval


def unable(model_type: str) -> str | None:
    plugin = formalisms.get(model_type)
    if plugin is not None and plugin.implies_independences:
        return None
    able = ", ".join(sorted(f.model_type for f in formalisms.all_formalisms() if f.implies_independences))
    return (f"{model_type} has no implied independences to test: its links aren't read as a causal DAG. "
            f"The model types that have them: {able}")


@dataclass(frozen=True)
class Found:
    """The partial correlation of two columns given others, and what it rests on."""

    r: float
    low: float | None  # the 95% interval (Fisher's z); None when the rows are too few for one
    high: float | None
    rows: int
    dropped: int  # rows left out for a missing value


def _links(paths: ProjectPaths, model_type: str) -> list[Any]:
    """The causal links of ``model_type`` as its check reads it (``membership.as_read``): an implied
    independence is the model type's, never the whole map's."""
    from latris.operations import graph_analysis as ga
    from latris.operations.membership import as_read

    return ga.causal_edges(as_read(paths, model_type).edges)


def implied(paths: ProjectPaths, model_type: str, x: str, y: str, given: list[str]) -> bool:
    """Whether ``model_type``'s structure implies ``x`` and ``y`` independent given ``given`` (d-separation)."""
    from latris.operations import graph_analysis as ga

    return ga.d_separation(_links(paths, model_type), {x}, {y}, set(given))


def implied_basis(paths: ProjectPaths, model_type: str) -> list[tuple[str, str, list[str]]]:
    """The independences that, together, say everything the structure implies (the local Markov property):
    each factor is independent of every factor before it that isn't one of its direct causes, given its
    direct causes. Each is ``(factor, the other, given)``. Factors with no link are left out: an unlinked
    factor may only be unfinished. Raises ValueError when the links form a loop."""
    from latris.operations import graph_analysis as ga

    edges = _links(paths, model_type)
    if not edges:
        return []
    order = ga.topological_sort(edges)
    parents: dict[str, list[str]] = {}
    for e in edges:
        parents.setdefault(e.to_id, []).append(e.from_id)
    out = []
    for i, later in enumerate(order):
        mine = sorted(set(parents.get(later, [])), key=order.index)
        out += [(later, earlier, mine) for earlier in order[:i] if earlier not in mine]
    return out


def partial_correlation(frame: Any, x: str, y: str, given: list[str], *, rank: bool = False) -> Found:
    """The correlation of columns ``x`` and ``y`` of ``frame`` once each has had its straight-line
    dependence on the ``given`` columns taken out. ``rank``: of the complete rows' ranks in each column
    (Spearman's partial correlation). Raises ValueError when it can't be computed."""
    import numpy as np

    used = frame[[x, y, *given]]
    kept = used.dropna()
    if rank:
        kept = kept.rank()
    n, k = len(kept), len(given)
    if n < k + 3:
        raise ValueError(f"{n} complete row{'s' if n != 1 else ''} are too few to measure a dependence given "
                         f"{k} other factor{'s' if k != 1 else ''}")
    design = np.column_stack([np.ones(n), *(kept[c].to_numpy(dtype=float) for c in given)])

    def residual(column: str) -> Any:
        values = kept[column].to_numpy(dtype=float)
        fitted, *_ = np.linalg.lstsq(design, values, rcond=None)
        return values - design @ fitted

    rx, ry = residual(x), residual(y)
    sx, sy = float(np.sqrt((rx * rx).sum())), float(np.sqrt((ry * ry).sum()))
    scale_x = float(np.abs(kept[x].to_numpy(dtype=float)).max()) or 1.0
    scale_y = float(np.abs(kept[y].to_numpy(dtype=float)).max()) or 1.0
    if sx <= 1e-12 * scale_x * math.sqrt(n) or sy <= 1e-12 * scale_y * math.sqrt(n):
        raise ValueError("one of the two columns doesn't vary once the others are held fixed, so no dependence "
                         "can be measured")
    r = max(-1.0, min(1.0, float((rx * ry).sum()) / (sx * sy)))
    low = high = None
    if n - k - 3 > 0 and abs(r) < 1:
        z, se = math.atanh(r), 1 / math.sqrt(n - k - 3)
        low, high = math.tanh(z - _Z95 * se), math.tanh(z + _Z95 * se)
    return Found(r, low, high, n, len(used) - n)


def _frame(paths: ProjectPaths, setup: Independence, ids: list[str], names: dict[str, str]) -> Any:
    """The dataset's columns for these factors, as numbers (a two-valued column as 0 and 1)."""
    from latris.operations import data_access
    from latris.operations.estimation import _numeric

    frame = data_access.load(setup.dataset_id, paths).table
    out = {}
    for i in ids:
        column = setup.columns.get(i)
        if column is None or column not in frame.columns:
            raise ValueError(f"the dataset has no column {column!r} for {names.get(i, i)}")
        out[column], _ = _numeric(frame[column], names.get(i, i), "a factor of the test")
    import pandas as pd

    return pd.DataFrame(out)


_MEASURED = {"linear": "Partial correlation", "rank": "Partial rank correlation (Spearman)"}
_SEES = {
    "linear": "A linear measure: it can miss a dependence that isn't a straight line.",
    "rank": "A rank measure: it sees a dependence that only rises or only falls, straight or not, and can miss "
            "one that rises and then falls.",
}


def _r(x: float) -> str:
    return number(round(x, 3) + 0.0)  # + 0.0: no "-0"


def _ids(test: ModelTest) -> list[str]:
    setup = test.independence
    assert setup is not None
    return [test.observe.target_id, setup.of, *setup.given]


def _prepare(test: ModelTest, paths: ProjectPaths) -> Any:
    from latris.operations.targets import names as target_names

    setup, c = test.independence, test.criterion
    if setup is None:
        raise ValueError("an implied-independence test names the dataset, the other factor and the factors "
                         "held fixed")
    for said in ("expect", "equals", "tolerance", "rank", "min"):
        if getattr(c, said) is not None:
            raise ValueError("an implied-independence test holds the partial correlation below a threshold "
                             "(--max): `latris test kinds` says what each kind holds")
    if c.max is None or not 0 < c.max < 1:
        raise ValueError("say how large a partial correlation still counts as none (--max, between 0 and 1) "
                         "and why: Latris sets no threshold")
    if test.setup.changes or test.setup.sweep is not None:
        raise ValueError("an implied-independence test reads the model's structure as it stands: it changes "
                         "no input")
    x, y, given = test.observe.target_id, setup.of, setup.given
    if len({x, y, *given}) != len(given) + 2:
        raise ValueError("an independence is between two different factors, given others: each factor is "
                         "named once")
    names = target_names(paths)
    if not implied(paths, test.model_type, x, y, given):
        holding = f"given {', '.join(names.get(i, i) for i in given)}" if given else "with nothing held fixed"
        raise ValueError(f"the model doesn't imply that {names.get(x, x)} and {names.get(y, y)} are independent "
                         f"{holding}: a path between them is open (`latris analyse d-sep` checks one)")
    return _frame(paths, setup, _ids(test), names)


def _check(test: ModelTest, paths: ProjectPaths) -> None:
    setup = test.independence
    frame = _prepare(test, paths)
    assert setup is not None
    x, y, *given = (setup.columns[i] for i in _ids(test))
    partial_correlation(frame, x, y, given, rank=setup.measure == "rank")


def _run(test: ModelTest, paths: ProjectPaths) -> Measured:
    from latris.operations import data_access

    setup = test.independence
    try:
        assert setup is not None
        if data_access.current_fingerprint(setup.dataset_id, paths) != setup.dataset_fingerprint:
            return Measured("inconclusive", "The test could not be run: the dataset has changed since the test "
                            "was written. Write the test again for the dataset as it is.")
        frame = _prepare(test, paths)
        x, y, *given = (setup.columns[i] for i in _ids(test))
        found = partial_correlation(frame, x, y, given, rank=setup.measure == "rank")
    except (ValueError, data_access.MissingDataError) as exc:
        return Measured("inconclusive", f"The test could not be run: {exc}")
    limit = test.criterion.max
    assert limit is not None
    size = abs(found.r)
    interval = (f" (95% interval {_r(found.low)} to {_r(found.high)})"
                if found.low is not None and found.high is not None else "")
    rows = f"{found.rows} row{'s' if found.rows != 1 else ''}"
    if found.dropped:
        rows += f" ({found.dropped} left out for a missing value)"
    detail = (f"{_MEASURED[setup.measure]} {_r(found.r)}{interval} on {rows}; the test requires at most "
              f"{number(limit)} in size. {_SEES[setup.measure]}")
    return Measured("passed" if size <= limit else "failed", detail, size)


def _words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    setup, c = test.independence, test.criterion
    what = names.get(test.observe.target_id, test.observe.target_id)
    if setup is None:
        return "", what
    given = f" given {', '.join(names.get(i, i) for i in setup.given)}" if setup.given else ""
    claim = f"{what} is independent of {names.get(setup.of, setup.of)}{given}"
    if c.max is not None:
        claim += f": partial {'rank ' if setup.measure == 'rank' else ''}correlation at most {number(c.max)} in size"
    return names.get(setup.dataset_id, "the dataset"), claim


IMPLIED_INDEPENDENCE = register(Kind(
    name="implied-independence", step=STEP, title="Implied independence",
    holds="Two factors the structure implies are independent, given others, show no dependence in a dataset: "
          "their partial correlation is held below a threshold.",
    unable=unable, prepare=_check, run=_run, words=_words, structural=True,
    options=Options(required=("observe", "dataset", "independent_of", "max"),
                    optional=("given", "column_for", "dependence"), edits=("max",)),
))
