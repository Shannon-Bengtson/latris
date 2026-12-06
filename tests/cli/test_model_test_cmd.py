"""`latris test`: record what the model must do, run it, keep the record."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.testing import build_example

runner = CliRunner(env={"COLUMNS": "400"})  # wide, so a table cell isn't wrapped mid-phrase


@pytest.fixture(autouse=True)
def _wide_consoles(monkeypatch: pytest.MonkeyPatch) -> None:
    """A console fixes its width when it is made if ``COLUMNS`` is set then, and the CLI's are made at import,
    which may be inside another test's narrower run. Clear that, so each reads the runner's width."""
    import sys

    from rich.console import Console
    for name, module in list(sys.modules.items()):
        if name.startswith("latris.cli") and isinstance(getattr(module, "console", None), Console):
            monkeypatch.setattr(module.console, "_width", None)


@pytest.fixture(autouse=True)
def only_the_tests_written_here(monkeypatch) -> None:
    """These are about the tests a person or an agent writes. The checks Latris adds itself when tests run
    (units, conservation, step size) have their own file: tests/operations/test_verification_tests.py."""
    from latris.operations import model_tests as register

    monkeypatch.setattr(register, "_add_automatic", lambda paths, tests: [])


def _json(*args: str) -> dict:
    result = runner.invoke(app, ["--json", *args])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.fixture
def channel(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = build_example("equation_model", tmp_path / "channel")
    monkeypatch.chdir(root)
    monkeypatch.setenv("LATRIS_AGENT", "none")  # a person at their own terminal
    return root


def test_no_tests_is_said_not_hidden(channel: Path) -> None:
    out = runner.invoke(app, ["test", "list"]).output
    assert "No tests recorded." in out and "latris test add" in out
    assert "Nothing to run." in runner.invoke(app, ["test", "run"]).output
    assert {k["kind"] for k in _json("test", "kinds")["result"]} >= {"direction", "magnitude"}


def test_add_run_show_waive_retire(channel: Path) -> None:
    added = _json("test", "add", "direction", "--observe", "Discharge", "--change", "Flow depth=+20%",
                  "--expect", "increases", "--rationale", "A deeper channel carries more water.")
    deeper = added["result"]
    assert added["commit_sha"] and deeper["state"] == "not-run" and deeper["step"] == "test.behaviour"
    assert deeper["setup_words"] == "Flow depth +20%" and deeper["criterion_words"] == "Discharge increases"
    low = _json("test", "add", "magnitude", "Discharge is far above what this channel can carry", "--observe",
                "Discharge", "--min", "100000", "--rationale", "Deliberately out of reach.")["result"]

    ran = runner.invoke(app, ["test", "run"])
    assert ran.exit_code == 0  # a failing test refuses nothing
    assert "passed" in ran.output and "failed" in ran.output and "2 tests: 1 passed, 1 failed." in ran.output
    listed = _json("test", "list")["result"]["tests"]
    assert [(t["id"], t["state"]) for t in listed] == [(deeper["id"], "passed"), (low["id"], "failed")]

    shown = runner.invoke(app, ["test", "show", low["id"]]).output
    assert "Runs" in shown and "Questions" in shown and "raised by Latris" in shown

    waived = _json("test", "waive", low["id"], "--rationale", "It was never meant to hold.")
    assert waived["result"]["attribute"] == "failure"
    assert _json("test", "show", low["id"])["result"]["state"] == "waived"

    refused = runner.invoke(app, ["test", "remove", low["id"]])
    assert refused.exit_code != 0 and "retire it" in refused.output
    assert _json("test", "retire", low["id"], "--rationale", "Not a real expectation.")["result"]["retired"]
    assert [t["id"] for t in _json("test", "list")["result"]["tests"]] == [deeper["id"]]
    assert len(_json("test", "list", "--retired")["result"]["tests"]) == 2


def test_an_agent_proposes_a_test_and_needs_the_person_to_confirm_it(channel: Path, monkeypatch) -> None:
    monkeypatch.setenv("LATRIS_AGENT", "test-agent")
    proposed = _json("test", "add", "magnitude", "--observe", "Discharge", "--min", "0", "--rationale",
                     "A discharge can't be negative.")["result"]
    assert (proposed["origin"], proposed["checked"], proposed["confirmed"]) == ("ai-proposed", None, "never")
    assert "AI-proposed, not confirmed" in runner.invoke(app, ["test", "list"]).output
    refused = runner.invoke(app, ["test", "confirm", proposed["id"]])
    assert refused.exit_code != 0 and "--confirmed-by-person" in refused.output
    confirmed = _json("test", "confirm", proposed["id"], "--confirmed-by-person")["result"]
    assert confirmed["checked"]["author"]["name"] == "Test Runner"


def test_a_network_test_observes_a_state_and_reads_a_probability(tmp_path: Path, git_identity, monkeypatch) -> None:
    monkeypatch.chdir(build_example("system", tmp_path / "city"))
    monkeypatch.setenv("LATRIS_AGENT", "none")
    made = _json("test", "add", "direction", "-m", "bn", "--observe", "Respiratory Health", "--state", "poor",
                 "--set", "Air Quality Index=poor", "--expect", "increases",
                 "--rationale", "Worse air means worse lungs.")["result"]
    assert made["criterion_words"] == "P(Respiratory Health = poor) increases"
    assert made["setup_words"] == "Air Quality Index = poor"
    done = _json("test", "add", "direction", "-m", "bn", "--observe", "Respiratory Health", "--state", "poor",
                 "--do", "Air Quality Index=good", "--expect", "decreases",
                 "--rationale", "Cleaning the air helps, however it is done.")["result"]
    assert done["setup_words"] == "Air Quality Index made good"
    ran = _json("test", "run")["result"]["ran"]
    assert [t["state"] for t in ran] == ["passed", "passed"]
    no_state = runner.invoke(app, ["test", "add", "magnitude", "-m", "bn", "--observe", "Respiratory Health",
                                   "--max", "1", "--rationale", "x"])
    assert no_state.exit_code != 0 and "say which state's probability" in no_state.output


def test_the_other_kinds_and_edit_from_the_command_line(channel: Path) -> None:
    def run(*args: str) -> dict:
        return _json("test", *args)["result"]

    rises = run("add", "monotonic", "--observe", "Discharge", "--across", "Flow depth=0.5..3", "--points", "5",
                "--expect", "increases", "--rationale", "More depth, more flow.")
    assert rises["setup"]["sweep"]["points"] == 5 and rises["criterion_words"] == "Discharge only rises"
    run("add", "response-size", "--observe", "Discharge", "--change", "Flow depth=+100%", "--min", "2",
        "--rationale", "Faster than depth.")
    known = run("add", "limiting-case", "--observe", "Velocity", "--set", "Roughness=0.03", "--equals", "2",
                "--tolerance", "5%", "--rationale", "A hand calculation.")
    assert known["criterion_words"] == "Velocity is 2 (within 5%)"
    assert [t["state"] for t in run("run")["ran"]] == ["passed", "passed", "failed"]

    edited = run("edit", known["id"], "--equals", "1", "--clear", "tolerance", "--rationale", "Checked again.")
    assert (edited["criterion"]["equals"], edited["criterion"]["tolerance"]) == (1, None)
    assert edited["state"] == "not-run" and edited["edited_after_run"] and edited["rationale"] == "Checked again."

    for args, message in (
        (["add", "monotonic", "--observe", "Discharge", "--across", "Flow depth=3", "--expect", "increases",
          "--rationale", "x"], "factor=low..high"),
        (["add", "ordering", "--observe", "Discharge", "--above", "Velocity", "--below", "Velocity",
          "--rationale", "x"], "not both"),
        (["add", "ordering", "--observe", "Discharge", "--above", "Velocity", "--rationale", "x"],
         "different units"),
        (["edit", known["id"], "--clear", "equals"], "is not one of"),
    ):
        result = runner.invoke(app, ["test", *args])
        assert result.exit_code != 0 and message in " ".join(result.output.split()), result.output
