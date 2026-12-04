"""A system dynamics model against a dataset's rows: what a test against data reads
(``operations/test_kinds/data``; declared as ``Formalism.data_tester``).

``observations`` reads the observed series and says which rows are held out, ``check`` refuses a fit
that can't be made, and ``evaluate`` gives the
model's values at the held-out times: from the model as it stands, or, where the split says what to fit,
from a calibration that saw the training rows only (``sd_calibration.calibrate(until=…)``). Nothing is
written: the fitted values exist for the test and are gone after it.
"""

from __future__ import annotations

from typing import Any

from latris.operations import sd_calibration
from latris.operations.test_kinds.data import Evaluation, Observed
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.model_tests import DataSetup


def _series(paths: ProjectPaths, data: DataSetup, target_id: str) -> tuple[Any, Any, dict[str, Any]]:
    from latris.operations import datasets as data_ops
    from latris.operations import sd as sd_ops
    from latris.operations._data_engine import load_dataframe

    substrate = load_model(Substrate, paths.conceptual_yaml)
    model = sd_ops.compile_project(root=paths.root)
    ds = data_ops.get_dataset(data.dataset_id, root=paths.root)
    df = load_dataframe(paths.root / ds.location)
    [series] = sd_calibration._observed(df, model, substrate, data.time, {target_id: data.column})
    return model, substrate, series


def observations(paths: ProjectPaths, data: DataSetup, target_id: str) -> Observed:
    """The observed series, in time order, and which of its rows are held out."""
    model, _, series = _series(paths, data, target_id)
    times, values = [float(t) for t in series["t"]], [float(y) for y in series["y"]]
    after = data.split.after
    return Observed(times=times, values=values, held_out=[after is None or t > after for t in times],
                    units=model.unit_text.get(target_id) or str(model.stock_units.get(target_id, "")) or None)


def check(paths: ProjectPaths, data: DataSetup, target_id: str) -> None:
    """Refuse a split whose fit can't be made: something that isn't a constant or a stock's starting value,
    a value a person elicited or checked, or a column the dataset doesn't have."""
    from latris.operations import datasets as data_ops
    from latris.operations._data_engine import load_dataframe

    if not data.split.fit:
        return
    model, substrate, _ = _series(paths, data, target_id)
    sd_calibration._parameters(paths, model, substrate, list(data.split.fit))
    if data.also:
        df = load_dataframe(paths.root / data_ops.get_dataset(data.dataset_id, root=paths.root).location)
        sd_calibration._observed(df, model, substrate, data.time, dict(data.also))


def _fitted_elsewhere(paths: ProjectPaths, data: DataSetup) -> list[str]:
    """Values the model holds that were fitted to this dataset outside the test (and are not fitted again
    inside it): with them, the held-out rows are not unseen."""
    from latris.operations import sd as sd_ops
    from latris.operations.analysis_results import list_results

    fitted: set[str] = set()
    for run, _, _ in list_results(root=paths.root):
        if data.dataset_id in run.input_dataset_ids:
            fitted.update(run.affected_target_ids)
    stored = [*sd_ops.get_constants(root=paths.root).entries, *sd_ops.get_stocks(root=paths.root).entries]
    return [e.target_id for e in stored
            if e.origin == "data-derived" and e.target_id in fitted and e.target_id not in data.split.fit]


def evaluate(paths: ProjectPaths, data: DataSetup, target_id: str) -> Evaluation:
    """The model's values at the held-out times. Raises ValueError when the model can't be run or fitted."""
    import numpy as np

    model, _, series = _series(paths, data, target_id)
    split = data.split
    params: list[dict[str, Any]] = []
    values: list[float] = []
    if split.fit:
        payload = sd_calibration.calibrate(
            data.dataset_id, time=data.time, fit=list(split.fit),
            columns={target_id: data.column, **data.also}, scale=split.scale, until=split.after, root=paths.root)
        params = payload["parameters"]
        values = [p["estimate"] for p in params]
    held = {**series, "t": np.array([t for t in series["t"] if split.after is None or t > split.after])}
    _, run = sd_calibration._residuals(model, params, [held], split.scale)
    got = run(np.array(values))
    if got is None:
        raise ValueError("the model can't be run" + (" with the values fitted on the training rows" if params else ""))
    final = float(model.settings.final_time)
    beyond = [float(t) for t in held["t"] if t > final]
    if beyond:
        raise ValueError(f"the model's run ends at {final:g}, before the held-out rows do ({max(beyond):g}): "
                         "lengthen the run (`latris sd settings --final-time`)")
    return Evaluation(predicted=[float(v) for v in got[0]],
                      fitted={p["name"]: float(p["estimate"]) for p in params},
                      fitted_elsewhere=_fitted_elsewhere(paths, data))
