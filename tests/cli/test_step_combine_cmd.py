"""`latris data step combine` and `data step propose --combine` at the command line: what they print and
their exit codes (#382)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import recipe_drafts, recipes
from tests.operations.test_step_combine import build

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

runner = CliRunner(env={"COLUMNS": "400"})  # wide, so a line isn't wrapped mid-phrase


@pytest.fixture(autouse=True)
def _wide_consoles(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from rich.console import Console
    for name, module in list(sys.modules.items()):
        if name.startswith("latris.cli") and isinstance(getattr(module, "console", None), Console):
            monkeypatch.setattr(module.console, "_width", None)


@pytest.fixture
def root(tmp_path: Path, git_identity, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = build(tmp_path)
    monkeypatch.chdir(root)
    monkeypatch.setenv("LATRIS_AGENT", "none")  # a person at their own terminal
    return root


def test_identical_set_cells_combine_exits_zero_and_says_how_to_keep_it(root: Path) -> None:
    result = runner.invoke(app, ["data", "step", "combine", "roster", "fix1", "fix2", "fix3"])
    assert result.exit_code == 0, result.output
    assert "one step in place of fix1, fix2, fix3 in roster" in result.output
    assert "identical: its output's fingerprint is fix3's" in result.output
    assert "latris data step keep draft_" in result.output
    as_json = json.loads(runner.invoke(app, ["--json", "data", "step", "combine", "roster", "fix1", "fix2"]).output)
    draft = as_json["result"]["draft"]
    assert draft["combines"] == ["fix1", "fix2"] and draft["identical"] is True and draft["difference"] is None


def test_an_output_that_is_not_identical_exits_one_naming_the_difference(root: Path) -> None:
    result = runner.invoke(app, ["data", "step", "combine", "roster", "fix1", "fix2", "fix3",
                                 "--run", "steps/mine.py:all_at_once", "--set", "third=51"])
    assert result.exit_code == 1, result.output
    assert "not identical to fix3's output: column 'hours', id=3: 51 here, 50 in 'fix3''s output" in result.output
    assert "It can't be kept as it is" in result.output
    draft = recipe_drafts.list_drafts(root=root)[-1]
    kept = runner.invoke(app, ["data", "step", "keep", draft.id])
    assert kept.exit_code != 0 and "can't replace them" in kept.output


def test_a_combined_step_that_fails_exits_one_saying_so(root: Path) -> None:
    result = runner.invoke(app, ["data", "step", "combine", "roster", "fix1", "fix2", "--run", "steps/mine.py:boom"])
    assert result.exit_code == 1, result.output
    assert "failed: RuntimeError: no" in result.output


def test_steps_that_are_not_consecutive_are_refused_with_the_reason(root: Path) -> None:
    result = runner.invoke(app, ["data", "step", "combine", "roster", "fix1", "fix3"])
    assert result.exit_code == 2, result.output
    assert "aren't consecutive" in result.output
    assert recipe_drafts.list_drafts(root=root) == []


def test_combine_takes_input_key_and_rationale(root: Path) -> None:
    result = runner.invoke(app, ["--json", "data", "step", "combine", "roster", "fix1", "fix2", "fix3",
                                 "--run", "steps/mine.py:all_at_once", "--set", "third=50", "--input",
                                 "table=people", "--key", "id", "--rationale", "All three at once."])
    assert result.exit_code == 0, result.output
    draft = recipe_drafts.list_drafts(root=root)[-1]
    assert draft.step.key == ["id"] and draft.step.rationale == "All three at once."
    assert draft.step.inputs == {"table": "people"} and draft.step.params == {"third": 50}


def test_propose_with_combine_says_to_try_it_with_combine(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from latris.ai.adapters import MockAdapter
    from latris.ai.adapters.base import ChatResult
    from latris.ai.proposals import ProposedStep

    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    MockAdapter.shared().register_default(response_cls=ProposedStep, result=ChatResult(
        parsed=ProposedStep(template="set_cells", settings=["key=id", "edits=[{key: 2, column: team, value: blue, "
                                                            "rationale: x}]"], inputs=["table=people"], key=["id"],
                            rationale="One set_cells."),
        raw="(mock)", model_id="mock-model"))
    try:
        result = runner.invoke(app, ["data", "step", "propose", "roster", "fix2", "--combine", "fix1",
                                     "--combine", "fix2"])
        no_words = runner.invoke(app, ["data", "step", "propose", "roster", "other"])
    finally:
        MockAdapter.reset_shared()
    assert result.exit_code == 0, result.output
    assert "latris data step combine roster fix1 fix2 --run steps/set_cells.py:set_cells" in result.output
    assert no_words.exit_code == 2 and "say what the step should do" in no_words.output
    assert [s.name for s in recipes.get_recipe("roster", root).steps] == ["fix1", "fix2", "fix3", "sorted"]
