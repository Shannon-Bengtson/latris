"""A step test of a step that works on a grid (``operations/step_tests.py``; docs/engineering/
MODEL_TESTING.md → "Tests of a step"; latris#507).

The test hands the step a small NetCDF fixture file of the project and reads a variable of the grid the
step makes: at the cells whose coordinates have the values it gives, or a statistic over them. The
acceptance case is DATA.md's own, on a grid ("A recorded step that was wrong"): the anomaly matched by day
of the year fails a limiting case that the one matched by month and day passes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import model_tests, recipes
from latris.operations.commit import auto_commit
from latris.operations.datasets import add_dataset
from latris.repo.layout import ProjectPaths
from tests.step_templates import _fixtures

pytest.importorskip("xarray")

STEPS = '''
def by_day_of_year(field):
    """Each value minus the mean of its day of the year."""
    day = field.time.dt.dayofyear
    return field - field.groupby(day).mean("time").sel(dayofyear=day)


def by_month_and_day(field):
    """Each value minus the mean of its calendar day (month and day)."""
    key = (field.time.dt.month * 100 + field.time.dt.day).rename("month_day")
    return (field - field.groupby(key).mean("time").sel(month_day=key)).drop_vars("month_day")


def scaled(field, *, scale=1.0):
    return field * scale


def as_table(field):
    return field.to_dataframe().reset_index()


def as_array(field):
    return field["tas"]


def words(field):
    return field.assign(label=("lat", ["south", "north"]))


def peeks(field):
    """Opens a file it wasn't handed."""
    import pathlib

    (pathlib.Path(__file__).parents[2] / "project.yaml").read_text(encoding="utf-8")
    return field
