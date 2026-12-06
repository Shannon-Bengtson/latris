"""`latris challenge`: add, turn, close, list, show — flags and error paths."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import challenges as ch_ops
from latris.operations.init import init_project
from latris.operations.nodes import add_node

runner = CliRunner()


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "proj"
    init_project(root, statement="What drives demand?")
    add_node("Price", root=root)
    monkeypatch.chdir(root)
    return root


def _open(*extra: str) -> str:
    result = runner.invoke(app, ["challenge", "add", "Price is set, not driven.", "--target", "Price", *extra])
    assert result.exit_code == 0, result.output
    return ch_ops.list_challenges()[-1].id


def test_list_empty(project: Path) -> None:
    result = runner.invoke(app, ["challenge", "list"])
    assert result.exit_code == 0
    assert "no challenges recorded" in result.output


def test_open_unknown_target(project: Path) -> None:
    result = runner.invoke(app, ["challenge", "add", "x", "--target", "Nothing"])
    assert result.exit_code == 1
    assert "resolve error" in result.output


def test_lifecycle_and_show(project: Path) -> None:
    cid = _open("--attribute", "description")
    assert runner.invoke(app, ["challenge", "turn", cid, "First reply"]).exit_code == 0
    result = runner.invoke(app, ["challenge", "turn", cid, "Second reply"])
    assert "now 2 turn(s)" in result.output

    out = runner.invoke(app, ["challenge", "show", cid]).output
    assert "a challenge about Price (description)" in out
    assert "State         open" in out
    assert "1. Test Runner: First reply" in out and "2. Test Runner: Second reply" in out

    result = runner.invoke(app, ["challenge", "close", cid, "-o", "retained-unchanged", "-r", "evidence holds"])
    assert result.exit_code == 0, result.output
    assert "→ retained-unchanged" in result.output
    out = runner.invoke(app, ["challenge", "show", cid]).output
    assert "retained-unchanged by Test Runner" in out and "evidence holds" in out

    again = runner.invoke(app, ["challenge", "close", cid, "-o", "retained-unchanged", "-r", "again"])
    assert again.exit_code == 2
    assert "already closed" in again.output


def test_show_bare_challenge(project: Path) -> None:
    cid = _open()
    out = runner.invoke(app, ["challenge", "show", cid]).output
    assert "a challenge about Price" in out and "(description)" not in out
    assert "Turn" not in out


def test_closing_needs_an_outcome_and_a_reason(project: Path) -> None:
    cid = _open()
    assert runner.invoke(app, ["challenge", "close", cid, "-o", "retained-unchanged"]).exit_code == 2  # no reason
    result = runner.invoke(app, ["challenge", "close", cid, "-r", "it holds"])
    assert result.exit_code == 2 and "Say which" in result.output


@pytest.mark.parametrize("outcome", ["open", "maybe"])
def test_close_with_an_outcome_a_challenge_does_not_have(project: Path, outcome: str) -> None:
    cid = _open()
    result = runner.invoke(app, ["challenge", "close", cid, "-o", outcome, "-r", "x"])
    assert result.exit_code == 2
    assert f"'{outcome}' is not one of" in result.output and "retained-unchanged" in result.output


def test_close_by_an_agent_needs_the_person(project: Path, monkeypatch) -> None:
    cid = _open()
    monkeypatch.setenv("LATRIS_AGENT", "test-agent")
    result = runner.invoke(app, ["challenge", "close", cid, "-o", "retained-unchanged", "-r", "holds"])
    assert result.exit_code == 2
    assert "--confirmed-by-person" in result.output
    result = runner.invoke(
        app, ["challenge", "close", cid, "-o", "retained-unchanged", "-r", "holds", "--confirmed-by-person"]
    )
    assert result.exit_code == 0, result.output


def test_unknown_challenge(project: Path) -> None:
    for args in (["show", "challenge_nope"], ["turn", "challenge_nope", "x"]):
        result = runner.invoke(app, ["challenge", *args])
        assert result.exit_code != 0
        assert result.output.strip()


def test_list_text_and_json(project: Path) -> None:
    _open()
    runner.invoke(app, ["challenge", "add", "A long argument " * 6, "--target", "Price"])
    result = runner.invoke(app, ["challenge", "list"])
    assert result.exit_code == 0
    assert "Challenges (2)" in result.output and "Price: Price is set, not driven." in result.output

    result = runner.invoke(app, ["--json", "challenge", "list"])
    assert result.exit_code == 0
    assert len(json.loads(result.output)["result"]) == 2
