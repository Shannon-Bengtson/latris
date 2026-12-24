"""What the tests of a model say to the other surfaces: the report's "not tested" and "tested range",
``predict``'s ``testing`` block, the line a sign-off records, and the failed tests a finding or a claim
drawn from a result must carry. Everything here reads; nothing is stored but the sign-off's line.

A test counts here when its latest run is of the model as it is (passed, failed or waived): one not run,
or run on an earlier model, exercised nothing a reader can lean on. Design:
``docs/engineering/MODEL_TESTING.md`` → "What every surface shows".
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from latris.operations.predictors import Candidate, key
from latris.repo.layout import ProjectPaths

_RAN = ("passed", "failed", "waived")


@dataclass(frozen=True)
class Range:
    """The values tests gave one input, lowest to highest, in the model's own units."""

    key: str
    model_type: str
    label: str
    low: float
    high: float
    units: str | None
    tests: int


def _active(paths: ProjectPaths, model_type: str | None = None) -> list[Any]:
    from latris.operations import model_tests

    return [s for s in model_tests.standings(root=paths.root) if model_type in (None, s.test.model_type)]


def _inputs(paths: ProjectPaths, model_type: str) -> dict[str, Candidate]:
    from latris.operations import contract as contract_ops

    try:
        return {c.key: c for c in contract_ops.predictor_for(model_type, paths).inputs()}
    except Exception:  # noqa: BLE001 - a model that can't be read has no tested range to show
        return {}


def _exercised(test: Any, ins: dict[str, Candidate], paths: ProjectPaths) -> dict[str, list[float]]:
    """The numbers one test gave each input: a scenario it starts from, its changes (and the value each
    was moved from), and the ends of a range it crosses."""
    from latris.operations.test_kinds.behaviour import _changed_value

    out: dict[str, list[float]] = {}

    def note(k: str, value: Any) -> None:
        if isinstance(value, int | float) and not isinstance(value, bool):
            out.setdefault(k, []).append(float(value))

    if test.setup.scenario:
        from latris.operations import scenarios

        try:
            _, values, _ = scenarios.start(test.model_type, test.setup.scenario, paths, ins)
        except (ValueError, LookupError):
            values = {}
        for k, value in values.items():
            note(k, value)
        ins = {k: replace(c, value=values[k]) if k in values and "value" in c.kinds else c for k, c in ins.items()}
    for change in test.setup.changes:
        c = ins.get(key(change.target_id, change.cell))
        if c is None or "value" not in c.kinds:
            continue
        try:
            note(c.key, _changed_value(change, c))
        except ValueError:
            continue
        note(c.key, c.value)  # what it was moved from: the test read the model there too
    sweep = test.setup.sweep
    if sweep is not None:
        k = key(sweep.target_id, sweep.cell)
        note(k, sweep.low)
        note(k, sweep.high)
    return out


def tested_ranges(found: list[Any], paths: ProjectPaths,
                  inputs: dict[str, dict[str, Candidate]] | None = None) -> list[Range]:
    """For each input a test changed, the range over which the tests that ran exercised it. ``inputs``:
    a model type's inputs by key, when the caller has them loaded."""
    inputs = dict(inputs or {})
    seen: dict[tuple[str, str], list[list[float]]] = {}
    for s in found:
        test = s.test
        if s.retired or s.state not in _RAN or not (test.setup.changes or test.setup.sweep or test.setup.scenario):
            continue
        if test.model_type not in inputs:
            inputs[test.model_type] = _inputs(paths, test.model_type)
        for k, values in _exercised(test, inputs[test.model_type], paths).items():
            seen.setdefault((test.model_type, k), []).append(values)
    out = []
    for (model_type, k), per_test in seen.items():
        c = inputs[model_type].get(k)
        values = [v for one in per_test for v in one]
        out.append(Range(k, model_type, c.label if c else k, min(values), max(values), c.units if c else None,
                         len(per_test)))
    return sorted(out, key=lambda r: (r.model_type, r.label))


def _reads(test: Any) -> set[str]:
    """The outputs a test reads, by key."""
    out = {key(test.observe.target_id, test.observe.cell)}
    if test.criterion.than is not None:
        out.add(key(test.criterion.than.target_id, test.criterion.than.cell))
    return out


