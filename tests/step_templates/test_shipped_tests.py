"""The tests each template ships with (``step_templates/_tests.yaml``) come with it into a project, as
tests of the step it was added for (docs/engineering/DATA.md → "Templates"; #367).

Every template has at least one, each passes on the template as shipped, and one fails once the project's
copy of the code is edited to do something else.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

import pytest

from latris.operations import _grids, model_tests, recipe_drafts, recipe_edit, recipes, step_tests
from latris.operations.datasets import add_dataset
from latris.repo import git
from latris.repo.layout import ProjectPaths
from tests.step_templates import _fixtures

TEMPLATES = recipe_edit.template_names()


@pytest.fixture
def project(empty_project_root: Path, tmp_path: Path) -> Path:
    root = empty_project_root
    csv = tmp_path / "series.csv"
    csv.write_text("g,t,x\na,1,1.0\na,2,3.0\nb,1,10.0\n", encoding="utf-8")
    add_dataset(csv, name="series", root=root)
    recipes.create_recipe("tidy", datasets={"series": "series"}, outputs=[], root=root, steps=[])
    return root


def _wired(template: str) -> dict[str, str]:
    """Something for each data input of a step of the template to be wired to: a shipped test hands the
    step its own inputs, so what the recipe gives it is never read."""
    return {argument: "series" for argument in recipe_edit.get_template(template).inputs}


def _settings(template: str) -> dict:
    """Settings a step of the template can be added with: those of its first shipped test."""
    return dict(step_tests.template_tests(template)[0]["params"])


def test_every_template_ships_at_least_one_test_and_no_test_is_of_a_template_that_is_gone() -> None:
    assert [name for name in TEMPLATES if not step_tests.template_tests(name)] == []
    assert sorted(step_tests._shipped()) == TEMPLATES
    for name in TEMPLATES:
        for test in step_tests.template_tests(name):
            assert test["kind"] in step_tests.KINDS, (name, test["statement"])
            assert test["statement"].startswith(f"{name}: ") and test["rationale"].strip(), (name, test)


def test_every_shipped_test_passes_on_its_template_as_shipped(project: Path) -> None:
    """All of them in one project, a step per template: each is written as a step test of that step and
    run on the project's copy of the template's file."""
    for name in TEMPLATES:
        recipe_edit.add_step("tidy", f"a_{name}", template=name, inputs=_wired(name),
                             params=_settings(name), root=project)
    shipped = sum(len(step_tests.template_tests(name)) for name in TEMPLATES)
    found, _ = model_tests.run_tests(steps=True, root=project)
    assert len(found) == shipped
    assert [(s.test.statement, s.run.detail) for s in found if s.state != "passed"] == []


def test_a_template_s_tests_come_with_it_in_the_commit_that_adds_the_step(project: Path) -> None:
    step, sha = recipe_edit.add_step("tidy", "before", template="lag", inputs={"table": "series"},
                                     params={"column": "x", "order": "t", "by": ["g"]}, root=project)
    tests = model_tests.load(ProjectPaths(project)).tests
    assert [t.statement for t in tests] == [t["statement"] for t in step_tests.template_tests("lag")]
    for test in tests:
        assert (test.origin, test.model_type, test.checked) == ("imported", "", None)
        assert (test.subject.step_id, test.subject.template) == (step.id, "lag")
        # Its own settings, not the project's: the test holds the template's code, however the step uses it.
        assert test.subject.params == {"column": "x", "order": "t", "by": ["g"], "into": "before"}
    together = ["data/recipes/tidy.yaml", "data/steps/lag.py", "tests/tests.yaml"]
    assert sorted(git.changed_paths(project, f"{sha}~1", sha, together)) == together
    assert [s.state for s in model_tests.standings(root=project)] == ["not-run", "not-run"]  # adding runs nothing
    coverage = step_tests.coverage(ProjectPaths(project), tests)
    assert (coverage.steps, coverage.tested) == (1, 1)


def test_a_shipped_test_fails_once_the_project_s_copy_does_something_else(project: Path) -> None:
    recipe_edit.add_step("tidy", "bounded", template="clip", inputs={"table": "series"},
                         params={"column": "x", "lower": 0}, root=project)
    assert {s.state for s in model_tests.run_tests(steps=True, root=project)[0]} == {"passed"}
    file = ProjectPaths(project).data_steps_dir / "clip.py"
    text = file.read_text(encoding="utf-8")
    assert "lower=lower" in text
    file.write_text(text.replace("lower=lower", "lower=None"), encoding="utf-8")
    assert {s.state for s in model_tests.standings(root=project)} == {"not-run"}  # the step changed
    states = {s.test.statement: s.state for s in model_tests.run_tests(steps=True, root=project)[0]}
    assert states == {"clip: no value is left below the lower bound": "failed",
                      "clip: no value is left above the upper bound": "passed"}


def test_a_step_refused_leaves_no_test_behind(project: Path) -> None:
    with pytest.raises(ValueError):
        recipe_edit.add_step("tidy", "before", template="lag", inputs={"nothing": "series"}, root=project)
    paths = ProjectPaths(project)
    assert not paths.tests_yaml.exists() and model_tests.load(paths).tests == []
    assert not git.is_dirty(project)


def test_a_draft_kept_from_a_template_comes_with_its_tests(project: Path) -> None:
    tried = recipe_drafts.try_step("tidy", "bounded", template="clip", inputs={"table": "series"},
                                   params={"column": "x", "lower": 0}, root=project)
    assert model_tests.load(ProjectPaths(project)).tests == []  # a draft is not in the recipe yet
    _, step, _ = recipe_drafts.keep_step(tried.draft.id, root=project)
    tests = model_tests.load(ProjectPaths(project)).tests
    assert [(t.subject.step_id, t.subject.template) for t in tests] == [(step.id, "clip")] * 2
    assert not git.is_dirty(project)


# ── the grid templates' tests, and the fixture files they name (latris#507) ──────────────────────────

GRID_TEMPLATES = ("anomaly", "area_weighted_mean", "climatology")


def _fixture_names() -> dict[str, set[str]]:
    """Each template's fixture files, as its shipped tests name them."""
    return {name: set(step_tests.template_fixtures(name)) for name in TEMPLATES
            if step_tests.template_fixtures(name)}


