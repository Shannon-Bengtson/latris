"""The model library: the catalogue, and loading a model as a project (new, or into an empty one)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from latris import __version__
from latris.operations import library
from latris.operations.errors import NotFoundError
from latris.operations.replications import list_replications
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import EvidenceLinkSet, ProjectFoundation, Substrate
from latris.schema.replication import LibraryOrigin


def test_catalogue_lists_every_replication() -> None:
    entries = library.list_library()
    reps = list_replications()
    assert [e.id for e in entries] == [r.id for r in reps]
    for entry, rep in zip(entries, reps, strict=True):
        assert entry.checks == len(rep.checks) == sum(entry.checked.values())
        assert entry.citation == rep.source.citation and entry.analyses >= 0
    nhefs = library.get_entry("hernan-nhefs")
    assert nhefs.datasets and all(".csv" in name for name in nhefs.datasets)


def test_unknown_model() -> None:
    with pytest.raises(NotFoundError, match="no replication 'nope'"):
        library.get_entry("nope")
    with pytest.raises(NotFoundError):
        library.get_checks("nope")


def test_origin_round_trips(tmp_path: Path) -> None:
    origin = LibraryOrigin(id="asia", title="Asia", latris_version="1.2.3")
    dump_model(origin, tmp_path / "o.yaml")
    assert load_model(LibraryOrigin, tmp_path / "o.yaml") == origin


def test_new_project(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    root = tmp_path / "front-door"
    loaded = library.new_project("pearl-front-door", root)
    assert loaded.passed and loaded.outcomes and loaded.root == root.as_posix()
    assert len(loaded.analyses) == library.get_entry("pearl-front-door").analyses
    paths = ProjectPaths(root)
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    assert foundation.selected_model_types == ["bn"] and foundation.name  # named after the model by default
    assert library.origin(root) == LibraryOrigin(
        id="pearl-front-door", title=loaded.title, latris_version=__version__
    )
    assert not git.is_dirty(root)  # everything it wrote is committed


def test_citations_are_recorded_as_unread(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    # Nobody has read the sources for this project, so the citations aren't a person's.
    library.new_project("asia", tmp_path / "asia")
    links = load_model(EvidenceLinkSet, ProjectPaths(tmp_path / "asia").evidence_links_yaml).entries
    assert links and {link.verified_by for link in links} == {"ai"}


def test_load_into_an_empty_project(empty_project_root: Path) -> None:
    before = load_model(ProjectFoundation, ProjectPaths(empty_project_root).project_yaml)
    loaded = library.load_into_project("pearl-backdoor", root=empty_project_root)
    assert loaded.passed
    after = load_model(ProjectFoundation, ProjectPaths(empty_project_root).project_yaml)
    assert after.name == before.name  # the person's project keeps its name
    assert after.statement != before.statement and after.selected_model_types == ["dag"]
    assert load_model(Substrate, ProjectPaths(empty_project_root).conceptual_yaml).entities
    origin = library.origin(empty_project_root)
    assert origin is not None and origin.id == "pearl-backdoor"


def test_load_refuses_a_project_with_a_model(two_node_project_root: Path) -> None:
    head = git.head_sha(two_node_project_root)
    with pytest.raises(ValueError, match="already has a model"):
        library.load_into_project("asia", root=two_node_project_root)
    assert git.head_sha(two_node_project_root) == head
    assert library.origin(two_node_project_root) is None


def _yaml_text(root: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in root.rglob("*.yaml") if ".git" not in p.parts)


@pytest.mark.parametrize("model_id", ["chancellor-hiv", "asia", "texaco-pennzoil", "manning-channel"])
def test_a_loaded_model_has_no_origin_that_is_a_persons(
    model_id: str, tmp_path: Path, git_identity: tuple[str, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Roles, start values, state spaces, tables and every value: nobody typed them into this project. Holds
    # with no default origin set (the server route), and a person's own setting is put back afterwards.
    monkeypatch.delenv("LATRIS_DEFAULT_ORIGIN", raising=False)
    library.new_project(model_id, tmp_path / "loaded")
    text = _yaml_text(tmp_path / "loaded")
    assert "origin: human-direct" not in text and "origin: human-elicited" not in text
    assert "origin: ai-proposed" in text
    assert "LATRIS_DEFAULT_ORIGIN" not in os.environ


def test_no_library_spec_states_an_origin() -> None:
    # A spec that says "human-direct" would be recorded so in every project started from it.
    from latris.operations.replications import list_replications, spec_path

    stated = [r.id for r in list_replications() if '"origin"' in spec_path(r.id).read_text(encoding="utf-8")]
    assert not stated


def test_replicate_build_records_nothing_as_a_persons(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    # The pressure tank's spec marks its probabilities verified. Built for someone, nobody has checked them, or
    # read the sources, in that project: the same as starting from the library.
    from latris.operations.init import init_project
    from latris.operations.replications import apply_replication, build_replication

    build_replication("nureg-pressure-tank", tmp_path / "built")
    library.new_project("nureg-pressure-tank", tmp_path / "loaded")
    for root in (tmp_path / "built", tmp_path / "loaded"):
        text = _yaml_text(root)
        assert "human-verified" not in text and "verified_by: human" not in text, root.name
        assert "verified_by: ai" in text

    # What "human" would have recorded (a person building the spec themselves), so the check above means something.
    init_project(tmp_path / "by-hand", statement="Q?")
    apply_replication("nureg-pressure-tank", tmp_path / "by-hand", verified_by="human")
    assert "human-verified" in _yaml_text(tmp_path / "by-hand")
