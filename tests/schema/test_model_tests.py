"""The shape of a test and of a run (schema/model_tests.py)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_jsonl_append as append
from latris.repo.yaml_io import dump_model, iter_jsonl, load_model
from latris.schema.common import Check, HumanActor
from latris.schema.ids import new_id
from latris.schema.model_tests import (
    Change,
    Criterion,
    ModelTest,
    ModelTestRegister,
    ModelTestRun,
    Observation,
    Retirement,
    RunSeries,
    Setup,
)

ADA = HumanActor(name="Ada")


def _test(**fields) -> ModelTest:
    return ModelTest(**{
        "id": new_id("test"), "model_type": "sd", "kind": "direction",
        "statement": "Raising the contact rate raises peak infections",
        "setup": Setup(changes=[Change(target_id=new_id("node"), by="+20%")]),
        "observe": Observation(target_id=new_id("node"), metric="peak"),
        "criterion": Criterion(expect="increases"), "rationale": "More contacts, faster spread.", "author": ADA,
        **fields,
    })


def test_a_register_round_trips_with_everything_a_test_can_carry(tmp_path: Path) -> None:
    register = ModelTestRegister(tests=[
        _test(),
        _test(kind="magnitude", setup=Setup(), criterion=Criterion(min=1, max=50), origin="ai-proposed",
              agent="some-model", checked=Check(author=ADA), source_id=new_id("interaction"),
              retired=Retirement(rationale="The output was removed.", author=ADA)),
        _test(setup=Setup(changes=[Change(target_id=new_id("node"), to="yes", mode="set")]),
              observe=Observation(target_id=new_id("node"), state="poor")),
        _test(kind="agreement", setup=Setup(), criterion=Criterion(same_choice=True)),
    ])
    path = tmp_path / "tests.yaml"
    dump_model(register, path)
    assert load_model(ModelTestRegister, path) == register


def test_a_run_round_trips(tmp_path: Path) -> None:
    run = ModelTestRun(id=new_id("test-run"), test_id=new_id("test"), outcome="failed", measured=12.5, baseline=10,
                       units="person", detail="It rose.", definition="abc", model_fingerprint="def",
                       commit="0" * 40, latris_version="0.0.0", author=ADA)
    path = tmp_path / "runs.jsonl"
    append(run, path)
    assert list(iter_jsonl(ModelTestRun, path)) == [run]


def _run(**fields) -> ModelTestRun:
    return ModelTestRun(**{
        "id": new_id("test-run"), "test_id": new_id("test"), "outcome": "passed", "measured": 12.5, "baseline": 10,
        "units": "person", "detail": "It rose.", "definition": "abc", "model_fingerprint": "def",
        "commit": "0" * 40, "latris_version": "0.0.0", "author": ADA, **fields})


def test_a_run_round_trips_with_the_series_it_read_and_without(tmp_path: Path) -> None:
    after = RunSeries(times=[0, 0.5, 1], values=[10, 11.5, 12.5], time_units="month")
    before = RunSeries(times=[0, 0.5, 1], values=[10, 10, 10], time_units="month")
    runs = [_run(), _run(series=after), _run(series=after, baseline_series=before),
            _run(series=RunSeries(times=[0], values=[12.5]))]
    path = tmp_path / "runs.jsonl"
    for run in runs:
        append(run, path)
    read = list(iter_jsonl(ModelTestRun, path))
    assert read == runs
    assert (read[0].series, read[0].baseline_series) == (None, None)
    assert read[2].series.values[-1] == read[2].measured and read[2].baseline_series.values[-1] == read[2].baseline
    assert read[3].series.time_units is None


def test_a_run_recorded_before_runs_kept_a_series_still_loads(tmp_path: Path) -> None:
    # A line of tests/runs.jsonl as Latris 0.35 wrote it: no `series`, no `baseline_series`.
    line = ('{"id": "test-run_01KDY0000000000000000000AA", "test_id": "test_01KDY0000000000000000000BB", '
            '"outcome": "failed", "measured": 12.96, "baseline": 10.8, "units": "m**3/s", '
            '"detail": "It rose from 10.8 m³/s to 12.96 m³/s; the test expects that it decreases.", '
            '"contaminated": false, "definition": "abc", "model_fingerprint": "def", "commit": null, '
            '"uncommitted_changes": false, "latris_version": "0.35.0", '
            '"author": {"kind": "human", "name": "Ada", "email": null}, "agent": null, '
            '"at": "2026-12-01T09:30:00Z"}')
    path = tmp_path / "runs.jsonl"
    path.write_text(line + "\n", encoding="utf-8")
    [run] = iter_jsonl(ModelTestRun, path)
    assert (run.outcome, run.measured, run.baseline, run.units) == ("failed", 12.96, 10.8, "m**3/s")
    assert (run.series, run.baseline_series) == (None, None)
    assert run.latris_version == "0.35.0" and run.author == ADA and run.at.year == 2026


def test_a_series_has_a_value_for_each_time() -> None:
    with pytest.raises(ValidationError, match="a value for each time"):
        RunSeries(times=[0, 1], values=[1])
    with pytest.raises(ValidationError, match="at least one"):
        RunSeries(times=[], values=[])
    with pytest.raises(ValidationError):
        RunSeries(times=[0], values=[1], points=1)  # nothing else is stored on one


def test_a_change_sets_or_moves_never_both_or_neither() -> None:
    node = new_id("node")
    with pytest.raises(ValidationError, match="give one of them"):
        Change(target_id=node)
    with pytest.raises(ValidationError, match="give one of them"):
        Change(target_id=node, to=1, by="+1")


def test_bounds_are_the_right_way_round_and_an_outcome_is_one_of_three() -> None:
    with pytest.raises(ValidationError, match="above the upper bound"):
        Criterion(min=5, max=1)
    with pytest.raises(ValidationError):
        ModelTestRun(id=new_id("test-run"), test_id=new_id("test"), outcome="not-run", definition="a",
                     model_fingerprint="b", author=ADA)
