"""The same verbs, spelled the same, for every kind of provenance entry; and one word for "why".

Guards (docs/engineering/PROVENANCE.md → "Guards", "One vocabulary"): every kind of entry has every
verb in ``ENTRY_VERBS`` unless ``VERBS_NOT_FOR`` says why not; the options an entry command takes are
the shared ones; and no command anywhere has an option that is another word for a rationale.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.schema.provenance import ENTRY_KINDS, ENTRY_VERBS, VERBS_NOT_FOR

runner = CliRunner()
ROOT = get_command(app)

# Options that are another word for the reason, the target or the attribute. One spelling each.
FORBIDDEN = {"--reason", "--why", "--because", "--target-attribute", "--target-id", "--about"}
# An option with one of those names that means something else, with what it means.
NOT_A_RATIONALE = {
    ("argument link", "--reason"): "an argument map's reason: the name premises that work together share",
}


def _commands(command=ROOT, path=()):
    subs = getattr(command, "commands", None)
    if subs:
        for name, sub in subs.items():
            yield from _commands(sub, (*path, name))
    else:
        yield " ".join(path), command


def _options(command) -> set[str]:
    return {opt for p in command.params if p.param_type_name == "option" for opt in p.opts}


COMMANDS = dict(_commands())


@pytest.mark.parametrize("kind", [k.name for k in ENTRY_KINDS])
def test_every_kind_has_every_verb(kind: str) -> None:
    for verb in ENTRY_VERBS:
        there = f"{kind} {verb}" in COMMANDS
        why_not = VERBS_NOT_FOR.get((kind, verb))
        assert there != bool(why_not), f"`latris {kind} {verb}`: {'exists but is listed as absent' if there else 'missing'}"


def test_the_verbs_a_kind_lacks_each_say_why() -> None:
    kinds = {k.name for k in ENTRY_KINDS}
    for (kind, verb), why in VERBS_NOT_FOR.items():
        assert kind in kinds and verb in ENTRY_VERBS and why.strip()


@pytest.mark.parametrize("kind", [k.name for k in ENTRY_KINDS])
def test_an_entry_command_takes_the_shared_options(kind: str) -> None:
    """``--target``, ``--attribute`` and ``--rationale``, under those names, wherever the verb takes them."""
    # A citation names its claim and its source in place: `evidence add <target> <attribute> <key>`.
    if kind != "evidence" and (kind, "add") not in VERBS_NOT_FOR:
        add = _options(COMMANDS[f"{kind} add"])
        assert {"--target", "--rationale"} <= add, add
        assert "--attribute" in add or kind == "signoff"  # a sign-off accepts a thing, not one claim about it
    assert {"--target", "--attribute"} <= _options(COMMANDS[f"{kind} list"])
    if (kind, "edit") not in VERBS_NOT_FOR:
        edit = _options(COMMANDS[f"{kind} edit"])
        assert {"--statement", "--rationale", "--target", "--attribute"} <= edit
    if (kind, "close") not in VERBS_NOT_FOR:
        assert {"--outcome", "--rationale"} <= _options(COMMANDS[f"{kind} close"])


def test_one_word_for_why_on_every_command() -> None:
    found = {(path, opt) for path, cmd in COMMANDS.items() for opt in _options(cmd) & FORBIDDEN}
    assert found == set(NOT_A_RATIONALE), (
        f"use --rationale, --target and --attribute: {sorted(found - set(NOT_A_RATIONALE))}; "
        f"no longer there: {sorted(set(NOT_A_RATIONALE) - found)}"
    )


# -- the verbs at work, the same way for each kind ------------------------------------------------------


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


# The kinds added with a statement, a reason and a target. Evidence and a sign-off take more; a contribution
# is recorded in a session's activity (tests/cli/test_session_cmd.py).
PLAIN = [k.name for k in ENTRY_KINDS if k.name not in ("evidence", "signoff", "contribution")]


@pytest.mark.parametrize("kind", PLAIN)
def test_add_list_show_edit_close(project: Path, kind: str) -> None:
    added = _json(kind, "add", "First words", "--rationale", "Because.", "--target", "Workload -> Burnout",
                  "--attribute", "existence")["result"]
    assert added["id"].startswith(kind + "_") and added["attribute"] == "existence" and added["rationale"] == "Because."

    listed = _json(kind, "list", "--target", "Workload -> Burnout")["result"]
    assert [e["id"] for e in listed] == [added["id"]]
    assert _json(kind, "list", "--target", "Workload")["result"] == []

    short = added["id"].partition("_")[2][:10]  # as `list` prints it
    shown = runner.invoke(app, [kind, "show", short]).output
    assert "First words" in shown and "Workload → Burnout (existence)" in shown and "Because." in shown

    edited = _json(kind, "edit", short, "--statement", "Better words", "--target", "Burnout", "--attribute", "")
    assert edited["result"]["statement"] == "Better words" and edited["result"]["attribute"] is None
    assert _json(kind, "list", "--target", "Burnout")["result"][0]["id"] == added["id"]

    outcomes = next(k for k in ENTRY_KINDS if k.name == kind).model.OUTCOMES
    args = [kind, "close", short, "--rationale", "It no longer applies."]
    if len(outcomes) > 1:
        refused = runner.invoke(app, args)
        assert refused.exit_code == 2 and "Say which" in refused.output
        args += ["--outcome", outcomes[0]]
    closed = _json(*args)["result"]["closed"]
    assert closed["outcome"] == outcomes[0] and closed["rationale"] == "It no longer applies."

    assert _json(kind, "list", "--open")["result"] == []
    assert len(_json(kind, "list")["result"]) == 1  # closed, and still on record
    assert runner.invoke(app, [kind, "edit", short, "--statement", "Again"]).exit_code == 2  # closed: not edited
    assert runner.invoke(app, [kind, "close", short, "--rationale", "Again", "--outcome", outcomes[0]]).exit_code == 2


@pytest.mark.parametrize("kind", PLAIN)
def test_remove_takes_it_off_the_record(project: Path, kind: str) -> None:
    added = _json(kind, "add", "A mistake", "--rationale", "Wrong target.")["result"]
    removed = _json(kind, "remove", added["id"])
    assert removed["result"]["id"] == added["id"] and removed["commit_sha"]
    assert _json(kind, "list")["result"] == []
    assert runner.invoke(app, [kind, "show", added["id"]]).exit_code != 0


def test_a_signoff_is_added_closed_and_never_edited(project: Path) -> None:
    signed = _json("signoff", "add", "--role", "Reviewer", "--target", "Workload", "--rationale", "Read it.")["result"]
    assert signed["statement"] == "Workload" and signed["rationale"] == "Read it." and signed["fingerprint"]
    assert "edit" not in ROOT.commands["signoff"].commands
    closed = _json("signoff", "close", signed["id"], "--rationale", "Signed the wrong factor.")["result"]
    assert closed["closed"]["outcome"] == "withdrawn"


def test_a_citation_is_listed_shown_edited_and_removed_by_id(project: Path) -> None:
    assert runner.invoke(app, ["ref", "add", "smith2021", "--title", "Hours and exhaustion", "--year", "2021"]).exit_code == 0
    cited = _json("evidence", "add", "Workload -> Burnout", "existence", "smith2021", "--statement", "Table 2")["result"]
    assert cited["statement"] == "Table 2"
    assert [e["id"] for e in _json("evidence", "list", "--target", "Workload -> Burnout")["result"]] == [cited["id"]]
    assert "Hours and exhaustion (not checked against the source): Table 2" in runner.invoke(app, ["evidence", "show", cited["id"]]).output
    assert _json("evidence", "edit", cited["id"], "--statement", "Table 3")["result"]["statement"] == "Table 3"
    retarget = runner.invoke(app, ["evidence", "edit", cited["id"], "--target", "Workload"])
    assert retarget.exit_code == 2 and "Only a citation's note" in retarget.output
    assert "close" not in ROOT.commands["evidence"].commands
    assert _json("evidence", "remove", cited["id"])["result"]["id"] == cited["id"]
    assert _json("evidence", "list")["result"] == []


def test_an_agent_closes_nothing_and_removes_only_an_unchecked_proposal(project: Path, monkeypatch) -> None:
    mine = _json("assumption", "add", "A person's own.")["result"]["id"]
    monkeypatch.setenv("LATRIS_AGENT", "test-agent")
    proposed = _json("assumption", "add", "An agent's proposal.")["result"]
    assert proposed["origin"] == "ai-proposed" and proposed["agent"] == "test-agent"

    refused = runner.invoke(app, ["assumption", "close", proposed["id"], "--rationale", "Not needed."])
    assert refused.exit_code == 2 and "--confirmed-by-person" in refused.output
    refused = runner.invoke(app, ["assumption", "remove", mine])
    assert refused.exit_code == 2 and "--confirmed-by-person" in refused.output

    assert runner.invoke(app, ["assumption", "remove", proposed["id"]]).exit_code == 0
    assert runner.invoke(app, ["assumption", "remove", mine, "--confirmed-by-person"]).exit_code == 0


def test_an_edit_clears_the_check_and_keeps_the_kinds_rules(project: Path) -> None:
    from latris.operations import provenance as ops
    from latris.operations._actor import check
    from latris.repo.layout import ProjectPaths
    from latris.schema import Decision

    added = _json("decision", "add", "One factor", "--rationale", "No data to split it.")["result"]
    paths = ProjectPaths(project)
    log = ops.load_entries(paths, Decision)
    log.entries[0].checked = check(project)
    ops.save_entries(paths, Decision, log)

    blank = runner.invoke(app, ["decision", "edit", added["id"], "--rationale", " "])
    assert blank.exit_code == 2 and "needs a rationale" in blank.output  # a decision still needs its reason
    assert ops.get_entry(added["id"], root=project).checked is not None  # refused: nothing changed

    edited = _json("decision", "edit", added["id"], "--rationale", "The survey can't split it.")["result"]
    assert edited["checked"] is None
    assert runner.invoke(app, ["decision", "edit", added["id"], "--rationale", "The survey can't split it."]).exit_code == 2


def test_provenance_prints_a_things_block_and_the_register(project: Path) -> None:
    runner.invoke(app, ["assumption", "add", "Hours are reported honestly", "-t", "Workload", "-r", "Audited."])
    runner.invoke(app, ["question", "add", "Does it differ by site?", "-t", "Workload -> Burnout", "-a", "existence"])
    runner.invoke(app, ["signoff", "add", "--role", "Reviewer"])

    block = runner.invoke(app, ["provenance", "Workload"]).output.splitlines()
    assert block[0].split("    ") == ["Workload", "written by a person"]
    assert block[1].split(None, 1) == ["Assumptions", "Hours are reported honestly: Audited."]

    narrowed = _json("provenance", "Workload -> Burnout", "--attribute", "existence")["result"]
    assert narrowed["kind"] == "link" and narrowed["attribute"] == "existence" and narrowed["rung"] == "proposed"
    assert [v["statement"] for v in narrowed["entries"]["question"]] == ["Does it differ by site?"]

    model = _json("provenance", "--model")["result"]
    assert model["target_id"] is None and model["rung"] == "signed-off" and list(model["entries"]) == ["signoff"]

    register = _json("provenance")["result"]
    assert [(v["kind"], v["about"]) for v in register] == [
        ("assumption", "Workload"), ("question", "Workload → Burnout"), ("signoff", "the model")]
    assert [v["kind"] for v in _json("provenance", "--kind", "question")["result"]] == ["question"]
    text = runner.invoke(app, ["provenance"]).output
    assert "Assumptions (1)" in text and "Workload → Burnout (existence): Does it differ by site?" in text


def test_a_source_a_dataset_and_a_result_are_named_like_anything_else(project: Path, tmp_path: Path) -> None:
    """An entry goes on a source by its key and a dataset by its name, and the thing's block is printed
    where the thing is shown."""
    csv = tmp_path / "survey.csv"
    csv.write_text("hours,burnout\n40,2\n55,4\n", encoding="utf-8")
    assert runner.invoke(app, ["data", "add", str(csv), "--name", "Survey"]).exit_code == 0
    runner.invoke(app, ["ref", "add", "smith2021", "--title", "Hours", "--author", "Smith, J", "--year", "2021"])

    about_source = _json("challenge", "add", "One hospital only", "--target", "smith2021")["result"]
    assert about_source["target_id"].startswith("reference_")
    about_data = _json("assumption", "add", "The sample is representative", "--target", "dataset:survey")["result"]
    assert about_data["target_id"].startswith("dataset_")

    assert runner.invoke(app, ["provenance", "smith2021"]).output.splitlines()[:2] == [
        "Smith 2021    written by a person", "  Challenges    One hospital only"]
    shown = runner.invoke(app, ["data", "show", "Survey"]).output
    assert "Survey    written by a person" in shown and "Assumptions   The sample is representative" in shown

    listed = _json("assumption", "list", "--target", "Survey")["result"]
    assert [e["id"] for e in listed] == [about_data["id"]]
    register = runner.invoke(app, ["provenance"]).output
    assert "Survey: The sample is representative" in register and "Smith 2021: One hospital only" in register
