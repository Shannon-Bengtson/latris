"""An effect estimate put to a refuter: estimated again from data changed in a way with a known answer.

An estimate read from a causal DAG rests on the DAG and on the model fitted to the data. A refuter
changes one thing whose consequence is known and estimates again with the same estimator
(``operations/estimation``):

- ``placebo``: the treatment's column is shuffled, so it can cause nothing. The estimate must vanish.
- ``negative-control``: the outcome is replaced by one the treatment can't affect (a column the person
  names). The estimate must vanish.
- ``random-common-cause``: a column of noise is adjusted for as well. The estimate must not move.
- ``subset``: a random share of the rows is kept. The estimate must not move.

An estimate that survives is not proved; one that doesn't is wrong somewhere (the adjustment set, the
model, or too few rows). The criterion is the person's: how large an estimate still counts as none
(``max``), or how far it may move (``tolerance``). With neither, the original estimate's own 95%
interval decides, and the outcome says so. The seed is recorded with the test. A model type can have
these when its links read as a causal DAG (``Formalism.implies_independences``). Design:
``docs/engineering/MODEL_TESTING.md`` → "Tests against data".
"""

from __future__ import annotations

from typing import Any

from latris.operations import formalisms
from latris.operations.test_kinds import Kind, Measured, Options, register
from latris.operations.test_kinds.behaviour import number
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import ModelTest, Observation, Refutation

STEP = "test.data"
VANISHES = ("placebo", "negative-control")
NOISE = "(random common cause)"
_HOW = {
    "placebo": "the treatment's column shuffled",
    "negative-control": "an outcome the treatment can't affect",
    "random-common-cause": "a column of noise adjusted for as well",
    "subset": "a random share of the rows",
}


def unable(model_type: str) -> str | None:
    plugin = formalisms.get(model_type)
    if plugin is not None and plugin.implies_independences:
        return None
    able = ", ".join(sorted(f.model_type for f in formalisms.all_formalisms() if f.implies_independences))
    return (f"{model_type} has no effect estimates to refute: its links aren't read as a causal DAG. "
            f"The model types that have them: {able}")


def setup_from(paths: ProjectPaths, observe: dict[str, Any], said: dict[str, Any]) -> tuple[Observation, Refutation]:
    """What a refutation test reads, from what a caller named: the outcome (``observe``), the treatment,
    the dataset as it is now, the refuter and what it needs."""
    from latris.operations import data_access
    from latris.operations._resolve import resolve_entity
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    entities = load_model(Substrate, paths.conceptual_yaml).entities
    if not observe.get("target") or not said.get("treatment"):
        raise ValueError("a refutation is of one effect: say the treatment and the outcome (the factor the test "
                         "reads)")
    if not said.get("dataset"):
        raise ValueError("a refutation test names the dataset the effect is estimated from")
    if not said.get("refuter"):
        raise ValueError("say which refuter: placebo, random-common-cause, subset or negative-control")
    data = data_access.resolve(str(said["dataset"]), paths)
    fingerprint = data_access.current_fingerprint(data.ref, paths)
    if fingerprint is None:
        raise ValueError(f"{data.name} has no data yet: run its recipe first")
    adjust = said.get("adjust")
    extras = {k: said[k] for k in ("seed", "share") if said.get(k) is not None}
    return Observation(target_id=resolve_entity(str(observe["target"]), entities).id), Refutation(
        dataset_id=data.ref, dataset_fingerprint=fingerprint,
        treatment=resolve_entity(str(said["treatment"]), entities).id, refuter=said["refuter"],
        control_column=said.get("control_column") or None,
        adjust=[resolve_entity(str(a), entities).id for a in adjust] if adjust else None,
        columns={resolve_entity(name, entities).id: col for name, col in (said.get("columns") or {}).items()},
        **extras)


def _alter(setup: Refutation) -> Any:
    import numpy as np

    rng = np.random.default_rng(setup.seed)

    def alter(df: Any, colmap: dict[str, str], x: str, y: str) -> tuple[Any, list[str]]:
        df = df.copy()
        if setup.refuter == "placebo":
            df[colmap[x]] = rng.permutation(df[colmap[x]].to_numpy())
        elif setup.refuter == "random-common-cause":
            df[NOISE] = rng.normal(size=len(df))
            return df, [NOISE]
        elif setup.refuter == "subset":
            keep = rng.permutation(len(df))[: max(1, round(setup.share * len(df)))]
            df = df.iloc[sorted(keep)]
        else:
            if setup.control_column not in df.columns:
                raise ValueError(f"the dataset has no column {setup.control_column!r} (the negative-control "
                                 "outcome)")
            colmap[y] = str(setup.control_column)
        return df, []

    return alter


