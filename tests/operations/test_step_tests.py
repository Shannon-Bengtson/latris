"""Tests of a step: the Test stage's kinds applied to a step of a recipe (``operations/step_tests.py``;
docs/engineering/DATA.md → "Checks and tests"; docs/engineering/MODEL_TESTING.md → "Tests of a step"; #367).

The acceptance case is DATA.md's own ("A recorded step that was wrong"): an anomaly step that matches days
by day of year is wrong from March on in every year, on a series whose true anomaly is zero everywhere, and
its mean is still zero. A ``limiting-case`` test with that known answer fails it; the step that matches by
month and day passes.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.operations import model_tests, provenance, recipe_edit, recipes, step_tests, test_kinds
from latris.operations.commit import auto_commit
from latris.operations.datasets import add_dataset
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema.model_tests import ModelTestRegister, StepInput, StepSubject
from latris.schema.recipes import Recipe

ANOMALY = '''
def by_day_of_year(temperature):
    """Daily temperature minus the day-of-year climatology."""
    day = temperature["date"].dt.day_of_year
    out = temperature.copy()
    out["anomaly"] = out["temperature"] - out.groupby(day)["temperature"].transform("mean")
    return out


def by_month_and_day(temperature):
    """Daily temperature minus the climatology of its calendar day (month and day)."""
    out = temperature.copy()
    days = [out["date"].dt.month, out["date"].dt.day]
    out["anomaly"] = out["temperature"] - out.groupby(days)["temperature"].transform("mean")
    return out
'''

RAIN = '''
def total(rain, *, scale=1.0, days=None):
    """Each station's total rainfall, times a scale; over its first ``days`` days when given."""
    kept = rain if days is None else rain[rain["day"] <= days]
    out = kept.groupby("station", as_index=False)["mm"].sum()
    out["mm"] = out["mm"] * scale
    return out


def share(rain):
    """Each row's share of its station's rainfall."""
    out = rain.copy()
    out["share"] = out["mm"] / out.groupby("station")["mm"].transform("sum")
    return out


def peeks(rain):
    """Opens a file it wasn't handed."""
    import pathlib

    (pathlib.Path(__file__).parents[2] / "project.yaml").read_text(encoding="utf-8")
    return rain


def breaks(rain):
    raise RuntimeError("no rain today")
