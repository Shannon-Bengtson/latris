"""The model library: the catalogue, and loading a model as a project (new, or into an empty one)."""

from __future__ import annotations

import os
import re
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


_CHECKED = re.compile(r"checked:\s*\n\s+author:")  # a value a person has checked


def test_replicate_build_records_nothing_as_a_persons(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    # The pressure tank's spec marks its probabilities verified. Built for someone, nobody has checked them, or
    # read the sources, in that project: the same as starting from the library.
    from latris.operations.init import init_project
    from latris.operations.replications import apply_replication, build_replication

    build_replication("nureg-pressure-tank", tmp_path / "built")
    library.new_project("nureg-pressure-tank", tmp_path / "loaded")
    for root in (tmp_path / "built", tmp_path / "loaded"):
        text = _yaml_text(root)
        assert not _CHECKED.search(text) and "verified_by: human" not in text, root.name
        assert "verified_by: ai" in text

    # What "human" would have recorded (a person building the spec themselves), so the check above means something.
    init_project(tmp_path / "by-hand", statement="Q?")
    apply_replication("nureg-pressure-tank", tmp_path / "by-hand", verified_by="human")
    assert _CHECKED.search(_yaml_text(tmp_path / "by-hand"))


def test_get_replication_reads_its_own_folder() -> None:
    from latris.operations.replications import REPLICATIONS_DIR, get_replication

    for folder in sorted(d for d in REPLICATIONS_DIR.iterdir() if (d / "replication.yaml").is_file()):
        assert get_replication(folder.name).id == folder.name


def test_catalogue_says_what_a_model_needs() -> None:
    entries = {e.id: e for e in library.list_library()}
    assert entries["asia"].requires == ["data", "quant"]  # a BN query runs on pgmpy
    assert entries["sir-epidemic"].requires == ["data"]  # rk4 runs on scipy
    assert entries["pearl-backdoor"].requires == [] and entries["pearl-backdoor"].downloads == []
    assert entries["flexsurv-bc"].downloads == ["bc.csv"]  # fetched the first time, not shipped
    assert all(set(e.requires) <= {"data", "quant"} for e in entries.values())


def test_every_analysis_kind_in_the_library_says_what_it_needs() -> None:
    # A new kind of analysis in a library model is a decision: which extras it needs, if any.
    from latris.operations.build import load_spec
    from latris.operations.replications import list_replications, spec_path

    kinds = {
        a.kind
        for r in list_replications()
        for a in load_spec(spec_path(r.id).read_text(encoding="utf-8")).analyses
    }
    assert kinds - set(library.ANALYSIS_EXTRAS) == set()


def _no_quant(monkeypatch: pytest.MonkeyPatch) -> None:
    from latris.operations import capabilities

    monkeypatch.setattr(capabilities, "installed_extras", lambda: {"data": True, "quant": False})


def test_a_missing_extra_is_refused_before_anything_is_written(
    tmp_path: Path, git_identity: tuple[str, str], monkeypatch: pytest.MonkeyPatch, empty_project_root: Path,
) -> None:
    _no_quant(monkeypatch)
    with pytest.raises(library.MissingExtrasError, match=r'needs the quant extra.*pip install "latris\[quant\]"'):
        library.new_project("asia", tmp_path / "asia")
    assert not (tmp_path / "asia").exists()

    head = git.head_sha(empty_project_root)
    with pytest.raises(library.MissingExtrasError):
        library.load_into_project("asia", root=empty_project_root)
    assert git.head_sha(empty_project_root) == head
    library.new_project("pearl-backdoor", tmp_path / "dag")  # a model that needs no extra still loads


def test_data_that_cant_be_downloaded_is_refused_before_anything_is_written(
    tmp_path: Path, git_identity: tuple[str, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from latris.operations import replications

    def offline(rep_id: str, **_: object) -> list[Path]:
        raise replications.ExternalDataError("couldn't fetch bc")

    monkeypatch.setattr(replications, "fetch_external", offline)
    with pytest.raises(replications.ExternalDataError):
        library.new_project("flexsurv-bc", tmp_path / "bc")
    assert not (tmp_path / "bc").exists()


def _fail_part_way(monkeypatch: pytest.MonkeyPatch) -> None:
    """Building fails after the model's factors are committed: the half-built project the issue saw."""
    from latris.operations import replications

    real = replications.apply_replication

    def half(rep_id: str, root: Path, **kw: object) -> list[str]:
        real(rep_id, root, **kw)  # type: ignore[arg-type]
        raise ValueError(f"replication {rep_id!r}: analysis 'bn_query' not run")

    monkeypatch.setattr(replications, "apply_replication", half)


def test_a_failed_new_project_can_be_tried_again(
    tmp_path: Path, git_identity: tuple[str, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as m:
        _fail_part_way(m)
        with pytest.raises(ValueError, match="not run"):
            library.new_project("pearl-backdoor", tmp_path / "new")
        assert not (tmp_path / "new").exists()  # made by the load, so removed

        (tmp_path / "mine").mkdir()
        with pytest.raises(ValueError, match="not run"):
            library.new_project("pearl-backdoor", tmp_path / "mine")
        assert (tmp_path / "mine").is_dir() and not any((tmp_path / "mine").iterdir())  # the person's: emptied

    assert library.new_project("pearl-backdoor", tmp_path / "mine").passed


def test_a_failed_load_into_a_project_puts_it_back(
    empty_project_root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = ProjectPaths(empty_project_root)
    head = git.head_sha(empty_project_root)
    before = load_model(ProjectFoundation, paths.project_yaml)
    with monkeypatch.context() as m:
        _fail_part_way(m)
        with pytest.raises(ValueError, match="not run"):
            library.load_into_project("pearl-backdoor", root=empty_project_root)
    assert git.head_sha(empty_project_root) == head and not git.is_dirty(empty_project_root)
    assert load_model(ProjectFoundation, paths.project_yaml) == before  # the question is the person's again
    assert not load_model(Substrate, paths.conceptual_yaml).entities
    assert library.load_into_project("pearl-backdoor", root=empty_project_root).passed  # and it can be retried


def test_load_refuses_a_project_with_uncommitted_changes(empty_project_root: Path) -> None:
    # A failed load resets to the last commit, so it doesn't start over someone's unsaved work.
    (empty_project_root / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError, match="uncommitted changes"):
        library.load_into_project("pearl-backdoor", root=empty_project_root)
    assert (empty_project_root / "notes.txt").read_text(encoding="utf-8") == "mine"
