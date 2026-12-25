"""The tests each template ships with (``step_templates/_tests.yaml``) come with it into a project, as
tests of the step it was added for (docs/engineering/DATA.md → "Templates"; #367).

Every template has at least one, each passes on the template as shipped, and one fails once the project's
copy of the code is edited to do something else.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import model_tests, recipe_drafts, recipe_edit, recipes, step_tests
from latris.operations.datasets import add_dataset
from latris.repo import git
from latris.repo.layout import ProjectPaths

# A step test can't yet be handed a grid, so the grid templates ship no tests of their own until the
# founder decides the form (latris#507). This list only shrinks.
WAITING = {"anomaly": "latris#507", "climatology": "latris#507"}
TEMPLATES = [name for name in recipe_edit.template_names() if name not in WAITING]


@pytest.fixture
def project(empty_project_root: Path, tmp_path: Path) -> Path:
    root = empty_project_root
    csv = tmp_path / "series.csv"
    csv.write_text("g,t,x\na,1,1.0\na,2,3.0\nb,1,10.0\n", encoding="utf-8")
    add_dataset(csv, name="series", root=root)
    recipes.create_recipe("tidy", datasets={"series": "series"}, outputs=[], root=root, steps=[])
    return root


def _settings(template: str) -> dict:
    """Settings a step of the template can be added with: those of its first shipped test."""
    return dict(step_tests.template_tests(template)[0]["params"])


def test_every_template_ships_at_least_one_test_and_no_test_is_of_a_template_that_is_gone() -> None:
    assert [name for name in TEMPLATES if not step_tests.template_tests(name)] == []
    assert sorted(step_tests._shipped()) == TEMPLATES
    assert set(WAITING) <= set(recipe_edit.template_names())  # a template no longer shipped leaves the list
    for name in TEMPLATES:
        for test in step_tests.template_tests(name):
            assert test["kind"] in step_tests.KINDS, (name, test["statement"])
            assert test["statement"].startswith(f"{name}: ") and test["rationale"].strip(), (name, test)


def test_every_shipped_test_passes_on_its_template_as_shipped(project: Path) -> None:
    """All of them in one project, a step per template: each is written as a step test of that step and
    run on the project's copy of the template's file."""
    for name in TEMPLATES:
        recipe_edit.add_step("tidy", f"a_{name}", template=name, inputs={"table": "series"},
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
