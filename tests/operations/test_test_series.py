"""A test's run keeps the time series it read its number from (docs/engineering/MODEL_TESTING.md →
"What a run keeps of a time series")."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from latris.operations import model_tests, sd
from latris.operations.references import add_reference
from latris.operations.sd_sensitivity import measure
from latris.operations.test_kinds import thin
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import SERIES_POINTS
from latris.testing import build_example

MONTHS = 24.0
SAVED = 385  # one point every sixteenth of a month over 24 months, both ends counted


@pytest.fixture(autouse=True)
def only_the_tests_written_here(monkeypatch) -> None:
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, tests: [])


def _club(base: Path) -> Path:
    """Members grow by referral: dMembers/dt = 0.05 × Members from 100, so Members(t) = 100·exp(0.05·t).
    Saved every sixteenth of a month for 24 months: more points than a run keeps."""
    root = build_example("sd_calibration", base / "club")
    sd.set_settings(final_time=MONTHS, saveper=0.0625, root=root)
    add_reference("sterman2000", "Business dynamics", authors=["Sterman, J. D."], year=2000, root=root)
    return root


@pytest.fixture
def club(built_once, monkeypatch) -> Path:
    root = built_once(_club)
    monkeypatch.chdir(root)
    return root


def _members(months: float, rate: float = 0.05) -> float:
    return 100 * math.exp(rate * months)  # worked out here, not by Latris


def _ran(root: Path, kind: str, **kwargs):
    kwargs.setdefault("observe", {"target": "Members"})
    test = model_tests.add_test(kind, rationale="The club grows by referral.", root=root, **kwargs)[0]
    found, _ = model_tests.run_tests([test.id], root=root)
    return found[0].run


def _even(times: list[float]) -> bool:
    """No gap between kept points is more than a little over the even spacing."""
    widest = max(b - a for a, b in zip(times, times[1:], strict=False))
    return widest <= 0.0625 * math.ceil((SAVED - 1) / (SERIES_POINTS - 5))


def test_a_magnitude_test_over_a_stock_keeps_the_series_its_number_was_read_from(club: Path) -> None:
    run = _ran(club, "magnitude", minimum=300, maximum=400)
    assert run.outcome == "passed" and run.measured == pytest.approx(_members(MONTHS), rel=1e-6)
    s = run.series
    assert s is not None and run.baseline_series is None and run.baseline is None
    assert len(s.times) == len(s.values) <= SERIES_POINTS and len(s.times) > SERIES_POINTS - 10
    assert (s.times[0], s.times[-1]) == (0.0, MONTHS)
    assert s.values[0] == 100 and s.values[-1] == run.measured  # the last value is the number judged
    assert s.times == sorted(set(s.times)) and _even(s.times)
    # Each kept point is the model's own value at that time, not a smoothed one.
    assert all(v == pytest.approx(_members(t), rel=1e-6) for t, v in zip(s.times, s.values, strict=True))


def test_a_failed_run_keeps_its_series_too(club: Path) -> None:
    run = _ran(club, "magnitude", maximum=200)
    assert run.outcome == "failed" and run.series is not None and run.series.values[-1] == run.measured
    assert max(run.series.values) > 200 > run.series.values[0]  # the curve that crossed the bound


def test_a_direction_test_keeps_the_series_before_its_changes_as_well(club: Path) -> None:
    run = _ran(club, "direction", changes=[{"target": "Referral rate", "to": 0.1}], expect="increases")
    assert run.outcome == "passed"
    after, before = run.series, run.baseline_series
    assert after is not None and before is not None
    assert before.values[-1] == run.baseline == pytest.approx(_members(MONTHS), rel=1e-6)
    assert after.values[-1] == run.measured == pytest.approx(_members(MONTHS, 0.1), rel=1e-5)
    for s in (after, before):
        assert len(s.times) <= SERIES_POINTS and (s.times[0], s.times[-1]) == (0.0, MONTHS)


@pytest.mark.parametrize(("metric", "at"), [("peak", None), ("min", None), ("peak-time", None), ("at:7.03", 7.03)])
def test_the_metric_a_test_names_read_from_the_kept_series_is_the_number_judged(club: Path, metric, at) -> None:
    run = _ran(club, "magnitude", observe={"target": "Members", "metric": metric}, minimum=0)
    s = run.series
    assert s is not None and len(s.times) <= SERIES_POINTS
    assert measure(s.times, s.values, metric.split(":")[0], at) == pytest.approx(run.measured, rel=1e-12)
    expected = {"peak": _members(MONTHS), "min": 100, "peak-time": MONTHS, "at:7.03": _members(7.03)}[metric]
    assert run.measured == pytest.approx(expected, rel=1e-4)


@pytest.mark.parametrize("metric", ["mean", "total", " Mean "])
def test_a_test_read_with_a_mean_or_a_total_keeps_the_run_s_shape_and_is_judged_on_the_whole_run(
        club: Path, metric: str) -> None:
    """The founder's answer to #564: the kept series is the curve to draw. No 200 of the run's 385 points give
    its mean or total again, so the number judged stays the whole run's and is not worked out from them."""
    run = _ran(club, "magnitude", observe={"target": "Members", "metric": metric}, minimum=0)
    area = (_members(MONTHS) - 100) / 0.05  # the integral of 100·exp(0.05·t) over 24 months
    name = metric.strip().lower()
    assert run.measured == pytest.approx(area if name == "total" else area / MONTHS, rel=1e-4)
    s = run.series
    assert s is not None and run.baseline_series is None
    assert len(s.times) <= SERIES_POINTS and (s.times[0], s.times[-1]) == (0.0, MONTHS) and _even(s.times)
    assert all(v == pytest.approx(_members(t), rel=1e-6) for t, v in zip(s.times, s.values, strict=True))
    again = measure(s.times, s.values, name)
    assert again != run.measured  # not the same number …
    assert again == pytest.approx(run.measured, rel=1e-4)  # … though close, for a curve this smooth
    line = _last_line(club)
    assert line["id"] == run.id and line["series"] == {"times": s.times, "values": s.values}
    assert "baseline_series" not in line


