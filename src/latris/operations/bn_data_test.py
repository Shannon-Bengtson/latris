"""A Bayesian network against a dataset's rows: what a test against data reads
(``operations/test_kinds/data``; declared as ``Formalism.data_tester``).

Each row of the dataset is one case: a column for every factor of the network, holding one of its
states. For each held-out row the network is given the row's value of every other factor and asked for
the distribution of the factor under test; the test scores that distribution against the state the row
shows (log loss, Brier score, accuracy). The naive forecast is how often each state was seen in the
training rows. Where the split says what to fit, those factors' probability tables are learned from the
training rows only (as ``latris bn learn`` does, with its defaults) and used for the test alone: nothing
is written.
"""

from __future__ import annotations

from typing import Any

from latris.operations import bn as bn_ops
from latris.operations import bn_learn
from latris.operations.test_kinds.data import Evaluation, Observed
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.model_tests import DataSetup

MEASURES = ("log-loss", "brier", "accuracy")
TIMELESS = True  # a row is a case, not a time


def _cases(paths: ProjectPaths, data: DataSetup) -> tuple[Any, dict[str, list[str]], dict[str, list[str]], Any]:
    """The dataset as cases (a column per factor, by ID), the parents and states of each factor, and the
    dataset as it is stored (for a column that isn't a factor)."""
    from latris.operations import data_access

    substrate = load_model(Substrate, paths.conceptual_yaml)
    nodes, parents = bn_ops.network_structure(paths, substrate)
    if not nodes:
        raise ValueError("the network has no factors joined by a link yet")
    states = {e.target_id: list(e.states) for e in bn_ops.get_state_spaces(root=paths.root).entries}
    labels = {e.id: e.label for e in substrate.entities}
    missing = sorted(labels.get(n, n) for n in nodes if n not in states)
    if missing:
        raise ValueError(f"set the states of {', '.join(missing)} before testing the network against data")
    from latris.operations import _bindings as binding_ops

    stored = data_access.load(data.dataset_id, paths).table
    bound = {n: b for n, b in binding_ops.bound(paths, data.dataset_id).items() if n in nodes}
    df, _, _ = bn_learn._load_mapped_dataframe(substrate, stored.copy(), nodes, states, bound)
    return df, {n: list(parents.get(n, [])) for n in nodes}, states, stored


def observations(paths: ProjectPaths, data: DataSetup, target_id: str) -> Observed:
    """The state each row shows for the factor under test, as its place among the factor's states."""
    df, _, states, stored = _cases(paths, data)
    if target_id not in states:
        raise ValueError("a test against data reads a factor of the network")
    groups = None
    if data.split.design == "grouped":
        if data.split.group not in stored.columns:
            raise ValueError(f"the dataset has no column {data.split.group!r} to group rows by")
        groups = [str(g) for g in stored.loc[df.index, data.split.group]]
    return Observed(times=[float(i) for i in range(len(df))],
                    values=[float(states[target_id].index(v)) for v in df[target_id]],
                    groups=groups, states=states[target_id])


def check(paths: ProjectPaths, data: DataSetup, target_id: str) -> None:
    """Refuse a split by time (a row is a case), and a fit of something that isn't a factor's table."""
    if data.split.design == "temporal":
        raise ValueError("a network's rows are cases, not times: hold rows out with --split (holdout, k-fold, "
                         "leave-one-out or grouped)")
    _, parents, _, _ = _cases(paths, data)
    noisy = {e.target_id for e in bn_ops.get_noisy_or(root=paths.root).entries}
    for factor in data.split.fit:
        if factor not in parents:
            raise ValueError("what is fitted for the test is a factor of the network: its probability table is "
                             "learned from the training rows")
        if factor in noisy:
            raise ValueError("a factor given by a noisy-OR has no table to learn from the training rows")


def _fitted_elsewhere(paths: ProjectPaths, data: DataSetup) -> list[str]:
    """Factors whose tables were learned from this dataset outside the test (and are not learned again
    inside it): with them, the held-out rows are not unseen."""
    from latris.operations.analysis_results import list_results

    learned: set[str] = set()
    for run, _, _ in list_results(root=paths.root):
        if data.dataset_id in run.input_dataset_ids:
            learned.update(run.affected_target_ids)
    return [e.target_id for e in bn_ops.get_cpts(root=paths.root).entries
            if e.target_id in learned and e.target_id not in data.split.fit
            and (e.origin == "data-derived" or any(r.origin == "data-derived" for r in e.rows))]


def evaluate(paths: ProjectPaths, data: DataSetup, target_id: str, held_out: list[bool]) -> Evaluation:
    """The network's distribution of the factor at each held-out row, given the row's other factors."""
    from pgmpy.models import DiscreteBayesianNetwork

    from latris.operations import _bn_engine

    df, parents, states, _ = _cases(paths, data)
    cpts = dict(bn_ops.network(paths)[1])  # refuses a table that depends on a factor left out of the network
    training = df[[not out for out in held_out]]
    if data.split.fit:
        model = DiscreteBayesianNetwork()
        model.add_nodes_from(sorted(parents))
        model.add_edges_from([(p, child) for child, ps in parents.items() for p in ps])
        learned = {c.variable: c for c in bn_learn._fit(model, training, states, estimator="bayesian", prior="BDeu",
                                                        ess=5)}
        for factor in data.split.fit:
            cpts[factor] = bn_learn._cpd_to_entry(learned[factor], parents[factor], states)
    try:
        network = _bn_engine.build_network(states, cpts)
    except Exception as exc:  # noqa: BLE001 — an incomplete network: say so as the test's outcome
        raise ValueError(f"the network can't be queried: {exc}") from exc
    others = [n for n in parents if n != target_id]
    seen: dict[tuple[str, ...], list[float]] = {}
    out: list[list[float]] = []
    for _, row in df[held_out].iterrows():
        key = tuple(str(row[n]) for n in others)
        if key not in seen:
            got = _bn_engine.query_marginals(network, [target_id], dict(zip(others, key, strict=True)))[target_id]
            seen[key] = [float(got[s]) for s in states[target_id]]
        out.append(seen[key])
    labels = {e.id: e.label for e in load_model(Substrate, paths.conceptual_yaml).entities}
    return Evaluation(probabilities=out,
                      fitted={f"{labels.get(f, f)}'s table": float(len(training)) for f in data.split.fit},
                      fitted_elsewhere=_fitted_elsewhere(paths, data))
