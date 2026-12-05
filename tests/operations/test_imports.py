"""The record of a model brought in, and the question raised when its source has changed since."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import imports, library, origins
from latris.operations import replications as reps
from latris.operations.build import build_from_spec, load_spec
from latris.operations.init import init_project
from latris.operations.share_link import export_spec
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import QuestionLog, Substrate
from latris.server.app import create_app

MODEL = "pearl-front-door"


def _build_loaded(base: Path) -> Path:
    root = base / "front-door"
    library.new_project(MODEL, root)
    return root


@pytest.fixture
def loaded(built_once) -> Path:
    root = built_once(_build_loaded)
    return root


def test_a_library_load_is_recorded_once(loaded: Path, git_identity: tuple[str, str]) -> None:
    paths = ProjectPaths(loaded)
    (record,) = imports.load_imports(paths)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    assert (record.kind, record.library_id, record.author.name) == ("library", MODEL, git_identity[0])
    assert record.name.endswith("(library)")
    assert {e.id for e in substrate.entities} | {e.id for e in substrate.edges} <= set(record.things)
    assert not paths.library_origin_yaml.exists()  # the record replaced it
    began = library.origin(loaded)
    assert began is not None and began.id == MODEL and began.latris_version == record.latris_version
    shown = origins.resolve_origin_record(record.id, root=loaded)
    assert shown is not None and shown.words == "a model brought in" and record.name in shown.summary


def test_a_project_made_before_the_record_still_says_where_it_began(loaded: Path) -> None:
    from latris.repo.yaml_io import dump_model
    from latris.schema.replication import LibraryOrigin

    paths = ProjectPaths(loaded)
    paths.imports_yaml.unlink()
    dump_model(LibraryOrigin(id=MODEL, title="Front door", latris_version="0.20.0"), paths.library_origin_yaml)
    began = library.origin(loaded)
    assert began is not None and (began.id, began.latris_version) == (MODEL, "0.20.0")
    assert imports.source_changes(root=loaded) == []


def _corrected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """The installed library model with one link's rationale corrected and one factor added."""
    spec = json.loads(reps.spec_path(MODEL).read_text(encoding="utf-8"))
    link = spec["links"][0]
    link["rationale"] = "Corrected in an erratum."
    spec["factors"].append({"label": "A factor added later"})
    changed = tmp_path / "corrected.json"
    changed.write_text(json.dumps(spec), encoding="utf-8")
    real = reps.spec_path
    monkeypatch.setattr(reps, "spec_path", lambda rep_id: changed if rep_id == MODEL else real(rep_id))
    return f"{link['from']} -> {link['to']}"


def test_nothing_changed_nothing_asked(loaded: Path) -> None:
    assert imports.source_changes(root=loaded) == []
    assert imports.ask_about_changes(root=loaded) == ([], None)


def test_a_changed_source_raises_a_question_and_changes_nothing(
    loaded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = _corrected(tmp_path, monkeypatch)
    paths = ProjectPaths(loaded)
    before = paths.conceptual_yaml.read_text(encoding="utf-8")
    found = {(c.item, c.what) for c in imports.source_changes(root=loaded)}
    assert found == {(f"link: {link}", "changed"), ("factor: A factor added later", "added")}

    raised, sha = imports.ask_about_changes(root=loaded)
    assert sha and len(raised) == 2
    about_link = next(q for q in raised if link in q.statement)
    edge = next(e for e in load_model(Substrate, paths.conceptual_yaml).edges if e.id == about_link.target_id)
    assert edge is not None
    assert {q.origin for q in raised} == {"computed"} and all(q.stands and q.agent is None for q in raised)
    assert next(q for q in raised if "added later" in q.statement).target_id is None  # not in this model
    assert paths.conceptual_yaml.read_text(encoding="utf-8") == before

    # Asked once: asking again raises nothing, even after one is closed.
    assert imports.ask_about_changes(root=loaded) == ([], None)
    assert len(load_model(QuestionLog, paths.questions_yaml).entries) == 2


def test_restating_who_checked_a_thing_is_not_a_change(
    loaded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = json.loads(reps.spec_path(MODEL).read_text(encoding="utf-8"))
    spec["origin"] = "human-direct"
    spec["factors"][0]["checked"] = {"by": "R. Haddad", "at": "2026-11-02T00:00:00Z"}
    stated = tmp_path / "stated.json"
    stated.write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.setattr(reps, "spec_path", lambda rep_id: stated)
    assert imports.source_changes(root=loaded) == []


def test_cli_and_routes(loaded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _corrected(tmp_path, monkeypatch)
    monkeypatch.chdir(loaded)
    runner = CliRunner()
    listed = runner.invoke(app, ["replicate", "changed"])
    assert listed.exit_code == 0 and "A factor added later" in listed.stdout and "--ask" in listed.stdout
    client = TestClient(create_app(project_root=loaded))
    assert client.get("/api/library/changes").json()["count"] == 2
    asked = client.post("/api/library/changes/ask").json()
    assert len(asked["result"]) == 2 and asked["commit_sha"]
    again = runner.invoke(app, ["--json", "replicate", "changed", "--ask"])
    assert json.loads(again.stdout.strip().splitlines()[-1])["result"]["questions"] == []


def test_a_spec_from_another_project_is_recorded_when_brought_in_as_one(
    tmp_path: Path, git_identity: tuple[str, str]
) -> None:
    made = init_project(tmp_path / "made", statement="Q?", name="Made here").root
    build_from_spec(load_spec('{"factors": [{"label": "A"}, {"label": "B"}], "links": [{"from": "A", "to": "B"}]}'),
                    root=made)
    _, spec = export_spec(root=made)
    plain = init_project(tmp_path / "plain", statement="Q?").root
    build_from_spec(spec, root=plain)
    assert imports.load_imports(ProjectPaths(plain)) == []  # a build is not an import unless it says so
    opened = init_project(tmp_path / "opened", statement="Q?").root
    build_from_spec(spec, checks_from="Made here (share link)", import_kind="share-link", root=opened)
    (record,) = imports.load_imports(ProjectPaths(opened))
    assert (record.kind, record.name, len(record.things)) == ("share-link", "Made here (share link)", 3)
    assert imports.source_changes(root=opened) == []  # only a library model's source is at hand


def test_running_every_test_looks_for_a_changed_source(
    loaded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody has to ask: a full test run raises the questions, once."""
    from latris.operations import model_tests

    _corrected(tmp_path, monkeypatch)
    paths = ProjectPaths(loaded)
    model_tests.run_tests([], root=loaded)
    asked = [q for q in load_model(QuestionLog, paths.questions_yaml).entries if q.origin == "computed"]
    assert len(asked) == 2
    model_tests.run_tests([], root=loaded)
    again = [q for q in load_model(QuestionLog, paths.questions_yaml).entries if q.origin == "computed"]
    assert len(again) == 2