def test_every_fixture_a_shipped_test_names_ships_and_is_named_for_its_template() -> None:
    named = _fixture_names()
    assert set(named) == set(GRID_TEMPLATES)  # every grid template's tests hand it a grid
    for template, files in named.items():
        for rel in files:
            folder, _, name = rel.rpartition("/")
            assert folder == "tests/fixtures" and name.startswith(f"{template}_") and name.endswith(
                (".nc", ".geojson")), rel
    shipped = resources.files("latris.step_templates").joinpath("_fixtures")
    assert sorted(f.name for f in shipped.iterdir()) == sorted(
        rel.rpartition("/")[2] for files in named.values() for rel in files) == sorted(
        [*_fixtures.FIXTURES, *_fixtures.SHAPES])


@pytest.mark.parametrize("name", sorted(_fixtures.FIXTURES))
def test_a_shipped_fixture_holds_what_its_function_makes(name: str) -> None:
    """The file is binary, so what it holds is held to the function that says so, as Latris reads it."""
    shipped = _grids.open_grid(_fixtures.SHIPPED / name, "netcdf")
    try:
        made = _fixtures.FIXTURES[name]()
        assert shipped.load().equals(made), name
        assert {str(v): shipped[v].attrs for v in shipped.variables} == {str(v): made[v].attrs
                                                                         for v in made.variables}
    finally:
        shipped.close()
    assert (_fixtures.SHIPPED / name).stat().st_size < 40_000  # it is committed with every project that uses it


@pytest.mark.parametrize("name", sorted(_fixtures.SHAPES))
def test_a_shipped_shapes_fixture_holds_what_its_function_makes(name: str) -> None:
    """Read as a dataset of shapes is (``_shapes.read``), it holds the regions its function makes, in their
    coordinate system."""
    from latris.operations import _shapes

    shipped, _ = _shapes.read_file(_fixtures.SHIPPED / name, "geojson")
    made = _fixtures.SHAPES[name]()
    assert list(shipped.columns) == list(made.columns)
    assert list(shipped["name"]) == list(made["name"])
    assert all(a.equals(b) for a, b in zip(shipped.geometry, made.geometry, strict=True))
    assert shipped.crs.equals(made.crs, ignore_axis_order=True)
    assert (_fixtures.SHIPPED / name).stat().st_size < 4_000