def test_a_direction_test_read_with_a_mean_keeps_both_series(club: Path) -> None:
    run = _ran(club, "direction", observe={"target": "Members", "metric": "mean"},
               changes=[{"target": "Referral rate", "to": 0.1}], expect="increases")
    assert run.outcome == "passed"
    after, before = run.series, run.baseline_series
    assert after is not None and before is not None
    assert before.values[-1] == pytest.approx(_members(MONTHS), rel=1e-6)
    assert after.values[-1] == pytest.approx(_members(MONTHS, 0.1), rel=1e-5)
    assert run.baseline == pytest.approx((_members(MONTHS) - 100) / 0.05 / MONTHS, rel=1e-4)  # the whole run's mean


def test_the_kinds_that_hold_one_output_to_a_known_value_keep_the_series(club: Path) -> None:
    still = [{"target": "Referral rate", "to": 0}]
    for kind in ("extreme-condition", "limiting-case"):
        run = _ran(club, kind, changes=still, equals=100)
        assert run.outcome == "passed" and run.baseline_series is None
        assert run.series is not None and set(run.series.values) == {100.0}
        assert len(run.series.times) <= SERIES_POINTS and run.series.times[-1] == MONTHS
    published = _ran(club, "published-value", equals=332, tolerance="1%",
                     source="sterman2000")
    assert published.outcome == "passed" and published.baseline_series is None
    assert published.series is not None and published.series.values[-1] == published.measured
    changed = _ran(club, "published-value", changes=still, equals=100, tolerance=0.5, source="sterman2000")
    assert changed.outcome == "passed" and set(changed.series.values) == {100.0}  # the run with the change made