'''

FIELD = "tests/fixtures/field.nc"


@pytest.fixture
def project(empty_project_root: Path) -> Path:
    """A project with grid steps in a recipe and a NetCDF fixture of six years of a temperature that
    depends only on the calendar day, at two latitudes; nothing run."""
    root = empty_project_root
    paths = ProjectPaths(root)
    csv = root / "series.csv"
    csv.write_text("t,x\n1,1.0\n", encoding="utf-8")
    add_dataset(csv, name="series", root=root)
    csv.unlink()
    paths.data_steps_dir.mkdir(parents=True, exist_ok=True)
    (paths.data_steps_dir / "grid.py").write_text(STEPS, encoding="utf-8")
    fixture = root / FIELD
    fixture.parent.mkdir(parents=True, exist_ok=True)
    _fixtures.field().to_netcdf(fixture, engine="h5netcdf")
    auto_commit(root, subject="Grid steps and a fixture", paths=[paths.data_steps_dir / "grid.py", fixture])
    names = ("by_day_of_year", "by_month_and_day", "scaled", "as_table", "as_array", "words", "peeks")
    recipes.create_recipe("climate", datasets={"series": "series"}, outputs=[], root=root, steps=[
        {"name": name, "run": f"steps/grid.py:{name}", "inputs": {"field": "series"}} for name in names])
    return root


def _add(root: Path, kind: str = "limiting-case", step: str = "scaled", given: dict | None = None, **said):
    criterion = {k: said.pop(k) for k in ("expect", "minimum", "maximum", "equals", "tolerance") if k in said}
    changes = {k: said.pop(k) for k in ("changes", "sweep") if k in said}
    return model_tests.add_test(
        kind, observe={}, root=root, rationale="The field depends only on the calendar day.", **criterion,
        step={"step": f"climate/{step}", "inputs": {"field": given or {"file": FIELD}},
              **({"column": "tas"} | said), **changes})[0]


def _run(root: Path, test) -> model_tests.Standing:
    found, _ = model_tests.run_tests([test.id], steps=True, root=root)
    return found[0]


def test_a_limiting_case_fails_the_grid_anomaly_by_day_of_year_and_passes_the_one_by_month_and_day(
        project: Path) -> None:
    said = {"statistic": "max-abs", "equals": 0, "tolerance": 1e-9}
    wrong = _run(project, _add(project, step="by_day_of_year", **said))
    assert wrong.state == "failed" and wrong.run.measured > 0.005, wrong.run.detail
    right = _run(project, _add(project, step="by_month_and_day", **said))
    assert right.state == "passed" and right.run.measured < 1e-12, right.run.detail


def test_a_value_is_read_at_the_one_cell_its_coordinates_name(project: Path) -> None:
    at = _run(project, _add(project, where={"time": "2001-03-01", "lat": "10"}, equals=13.01, tolerance=1e-9))
    assert (at.state, at.run.measured) == ("passed", 13.01), at.run.detail
    many = _run(project, _add(project, where={"lat": "10"}, equals=13.01))
    assert many.state == "inconclusive" and "2192 cells of the step's output match" in many.run.detail
    none = _run(project, _add(project, where={"time": "1999-03-01", "lat": "10"}, equals=13.01))
    assert none.state == "inconclusive" and "0 cells" in none.run.detail


def test_a_statistic_is_over_every_cell_the_coordinates_keep(project: Path) -> None:
    def read(statistic: str, **where: str) -> float:
        test = _add(project, "magnitude", statistic=statistic, where=where, minimum=-1e9)
        return _run(project, test).run.measured

    assert read("count") == 2192 * 2 and read("count", lat="-10") == 2192
    assert read("count", time="2004-02-29") == 2 and read("missing") == 0
    assert read("min") == 1.01 and read("max") == 22.31 and read("max", lat="-10") == 12.31
    assert read("mean", time="2000-01-01") == pytest.approx(6.01)
    assert read("distinct", lat="-10") == 366


def test_what_a_grid_does_not_have_is_said_in_a_grid_s_words(project: Path) -> None:
    def why(**said) -> str:
        found = _run(project, _add(project, "magnitude", minimum=0, **said))
        assert found.state == "inconclusive"
        return found.run.detail

    assert "is a grid with no variable 'pr' (it has: tas)" in why(column="pr", statistic="max")
    assert "has no coordinate 'lon' along one of its dimensions (it has: lat, time)" in why(
        where={"lon": "3"}, statistic="max")
    assert "the variable 'label' of the step's output isn't a number" in why(step="words", column="label",
                                                                              statistic="max")
    assert _run(project, _add(project, "magnitude", step="words", column="label", statistic="distinct",
                              minimum=2, maximum=2)).state == "passed"


def test_a_change_and_a_range_move_a_variable_of_the_grid_or_a_setting(project: Path) -> None:
    def state(kind: str, **said) -> str:
        found = _run(project, _add(project, kind, statistic="mean", **said))
        assert found.state != "inconclusive", found.run.detail
        return found.state

    assert state("direction", changes=[{"name": "field.tas", "by": "+1"}], expect="increases") == "passed"
    assert state("direction", changes=[{"name": "field.tas", "by": "+1"}], expect="decreases") == "failed"
    assert state("direction", changes=[{"name": "field.tas", "to": 0.0}], expect="decreases") == "passed"
    assert state("direction", changes=[{"name": "scale", "to": 2.0}], expect="increases") == "passed"
    assert state("monotonic", sweep={"name": "field.tas", "low": 1, "high": 3}, expect="increases") == "passed"
    held = _run(project, _add(project, "limiting-case", statistic="max",
                              changes=[{"name": "field.tas", "to": 4.5}], equals=4.5))
    assert (held.state, held.run.measured) == ("passed", 4.5), held.run.detail
    absent = _run(project, _add(project, "direction", statistic="mean",
                                changes=[{"name": "field.pr", "by": "+1"}], expect="increases"))
    assert absent.state == "inconclusive" and "has no variable 'pr'" in absent.run.detail
    text = _run(project, _add(project, "direction", step="words", statistic="mean",
                              changes=[{"name": "field.time", "by": "+1"}], expect="increases"))
    assert text.state == "inconclusive" and "has no variable 'time'" in text.run.detail


def test_a_step_handed_a_grid_may_return_a_table_or_one_variable(project: Path) -> None:
    table = _run(project, _add(project, step="as_table", where={"time": "2001-03-01", "lat": "10"}, equals=13.01,
                               tolerance=1e-9))
    assert table.state == "passed", table.run.detail
    array = _run(project, _add(project, step="as_array", where={"time": "2001-03-01", "lat": "10"}, equals=13.01,
                               tolerance=1e-9))
    assert array.state == "passed", array.run.detail


def test_a_step_given_a_grid_is_still_stopped_at_a_file_it_was_not_handed(project: Path) -> None:
    found = _run(project, _add(project, step="peeks", statistic="max", equals=22.31))
    assert found.state == "inconclusive" and "project.yaml" in found.run.detail


def test_a_netcdf_fixture_is_checked_when_the_test_is_written(project: Path) -> None:
    with pytest.raises(ValueError, match="a NetCDF, GeoJSON or GeoPackage file says its own types"):
        _add(project, given={"file": FIELD, "dates": ["time"]}, statistic="max", equals=1)
    with pytest.raises(ValueError, match="there is no file 'tests/fixtures/none.nc'"):
        _add(project, given={"file": "tests/fixtures/none.nc"}, statistic="max", equals=1)
    with pytest.raises(ValueError, match=r"CSV or Parquet file \(a table\), a NetCDF file \(a grid\) or a GeoJSON"):
        _add(project, given={"file": "data/steps/grid.py"}, statistic="max", equals=1)


def test_a_file_that_is_not_netcdf_whatever_its_name_leaves_the_test_inconclusive(project: Path) -> None:
    test = _add(project, statistic="max", equals=22.31)
    (project / FIELD).write_bytes(b"not a grid")
    found = _run(project, test)
    assert found.state == "inconclusive" and "it isn't a NetCDF file" in found.run.detail


def test_a_changed_netcdf_fixture_makes_the_run_one_of_other_data(project: Path) -> None:
    test = _add(project, statistic="max", equals=22.31)
    assert _run(project, test).state == "passed"
    assert model_tests.standings(root=project)[0].state == "passed"
    (_fixtures.field() + 1).to_netcdf(project / FIELD, engine="h5netcdf")
    assert model_tests.standings(root=project)[0].state == "not-run"
    assert _run(project, test).state == "failed"
