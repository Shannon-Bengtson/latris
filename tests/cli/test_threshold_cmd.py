"""`latris threshold`: record the number a decision turns on, and read it back."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.operations.references import add_reference

runner = CliRunner(env={"COLUMNS": "400"})  # wide, so a line isn't wrapped mid-phrase


@pytest.fixture(autouse=True)
def _wide_consoles(monkeypatch: pytest.MonkeyPatch) -> None:
    """A console fixes its width when it is made if ``COLUMNS`` is set then, and the CLI's are made at import,
    which may be inside another test's narrower run. Clear that, so each reads the runner's width."""
    import sys

    from rich.console import Console
    for name, module in list(sys.modules.items()):
        if name.startswith("latris.cli") and isinstance(getattr(module, "console", None), Console):
            monkeypatch.setattr(module.console, "_width", None)


@pytest.fixture
def fishery(tmp_path: Path, git_identity, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "fishery"
    init_project(root, statement="How much can be caught?")
    add_node("Fish stock", root=root)
    add_reference("council2020", "Fishery management plan", authors=["Council, T"], year=2020, root=root)
    monkeypatch.chdir(root)
    monkeypatch.setenv("LATRIS_AGENT", "none")  # a person at their own terminal
    return root


def _json(*args: str) -> dict:
    result = runner.invoke(app, ["--json", *args])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_none_is_said_with_how_to_add_one(fishery: Path) -> None:
    out = runner.invoke(app, ["threshold", "list"]).output
    assert "no decision thresholds" in out and "latris threshold add" in out
    assert _json("threshold", "list") == {"result": []}


def test_add_cite_show_and_remove_with_the_existing_commands(fishery: Path) -> None:
    out = runner.invoke(app, ["threshold", "add", "Fish stock", "above", "30", "--units", "kt", "--time", "10",
                              "--description", "The council's minimum stock."]).output
    assert "added decision threshold Fish stock above 30 kt at time 10" in out
    assert "latris evidence add <id> value <key>" in out  # how to say where the number comes from
    [row] = _json("threshold", "list")["result"]
    tid = row["id"]
    assert tid.startswith("threshold_") and row["supported"] is False and row["origin"] == "human-direct"
    assert "no source or reasoning recorded" in runner.invoke(app, ["threshold", "list"]).output

    # The same commands as for a factor's value, naming the threshold by its ID.
    for args in (["evidence", "add", tid, "value", "council2020"],
                 ["assumption", "add", "The 2020 plan still applies.", "--target", tid],
                 ["question", "add", "Is 30 kt still the council's figure?", "--target", tid],
                 ["decision", "add", "Use the council's minimum.", "--rationale", "They act on it.", "--target", tid],
                 ["challenge", "add", "The advice says 45 kt.", "--target", tid],
                 ["mature", "review", tid]):
        done = runner.invoke(app, args)
        assert done.exit_code == 0, done.output
    read = runner.invoke(app, ["provenance", tid]).output
    for words in ("Council 2020", "The 2020 plan still applies.", "Is 30 kt still the council's figure?",
                  "Use the council's minimum.", "The advice says 45 kt."):
        assert words in read, read

    shown = _json("threshold", "show", tid[:18])["result"]
    assert (shown["evidence"], shown["assumptions"], shown["decisions"], shown["rung"]) == (1, 1, 1, "checked")
    text = runner.invoke(app, ["threshold", "show", tid]).output
    assert "The council's minimum stock." in text and "1 source, 1 assumption, 1 decision" in text

    removed = _json("threshold", "remove", tid)
    assert removed["result"]["id"] == tid and removed["commit_sha"]
    assert _json("threshold", "list") == {"result": []}


def test_what_add_refuses(fishery: Path) -> None:
    unknown = runner.invoke(app, ["threshold", "add", "Cod stock", "above", "30"])
    assert unknown.exit_code != 0 and "'Cod stock' isn't one" in unknown.output
    sideways = runner.invoke(app, ["threshold", "add", "Fish stock", "beside", "30"])
    assert sideways.exit_code != 0
    negative = runner.invoke(app, ["threshold", "add", "Fish stock", "above", "--", "-5"])
    assert negative.exit_code == 0 and "Fish stock above -5" in negative.output
    missing = runner.invoke(app, ["threshold", "show", "threshold_0000"])
    assert missing.exit_code != 0 and "no decision threshold" in missing.output
