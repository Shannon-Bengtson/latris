"""``latris session …`` and ``latris contribution …``: a session with people, recorded end to end.

Each rule the record holds an answer to is tried here through the command line, which is one parse and one
call into ``operations/sessions/`` (docs/engineering/SESSIONS.md)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.repo import git
from latris.repo.layout import ProjectPaths

runner = CliRunner()


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "proj"
    init_project(root, statement="Why are volunteers leaving?")
    a, _ = add_node("Workload", root=root)
    b, _ = add_node("Burnout", root=root)
    add_edge(a.id, b.id, root=root)
    monkeypatch.chdir(root)
    return root


def _json(*args: str) -> dict:
    result = runner.invoke(app, ["--json", *args])
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def _refused(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == 2, result.output
    return " ".join(result.output.split())


def _workshop(*more: str) -> dict:
    return _json("session", "start", "Workshop", "-p", "Ana Ruiz; Coast Council; hydrologist", "-p", "Ben Ode",
                 "-p", "Cy Lam", "--date", "2026-01-05", *more)["result"]


def _rating() -> None:
    _json("session", "activity", "Workshop", "How sure?", "--ask", "Workload -> Burnout / confidence",
          "--form", "rating", "--scale", "1=not at all,5=certain", "--reasons", "required")


def test_a_session_end_to_end(project: Path) -> None:
    session = _workshop("--consent", "Notes are kept.", "--withdraw-until", "2026-02-01")
    assert session["phase"] == "open" and session["protocol"] == "custom" and session["people"] == "named"
    assert [p["name"] for p in session["participants"]] == ["Ana Ruiz", "Ben Ode", "Cy Lam"]
    assert session["participants"][0]["affiliation"] == "Coast Council"
    assert session["facilitator"]["name"] == "Test Runner"  # the configured person, unless named
    assert session["report"] == {"participants": "hidden", "answers": "unattributed"}  # the least, unless told

    _json("session", "activity", "Workshop", "Brainstorm", "--structure", "--question", "What is missing?",
          "--entry", "private-then-reveal")
    _rating()
    for who, said in (("Ana Ruiz", "Sleep"), ("Ben Ode", "Pay"), ("Cy Lam", "Commuting")):
        _json("session", "answer", "Workshop", "Brainstorm", said, "-p", who, "--question", "What is missing?")
    rated = _json("session", "answer", "Workshop", "2", "4", "-p", "Ben Ode", "-r", "Last winter's rota.",
                  "-s", "Fairly sure.")["result"]
    assert rated["answer"] == {"form": "rating", "value": 4.0} and rated["round"] == 1
    assert rated["attribute"] == "confidence" and rated["target_id"].startswith("edge_")
    assert rated["statement"] == "Fairly sure." and rated["rationale"] == "Last winter's rota."
    assert rated["origin"] == "human-direct" and rated["agent"] is None

    assert "reveal the answers of 'Brainstorm' first" in _refused("session", "close", "Workshop")
    revealed = _json("session", "reveal", "Workshop", "Brainstorm")["result"]
    assert revealed["activities"][0]["revealed_at"]
    assert "already revealed" in _refused("session", "reveal", "Workshop", "Brainstorm")
    assert "only a private-then-reveal one is revealed" in _refused("session", "reveal", "Workshop", "How sure?")

    assert _json("session", "close", "Workshop")["result"]["phase"] == "closed"
    assert "is closed" in _refused("session", "answer", "Workshop", "2", "3", "-p", "Cy Lam", "-r", "A guess.")
    assert "is closed" in _refused("session", "activity", "Workshop", "Late", "--structure")

    (line,) = _json("session", "list")["result"]
    assert (line["title"], line["phase"], line["participants"], line["activities"], line["answered"]) == (
        "Workshop", "closed", 3, 2, 4)
    text = runner.invoke(app, ["session", "show", "Workshop"]).output
    assert "asks: Workload → Burnout (confidence)" in text  # a thing is shown by its name, stored by its ID
    assert "Ana Ruiz: Sleep" in text and "Ben Ode: 4 “Fairly sure.” because Last winter's rota." in text


def test_an_answer_the_activity_does_not_ask_for_is_refused(project: Path) -> None:
    _workshop()
    _rating()
    _json("session", "activity", "Workshop", "Two things", "--ask", "Workload / description", "--structure")
    base = ("session", "answer", "Workshop", "How sure?")
    assert "asks for an answer as rating" in _refused(*base, "quite", "-p", "Ben Ode", "-r", "A guess.")  # the wrong form
    assert "a rating here is from 1 to 5, not 9" in _refused(*base, "9", "-p", "Ben Ode", "-r", "A guess.")
    assert "doesn't ask about that" in _refused(*base, "4", "-p", "Ben Ode", "-r", "A guess.", "--target", "Workload",
                                                "--attribute", "description")  # a target it doesn't ask about
    assert "doesn't ask about that" in _refused(*base, "4", "-p", "Ben Ode", "-r", "A guess.", "--structure")
    assert "is not a participant" in _refused(*base, "4", "-p", "Dee Unknown", "-r", "A guess.")
    assert "come with their reasons" in _refused(*base, "4", "-p", "Ben Ode")  # reasons are required here
    assert "say whose this is" in _refused(*base, "4", "-r", "A guess.")
    assert "asks 2 things: say which" in _refused("session", "answer", "Workshop", "Two things", "More of it",
                                                  "-p", "Ben Ode")
    assert _json("contribution", "list")["result"] == []  # nothing refused was written


def test_each_form_holds_its_answer(project: Path) -> None:
    _workshop()
    forms = {
        "number": ("12.5", {"value": 12.5}, "twelve"),
        "probability": ("0.3", {"value": 0.3}, "1.4"),
        "quantiles": ("0.05=10,0.5=20,0.95=40", {"quantiles": [{"p": 0.05, "value": 10.0}, {"p": 0.5, "value": 20.0},
                                                                {"p": 0.95, "value": 40.0}]}, "0.5=20,0.05=10"),
        "interval": ("10,20,40", {"low": 10.0, "value": 20.0, "high": 40.0}, "30,20,40"),
        "signed-link": ("Workload -> Burnout +", {"polarity": "+"}, "Workload -> Nowhere +"),
        "link-weight": ("Workload -> Burnout 0.6", {"weight": 0.6}, "Workload -> Burnout 1.6"),
    }
    for form, (text, held, wrong) in forms.items():
        _json("session", "activity", "Workshop", f"As {form}", "--structure", "--form", form)
        answer = _json("session", "answer", "Workshop", f"As {form}", text, "-p", "Ana Ruiz")["result"]["answer"]
        assert answer["form"] == form and held.items() <= answer.items(), answer
        if form in ("signed-link", "link-weight"):
            assert answer["from_id"].startswith("node_") and answer["to_id"].startswith("node_")  # stored by ID
        refused = runner.invoke(app, ["session", "answer", "Workshop", f"As {form}", wrong, "-p", "Ben Ode"])
        assert refused.exit_code != 0 and "error:" in refused.output, refused.output

    _json("session", "activity", "Workshop", "Vote", "--question", "Which first?", "--form", "choice",
          "--option", "Rota,Pay", "--no-attributed")
    assert "is not one of the options: Rota, Pay" in _refused("session", "answer", "Workshop", "Vote", "Parking")
    assert "are the group's" in _refused("session", "answer", "Workshop", "Vote", "Rota", "-p", "Ana Ruiz")
    voted = _json("session", "answer", "Workshop", "Vote", "Rota")["result"]
    assert voted["participant_id"] is None and voted["answer"] == {"form": "choice", "choice": "Rota"}
    assert "a rating needs its scale" in _refused("session", "activity", "Workshop", "Bare", "--structure",
                                                  "--form", "rating")
    assert "no rule for combining answers is called 'median'" in _refused(
        "session", "activity", "Workshop", "Median", "--structure", "--rule", "median")


def test_reasons_kept_for_the_group_only(project: Path) -> None:
    _workshop()
    _json("session", "activity", "Workshop", "Round table", "--structure", "--reasons", "group")
    assert "kept for the group's answer only" in _refused("session", "answer", "Workshop", "1", "More links",
                                                          "-p", "Ana Ruiz", "-r", "Because.")
    assert _json("session", "answer", "Workshop", "1", "More links", "-p", "Ana Ruiz")["result"]["rationale"] == ""


def test_a_labelled_session_writes_no_name(project: Path) -> None:
    session = _json("session", "start", "Farm interviews", "--people", "labelled", "-p", "Participant 1; a farmer",
                    "-p", "Participant 2", "--report-participants", "labels")["result"]
    assert [(p["label"], p["role"], p["name"]) for p in session["participants"]] == [
        ("Participant 1", "a farmer", None), ("Participant 2", None, None)]
    assert "no names to show" in _refused("session", "start", "Other", "--people", "labelled", "-p", "Participant 1",
                                          "--report-answers", "names")
    _json("session", "activity", "Farm interviews", "Open", "--question", "What changed?")
    said = _json("session", "answer", "Farm interviews", "Open", "The rain.", "-p", "Participant 1")["result"]
    assert said["participant_id"] == session["participants"][0]["id"]

    stored = "".join(p.read_text(encoding="utf-8") for p in ProjectPaths(project).provenance_dir.rglob("*.yaml"))
    names = [line.split(":", 1)[1].strip() for line in stored.splitlines() if line.strip().startswith("name:")]
    assert "Participant 1" in stored and set(names) == {"null", "Test Runner"}  # only who recorded it is named
    messages = git.log_text(project, "%B", limit=50)
    assert "Participant" not in messages and "farmer" not in messages  # nor in a commit


def test_names_are_not_shown_against_the_consent(project: Path) -> None:
    refused = _refused("session", "start", "Workshop", "-p", "Ana Ruiz", "--consent", "Notes are kept.",
                       "--report-participants", "names")
    assert "participants may not be named in outputs" in refused
    allowed = _json("session", "start", "Workshop", "-p", "Ana Ruiz", "--consent", "Notes are kept.",
                    "--consent-named", "--report-participants", "names")["result"]
    assert allowed["consent"] == {"terms": "Notes are kept.", "named": True, "withdraw_until": None}
    assert "isn't in the project" in _refused("session", "start", "Notes", "--notes-file", "missing.md")
    assert "say what the participants agreed to" in _refused("session", "start", "Bare", "--consent-named")


def test_unrevealed_answers_are_counted_and_not_shown(project: Path) -> None:
    _workshop()
    _json("session", "activity", "Workshop", "Brainstorm", "--structure", "--entry", "private-then-reveal")
    _json("session", "activity", "Workshop", "Aloud", "--structure", "--entry", "open")
    _json("session", "activity", "Workshop", "Alone", "--structure", "--entry", "private")
    secret = _json("session", "answer", "Workshop", "Brainstorm", "A hidden thought", "-p", "Ana Ruiz")["result"]
    _json("session", "answer", "Workshop", "Brainstorm", "Another hidden thought", "-p", "Ben Ode")
    _json("session", "answer", "Workshop", "Aloud", "Said aloud", "-p", "Ana Ruiz")
    _json("session", "answer", "Workshop", "Alone", "Written alone", "-p", "Ana Ruiz")

    shown = _json("session", "show", "Workshop")["result"]
    hidden, aloud, alone = shown["answers"]
    assert (hidden["hidden"], hidden["answered"], hidden["participants"], hidden["contributions"]) == (True, 2, 2, [])
    assert [c["answer"]["text"] for c in aloud["contributions"]] == ["Said aloud"] and not aloud["hidden"]
    assert [c["answer"]["text"] for c in alone["contributions"]] == ["Written alone"]  # private: the record shows it
    for command in (["session", "show", "Workshop"], ["contribution", "list"], ["provenance"], ["--json", "provenance"]):
        text = runner.invoke(app, command).output
        assert "hidden thought" not in text and "Said aloud" in text, command
    assert "2 answers from 2 participants, not revealed yet" in runner.invoke(app, ["session", "show", "Workshop"]).output
    assert "hasn't been revealed yet" in _refused("contribution", "show", secret["id"])

    _json("session", "reveal", "Workshop", "Brainstorm")
    revealed = _json("session", "show", "Workshop")["result"]["answers"][0]
    assert [c["answer"]["text"] for c in revealed["contributions"]] == ["A hidden thought", "Another hidden thought"]
    assert "A hidden thought" in runner.invoke(app, ["contribution", "show", secret["id"]]).output


def test_an_agent_relays_an_answer_and_is_never_a_participant(project: Path, monkeypatch) -> None:
    _workshop()
    _json("session", "activity", "Workshop", "Brainstorm", "--structure", "--entry", "private-then-reveal")
    monkeypatch.setenv("LATRIS_AGENT", "test-agent")
    relayed = _json("session", "answer", "Workshop", "Brainstorm", "Sleep", "-p", "Ana Ruiz")["result"]
    assert relayed["origin"] == "ai-proposed" and relayed["agent"] == "test-agent" and relayed["checked"] is None
    assert relayed["author"]["name"] == "Test Runner"  # the responsible person; the commit is theirs too
    assert "Recorded-by-agent: test-agent" in git.log_text(project, "%B", limit=1)

    assert "not a participant" in _refused("session", "answer", "Workshop", "Brainstorm", "Mine", "-p", "test-agent")
    assert "not a participant" in _refused("session", "start", "Other", "-p", "Test-Agent")
    # Revealing and closing are the facilitator's own acts.
    assert "--confirmed-by-person" in _refused("session", "reveal", "Workshop", "Brainstorm")
    assert "--confirmed-by-person" in _refused("session", "close", "Workshop")
    assert "--confirmed-by-person" in _refused("contribution", "close", relayed["id"], "-o", "withdrawn", "-r", "No.")
    assert runner.invoke(app, ["session", "reveal", "Workshop", "Brainstorm", "--confirmed-by-person"]).exit_code == 0
    monkeypatch.delenv("LATRIS_AGENT")
    assert "relayed by test-agent, unchecked" in runner.invoke(app, ["session", "show", "Workshop"]).output


def test_a_closed_contribution_keeps_its_outcome_and_reason(project: Path) -> None:
    _workshop()
    _json("session", "activity", "Workshop", "Aloud", "--structure")
    first = _json("session", "answer", "Workshop", "Aloud", "More links", "-p", "Ana Ruiz")["result"]
    second = _json("session", "answer", "Workshop", "Aloud", "Fewer links", "-p", "Ana Ruiz")["result"]  # again
    other = _json("session", "answer", "Workshop", "Aloud", "A new factor", "-p", "Ben Ode")["result"]

    by_id = {c["id"]: c for c in _json("contribution", "list")["result"]}
    assert by_id[first["id"]]["closed"]["outcome"] == "superseded"
    assert by_id[first["id"]]["closed"]["rationale"] == f"answered again: {second['id']}"
    assert by_id[second["id"]]["closed"] is None and by_id[other["id"]]["closed"] is None

    assert "Say which" in _refused("contribution", "close", other["id"], "-r", "Off topic.")
    assert "Missing option '--rationale'" in _refused("contribution", "close", other["id"], "-o", "excluded")
    closed = _json("contribution", "close", other["id"], "-o", "excluded", "-r", "Off topic.")["result"]["closed"]
    assert (closed["outcome"], closed["rationale"], closed["author"]["name"]) == ("excluded", "Off topic.", "Test Runner")
    withdrawn = _json("contribution", "close", second["id"], "-o", "withdrawn", "-r", "She asked.")["result"]
    assert withdrawn["closed"]["outcome"] == "withdrawn"
    assert "already closed" in _refused("contribution", "close", other["id"], "-o", "withdrawn", "-r", "Again.")
    assert len(_json("contribution", "list")["result"]) == 3 and _json("contribution", "list", "--open")["result"] == []
    shown = runner.invoke(app, ["contribution", "show", other["id"]]).output
    assert "excluded by Test Runner" in shown and "Off topic." in shown

    for verb in ("add", "edit", "remove"):  # it is what someone said: never added here, edited or removed
        assert verb not in {c.name for c in _commands("contribution")}
    (line,) = _json("session", "list")["result"]
    assert line["answered"] == 0


def _commands(group: str):
    from typer.main import get_command

    return get_command(app).commands[group].commands.values()  # type: ignore[attr-defined]


def test_show_log_lists_exactly_the_sessions_commits(project: Path) -> None:
    _workshop()
    before = git.head_sha(project)
    _json("session", "start", "Another", "-p", "Dee Poe")
    _json("session", "activity", "Another", "Aloud", "--structure")
    _json("session", "activity", "Workshop", "Aloud", "--structure")
    runner.invoke(app, ["assumption", "add", "Hours are reported honestly."])  # not a session's commit
    said = _json("session", "answer", "Workshop", "Aloud", "More links", "-p", "Ana Ruiz")["result"]
    _json("session", "answer", "Another", "Aloud", "Other links", "-p", "Dee Poe")
    _json("contribution", "close", said["id"], "-o", "withdrawn", "-r", "She asked.")
    _json("session", "close", "Workshop")

    log = _json("session", "show", "Workshop", "--log")["result"]["log"]
    assert [line["subject"].split(":")[0] for line in log] == [
        "Started session", "Added activity to session", "Recorded an answer in",
        f"Closed contribution {said['id'][:20]}…", "Closed session"]
    assert log[0]["sha"] == before and {line["author"] for line in log} == {"Test Runner"}
    session_id = _json("session", "show", "Workshop")["result"]["session"]["id"]
    for line in log:  # each carries the trailer, and nothing else in the history does
        assert f"Session: {session_id}" in git.log_text(project, "%B", limit=1, paths=None).__class__(
            git.run_git(["show", "-s", "--format=%B", line["sha"]], cwd=project).stdout)
    assert git.log_text(project, "%B", limit=100).count(f"Session: {session_id}") == len(log)
    assert _json("session", "show", "Workshop")["result"]["log"] is None  # only when asked for
    assert len(_json("session", "show", "Another", "--log")["result"]["log"]) == 3


def test_sessions_are_found_by_title_id_and_number(project: Path) -> None:
    session = _workshop()
    _json("session", "activity", "Workshop", "Aloud", "--structure")
    activity = _json("session", "show", session["id"])["result"]["session"]["activities"][0]
    short = session["id"].partition("_")[2][:10]
    assert _json("session", "show", short)["result"]["session"]["id"] == session["id"]
    for ref in ("Aloud", "1", activity["id"], activity["id"].partition("_")[2][:12]):
        assert runner.invoke(app, ["session", "answer", short, ref, "Yes", "-p", "ben ode"]).exit_code == 0, ref
    assert "no session is called 'Nothing'" in _refused("session", "show", "Nothing")
    assert "has no activity called '7'" in _refused("session", "reveal", "Workshop", "7")


def test_check_says_when_old_session_files_are_no_longer_read(project: Path) -> None:
    paths = ProjectPaths(project)
    assert "old_session_record" not in runner.invoke(app, ["--json", "check", "integrity"]).output
    paths.sessions_yaml.write_text(
        "entries:\n- id: session_01HZZZZZZZZZZZZZZZZZZZZZZZ\n  held_at: 2026-01-02\n  attendees:\n"
        "  - kind: human\n    name: Ana\n  notes: Scoping.\n", encoding="utf-8")
    old_dir = paths.provenance_dir / "elicitations"
    old_dir.mkdir()
    (old_dir / "2026-01-02-delphi-confidence.yaml").write_text("id: elicitation_01\n", encoding="utf-8")
    (paths.provenance_dir / "elicitations.yaml").write_text(
        "entries:\n- id: elicitation_01\n  file_path: provenance/elicitations/2026-01-02-delphi-confidence.yaml\n",
        encoding="utf-8")

    problems = [p for p in json.loads(runner.invoke(app, ["--json", "check", "integrity"]).output)["result"]["problems"]
                if p["kind"] == "old_session_record"]
    assert sorted(p["where"] for p in problems) == [
        "provenance/elicitations", "provenance/elicitations.yaml", "provenance/sessions.yaml"]
    assert all("no longer reads" in p["message"] for p in problems)
    assert _json("session", "list")["result"] == []  # read as holding none, not as an error
    assert "older shape" in _refused("session", "start", "Workshop")  # and never written over
    assert "Ana" in paths.sessions_yaml.read_text(encoding="utf-8")