def _estimates(test: ModelTest, paths: ProjectPaths) -> tuple[dict[str, Any], dict[str, Any]]:
    """The effect as estimated, and as estimated under the refuter."""
    from latris.operations.estimation import estimate

    setup = test.refutation
    assert setup is not None
    asked: dict[str, Any] = {"adjust": setup.adjust, "columns": dict(setup.columns), "root": paths.root}
    original = estimate(setup.treatment, test.observe.target_id, setup.dataset_id, **asked)
    refuted = estimate(setup.treatment, test.observe.target_id, setup.dataset_id, alter=_alter(setup), **asked)
    return original, refuted


def _prepare(test: ModelTest, paths: ProjectPaths) -> tuple[dict[str, Any], dict[str, Any]]:
    setup, c = test.refutation, test.criterion
    if setup is None:
        raise ValueError("a refutation test names the treatment, the dataset and the refuter")
    vanishes = setup.refuter in VANISHES
    for said in ("expect", "equals", "rank", "min", "tolerance" if vanishes else "max"):
        if getattr(c, said) is not None:
            raise ValueError("under this refuter the estimate must vanish: hold its size below a threshold (--max)"
                             if vanishes else
                             "under this refuter the estimate must not move: say how far it may (--tolerance)")
    if c.max is not None and c.max <= 0:
        raise ValueError("the largest estimate that still counts as none is above zero")
    if test.setup.changes or test.setup.sweep is not None:
        raise ValueError("a refutation test estimates from the dataset: it changes no input of the model")
    return _estimates(test, paths)


def _check(test: ModelTest, paths: ProjectPaths) -> None:
    _prepare(test, paths)


def _run(test: ModelTest, paths: ProjectPaths) -> Measured:
    from latris.operations import data_access

    setup, c = test.refutation, test.criterion
    try:
        if setup is not None and data_access.current_fingerprint(setup.dataset_id, paths) != setup.dataset_fingerprint:
            return Measured("inconclusive", "The test could not be run: the dataset has changed since the "
                            "test was written. Write the test again for the dataset as it is.")
        original, refuted = _prepare(test, paths)
    except (ValueError, data_access.MissingDataError) as exc:
        return Measured("inconclusive", f"The test could not be run: {exc}")
    assert setup is not None
    was, now = original["effect"], refuted["effect"]
    said = (f"Estimated effect {number(was['estimate'])} (95% interval {number(was['ci_low'])} to "
            f"{number(was['ci_high'])}); with {_HOW[setup.refuter]} (seed {setup.seed}), {number(now['estimate'])} "
            f"(95% interval {number(now['ci_low'])} to {number(now['ci_high'])}) on {refuted['n']} rows")
    if setup.refuter in VANISHES:
        if c.max is not None:
            held, required = abs(now["estimate"]) <= c.max, f"the test requires at most {number(c.max)} in size"
        else:
            held = now["ci_low"] <= 0 <= now["ci_high"]
            required = "no threshold was set, so the test asks only that this interval include zero"
    elif c.tolerance is not None:
        allowed = c.tolerance * abs(was["estimate"]) if c.tolerance_relative else c.tolerance
        held = abs(now["estimate"] - was["estimate"]) <= allowed
        required = f"the test requires it to move by at most {number(allowed)}"
    else:
        held = was["ci_low"] <= now["estimate"] <= was["ci_high"]
        required = "no tolerance was set, so the test asks only that it stay inside the original interval"
    return Measured("passed" if held else "failed", f"{said}; {required}.", now["estimate"], was["estimate"])


def _words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    setup, c = test.refutation, test.criterion
    outcome = names.get(test.observe.target_id, test.observe.target_id)
    if setup is None:
        return "", outcome
    effect = f"the effect of {names.get(setup.treatment, setup.treatment)} on {outcome}"
    how = _HOW[setup.refuter] + (f" ({setup.control_column})" if setup.control_column else "")
    where = f"{names.get(setup.dataset_id, 'the dataset')}, {how}"
    if setup.refuter in VANISHES:
        return where, f"{effect} vanishes" + (f": at most {number(c.max)} in size" if c.max is not None else "")
    if c.tolerance is not None:
        by = f"{number(c.tolerance * 100)}%" if c.tolerance_relative else number(c.tolerance)
        return where, f"{effect} does not move by more than {by}"
    return where, f"{effect} does not move"


REFUTATION = register(Kind(
    name="refutation", step=STEP, title="Refutation of an effect estimate",
    holds="An effect estimated from a dataset behaves as it must when the data is changed in a way with a known "
          "answer: it vanishes under a placebo treatment or a negative-control outcome, and does not move "
          "under a random common cause or on a subset of the rows.",
    unable=unable, prepare=_check, run=_run, words=_words, structural=True,
    # --max under a refuter the estimate must vanish under, --tolerance under one it must not move under.
    options=Options(required=("observe", "dataset", "treatment", "refuter"),
                    optional=("given", "column_for", "seed", "share", "control_column", "max", "tolerance"),
                    edits=("max", "tolerance", "clear")),
))