def untested_outputs(found: list[Any], paths: ProjectPaths, model_types: list[str]) -> list[str]:
    """The outputs the contract returns, and the model's outcome, that no test reads: each as a line."""
    from latris.operations import contract as contract_ops
    from latris.operations import formalisms
    from latris.operations.targets import names

    labels: dict[str, str] | None = None
    lines: list[str] = []
    for model_type in model_types:
        mine = [s.test for s in found if not s.retired and s.test.model_type == model_type]
        read = {k for t in mine for k in _reads(t)}
        read_ids = {t.observe.target_id for t in mine}
        wanted: dict[str, str] = {}
        contract = contract_ops.get(model_type, root=paths.root)
        for o in contract.outputs if contract else ():
            if contract_ops.entry_key(o) not in read:
                wanted[o.target_id] = f"the contract's output `{o.name}`"
        plugin = formalisms.get(model_type)
        for tid in sorted(plugin.outcome_ids(paths)) if plugin and plugin.outcome_role else ():
            if tid not in read_ids:
                wanted.setdefault(tid, "the model's outcome")
        if wanted and labels is None:
            labels = names(paths)
        for tid, what in wanted.items():
            lines.append(f"{(labels or {}).get(tid, tid)} ({what}): no test reads it.")
    return lines


def _touched(test: Any) -> list[tuple[str, str]]:
    """What a test changes and reads, each as (model type, the factor's or link's ID), in that order."""
    mine = [*test.setup.changes, test.setup.sweep, test.observe, test.criterion.than]
    out = [(test.model_type, x.target_id) for x in mine if x is not None]
    if test.other is not None:
        out += [(test.other.model_type, x.target_id) for x in (*test.other.changes, test.other.observe)]
    return list(dict.fromkeys(out))


def _unchecked_values(paths: ProjectPaths, model_type: str) -> dict[str, list[str]]:
    """Each factor or link whose values in this model type nobody has checked → those values' names."""
    from latris.repo.yaml_io import load_raw

    out: dict[str, list[str]] = {}
    for file in sorted(paths.parameters_dir.glob(f"{model_type}-*.yaml")):
        try:
            entries = (load_raw(file) or {}).get("entries") or []
        except (OSError, ValueError, AttributeError):  # unreadable, or not a file of values
            continue
        for e in entries:
            if isinstance(e, dict) and e.get("target_id") and not e.get("checked"):
                name = str(e.get("attribute") or file.stem.removeprefix(f"{model_type}-")).replace("_", " ")
                out.setdefault(e["target_id"], []).append(name)
    return out


def rests_on(found: list[Any], paths: ProjectPaths) -> list[tuple[Any, list[str]]]:
    """What each test leans on that is not settled: the open questions and the values nobody has checked
    on the factors it changes and reads. Read from those factors' provenance at each call; nothing is
    copied onto the test. A test with nothing to say is left out."""
    from latris.operations import provenance
    from latris.operations.predictors import MODEL
    from latris.operations.targets import names
    from latris.schema.provenance import Question

    asked: dict[str | None, list[str]] = {}
    for q in provenance.load_entries(paths, Question).entries:
        if q.stands:
            asked.setdefault(q.target_id, []).append(q.statement)
    unchecked: dict[str, dict[str, list[str]]] = {}
    labels: dict[str, str] | None = None
    out: list[tuple[Any, list[str]]] = []
    for s in found:
        if s.retired:
            continue
        lines: list[str] = []
        for model_type, tid in _touched(s.test):
            if tid == MODEL:
                continue
            if model_type not in unchecked:
                unchecked[model_type] = _unchecked_values(paths, model_type)
            said = []
            if unchecked[model_type].get(tid):
                said.append("nobody has checked its " + ", ".join(dict.fromkeys(unchecked[model_type][tid])))
            said += [f"open question: {q}" for q in asked.get(tid, [])]
            if said:
                labels = labels if labels is not None else names(paths)
                lines.append(f"{labels.get(tid, 'something since removed')}: {'; '.join(said)}")
        if lines:
            out.append((s, lines))
    return out


def evaluated_again(found: list[Any]) -> list[str]:
    """Tests against data whose held-out rows were not unseen: the model was fitted to them outside the
    test (contaminated), or they have been evaluated more than once."""
    data = [s for s in found if not s.retired and s.test.data is not None]
    return [
        *(f"{s.test.statement}: contaminated. The model was fitted to its held-out rows outside the test, so "
          "the outcome is not out of sample." for s in data if s.run is not None and s.run.contaminated),
        *(f"{s.test.statement}: its held-out rows have been evaluated {s.runs} times. One evaluation is a "
          "test; many, with changes in between, is a fit." for s in data if s.runs > 1),
    ]


def failed_about(found: list[Any], target_ids: set[str] | None = None) -> list[Any]:
    """The tests that fail on the model as it is and that nobody has accepted; with ``target_ids``, those
    reading one of these outputs."""
    return [s for s in found if not s.retired and s.state == "failed"
            and (target_ids is None or s.test.observe.target_id in target_ids)]


def failing_line(s: Any) -> str:
    detail = f" {s.run.detail}" if s.run is not None and s.run.detail else ""
    return f"A test of what this is about fails and nobody has accepted the failure: {s.test.statement}.{detail}"