def test_a_grid_template_s_fixtures_come_with_it_in_the_commit_that_adds_the_step(project: Path) -> None:
    step, sha = recipe_edit.add_step("tidy", "departure", template="anomaly", inputs=_wired("anomaly"),
                                     root=project)
    together = ["data/recipes/tidy.yaml", "data/steps/anomaly.py", "tests/fixtures/anomaly_climatology.nc",
                "tests/fixtures/anomaly_field.nc", "tests/tests.yaml"]
    assert sorted(git.changed_paths(project, f"{sha}~1", sha, together)) == together
    assert not git.is_dirty(project)
    for rel, data in step_tests.template_fixtures("anomaly").items():
        assert (project / rel).read_bytes() == data
    tests = model_tests.load(ProjectPaths(project)).tests
    assert [t.statement for t in tests] == [t["statement"] for t in step_tests.template_tests("anomaly")]
    assert {given.file for t in tests for given in t.subject.inputs.values()} == set(
        step_tests.template_fixtures("anomaly"))
    assert {s.state for s in model_tests.run_tests(steps=True, root=project)[0]} == {"passed"}
    # A second step from the template names the same files: nothing is copied or committed twice.
    _, again = recipe_edit.add_step("tidy", "once_more", template="anomaly", inputs=_wired("anomaly"),
                                    root=project)
    assert sorted(git.changed_paths(project, f"{again}~1", again, together)) == [
        "data/recipes/tidy.yaml", "tests/tests.yaml"]


def test_a_fixture_file_the_project_already_holds_is_left_as_it_is(project: Path) -> None:
    mine = project / "tests" / "fixtures" / "climatology_field.nc"
    mine.parent.mkdir(parents=True)
    (_fixtures.field() + 1).to_netcdf(mine, engine="h5netcdf")
    kept = mine.read_bytes()
    recipe_edit.add_step("tidy", "normal", template="climatology", inputs=_wired("climatology"),
                         params=_settings("climatology"), root=project)
    assert mine.read_bytes() == kept
    states = {s.test.statement: s.state for s in model_tests.run_tests(steps=True, root=project)[0]}
    assert states["climatology: a temperature that depends only on the calendar day is its own climatology"] \
        == "failed"  # the test reads the project's file, which is a degree warmer


def test_a_grid_step_refused_leaves_no_fixture_and_no_test_behind(project: Path) -> None:
    with pytest.raises(ValueError):
        recipe_edit.add_step("tidy", "departure", template="anomaly", inputs={"nothing": "series"}, root=project)
    paths = ProjectPaths(project)
    assert not (project / "tests" / "fixtures").exists() or not list((project / "tests" / "fixtures").iterdir())
    assert not paths.tests_yaml.exists() and not git.is_dirty(project)


def test_the_anomaly_s_shipped_limiting_case_fails_a_copy_that_matches_by_day_of_the_year(project: Path) -> None:
    """DATA.md → "A recorded step that was wrong", as the test a project holds: the project's copy edited to
    match days by day of the year is wrong from March on, and the test that came with the template says so."""
    recipe_edit.add_step("tidy", "departure", template="anomaly", inputs=_wired("anomaly"), root=project)
    file = ProjectPaths(project).data_steps_dir / "anomaly.py"
    text = file.read_text(encoding="utf-8")
    by_month_and_day = "key = times.dt.month * 100 + times.dt.day\n    leap = key == 229"
    assert by_month_and_day in text
    # Day of the year, numbered as the climatology's days are: day 60 is 29 February whatever the year.
    file.write_text(text.replace(by_month_and_day, (
        "leap = (times.dt.month * 100 + times.dt.day) == 229\n"
        "    days = sorted(have)\n"
        "    key = times.dt.dayofyear.copy(data=[days[d - 1] for d in times.dt.dayofyear.values])")),
        encoding="utf-8")
    found = {s.test.statement: s for s in model_tests.run_tests(steps=True, root=project)[0]}
    zero = found["anomaly: a temperature that depends only on the calendar day has no anomaly"]
    assert zero.state == "failed" and zero.run.measured > 0.005, zero.run.detail


def test_a_draft_kept_from_a_grid_template_comes_with_its_tests_and_fixtures(project: Path) -> None:
    paths = ProjectPaths(project)
    grid = paths.root / "field.nc"
    _fixtures.field().to_netcdf(grid, engine="h5netcdf")
    add_dataset(grid, name="field", root=project)
    grid.unlink()
    recipes.create_recipe("climate", datasets={"field": "field"}, outputs=[], root=project, steps=[])
    tried = recipe_drafts.try_step("climate", "normal", template="climatology", inputs={"field": "field"},
                                   params=_settings("climatology"), root=project)
    assert model_tests.load(paths).tests == [] and not (project / "tests" / "fixtures").exists()
    _, step, sha = recipe_drafts.keep_step(tried.draft.id, root=project)
    assert [t.subject.step_id for t in model_tests.load(paths).tests] == [step.id] * 4
    assert "tests/fixtures/climatology_field.nc" in git.changed_paths(
        project, f"{sha}~1", sha, ["tests/fixtures/climatology_field.nc"])
    assert not git.is_dirty(project)