def test_the_kinds_that_read_more_than_one_output_keep_none(club: Path) -> None:
    faster = [{"target": "Referral rate", "by": "+100%"}]
    for run in (
        _ran(club, "response-size", changes=faster, minimum=1),
        _ran(club, "monotonic", sweep={"target": "Referral rate", "low": 0.01, "high": 0.1, "points": 3},
             expect="increases"),
        _ran(club, "ordering", observe={"target": "Members"}, than={"target": "Members", "metric": "min"},
             rank="above"),
    ):
        assert run.outcome == "passed" and run.series is None and run.baseline_series is None


def test_a_test_that_could_not_run_keeps_no_series(club: Path, monkeypatch) -> None:
    from latris.operations.predictors.sd import SDPredictor

    def fails(self, values, modes, outputs):
        raise ValueError("the simulation failed: it did not converge")

    monkeypatch.setattr(SDPredictor, "run", fails)
    run = _ran(club, "direction", changes=[{"target": "Referral rate", "to": 0.1}], expect="increases")
    assert run.outcome == "inconclusive" and "did not converge" in run.detail
    assert run.series is None and run.baseline_series is None


def test_a_series_with_a_value_that_is_not_a_number_is_not_kept(club: Path, monkeypatch) -> None:
    """Infinity is not a number JSON has, so a line of the runs file holding one is not one every reader of
    the file can read."""
    from latris.operations.predictors import Run
    from latris.operations.predictors.sd import SDPredictor

    def overflows(self, values, modes, outputs):
        times = [0.0, 1.0, 2.0]
        return Run({o.name: 5.0 for o in outputs}, [],
                   {o.name: {"times": times, "values": [1.0, float("inf"), 5.0]} for o in outputs})

    monkeypatch.setattr(SDPredictor, "run", overflows)
    run = _ran(club, "magnitude", minimum=0)
    assert run.outcome == "passed" and run.measured == 5.0 and run.series is None
    assert [r.id for r in model_tests.runs(ProjectPaths(club))] == [run.id]  # the file still reads


def test_the_series_is_in_the_runs_file_and_a_run_without_one_reads_as_before(club: Path) -> None:
    run = _ran(club, "magnitude", minimum=300)
    path = ProjectPaths(club).test_runs_jsonl
    line = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert line["series"]["values"][-1] == run.measured and "baseline_series" not in line
    assert set(line["series"]) == {"times", "values"}

    # The same run as it was written before runs kept a series: the two keys are not in the line at all.
    before = {k: v for k, v in line.items() if k not in ("series", "baseline_series")}
    path.write_text(json.dumps(before) + "\n", encoding="utf-8")
    standing = model_tests.standing(run.test_id, root=club)
    assert standing.state == "passed" and standing.run.series is None and standing.run.baseline_series is None
    assert standing.run == run.model_copy(update={"series": None})
    assert standing.run.measured == run.measured


def _last_line(root: Path) -> dict:
    return json.loads(ProjectPaths(root).test_runs_jsonl.read_text(encoding="utf-8").splitlines()[-1])


def test_a_run_of_a_kind_that_keeps_no_series_is_written_without_the_keys(club: Path) -> None:
    """#560: the two fields are written when the output read is a time series "and left out otherwise"."""
    run = _ran(club, "response-size", changes=[{"target": "Referral rate", "by": "+100%"}], minimum=1)
    line = _last_line(club)
    assert line["id"] == run.id and "series" not in line and "baseline_series" not in line


def test_a_direction_test_writes_both_series(club: Path) -> None:
    run = _ran(club, "direction", changes=[{"target": "Referral rate", "to": 0.1}], expect="increases")
    line = _last_line(club)
    assert line["id"] == run.id and line["series"] and line["baseline_series"]


# ── thinning ─────────────────────────────────────────────────────────


