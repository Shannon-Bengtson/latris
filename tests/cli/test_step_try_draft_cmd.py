"""`latris data step try <draft>` at the command line: a draft the AI wrote is tried in place and kept as the
AI's (#456)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.ai.adapters import MockAdapter
from latris.ai.adapters.base import ChatResult
from latris.ai.proposals import ProposedStep
from latris.cli.app import app
from latris.operations import recipe_drafts, recipes

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

runner = CliRunner(env={"COLUMNS": "400"})  # wide, so a line isn't wrapped mid-phrase

CODE = '''def busy(table, *, above=40):
    """The rows whose hours are above a number of hours (40 unless set)."""
    return table[table["hours"] > above]
'''


@pytest.fixture(autouse=True)
def _wide_consoles(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from rich.console import Console
    for name, module in list(sys.modules.items()):
        if name.startswith("latris.cli") and isinstance(getattr(module, "console", None), Console):
            monkeypatch.setattr(module.console, "_width", None)


@pytest.fixture
def root(tmp_path: Path, git_identity, monkeypatch: pytest.MonkeyPatch) -> Path:
    from latris.operations import datasets, recipe_edit
    from latris.operations.init import init_project

    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    root = tmp_path / "proj"
    init_project(root, statement="Who works longest?")
    csv = tmp_path / "roster.csv"
    csv.write_text("id,team,hours\n1,red,40\n2,red,55\n3,blue,60\n", encoding="utf-8")
    datasets.add_dataset(csv, name="roster", root=root)
    recipe_edit.new_recipe("weekly", root=root)
    recipe_edit.add_dataset("weekly", "roster", root=root)
    MockAdapter.shared().register_default(
        response_cls=ProposedStep,
        result=ChatResult(parsed=ProposedStep(function="busy", code=CODE, inputs=["table=roster"],
                                              settings=["above=45"]), raw="(mock)", model_id="mock-model"))
    monkeypatch.chdir(root)
    monkeypatch.setenv("LATRIS_AGENT", "none")  # a person at their own terminal
    yield root
    MockAdapter.reset_shared()


def test_propose_names_the_try_then_try_and_keep_leave_one_ai_proposed_step(root: Path) -> None:
    proposed = runner.invoke(app, ["data", "step", "propose", "weekly", "busy", "--description", "Long hours."])
    assert proposed.exit_code == 0, proposed.output
    draft = recipe_drafts.list_drafts(root=root)[0]
    assert f"latris data step try {draft.id}" in proposed.output
    refused = runner.invoke(app, ["data", "step", "keep", draft.id])
    assert refused.exit_code != 0 and f"latris data step try {draft.id}" in refused.output
    tried = runner.invoke(app, ["--json", "data", "step", "try", draft.id])
    assert tried.exit_code == 0, tried.output
    shown = json.loads(tried.output)["result"]["draft"]
    assert shown["id"] == draft.id and shown["tried"] and shown["succeeded"] and shown["origin"] == "ai-proposed"
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [draft.id]
    kept = runner.invoke(app, ["data", "step", "keep", draft.id])
    assert kept.exit_code == 0, kept.output
    step = recipes.get_recipe("weekly", root).steps[0]
    assert step.origin == "ai-proposed" and step.source_id == draft.step.source_id is not None


def test_options_that_would_change_a_draft_are_refused_with_its_id(root: Path) -> None:
    runner.invoke(app, ["data", "step", "propose", "weekly", "busy", "--description", "Long hours."])
    draft = recipe_drafts.list_drafts(root=root)[0]
    result = runner.invoke(app, ["data", "step", "try", draft.id, "--set", "above=50", "--rationale", "x"])
    assert result.exit_code != 0
    assert "--set, --rationale can't be given with its ID" in result.output
    assert recipe_drafts.list_drafts(root=root)[0].run is None  # nothing ran
    plain = runner.invoke(app, ["data", "step", "try", "weekly"])
    assert plain.exit_code != 0 and "isn't a draft's ID" in plain.output