'''

ROWS = [{"station": "a", "day": 1, "mm": 2.0}, {"station": "a", "day": 2, "mm": 6.0},
        {"station": "b", "day": 1, "mm": 5.0}, {"station": "b", "day": 2, "mm": 0.0}]


def _calendar_temperature(day: dt.date) -> float:
    """A temperature that depends only on the calendar day: the same on 1 March of every year."""
    place = (dt.date(2000, day.month, day.day) - dt.date(2000, 1, 1)).days  # 2000 is a leap year: 0 to 365
    return round(10 + 8 * math.sin(2 * math.pi * place / 366), 6)


def _six_years() -> list[dt.date]:
    first = dt.date(2000, 1, 1)
    return [first + dt.timedelta(days=i) for i in range((dt.date(2006, 1, 1) - first).days)]


@pytest.fixture
def project(empty_project_root: Path) -> Path:
    """A project with the two anomaly steps and the rainfall steps in two recipes, a fixture file of six
    years of a temperature that depends only on the calendar day, and nothing run."""
    root = empty_project_root
    paths = ProjectPaths(root)
    rain = root / "rain.csv"
    rain.write_text("station,day,mm\na,1,2.0\na,2,6.0\nb,1,5.0\nb,2,0.0\n", encoding="utf-8")
    add_dataset(rain, name="rain", root=root)
    rain.unlink()
    temperature = root / "temperature.csv"
    temperature.write_text("date,temperature\n2000-01-01,1.0\n", encoding="utf-8")
    add_dataset(temperature, name="temperature", root=root)
    temperature.unlink()
    paths.data_steps_dir.mkdir(parents=True, exist_ok=True)
    (paths.data_steps_dir / "anomaly.py").write_text(ANOMALY, encoding="utf-8")
    (paths.data_steps_dir / "rain.py").write_text(RAIN, encoding="utf-8")
    fixture = root / "tests" / "fixtures" / "calendar.csv"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("date,temperature\n" + "".join(
        f"{day.isoformat()},{_calendar_temperature(day)}\n" for day in _six_years()), encoding="utf-8")
    auto_commit(root, subject="Steps and a fixture",
                paths=[paths.data_steps_dir / "anomaly.py", paths.data_steps_dir / "rain.py", fixture])
    recipes.create_recipe("climate", datasets={"temperature": "temperature"}, outputs=["right"], root=root, steps=[
        {"name": "wrong", "run": "steps/anomaly.py:by_day_of_year", "inputs": {"temperature": "temperature"}},
        {"name": "right", "run": "steps/anomaly.py:by_month_and_day", "inputs": {"temperature": "temperature"}},
    ])
    recipes.create_recipe("wet", datasets={"rain": "rain"}, outputs=["total", "share"], root=root, steps=[
        {"name": "total", "run": "steps/rain.py:total", "inputs": {"rain": "rain"}, "params": {"scale": 1.0}},
        {"name": "share", "run": "steps/rain.py:share", "inputs": {"rain": "rain"}},
        {"name": "peeks", "run": "steps/rain.py:peeks", "inputs": {"rain": "rain"}},
        {"name": "breaks", "run": "steps/rain.py:breaks", "inputs": {"rain": "rain"}},
    ])
    return root


def _zero_anomaly(root: Path, step: str):
    return model_tests.add_test(
        "limiting-case", equals=0, tolerance=1e-9, observe={}, root=root,
        rationale="A temperature that depends only on the calendar day has an anomaly of zero.",
        step={"step": f"climate/{step}", "column": "anomaly", "statistic": "max-abs",
              "inputs": {"temperature": {"file": "tests/fixtures/calendar.csv", "dates": ["date"]}}})[0]


def _of_rain(root: Path, kind: str, step: str = "total", **said):
    criterion = {k: said.pop(k) for k in ("expect", "minimum", "maximum", "equals", "tolerance") if k in said}
    return model_tests.add_test(
        kind, observe={}, root=root, rationale="Rain adds up.", **criterion,
        step={"step": f"wet/{step}", "inputs": {"rain": {"rows": ROWS}}, "column": "mm", **said})[0]


def _run(root: Path, test) -> model_tests.Standing:
    found, _ = model_tests.run_tests([test.id], steps=True, root=root)
    return found[0]


# ── the acceptance case ──────────────────────────────────────────────────────────────────────────────


def test_the_wrong_answer_is_what_the_design_says_it_is() -> None:
    """Worked out here without Latris: matching by day of year leaves an anomaly on most days from March
    on, though its mean is zero; matching by month and day leaves none."""
    days = _six_years()
    assert len(days) == 2192
    by_day_of_year: dict[int, list[float]] = {}
    for day in days:
        by_day_of_year.setdefault(day.timetuple().tm_yday, []).append(_calendar_temperature(day))
    anomalies = [_calendar_temperature(d) - sum(by_day_of_year[d.timetuple().tm_yday])
                 / len(by_day_of_year[d.timetuple().tm_yday]) for d in days]
    wrong = [a for a in anomalies if abs(a) > 1e-9]
    assert len(wrong) > 1800  # every day from 29 February or 1 March on, bar a few
    assert all(d.timetuple().tm_yday >= 60 for d, a in zip(days, anomalies, strict=True) if abs(a) > 1e-9)
    assert abs(sum(anomalies) / len(anomalies)) < 1e-9  # a mean of zero: a summary statistic sees nothing
    assert 0.05 < max(abs(a) for a in wrong) < 0.2


def test_a_limiting_case_fails_the_anomaly_matched_by_day_of_year_and_passes_the_one_by_month_and_day(
        project: Path) -> None:
    wrong, right = _zero_anomaly(project, "wrong"), _zero_anomaly(project, "right")
    failed, passed = _run(project, wrong), _run(project, right)

    assert failed.state == "failed"
    assert 0.05 < failed.run.measured < 0.2
    assert "the test requires 0" in failed.run.detail
    assert passed.state == "passed"
    assert passed.run.measured == pytest.approx(0, abs=1e-9)
    # The mean would not have caught it: the same test on the mean passes the wrong step.
    mean = model_tests.add_test(
        "limiting-case", equals=0, tolerance=1e-9, observe={}, root=project, rationale="Zero on average.",
        step={"step": "climate/wrong", "column": "anomaly", "statistic": "mean",
              "inputs": {"temperature": {"file": "tests/fixtures/calendar.csv", "dates": ["date"]}}})[0]
    assert _run(project, mean).state == "passed"


# ── what a step test says, kind by kind ──────────────────────────────────────────────────────────────


def test_a_magnitude_test_reads_a_column_at_a_key(project: Path) -> None:
    test = _of_rain(project, "magnitude", minimum=7, maximum=9, where={"station": "a"})
    s = _run(project, test)
    assert (s.state, s.run.measured) == ("passed", 8.0)
    assert s.criterion == "mm where station is a is between 7 and 9"
    assert s.setup == "the step wet/total given rain: 4 rows written in the test"
    assert test.statement == f"With {s.setup}: {s.criterion}"
    assert test.model_type == "" and test.observe.target_id == test.subject.step_id


def test_a_statistic_is_read_over_the_rows_where_keeps(project: Path) -> None:
    said = {"where": {"station": "a"}, "step": "share"}
    readings = {}
    for statistic in ("min", "max", "mean", "median", "sum", "std", "max-abs", "count", "missing", "distinct"):
        test = _of_rain(project, "magnitude", minimum=-1e9, statistic=statistic, **said)
        readings[statistic] = _run(project, test).run.measured
    assert readings == {"min": 2.0, "max": 6.0, "mean": 4.0, "median": 4.0, "sum": 8.0,
                        "std": pytest.approx(math.sqrt(8)), "max-abs": 6.0, "count": 2.0, "missing": 0.0,
                        "distinct": 2.0}


def test_a_share_stays_between_nought_and_one_and_an_extreme_condition_takes_a_known_value(project: Path) -> None:
    smallest = _of_rain(project, "magnitude", step="share", column="share", statistic="min", minimum=0)
    largest = _of_rain(project, "magnitude", step="share", column="share", statistic="max", maximum=1)
    assert [_run(project, t).state for t in (smallest, largest)] == ["passed", "passed"]
    # No rain at all: every station's total is zero.
    dry = _of_rain(project, "extreme-condition", equals=0, statistic="max",
                   changes=[{"name": "rain.mm", "to": 0.0}])
    s = _run(project, dry)
    assert (s.state, s.run.measured) == ("passed", 0.0)
    assert "rain.mm = 0.0" in s.setup


def test_a_direction_test_moves_a_setting_or_an_input_column(project: Path) -> None:
    by_setting = _of_rain(project, "direction", expect="increases", statistic="sum",
                          changes=[{"name": "scale", "to": 2.0}])
    s = _run(project, by_setting)
    assert (s.state, s.run.baseline, s.run.measured) == ("passed", 13.0, 26.0)
    by_column = _of_rain(project, "direction", expect="increases", statistic="sum",
                         changes=[{"name": "rain.mm", "by": "+20%"}])
    s = _run(project, by_column)
    assert (s.state, s.run.baseline, s.run.measured) == ("passed", 13.0, pytest.approx(15.6))
    wrong_way = _of_rain(project, "direction", expect="decreases", statistic="sum",
                         changes=[{"name": "scale", "by": "+1"}])
    s = _run(project, wrong_way)
    assert s.state == "failed" and "rose from 13 to 26" in s.run.detail


def test_a_monotonic_test_takes_a_setting_or_a_scaled_column_across_a_range(project: Path) -> None:
    more_rain = _of_rain(project, "monotonic", expect="increases", statistic="sum",
                         sweep={"name": "rain.mm", "low": 0.5, "high": 2, "points": 4})
    s = _run(project, more_rain)
    assert s.state == "passed" and "read at 4 points" in s.run.detail
    assert (s.run.baseline, s.run.measured) == (6.5, 26.0)
    assert "rain.mm multiplied by 0.5 to 2" in s.setup
    # ``days`` is a whole number: it takes 1 and 2, never 1.1.
    more_days = _of_rain(project, "monotonic", expect="increases", statistic="sum",
                         sweep={"name": "days", "low": 1, "high": 2})
    s = _run(project, more_days)
    assert s.state == "passed" and "read at 2 points" in s.run.detail
    falls = _of_rain(project, "monotonic", expect="decreases", statistic="sum",
                     sweep={"name": "scale", "low": 1, "high": 3})
    s = _run(project, falls)
    assert s.state == "failed" and "the test expects that it only falls" in s.run.detail


def test_a_step_is_given_a_registered_dataset(project: Path) -> None:
    test = model_tests.add_test(
        "magnitude", observe={}, minimum=13, maximum=13, root=project, rationale="The registered rain adds up.",
        step={"step": "wet/total", "inputs": {"rain": {"dataset": "rain"}}, "column": "mm", "statistic": "sum"})[0]
    assert test.subject.inputs["rain"].dataset.startswith("dataset_")
    s = _run(project, test)
    assert s.state == "passed" and "rain: a registered dataset" in s.setup


@pytest.mark.parametrize("kind", [k.name for k in test_kinds.kinds() if k.name not in step_tests.KINDS])
def test_a_kind_that_cannot_apply_to_a_step_is_refused_with_why(project: Path, kind: str) -> None:
    with pytest.raises(ValueError, match=f"a step has no {kind} test: .*The kinds a step can have: direction"):
        _of_rain(project, kind, equals=1)


def test_the_kinds_a_step_can_have_are_the_issue_s_five() -> None:
    assert step_tests.KINDS == ("direction", "monotonic", "magnitude", "extreme-condition", "limiting-case")
    assert all(test_kinds.kind(k).step == "test.behaviour" for k in step_tests.KINDS)


@pytest.mark.parametrize(("kind", "said", "why"), [
    ("magnitude", {}, "give a lower bound, an upper bound or both"),
    ("magnitude", {"minimum": 0, "expect": "increases"}, "a magnitude test has no use for a direction"),
    ("magnitude", {"minimum": 0, "sweep": {"name": "scale", "low": 1, "high": 2}}, "a monotonic test does"),
    ("direction", {"expect": "increases"}, "changes a setting of the step or a column of one of its inputs"),
    ("direction", {"changes": [{"name": "scale", "to": 2}]}, "says what the output should do"),
    ("monotonic", {"expect": "increases"}, "across a range"),
    ("monotonic", {"expect": "unchanged", "sweep": {"name": "scale", "low": 1, "high": 2}}, "increases or decreases"),
    ("limiting-case", {}, "says the value the output must take"),
    ("limiting-case", {"equals": 0, "tolerance": "1%"}, "a share of zero allows nothing"),
    ("magnitude", {"minimum": 0, "changes": [{"name": "nothing", "to": 1}]}, "names a setting of the step"),
    ("magnitude", {"minimum": 0, "changes": [{"name": "scale", "to": 1, "by": "+1"}]}, "give one of them"),
    ("magnitude", {"minimum": 0, "statistic": "mode"}, "there is no statistic 'mode'"),
    ("magnitude", {"minimum": 0, "column": ""}, "say which column"),
])
def test_a_step_test_its_kind_cannot_hold_is_refused(project: Path, kind: str, said: dict, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        _of_rain(project, kind, **said)
    assert model_tests.load(ProjectPaths(project)).tests == []


def test_what_a_step_is_given_is_checked_when_the_test_is_written(project: Path) -> None:
    def add(given: dict, step: str = "wet/total"):
        return model_tests.add_test("magnitude", observe={}, minimum=0, root=project, rationale="r",
                                    step={"step": step, "inputs": given, "column": "mm", "statistic": "sum"})

    with pytest.raises(ValueError, match="say what the step is given for rain"):
        add({})
    with pytest.raises(ValueError, match="has no input 'snow'"):
        add({"rain": {"rows": ROWS}, "snow": {"rows": ROWS}})
    with pytest.raises(ValueError, match="there is no file 'tests/fixtures/none.csv'"):
        add({"rain": {"file": "tests/fixtures/none.csv"}})
    with pytest.raises(ValueError, match="outside its folder|from the project's folder"):
        add({"rain": {"file": "../elsewhere.csv"}})
    with pytest.raises(ValueError, match="CSV or Parquet"):
        add({"rain": {"file": "data/steps/rain.py"}})
    with pytest.raises(ValueError, match="rows written in a test are a list of rows"):
        add({"rain": {"rows": []}})
    with pytest.raises(ValueError, match="too many to write in a test"):
        add({"rain": {"rows": ROWS * 60}})
    with pytest.raises(LookupError, match="no step 'wet/snow'.*steps: climate/wrong"):
        add({"rain": {"rows": ROWS}}, step="wet/snow")
    with pytest.raises(ValueError, match="a test needs a rationale"):
        model_tests.add_test("magnitude", observe={}, minimum=0, root=project,
                             step={"step": "wet/total", "inputs": {"rain": {"rows": ROWS}}, "column": "mm"})
    with pytest.raises(ValueError, match="reads no factor of a model"):
        model_tests.add_test("magnitude", observe={"target": "Rain"}, minimum=0, root=project, rationale="r",
                             step={"step": "wet/total", "inputs": {"rain": {"rows": ROWS}}, "column": "mm"})


# ── a run that can't decide ──────────────────────────────────────────────────────────────────────────


def test_a_step_that_cannot_be_run_leaves_the_test_inconclusive_and_says_why(project: Path) -> None:
    cases = {
        "peeks": ({}, "project.yaml"),  # the read rule holds for a test's run as for a recipe's
        "breaks": ({}, "the step raised RuntimeError: no rain today"),
        "total": ({"column": "snow"}, "the step's output has no column 'snow'"),
    }
    for step, (said, why) in cases.items():
        s = _run(project, _of_rain(project, "magnitude", step=step, minimum=0, statistic="sum", **said))
        assert s.state == "inconclusive", step
        assert s.run.detail.startswith("The test could not be run: ") and why in s.run.detail, s.run.detail
    two_rows = _run(project, _of_rain(project, "magnitude", step="share", minimum=0, where={"station": "a"}))
    assert two_rows.state == "inconclusive" and "a value at a key is one row" in two_rows.run.detail
    text = _run(project, _of_rain(project, "magnitude", minimum=0, column="station", statistic="max"))
    assert "isn't a number" in text.run.detail
    # A failure that could not decide raises its question like any other, in a step's words.
    questions = [q.statement for q in provenance.list_entries("question", root=project)]
    assert any("could not decide" in q and "Change the step" in q for q in questions)


def test_a_test_of_a_step_since_removed_is_inconclusive(project: Path) -> None:
    test = _of_rain(project, "magnitude", minimum=0, statistic="sum")
    recipe_edit.remove_step("wet", "total", root=project)
    s = _run(project, test)
    assert s.state == "inconclusive" and "has been removed from its recipe" in s.run.detail
    assert "(since removed)" in s.setup


# ── the record's rules ───────────────────────────────────────────────────────────────────────────────


def _rewrite(root: Path, file: str, old: str, new: str) -> None:
    path = ProjectPaths(root).root / file
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_a_run_stands_only_while_the_step_s_definition_is_as_it_was(project: Path) -> None:
    test = _of_rain(project, "magnitude", minimum=0, statistic="sum")
    other = _of_rain(project, "magnitude", step="share", minimum=0, statistic="sum")
    assert [_run(project, t).state for t in (test, other)] == ["passed", "passed"]

    def states() -> dict[str, str]:
        return {s.test.id: model_tests.state_words(s) for s in model_tests.standings(root=project)}

    # A change to the step's settings: this step's run is of an earlier step; the other step's stands.
    recipe_edit.set_step("wet", "total", params={"scale": 3.0}, root=project)
    assert states() == {test.id: "not run since the step or the test changed", other.id: "passed"}
    assert _run(project, test).state == "passed"
    # A change to the step's code, in an editor: both steps live in the file, so neither run stands.
    _rewrite(project, "data/steps/rain.py", "times a scale", "multiplied by a scale")
    assert set(states().values()) == {"not run since the step or the test changed"}
    assert model_tests.run_tests(stale_only=True, steps=True, root=project)[0][0].state == "passed"
    assert set(states().values()) == {"passed"}


def test_a_changed_fixture_file_or_dataset_makes_the_run_one_of_other_data(project: Path, tmp_path: Path) -> None:
    by_file = _zero_anomaly(project, "right")
    by_dataset = model_tests.add_test(
        "magnitude", observe={}, minimum=13, root=project, rationale="r",
        step={"step": "wet/total", "inputs": {"rain": {"dataset": "rain"}}, "column": "mm", "statistic": "sum"})[0]
    assert [_run(project, t).state for t in (by_file, by_dataset)] == ["passed", "passed"]
    _rewrite(project, "tests/fixtures/calendar.csv", "2000-01-01,10.0", "2000-01-01,11.0")
    more = tmp_path / "rain.csv"
    more.write_text("station,day,mm\na,1,1.0\n", encoding="utf-8")
    add_dataset(more, name="rain", root=project)
    assert [s.state for s in model_tests.standings(root=project)] == ["not-run", "not-run"]
    assert _run(project, by_file).state == "failed"  # one day now differs from its calendar day's mean
    assert _run(project, by_dataset).state == "failed"


def test_a_changed_criterion_is_a_different_test_and_an_accepted_failure_is_a_decision_about_it(
        project: Path) -> None:
    test = _zero_anomaly(project, "wrong")
    assert _run(project, test).state == "failed"
    decision, _ = model_tests.waive_test(test.id, "The error is below what the sensor resolves.", root=project)
    s = model_tests.standing(test.id, root=project)
    assert (s.state, s.waiver.id) == ("waived", decision.id)
    assert (decision.target_id, decision.attribute) == (test.id, "failure")

    edited, _ = model_tests.edit_test(test.id, criterion={"tolerance": 0.5}, root=project)
    s = model_tests.standing(test.id, root=project)
    assert (s.state, s.stale, s.edited_after_run) == ("not-run", True, True)
    assert "within 0.5" in edited.statement  # the statement Latris wrote follows the criterion
    assert _run(project, edited).state == "passed"
    with pytest.raises(ValueError, match="a limiting case test has no use for a lower bound"):
        model_tests.edit_test(test.id, criterion={"min": 0}, root=project)


def test_a_step_test_is_a_target_like_any_test(project: Path) -> None:
    test = _zero_anomaly(project, "right")
    entry, _ = provenance.add_entry("assumption", "Six years are enough to see the leap-year shift.",
                                    target=test.id, attribute="criterion", root=project)
    assert entry.target_id == test.id
    confirmed, _ = model_tests.confirm_test(test.id, root=project)
    assert confirmed.checked is not None
    retired, _ = model_tests.retire_test(test.id, "Replaced by a longer series.", root=project)
    assert retired.retired is not None
    assert model_tests.standings(root=project) == []


def test_a_step_test_round_trips_and_what_it_asks_is_hashed_with_its_subject(project: Path, tmp_path: Path) -> None:
    test = _of_rain(project, "monotonic", expect="increases", statistic="sum", where={"station": "a"},
                    changes=[{"name": "scale", "to": 2}], sweep={"name": "rain.mm", "low": 1, "high": 2})
    register = load_model(ModelTestRegister, ProjectPaths(project).tests_yaml)
    dump_model(register, tmp_path / "again.yaml")
    assert load_model(ModelTestRegister, tmp_path / "again.yaml") == register
    assert register.tests[0].subject == test.subject
    moved = test.model_copy(update={"subject": test.subject.model_copy(update={"column": "station"})})
    assert model_tests.definition(moved) != model_tests.definition(test)
    with pytest.raises(ValueError, match="one of: rows written in the test"):
        StepInput(rows=[{"a": 1}], file="a.csv")
    with pytest.raises(ValueError, match="a registered dataset says its own column types"):
        StepInput(dataset="dataset_1", dates=["day"])
    with pytest.raises(ValueError, match="one of the two"):
        StepSubject(recipe_id="r", step_id="s", column="c", changes=[{"setting": "a", "input": "b", "to": 1}])


# ── every surface ────────────────────────────────────────────────────────────────────────────────────

runner = CliRunner()


def _cli(root: Path, monkeypatch, *args: str) -> dict:
    monkeypatch.chdir(root)
    result = runner.invoke(cli, ["--json", *args])
    assert result.output.strip(), result.exception
    return json.loads(result.output)


def test_the_command_line_writes_lists_runs_and_shows_a_step_test(project: Path, monkeypatch) -> None:
    added = _cli(project, monkeypatch, "test", "add", "limiting-case", "--step", "climate/wrong",
                 "--input", "temperature=tests/fixtures/calendar.csv", "--dates", "temperature=date",
                 "--column", "anomaly", "--statistic", "max-abs", "--equals", "0", "--tolerance", "1e-9",
                 "--rationale", "A temperature that depends only on the calendar day has an anomaly of zero.")
    test = added["result"]
    assert test["subject"]["inputs"] == {"temperature": {"rows": None, "file": "tests/fixtures/calendar.csv",
                                                        "dataset": None, "dates": ["date"]}}
    assert (test["state"], test["step"], test["model_type"]) == ("not-run", "test.behaviour", "")
    rows = _cli(project, monkeypatch, "test", "add", "direction", "--step", "wet/total",
                "--input", 'rain=[{"station": "a", "day": 1, "mm": 2.0}, {"station": "a", "day": 2, "mm": 6}]',
                "--column", "mm", "--where", "station=a", "--set", "scale=2", "--expect", "increases",
                "--rationale", "Twice the scale, twice the rain.")["result"]
    assert rows["subject"]["changes"] == [{"setting": "scale", "input": None, "column": None, "to": 2, "by": None}]
    swept = _cli(project, monkeypatch, "test", "add", "monotonic", "--step", "wet/total",
                 "--input", "rain=dataset:rain", "--column", "mm", "--statistic", "sum", "--across",
                 "rain.mm=0.5..2", "--points", "4", "--change", "scale=+50%", "--expect", "increases",
                 "--rationale", "More rain never lowers the total.")["result"]
    assert swept["subject"]["sweep"]["points"] == 4 and swept["subject"]["changes"][0]["by"] == "+50%"

    listed = _cli(project, monkeypatch, "test", "list")["result"]
    assert [t["id"] for t in listed["tests"]] == [test["id"], rows["id"], swept["id"]]
    ran = _cli(project, monkeypatch, "test", "run")["result"]
    assert ran["summary"] == "3 tests: 2 passed, 1 failed."
    shown = _cli(project, monkeypatch, "test", "show", test["id"])["result"]
    assert shown["state"] == "failed" and len(shown["runs_history"]) == 1
    monkeypatch.chdir(project)
    text = runner.invoke(cli, ["test", "list"]).output
    assert "climate/wrong" in text and "failed" in text


@pytest.mark.parametrize(("args", "why"), [
    (["--input", "rain=[{\"mm\": 1}]"], "name the step with --step"),
    (["--step", "wet/total", "--observe", "Rain"], "--observe describes a test of a model"),
    (["--step", "wet/total", "--given", "Rain"], "--given describes a test of a model"),
    (["--step", "wet/total", "--input", "rain"], "isn't NAME=VALUE"),
    (["--step", "wet/total", "--dates", "rain=day"], "which no --input hands anything"),
    (["--step", "wet/total", "--input", "rain=[{\"mm\": 1}]", "--across", "scale"], "--across takes"),
    (["--step", "wet/total", "--input", "rain=[{\"mm\": 1}]", "--points", "3"], "give the range with --across"),
])
def test_the_command_line_says_what_a_step_test_s_options_need(project: Path, monkeypatch, args, why) -> None:
    out = _cli(project, monkeypatch, "test", "add", "magnitude", *args, "--column", "mm", "--min", "0",
               "--rationale", "r")
    assert why in out["error"]


def _some_value(name: str):
    """A value other than its default that the field of ``TestAddInput`` accepts."""
    from pydantic import ValidationError

    from latris.operations.specs.test import TestAddInput

    for value in ("x", ["x"], True, 2, 0.5, "holdout", "rmse", "linear", "placebo"):
        try:
            made = TestAddInput(kind="magnitude", step="wet/total", **{name: value})
        except ValidationError:
            continue
        if getattr(made, name) != TestAddInput.model_fields[name].default:
            return value
    raise AssertionError(f"no value found for {name}")


def test_every_option_a_step_test_does_not_take_is_refused_never_dropped(project: Path) -> None:
    """Whatever ``test add`` takes that a step test has no use for is refused by name: none is accepted and
    then ignored, so the test recorded is the one asked for. Held over every field, so a new option of a
    model's test is refused for a step until it is given a meaning there."""
    from latris.operations.spec import cli_form
    from latris.operations.specs import test as spec

    fields = spec.TestAddInput.model_fields
    assert set(fields) >= spec._OF_A_STEP
    others = sorted(set(fields) - spec._OF_A_STEP)
    assert {"seed", "share", "measure", "split", "hold_out_after", "fit", "column_for", "control_column",
            "given", "observe", "model_type"} <= set(others)
    for name in others:
        flag = cli_form(fields[name])["flags"][0]
        said = spec.TestAddInput(kind="magnitude", step="wet/total", inputs=['rain=[{"mm": 1.0}]'], column="mm",
                                 min=0, rationale="r", **{name: _some_value(name)})
        with pytest.raises(ValueError, match=f"^{flag} describes a test of a model"):
            spec._of_step(said)
    assert model_tests.load(ProjectPaths(project)).tests == []


def test_an_unaccepted_failure_of_a_step_test_is_a_limit_of_every_model_type_s_results(project: Path) -> None:
    from latris.operations import test_state

    paths = ProjectPaths(project)
    assert test_state.limits("sd", paths) == []
    wrong = _zero_anomaly(project, "wrong")
    _run(project, _zero_anomaly(project, "right"))  # one that passes is no limit
    assert _run(project, wrong).state == "failed"
    limits = test_state.limits("sd", paths)
    assert len(limits) == 1
    assert limits[0].startswith("A test of the step climate/wrong fails and nobody has accepted the failure")
    assert "results that rest on data the step prepares are not supported by its tests" in limits[0]
    model_tests.waive_test(wrong.id, "Below what the sensor resolves.", root=project)
    assert test_state.limits("sd", paths) == []


def test_a_server_never_runs_a_step_test(project: Path) -> None:
    """Running a step test runs the project's own step code, which a route never does."""
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    test = _of_rain(project, "magnitude", minimum=0, statistic="sum")
    client = TestClient(create_app(project_root=project))
    named = client.post("/api/tests/run", json={"tests": [test.id]})
    assert named.status_code == 422 and "from the command line" in named.text
    every = client.post("/api/tests/run", json={})
    assert every.status_code == 200
    assert [t["state"] for t in every.json()["result"]["tests"] if t["subject"]] == ["not-run"]
    assert model_tests.runs(ProjectPaths(project)) == [] or all(
        r.test_id != test.id for r in model_tests.runs(ProjectPaths(project)))
    # Nor does any other caller that doesn't say it may: the default leaves step tests alone.
    assert model_tests.run_tests(root=project) == ([], None)
    with pytest.raises(ValueError, match="from the command line"):
        model_tests.run_tests([test.id], root=project)
    # Writing one runs nothing, so it has its route.
    made = client.post("/api/tests", json={
        "kind": "magnitude", "step": "wet/share", "inputs": ['rain=[{"station": "a", "mm": 1.0}]'],
        "column": "share", "statistic": "max", "max": 1, "rationale": "A share is at most one."})
    assert made.status_code == 200, made.text
    assert made.json()["result"]["subject"]["statistic"] == "max"


# ── the report ───────────────────────────────────────────────────────────────────────────────────────


def test_which_steps_have_tests_and_which_outputs_rest_on_one_with_none(project: Path) -> None:
    paths = ProjectPaths(project)
    none = step_tests.coverage(paths, [])
    assert none.line == "None of the 6 steps of the project's recipes has a test."
    assert none.lines == ["The recipe output climate/right rests on a step with no test: right.",
                          "The recipe output wet/total rests on a step with no test: total.",
                          "The recipe output wet/share rests on a step with no test: share."]
    _zero_anomaly(project, "right")
    retired = _of_rain(project, "magnitude", minimum=0, statistic="sum")
    model_tests.retire_test(retired.id, "Not this one.", root=project)
    found = step_tests.coverage(paths, model_tests.load(paths).tests)
    assert found.line == "1 of the 6 steps of the project's recipes has tests."
    assert [line.split(" rests")[0] for line in found.lines] == ["The recipe output wet/total",
                                                                 "The recipe output wet/share"]


def test_an_output_rests_on_every_step_upstream_of_it(project: Path) -> None:
    file = ProjectPaths(project).data_recipe("wet")
    recipe = load_model(Recipe, file)
    steps = [s.model_copy(update={"inputs": {"rain": "total"}}) if s.name == "share" else s for s in recipe.steps]
    dump_model(recipe.model_copy(update={"steps": steps, "outputs": ["share"]}), file)
    found = step_tests.coverage(ProjectPaths(project), [])
    assert "The recipe output wet/share rests on steps with no test: total, share." in found.lines


def test_the_report_s_testing_section_says_how_the_steps_are_tested(project: Path) -> None:
    from latris.exporters.testing import render_testing

    def section() -> str:
        lines, _ = render_testing(ProjectPaths(project), model_type=None, model_types=[], analysis_runs=[],
                                  outcomes=0, reviews="", reader=False, show_ids=False)
        return "\n".join(lines)

    assert "None of the 6 steps of the project's recipes has a test." in section()
    _run(project, _zero_anomaly(project, "right"))
    text = section()
    assert "1 of the 6 steps of the project's recipes has tests." in text
    assert "The recipe output wet/total rests on a step with no test: total." in text
    assert "climate/right rests" not in text
    assert "the largest size of anomaly, whatever its sign is 0 (within 1e-09)" in text