def test_a_series_no_longer_than_the_limit_is_kept_whole() -> None:
    times = [float(i) for i in range(SERIES_POINTS)]
    values = [math.sin(t) for t in times]
    kept = thin(times, values)
    assert (kept.times, kept.values) == (times, values)
    for metric in ("final", "peak", "peak-time", "min", "mean", "total"):  # kept whole, so every metric is exact
        assert measure(kept.times, kept.values, metric) == measure(times, values, metric)
    one = thin([0.0], [3.0])
    assert (one.times, one.values) == ([0.0], [3.0])


@pytest.mark.parametrize("n", [SERIES_POINTS + 1, 2 * SERIES_POINTS - 1, 1000, 12345])
def test_a_longer_series_is_thinned_evenly_keeping_both_ends_and_its_extremes(n: int) -> None:
    times = [i * 0.5 for i in range(n)]
    values = [math.sin(7 * i / n) * (1 + i / n) for i in range(n)]  # a peak and a dip, neither at an end
    kept = thin(times, values)
    assert len(kept.times) == len(kept.values) <= SERIES_POINTS and len(kept.times) >= SERIES_POINTS - 4
    assert (kept.times[0], kept.times[-1]) == (times[0], times[-1])
    assert kept.times == sorted(set(kept.times))
    assert all(values[times.index(t)] == v for t, v in zip(kept.times, kept.values, strict=True))
    assert (max(kept.values), min(kept.values)) == (max(values), min(values))
    for metric in ("final", "peak", "peak-time", "min"):
        assert measure(kept.times, kept.values, metric) == measure(times, values, metric)
    # Evenly: up to four of the points kept are the ends and the extremes, the rest are spread along the
    # series, so no two neighbours are further apart than that spacing, rounded up to whole points.
    gaps = [b - a for a, b in zip(kept.times, kept.times[1:], strict=False)]
    assert max(gaps) <= 0.5 * math.ceil((n - 1) / (SERIES_POINTS - 5))


def test_a_mean_or_total_of_a_series_that_swings_fast_is_not_given_by_what_is_kept() -> None:
    """What the docs say thinning does not promise: a series that swings faster than the kept points follow
    keeps its ends and its extremes, and its mean read from what is kept is some other number."""
    n = 4000
    times = [float(i) for i in range(n)]
    values = [100.0 if i == 1000 else 0.0 for i in range(n)]  # one spike, a single point wide
    kept = thin(times, values)
    assert len(kept.times) <= SERIES_POINTS and (kept.times[0], kept.times[-1]) == (0.0, n - 1.0)
    for metric in ("final", "peak", "peak-time", "min"):
        assert measure(kept.times, kept.values, metric) == measure(times, values, metric)
    # Whole, the spike is a triangle two points wide: an area of 100. Kept, its neighbours are some twenty
    # points away on each side, so the same peak spans a triangle many times as wide.
    whole = measure(times, values, "total")
    assert whole == pytest.approx(100)
    assert measure(kept.times, kept.values, "total") > 5 * whole
    assert measure(kept.times, kept.values, "mean") > 5 * measure(times, values, "mean")


def test_the_value_at_a_time_is_the_same_read_from_the_kept_series() -> None:
    n = 5000
    times = [i * 0.01 for i in range(n)]
    values = [math.cos(i / 40) for i in range(n)]
    for at in (0.0, 0.004, 17.2345, 33.33, times[-1]):
        kept = thin(times, values, metric=f"at:{at}")
        assert len(kept.times) <= SERIES_POINTS
        assert measure(kept.times, kept.values, "at", at) == pytest.approx(measure(times, values, "at", at), abs=1e-15)


def test_a_flat_series_and_one_with_a_smaller_limit_still_keep_both_ends() -> None:
    flat = thin([float(i) for i in range(900)], [2.0] * 900)
    assert len(flat.times) <= SERIES_POINTS and (flat.times[0], flat.times[-1]) == (0.0, 899.0)
    few = thin([float(i) for i in range(50)], [float(i % 7) for i in range(50)], most=10)
    assert len(few.times) <= 10 and (few.times[0], few.times[-1]) == (0.0, 49.0) and max(few.values) == 6