def finding_notes(findings: list[Any], paths: ProjectPaths) -> dict[str, list[str]]:
    """Per finding ID, the failed and unaccepted tests of an output the finding is about."""
    failed = failed_about(_active(paths)) if findings else []
    out: dict[str, list[str]] = {}
    for f in findings:
        mine = [s for s in failed if s.test.model_type == f.model_type and s.test.observe.target_id in f.target_ids]
        if mine:
            out[f.id] = [failing_line(s) for s in mine]
    return out


def limits(model_type: str, paths: ProjectPaths) -> list[str]:
    """What the interpretation's limits must say of the tests: each failure nobody has accepted."""
    from latris.operations.targets import names

    # A failed test of a step is a limit of every model type's results: the data stands under them all.
    failed = failed_about([s for s in _active(paths) if model_type == s.test.model_type or s.test.subject is not None])
    if not failed:
        return []
    labels = names(paths)
    return [(f"A test of the step {labels.get(s.test.observe.target_id, '(since removed)')} fails and nobody has "
             f"accepted the failure ({s.test.statement}): results that rest on data the step prepares are not "
             "supported by its tests.") if s.test.subject is not None else
            (f"A test of {labels.get(s.test.observe.target_id, 'the model')} fails and nobody has accepted the "
             f"failure ({s.test.statement}): results that rest on it are not supported by the model's tests.")
            for s in failed]


def signoff_line(paths: ProjectPaths) -> str:
    """The test state a sign-off is given under: the counts, and who accepted each failure."""
    from latris.operations import model_tests

    found = _active(paths)
    line = model_tests.summary(found)
    by = sorted({s.waiver.author.name for s in found if s.waiver is not None})
    return line + (f" Failures accepted by {', '.join(by)}." if by else "")


_STATS = {"rmse": "RMSE", "r2": "R²", "pseudo_r2": "pseudo-R²", "aic": "AIC", "bic": "BIC"}


def _stats_of(item: dict[str, Any]) -> str:
    return ", ".join(f"{word} {item[k]:.4g}" for k, word in _STATS.items()
                     if isinstance(item.get(k), int | float) and not isinstance(item.get(k), bool))


def _fit_stats(payload: dict[str, Any]) -> list[str]:
    """The fit statistics a recorded result states, wherever its kind keeps them."""
    out = []
    for item in (payload, payload.get("fit")):
        said = _stats_of(item) if isinstance(item, dict) else ""
        if said:
            out.append(said)
    for series in payload.get("series") or []:
        if isinstance(series, dict) and _stats_of(series):
            out.append(f"{series.get('variable') or series.get('column') or 'series'}: {_stats_of(series)}")
    fits = [f for f in payload.get("fits") or [] if isinstance(f, dict) and _stats_of(f)]
    if fits:
        best = fits[0]
        out.append(f"{best.get('name') or best.get('distribution') or 'best fit'}: {_stats_of(best)}")
    return out


def fits_to_fitting_data(paths: ProjectPaths, model_types: list[str]) -> list[str]:
    """Recorded results that fitted the model to a dataset, each with how well it fits those same rows.
    This is fit to the data used for fitting: it says the fit worked, not that the model predicts."""
    from latris.operations.analysis_results import list_results, load_payload
    from latris.operations.targets import names

    labels: dict[str, str] | None = None
    lines: list[str] = []
    seen: set[tuple[str | None, str]] = set()
    for run, hidden, stale in list_results(root=paths.root):
        about = (run.result_kind, ",".join(run.input_dataset_ids))
        if hidden or not run.input_dataset_ids or run.target_view not in model_types or about in seen:
            continue
        stats = _fit_stats(load_payload(run, root=paths.root) or {})
        if not stats:
            continue
        seen.add(about)
        labels = labels if labels is not None else names(paths)
        data = ", ".join(labels.get(d, d) for d in run.input_dataset_ids)
        lines.append(f"{run.result_kind} on {data}: {'; '.join(stats)}"
                     + (" (recorded for an earlier model)" if stale else "") + ".")
    return lines


def for_predict(paths: ProjectPaths, model_type: str, ins: dict[str, Candidate]) -> dict[str, Any]:
    """What ``predict`` and the contract say of the tests at this version: the line, the counts, the
    failures nobody has accepted and the tested range of each input."""
    from latris.operations import model_tests
    from latris.schema.model_tests import TEST_STATES

    found = _active(paths, model_type)
    ranges = tested_ranges(found, paths, {model_type: ins})
    return {
        "summary": model_tests.summary(found),
        "counts": {state: sum(1 for s in found if s.state == state) for state in TEST_STATES},
        "failed": [{"id": s.test.id, "statement": s.test.statement, "reads": sorted(_reads(s.test)),
                    "found": s.run.detail if s.run else ""} for s in failed_about(found)],
        "tested_range": {r.key: {"label": r.label, "low": r.low, "high": r.high, "units": r.units,
                                 "tests": r.tests} for r in ranges},
    }
