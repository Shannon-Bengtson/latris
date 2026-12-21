"""Datasets in the store (#363; docs/engineering/DATA.md → "No data in git", "Datasets"): registering one puts
its bytes in the store and commits its registration; changed bytes under the same name are a new version; the
bytes never reach git."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from latris.operations import data_access
from latris.operations import datasets as ds_ops
from latris.operations.init import init_project
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from latris.schema.common import Check, HumanActor

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

SAMPLE = "name,age,score\nAlice,30,85.5\nBob,,92.0\nCarol,25,\nDave,35,78.0\n"


@pytest.fixture
def project(tmp_path: Path, git_identity):
    root = tmp_path / "demo"
    init_project(root, statement="Q?")
    return root


@pytest.fixture
def sample_csv(tmp_path: Path) -> Path:
    """A small CSV file, outside the project."""
    p = tmp_path / "sample.csv"
    p.write_text(SAMPLE, encoding="utf-8", newline="")
    return p


@pytest.fixture
def sample_tsv(tmp_path: Path) -> Path:
    p = tmp_path / "survey.tsv"
    p.write_text("id\tresponse\tregion\n1\thigh\tnorth\n2\tlow\tsouth\n3\tmedium\tnorth\n", encoding="utf-8",
                 newline="")
    return p


def _commit_count(root: Path) -> int:
    return int(git.run_git(["rev-list", "--count", "HEAD"], cwd=root).stdout.strip())


def _tracked(root: Path) -> list[str]:
    return git.run_git(["ls-files"], cwd=root).stdout.split()


# ---------------------------------------------------------------------------
# Adding one
# ---------------------------------------------------------------------------


class TestAdd:
    def test_the_bytes_go_to_the_store_and_the_registration_is_committed(self, project, sample_csv) -> None:
        before = _commit_count(project)
        dataset, sha = ds_ops.add_dataset(sample_csv, root=project)

        assert dataset.name == "sample" and dataset.kind == "table" and dataset.format == "csv"
        assert dataset.rows == 4 and [c.name for c in dataset.columns] == ["name", "age", "score"]
        assert dataset.fingerprint == "sha256:" + hashlib.sha256(SAMPLE.encode()).hexdigest()
        assert dataset.size == len(SAMPLE.encode()) and dataset.retrieved_at is not None
        assert store.has(project, dataset.fingerprint)
        assert store.path(project, dataset.fingerprint).read_bytes() == sample_csv.read_bytes()
        assert _commit_count(project) == before + 1 and sha is not None and len(sha) == 40
        changed = git.run_git(["show", "--name-only", "--format=", "HEAD"], cwd=project).stdout.split()
        assert changed == ["data/datasets.yaml"]

    def test_nothing_is_written_under_data_but_the_registration(self, project, sample_csv) -> None:
        ds_ops.add_dataset(sample_csv, root=project)
        data = ProjectPaths(project).data_dir
        assert sorted(p.relative_to(data).as_posix() for p in data.rglob("*") if p.is_file()) == ["datasets.yaml"]
        assert not (data / "files").exists()
        assert not any(".graph-tooling/store" in f for f in _tracked(project))

    def test_where_it_came_from(self, project, sample_csv) -> None:
        outside, _ = ds_ops.add_dataset(sample_csv, root=project)
        assert outside.location == "sample.csv"  # outside the project: its name, never this machine's path
        inside = project / "raw" / "inside.csv"
        inside.parent.mkdir()
        inside.write_text("a\n1\n", encoding="utf-8")
        assert ds_ops.add_dataset(inside, root=project)[0].location == "raw/inside.csv"
        given, _ = ds_ops.add_dataset(sample_csv, name="given", location="https://example.org/s.csv", root=project)
        assert given.location == "https://example.org/s.csv"

    def test_tsv(self, project, sample_tsv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_tsv, root=project)
        assert dataset.name == "survey" and dataset.format == "tsv" and dataset.rows == 3
        assert dataset.columns[0].name == "id"

    def test_custom_name_and_description(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, name="pricing data", description="Test data", root=project)
        assert dataset.name == "pricing data" and dataset.description == "Test data"

    def test_unsupported_format_stores_nothing(self, project, tmp_path) -> None:
        bad = tmp_path / "data.xlsx"
        bad.write_text("not a csv", encoding="utf-8")
        with pytest.raises(ValueError, match="Unsupported"):
            ds_ops.add_dataset(bad, root=project)
        assert store.status(project).objects == 0

    def test_empty_name_is_refused(self, project, sample_csv) -> None:
        with pytest.raises(ValueError, match="must not be empty"):
            ds_ops.add_dataset(sample_csv, name=" ", root=project)

    def test_cited_by_a_reference(self, project, sample_csv) -> None:
        from latris.operations.references import add_reference

        ref, _ = add_reference(bibkey="smith2020", title="Survey", root=project)
        dataset, _ = ds_ops.add_dataset(sample_csv, reference="smith2020", root=project)
        assert dataset.reference_id == ref.id


class TestNewVersion:
    def test_the_same_bytes_again_change_nothing(self, project, sample_csv) -> None:
        first, _ = ds_ops.add_dataset(sample_csv, root=project)
        before = _commit_count(project)
        again, sha = ds_ops.add_dataset(sample_csv, root=project)
        assert sha is None and again == first and _commit_count(project) == before

    def test_changed_bytes_under_the_same_name_are_a_new_version(self, project, sample_csv) -> None:
        first, _ = ds_ops.add_dataset(sample_csv, root=project)
        sample_csv.write_text(SAMPLE + "Erin,41,66.0\n", encoding="utf-8", newline="")
        second, sha = ds_ops.add_dataset(sample_csv, root=project)
        assert sha is not None and second.id == first.id
        assert second.fingerprint != first.fingerprint and second.rows == 5
        assert [(h.fingerprint, h.rows, h.location) for h in second.history] == [(first.fingerprint, 4, "sample.csv")]
        assert store.has(project, first.fingerprint)  # the earlier bytes stay
        assert ds_ops.list_datasets(project) == [second]

    def test_a_new_version_clears_a_persons_check(self, project, sample_csv) -> None:
        from latris.repo.yaml_io import dump_model, load_model
        from latris.schema import DatasetLibrary

        ds_ops.add_dataset(sample_csv, root=project)
        paths = ProjectPaths(project)
        library = load_model(DatasetLibrary, paths.data_datasets_yaml)
        library.entries[0].checked = Check(author=HumanActor(name="Ada"))
        dump_model(library, paths.data_datasets_yaml)
        sample_csv.write_text("name\nZed\n", encoding="utf-8")
        changed, _ = ds_ops.add_dataset(sample_csv, root=project)
        assert changed.checked is None


# ---------------------------------------------------------------------------
# List / get / remove
# ---------------------------------------------------------------------------


class TestListGetRemove:
    def test_list_empty(self, project) -> None:
        assert ds_ops.list_datasets(project) == []

    def test_list_empty_when_dataset_library_missing(self, project) -> None:
        (project / "data" / "datasets.yaml").unlink()
        assert ds_ops.list_datasets(project) == []

    def test_get_by_name_and_id(self, project, sample_csv) -> None:
        added, _ = ds_ops.add_dataset(sample_csv, root=project)
        assert ds_ops.get_dataset("SAMPLE", root=project).id == added.id
        assert ds_ops.get_dataset(added.id, root=project).name == "sample"

    def test_get_not_found(self, project) -> None:
        with pytest.raises(ValueError, match="not found"):
            ds_ops.get_dataset("nonexistent", root=project)

    def test_remove_takes_the_registration_and_leaves_the_bytes(self, project, sample_csv) -> None:
        added, _ = ds_ops.add_dataset(sample_csv, root=project)
        removed, sha = ds_ops.remove_dataset(added.id, root=project)
        assert removed.id == added.id and ds_ops.list_datasets(project) == [] and len(sha) == 40
        assert store.has(project, added.fingerprint)

    def test_remove_not_found(self, project) -> None:
        with pytest.raises(ValueError, match="not found"):
            ds_ops.remove_dataset("nonexistent", root=project)


# ---------------------------------------------------------------------------
# Column metadata
# ---------------------------------------------------------------------------


class TestColumnMetadata:
    def test_update_role_and_description(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, root=project)
        updated, _ = ds_ops.update_column_metadata(dataset.id, "name", role="id", root=project)
        assert [c.role for c in updated.columns if c.name == "name"] == ["id"]
        updated, _ = ds_ops.update_column_metadata(dataset.id, "score", description="0-100", root=project)
        assert [c.description for c in updated.columns if c.name == "score"] == ["0-100"]
        assert updated.fingerprint == dataset.fingerprint  # the bytes are never changed

    def test_update_nonexistent_column_fails(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, root=project)
        with pytest.raises(ValueError, match="not found"):
            ds_ops.update_column_metadata(dataset.id, "bogus", role="feature", root=project)


# ---------------------------------------------------------------------------
# Preview and stats, from the store
# ---------------------------------------------------------------------------


class TestPreviewAndStats:  # through the one loader
    def test_preview(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, root=project)
        preview = data_access.preview(dataset.id, root=project)
        assert preview["total_rows"] == 4 and preview["columns"] == ["name", "age", "score"]
        assert len(preview["rows"]) == 4
        page = data_access.preview(dataset.id, offset=1, limit=2, root=project)
        assert len(page["rows"]) == 2 and page["offset"] == 1 and page["total_rows"] == 4

    def test_column_stats(self, project, sample_csv) -> None:
        dataset, _ = ds_ops.add_dataset(sample_csv, root=project)
        stats = data_access.column_stats(dataset.id, "score", root=project)
        assert (stats["name"], stats["count"], stats["nulls"], stats["total"]) == ("score", 3, 1, 4)
        assert stats["mean"] == pytest.approx((85.5 + 92.0 + 78.0) / 3)
