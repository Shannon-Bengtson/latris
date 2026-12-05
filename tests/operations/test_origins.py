"""Guard: every ``source_id`` resolves.

A thing's ``source_id`` points at the record of what produced it. The kinds of record are registered
once (``schema/origins.py``), each with the origins that may point at it, and one function finds any
of them (``operations/origins.resolve_origin_record``). ``check integrity`` reads its table from the
registry. Design: docs/engineering/PROVENANCE.md → "One shape for what a thing came from" and
"Guards".
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from latris.ai import interactions as inter_ops
from latris.operations import (
    analysis_runs,
    checkpoints,
    elicitation,
    imports,
    nodes,
    origins,
    provenance,
)
from latris.operations.checks import integrity
from latris.operations.init import init_project
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, dump_raw, load_raw
from latris.schema import HumanActor
from latris.schema.build_spec import BuildSpec
from latris.schema.origins import ALL_ORIGINS, ANY_KIND, NOT_HERE, ORIGIN_KINDS, OriginRecord, kinds_for
from latris.schema.review import ReviewSession, ReviewSessionLog
from latris.schema.targets import NOT_TARGETS, kind_of_id

# ── The registry ────────────────────────────────────────────────────────


def test_every_kind_of_origin_record_is_registered_and_nothing_else_is() -> None:
    """``schema/targets.py`` says which ID kinds are records of what produced a thing; a result is one
    too, and is also a target: a value fitted to data points at the run, and an entry can be about it."""
    said_to_be = {kind for kind, why in NOT_TARGETS.items() if why.startswith("a record of what produced")}
    assert kind_of_id("analysis-run_1").name == "result"
    assert {k.id_kind for k in ORIGIN_KINDS} == said_to_be | {"analysis-run"}


def test_every_registered_kind_has_a_reader() -> None:
    assert set(origins._READERS) == {k.id_kind for k in ORIGIN_KINDS}


def test_every_origin_has_a_rule() -> None:
    """Each origin may point at some registered kind, at any of them, or at nothing held here."""
    for origin in ALL_ORIGINS:
        assert kinds_for(origin) or origin in NOT_HERE, origin
    assert kinds_for("mixed") == ORIGIN_KINDS and ANY_KIND == ("mixed",)
    assert kinds_for("imported") == ()
    assert [k.id_kind for k in kinds_for("ai-proposed")] == ["interaction"]
    assert [k.id_kind for k in kinds_for("human-elicited")] == ["elicitation", "session"]
    assert [k.id_kind for k in kinds_for("computed")] == ["analysis-run"]


# ── One resolver ────────────────────────────────────────────────────────


@pytest.fixture
def project(tmp_path: Path, git_identity: None) -> dict:
    """A project holding one record of each kind."""
    paths = init_project(tmp_path / "demo", statement="A demo.")
    root = paths.root
    price, _ = nodes.add_node("Price", root=root)
    call, _ = inter_ops.record_interaction(
        prompt_name="ExplainThisElement", prompt_inputs={}, model_id="some-model", response_summary="Explained.",
        target_ids=[price.id], root=root,
    )
    run, _ = analysis_runs.record_run(
        purpose="simulation", algorithm="euler", library_version="1", output_summary="Stock doubles by year 5.",
        root=root,
    )
    asked, _ = elicitation.start_session(
        "shelf", "Fay Facilitator", ["Ed Expert"], [(price.id, "description")], held_at=date(2026, 11, 2),
        root=root,
    )
    met, _ = provenance.record_session(date(2026, 11, 3), ["Ada", "Ben"], notes="Scoping.", root=root)
    said, _ = checkpoints.record_input("framing", "It is for the board.", via="claude-code", root=root)
    reviewed = ReviewSession(
        id="review-session_01EXAMPLE", export_commit_sha="abcdef0123456789", exported_by=HumanActor(name="Ada"),
        pack="review", sections=["findings"],
    )
    dump_model(ReviewSessionLog(entries=[reviewed]), paths.review_sessions_yaml)
    brought = imports.record_import(paths, kind="spec", name="Another model", spec=BuildSpec(), things=[price.id])
    return {"import": brought, "root": root, "price": price, "interaction": call, "analysis-run": run, "elicitation": asked,
            "session": met, "person-input": said, "review-session": reviewed}


def test_one_function_finds_a_record_of_any_kind(project: dict) -> None:
    root = project["root"]
    assert origins.origin_record_ids(ProjectPaths(root)) == {
        k.id_kind: {project[k.id_kind].id} for k in ORIGIN_KINDS
    }
    for kind in ORIGIN_KINDS:
        found = origins.resolve_origin_record(project[kind.id_kind].id, root=root)
        assert isinstance(found, OriginRecord)
        assert (found.id, found.kind, found.words) == (project[kind.id_kind].id, kind.id_kind, kind.words)
        assert found.at is not None and found.summary


def test_each_kind_is_shown_in_the_one_shape(project: dict) -> None:
    root, price = project["root"], project["price"]

    def shown(kind: str) -> OriginRecord:
        found = origins.resolve_origin_record(project[kind].id, root=root)
        assert found is not None
        return found

    call = shown("interaction")
    assert (call.agent, call.read, call.summary) == ("some-model", [price.id], "ExplainThisElement: Explained.")
    run = shown("analysis-run")
    assert run.author is not None and run.summary == "Stock doubles by year 5." and run.read[0].startswith("model at")
    asked = shown("elicitation")
    assert asked.author is not None and asked.author.name == "Fay Facilitator" and "Ed Expert" in asked.summary
    assert shown("session").summary == "Session with Ada, Ben"
    said = shown("person-input")
    assert (said.agent, said.summary) == ("claude-code", "framing checkpoint, It is for the board.")
    assert shown("review-session").summary == "review review pack"


def test_what_names_nothing_resolves_to_nothing(project: dict) -> None:
    root = project["root"]
    assert origins.resolve_origin_record(None, root=root) is None
    assert origins.resolve_origin_record("smith2020", root=root) is None  # not an ID of a registered kind
    assert origins.resolve_origin_record(project["price"].id, root=root) is None  # a factor is not a record
    assert origins.resolve_origin_record("interaction_01J0000000000000000000000Z", root=root) is None


# ── Integrity reads the registry ────────────────────────────────────────


def _problems(root: Path, origin: str, source_id: str) -> list[tuple[str, str]]:
    paths = ProjectPaths(root)
    raw = load_raw(paths.conceptual_yaml)
    raw["entities"][0].update(origin=origin, source_id=source_id)
    dump_raw(raw, paths.conceptual_yaml)
    return [(p.kind, p.message) for p in integrity.check_integrity(root=root).problems]


def test_an_origin_may_point_at_any_kind_registered_for_it(project: dict) -> None:
    root = project["root"]
    for kind in ORIGIN_KINDS:
        for origin in kind.origins:
            assert _problems(root, origin, project[kind.id_kind].id) == [], (origin, kind.id_kind)
        assert _problems(root, "mixed", project[kind.id_kind].id) == []


def test_a_pointer_of_the_wrong_kind_is_reported(project: dict) -> None:
    root = project["root"]
    ((kind, message),) = _problems(root, "ai-proposed", project["session"].id)
    assert kind == "source_mismatch" and "is ai-proposed but its source_id is a working session" in message
    # The kind is read from the ID even when the record isn't here.
    ((kind, message),) = _problems(root, "human-direct", "interaction_01J0000000000000000000000Z")
    assert kind == "source_mismatch" and "its source_id is an AI call" in message


def test_a_pointer_at_no_record_is_reported(project: dict) -> None:
    root = project["root"]
    ((kind, message),) = _problems(root, "ai-proposed", "interaction_01J0000000000000000000000Z")
    assert kind == "dangling_source" and "isn't a record of an AI call here" in message
    ((kind, message),) = _problems(root, "human-elicited", "from the workshop")
    assert kind == "dangling_source" and "an elicitation session or a working session" in message
    assert _problems(root, "imported", "from-another-project") == []
