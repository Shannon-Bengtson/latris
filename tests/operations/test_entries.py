"""Every kind of provenance entry shares one base: what it is about, what it says, who is responsible,
where it came from, and how it stopped standing. Design: docs/engineering/PROVENANCE.md → "Entries"."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.exporters import markdown as md_exporter
from latris.operations import challenges, maturity, provenance
from latris.operations._actor import closure
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import (
    Assumption,
    AssumptionLog,
    Challenge,
    Closure,
    Decision,
    Entry,
    Exclusion,
    HumanActor,
    Provenanced,
    Question,
    Signoff,
)

KINDS = (Assumption, Decision, Exclusion, Question, Challenge, Signoff)
ME = HumanActor(name="R. Haddad")


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "proj"
    init_project(root, statement="Why do volunteers leave?")
    add_node("Workload", root=root)
    monkeypatch.chdir(root)
    return root


def test_every_kind_is_an_entry_with_the_same_fields() -> None:
    base = {"id", "target_id", "attribute", "statement", "author", "agent", "closed",
            "origin", "source_id", "checked", "rationale"}
    assert set(Entry.model_fields) == base and set(Provenanced.model_fields) < base
    for kind in KINDS:
        assert issubclass(kind, Entry)
        assert base <= set(kind.model_fields), kind.__name__
        assert kind.OUTCOMES, f"{kind.__name__} can't be closed"
    # What each kind adds, and nothing else: the names for who, why and what are the base's.
    assert {k.__name__: sorted(set(k.model_fields) - base) for k in KINDS} == {
        "Assumption": [], "Decision": [], "Exclusion": [], "Question": ["concerns"],
        "Challenge": ["conversation"], "Signoff": ["fingerprint", "role", "signed_at", "tests"],
    }


@pytest.mark.parametrize("kind", KINDS)
def test_an_entry_is_closed_only_as_its_kind_allows(kind: type[Entry]) -> None:
    fields = {"id": "x", "statement": "s", "author": ME, "rationale": "because"}
    entry = kind(**fields)
    assert entry.stands and entry.origin == "human-direct" and entry.agent is None
    closed = kind(**fields, closed=Closure(outcome=kind.OUTCOMES[0], rationale="why", author=ME))
    assert not closed.stands
    with pytest.raises(ValueError, match="is closed as one of"):
        kind(**fields, closed=Closure(outcome="deleted", author=ME))


@pytest.mark.parametrize("kind", [Decision, Exclusion])
def test_a_decision_and_an_exclusion_need_a_rationale(kind: type[Entry], project: Path) -> None:
    with pytest.raises(ValueError, match="needs a rationale"):
        kind(id="x", statement="Left out paid staff.", author=ME)
    with pytest.raises(ValueError, match="needs some text"):
        provenance.log_decision("Left out paid staff.", "  ", root=project)
    with pytest.raises(ValueError, match="needs some text"):
        provenance.add_exclusion("Paid staff", "", root=project)


def test_a_challenge_reads_its_state_from_how_it_was_closed(project: Path, git_identity) -> None:
    challenge, _ = challenges.open_challenge("Workload", "Hours are self-reported.", root=project)
    assert (challenge.state, challenge.closed, challenge.author.name) == ("open", None, git_identity[0])
    resolved, _ = challenges.resolve_challenge(challenge.id, "retained-with-caveat", rationale="Noted.", root=project)
    assert resolved.state == "retained-with-caveat"
    assert (resolved.closed.outcome, resolved.closed.rationale, resolved.closed.author.name) == (
        "retained-with-caveat", "Noted.", git_identity[0])
    assert "state" not in resolved.model_dump()  # stored once, as how it was closed


def test_what_a_person_writes_is_theirs_and_what_an_agent_writes_says_so(project: Path, git_identity, monkeypatch) -> None:
    mine, _ = provenance.add_assumption("Demand is steady.", root=project)
    assert (mine.origin, mine.agent, mine.author.name) == ("human-direct", None, git_identity[0])

    monkeypatch.setenv("CLAUDECODE", "1")
    runner = CliRunner()
    assert runner.invoke(app, ["assumption", "add", "Rosters are complete."]).exit_code == 0
    assert runner.invoke(app, ["question", "add", "Does pay matter?", "--target", "Workload"]).exit_code == 0
    assert runner.invoke(app, ["challenge", "add", "It may be an effect, not a cause.", "--target", "Workload"]).exit_code == 0
    monkeypatch.delenv("CLAUDECODE")
    for name in ("LATRIS_DEFAULT_ORIGIN", "LATRIS_RECORDED_BY_AGENT"):
        monkeypatch.delenv(name, raising=False)

    paths = ProjectPaths(project)
    theirs = load_model(AssumptionLog, paths.assumptions_yaml).entries[-1]
    challenge = challenges.list_challenges(project)[-1]
    for entry in (theirs, challenge):
        # The person stays responsible; the entry says an AI proposed it, and which.
        assert (entry.origin, entry.agent, entry.author.name) == ("ai-proposed", "claude-code", git_identity[0])

    audit = md_exporter.render(paths, pack="audit", ai=False)
    assert f"- **Rosters are complete.**  _proposed by claude-code, for {git_identity[0]}," in audit
    assert f"- **Demand is steady.**  _by {git_identity[0]}," in audit
    assert f"- Does pay matter? (about _Workload_) _(proposed by claude-code, for {git_identity[0]}," in audit
    assert "It may be an effect, not a cause.  _(proposed by claude-code, for " in audit
    # A reader's pack leaves out who recorded what.
    assert "claude-code" not in md_exporter.render(paths, pack="client", ai=False)


def test_a_closed_entry_stays_on_record_and_leaves_the_readers_report(project: Path, git_identity) -> None:
    kept, _ = provenance.add_assumption("Demand is steady.", root=project)
    gone, _ = provenance.add_assumption("Rosters are complete.", root=project)
    paths = ProjectPaths(project)
    log = load_model(AssumptionLog, paths.assumptions_yaml)
    log.entries[-1].closed = closure(project, "withdrawn", "Two rosters were missing.")
    dump_model(log, paths.assumptions_yaml)

    client = md_exporter.render(paths, pack="client", ai=False)
    assert "Demand is steady." in client and "Rosters are complete." not in client
    audit = md_exporter.render(paths, pack="audit", ai=False)
    assert f"_(withdrawn by {git_identity[0]}," in audit and "Two rosters were missing.)_" in audit
    assert load_model(AssumptionLog, paths.assumptions_yaml).entries[-1].id == gone.id and kept.stands


def test_a_signoff_is_an_entry_withdrawn_like_any_other(project: Path, git_identity) -> None:
    maturity.approve("Workload", role="Lead", scope="The factor", notes="Read against the roster.", root=project)
    (signoff,) = maturity.Ladder(ProjectPaths(project)).signoffs
    assert (signoff.statement, signoff.rationale, signoff.role, signoff.author.name) == (
        "The factor", "Read against the roster.", "Lead", git_identity[0])
    maturity.propose("Workload", root=project)
    (withdrawn,) = maturity.Ladder(ProjectPaths(project)).signoffs
    assert withdrawn.closed.outcome == "withdrawn" and withdrawn.closed.author.name == git_identity[0]


def test_a_question_latris_raises_is_computed_not_a_persons(project: Path) -> None:
    from latris.operations.edges import add_edge
    from latris.operations.project import update_selected_models
    from latris.operations.view_attributes import set_view_attribute
    from latris.schema import QuestionLog

    update_selected_models(["cld"], root=project)
    add_node("Burnout", root=project)
    edge, _ = add_edge("Workload", "Burnout", root=project)
    set_view_attribute(edge.id, "cld", "polarity", "+", rationale="More hours, more exhaustion.", root=project)
    set_view_attribute(edge.id, "cld", "polarity", "-", root=project)
    (question,) = load_model(QuestionLog, ProjectPaths(project).questions_yaml).entries
    assert (question.origin, question.concerns, question.stands) == ("computed", "polarity_reason", True)
    assert "_(raised by Latris," in md_exporter.render(ProjectPaths(project), pack="audit", ai=False)
