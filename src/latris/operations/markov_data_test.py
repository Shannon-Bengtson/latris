"""A Markov model against time-to-event data: what a test against data reads
(``operations/test_kinds/data``; declared as ``Formalism.data_tester``).

The test reads the share of a strategy's cohort still in a state over time and compares it with the
Kaplan–Meier estimate from the dataset: the share of people who have not yet had the event, at each time
an event was seen. The dataset has a time column on the model's clock and an event column (1: the event
happened, 0: censored); ``where`` keeps the rows of one arm. The measure is the gap between the two
curves at those times (mean absolute error by default). The model is tested as it stands: fitting a
survival curve inside the test is not built, so a split is refused, and a model whose hazards were fitted
to the same dataset is named as not out of sample.
"""

from __future__ import annotations

from typing import Any

from latris.operations import markov, survival
from latris.operations.test_kinds.data import Evaluation, Observed
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import DataSetup

MEASURES = ("mae", "rmse", "bias", "r2")
WANTS_CELL = True  # the output is a strategy's share in one state
_TRACE = ":".join(("markov", "trace", ""))  # the predictor's name for a strategy's share in a state


def _state(cell: str | None) -> str:
    if not cell or not cell.startswith(_TRACE):
        raise ValueError("a test of a Markov model against data reads the share of a strategy's cohort still in "
                         "a state (its 'share in …' output): the state people leave when the event happens")
    return cell[len(_TRACE):]


def _curve(paths: ProjectPaths, data: DataSetup) -> tuple[Any, Any]:
    """The Kaplan–Meier estimate from the dataset's rows: (event times, share without the event)."""
    from latris.operations import datasets as data_ops
    from latris.operations._data_engine import load_dataframe

    df = load_dataframe(paths.root / data_ops.get_dataset(data.dataset_id, root=paths.root).location)
    for column, value in data.where.items():
        if column not in df.columns:
            raise ValueError(f"the dataset has no column {column!r}")
        df = df[df[column].astype(str) == value]
        if df.empty:
            raise ValueError(f"no row has {column} {value!r}")
    t, d, _, _, _ = survival._data(df, data.time, data.column, None, None, [])
    return survival._kaplan_meier(t, d)


def _within(paths: ProjectPaths, times: Any) -> Any:
    settings = markov.get_settings(root=paths.root)
    return times <= settings.num_cycles * settings.cycle_length


def observations(paths: ProjectPaths, data: DataSetup, target_id: str, cell: str | None = None) -> Observed:
    """The observed curve at each event time the model's run reaches."""
    _state(cell)
    times, share = _curve(paths, data)
    keep = _within(paths, times)
    return Observed(times=[float(t) for t in times[keep]], values=[float(s) for s in share[keep]])


def check(paths: ProjectPaths, data: DataSetup, target_id: str, cell: str | None = None) -> None:
    _state(cell)
    if data.split.design != "none":
        raise ValueError("a Markov model is tested against time-to-event data as it stands: fitting a survival "
                         "curve inside the test is not built, so there is nothing to hold rows out from")


def _fitted_elsewhere(paths: ProjectPaths, data: DataSetup) -> list[str]:
    """Transitions whose values came from a recorded fit to this dataset."""
    from latris.operations.analysis_results import list_results

    fitted: set[str] = set()
    for run, _, _ in list_results(root=paths.root):
        if data.dataset_id in run.input_dataset_ids:
            fitted.update(run.affected_target_ids)
    stored = [*markov.get_transitions(root=paths.root).entries, *markov.get_hazards(root=paths.root).entries]
    return sorted({e.target_id for e in stored if e.origin == "data-derived" and e.target_id in fitted})


def evaluate(paths: ProjectPaths, data: DataSetup, target_id: str, held_out: list[bool],
             cell: str | None = None) -> Evaluation:
    """The model's share in the state at each event time, read between cycles in a straight line."""
    import numpy as np

    state = _state(cell)
    m = markov.load(root=paths.root)
    if state not in m.states:
        raise ValueError("the state the test reads is no longer in the model")
    trace, _ = markov.cohort(m, target_id)
    share = trace[:, m.states.index(state)]
    clock = np.arange(len(share)) * m.settings.cycle_length
    times, _ = _curve(paths, data)
    times = times[_within(paths, times)]
    return Evaluation(predicted=[float(v) for v in np.interp(times, clock, share)],
                      fitted_elsewhere=_fitted_elsewhere(paths, data))
