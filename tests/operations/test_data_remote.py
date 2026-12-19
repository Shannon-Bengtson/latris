"""Pushing and pulling the objects a project needs (``operations/data_remote.py``; #361).

Nothing refers to a stored object until recipes and datasets do (#358, #363), so these tests give the
project a referrer of their own: a committed file ``data/needs.txt`` with one fingerprint per line. That
is the extension point the real ones use (``data_remote.REFERRERS``).
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.operations import data_remote
from latris.operations.commit import auto_commit
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from latris.schema.fingerprint import fingerprint_hex
from latris.server.app import create_app

OBJECTS = [b"station,date,rain\nA,2020-01-01,3.2\n", b"x\n" * 50_000, b""]


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _needs(root: Path) -> list[str]:
    listed = root / "data" / "needs.txt"
    return listed.read_text(encoding="utf-8").split() if listed.exists() else []


@pytest.fixture(autouse=True)
def _a_referrer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data_remote, "REFERRERS", [*data_remote.REFERRERS, _needs])


@pytest.fixture
def project(empty_project_root: Path) -> Path:
    """A project that refers to three objects, holds all three, and names a folder remote beside it."""
    root = empty_project_root
    fingerprints = [store.put_bytes(root, data) for data in OBJECTS]
    (root / "data" / "needs.txt").write_text("\n".join(fingerprints) + "\n", encoding="utf-8")
    auto_commit(root, subject="Refer to three objects", paths=[root / "data" / "needs.txt"])
    data_remote.set_remote("../remote", root=root)
    return root


def _clone(project: Path, dest: Path) -> Path:
    """A fresh clone: the project's files, none of its data."""
    git.clone(str(project), dest)
    return dest


def _remote_object(project: Path, fingerprint: str) -> Path:
    hexdigest = fingerprint_hex(fingerprint)
    return project.parent / "remote" / "objects" / hexdigest[:2] / hexdigest[2:]


def _objects(root: Path) -> dict[str, bytes]:
    objects = ProjectPaths(root).store_objects_dir
    return {p.relative_to(objects).as_posix(): p.read_bytes() for p in objects.rglob("*") if p.is_file()}


# ── What a project needs ───────────────────────────────────────────────────────────────────────────────


def test_a_project_that_refers_to_nothing_needs_nothing(empty_project_root: Path) -> None:
    assert data_remote.needed_objects(empty_project_root) == []
    assert data_remote.missing_objects(empty_project_root) == []


def test_needed_objects_are_each_named_once_in_order(project: Path) -> None:
    (project / "data" / "needs.txt").write_text("\n".join([_sha(b"b"), _sha(b"a"), _sha(b"b")]), encoding="utf-8")
    assert data_remote.needed_objects(project) == sorted({_sha(b"a"), _sha(b"b")})


def test_a_referrer_that_names_no_fingerprint_is_refused(project: Path) -> None:
    (project / "data" / "needs.txt").write_text("not-a-fingerprint\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not a fingerprint"):
        data_remote.needed_objects(project)


# ── The remote's name ──────────────────────────────────────────────────────────────────────────────────


def test_the_remote_is_committed_configuration(empty_project_root: Path) -> None:
    root = empty_project_root
    assert data_remote.get_remote(root=root) is None
    remote, sha = data_remote.set_remote("s3://bucket/volunteers", root=root)
    assert sha and remote.location == "s3://bucket/volunteers"
    assert (root / "data" / "remote.yaml").read_text(encoding="utf-8") == "location: s3://bucket/volunteers\n"
    assert git.untracked_files(root) == set() and not git.is_dirty(root)
    assert data_remote.get_remote(root=root) == remote
    again, sha = data_remote.set_remote("s3://bucket/volunteers", root=root)
    assert sha is None and again == remote  # naming it again commits nothing


def test_a_credential_is_never_written(empty_project_root: Path) -> None:
    with pytest.raises(ValueError, match="never a credential"):
        data_remote.set_remote("s3://key:secret@bucket/volunteers", root=empty_project_root)
    with pytest.raises(ValueError) as refused:
        data_remote.set_remote("https://example.org/store?sig=secret", root=empty_project_root)
    assert "secret" not in str(refused.value)
    assert not (empty_project_root / "data" / "remote.yaml").exists()


def test_push_and_pull_without_a_remote_say_how_to_set_one(empty_project_root: Path) -> None:
    for act in (data_remote.push, data_remote.pull):
        with pytest.raises(ValueError, match="latris data remote set"):
            act(root=empty_project_root)


# ── Push and pull ──────────────────────────────────────────────────────────────────────────────────────


def test_push_then_pull_into_a_fresh_clone_reproduces_every_object(project: Path, tmp_path: Path) -> None:
    pushed = data_remote.push(root=project)
    assert pushed.ok and pushed.needed == 3 and len(pushed.copied) == 3 and pushed.already_there == 0

    clone = _clone(project, tmp_path / "clone")
    assert _objects(clone) == {}
    assert data_remote.missing_objects(clone) == data_remote.needed_objects(project)

    pulled = data_remote.pull(root=clone)
    assert pulled.ok and sorted(pulled.copied) == data_remote.needed_objects(project)
    assert _objects(clone) == _objects(project)
    assert sorted(_objects(clone).values()) == sorted(OBJECTS)
    assert store.verify_all(clone).ok and data_remote.missing_objects(clone) == []
    assert not ProjectPaths(clone).store_tmp_dir.exists() or not list(ProjectPaths(clone).store_tmp_dir.iterdir())


def test_a_second_push_and_a_second_pull_copy_nothing(project: Path, tmp_path: Path) -> None:
    data_remote.push(root=project)
    before = {p: p.stat().st_mtime_ns for p in (project.parent / "remote").rglob("*") if p.is_file()}
    again = data_remote.push(root=project)
    assert again.ok and again.copied == [] and again.already_there == 3
    assert {p: p.stat().st_mtime_ns for p in (project.parent / "remote").rglob("*") if p.is_file()} == before

    clone = _clone(project, tmp_path / "clone")
    data_remote.pull(root=clone)
    again = data_remote.pull(root=clone)
    assert again.ok and again.copied == [] and again.already_there == 3


def test_push_sends_only_what_the_remote_lacks(project: Path) -> None:
    data_remote.push(root=project)
    new = store.put_bytes(project, b"a fourth object")
    with open(project / "data" / "needs.txt", "a", encoding="utf-8") as fh:
        fh.write(new + "\n")
    pushed = data_remote.push(root=project)
    assert pushed.copied == [new] and pushed.already_there == 3


def test_push_leaves_alone_what_the_project_does_not_refer_to(project: Path) -> None:
    stray = store.put_bytes(project, b"in the store, referred to by nothing")
    data_remote.push(root=project)
    assert not _remote_object(project, stray).exists()


def test_an_object_corrupted_on_the_remote_is_refused_on_pull(project: Path, tmp_path: Path) -> None:
    data_remote.push(root=project)
    bad = _sha(OBJECTS[0])
    _remote_object(project, bad).write_bytes(b"changed on the remote")

    clone = _clone(project, tmp_path / "clone")
    pulled = data_remote.pull(root=clone)
    assert not pulled.ok
    assert [r.fingerprint for r in pulled.refused] == [bad]
    assert "changed on the remote" not in pulled.refused[0].message
    assert sorted(pulled.copied) == sorted(_sha(d) for d in OBJECTS[1:])  # the sound ones still arrive
    assert not store.has(clone, bad)
    assert b"changed on the remote" not in _objects(clone).values()
    assert not list(ProjectPaths(clone).store_tmp_dir.iterdir())  # nothing partial is left
    assert data_remote.missing_objects(clone) == [bad]


def test_an_object_corrupted_here_is_refused_on_push(project: Path) -> None:
    bad = _sha(OBJECTS[0])
    obj = store.path(project, bad)
    os.chmod(obj, stat.S_IRUSR | stat.S_IWUSR)
    obj.write_bytes(b"changed here")
    pushed = data_remote.push(root=project)
    assert not pushed.ok and [r.fingerprint for r in pushed.refused] == [bad]
    assert len(pushed.copied) == 2
    assert not _remote_object(project, bad).exists()
    assert not list((project.parent / "remote" / "tmp").iterdir())


def test_an_object_neither_side_holds_is_missing(project: Path, tmp_path: Path) -> None:
    gone = _sha(b"referred to, held nowhere")
    with open(project / "data" / "needs.txt", "a", encoding="utf-8") as fh:
        fh.write(gone + "\n")
    auto_commit(project, subject="Refer to a fourth", paths=[project / "data" / "needs.txt"])
    pushed = data_remote.push(root=project)
    assert not pushed.ok and pushed.missing == [gone] and len(pushed.copied) == 3

    clone = _clone(project, tmp_path / "clone")
    pulled = data_remote.pull(root=clone)
    assert not pulled.ok and pulled.missing == [gone] and len(pulled.copied) == 3


def test_a_url_remote_round_trips_through_the_filesystem_library(project: Path, tmp_path: Path) -> None:
    fsspec = pytest.importorskip("fsspec")
    data_remote.set_remote("memory://latris-test-remote/volunteers", root=project)
    try:
        assert len(data_remote.push(root=project).copied) == 3
        clone = _clone(project, tmp_path / "clone")
        assert data_remote.pull(root=clone).ok
        assert _objects(clone) == _objects(project)
    finally:
        fsspec.filesystem("memory").rm("memory://latris-test-remote", recursive=True)


# ── The commands and the routes ────────────────────────────────────────────────────────────────────────


def test_status_says_what_the_project_needs_and_what_is_missing(project: Path, tmp_path: Path) -> None:
    data_remote.push(root=project)
    here = TestClient(create_app(project_root=project)).get("/api/data/store").json()
    assert here["needed"] == 3 and here["missing"] == [] and here["objects"] == 3

    clone = _clone(project, tmp_path / "clone")
    client = TestClient(create_app(project_root=clone))
    there = client.get("/api/data/store").json()
    assert there["needed"] == 3 and there["missing"] == data_remote.needed_objects(project) and there["objects"] == 0

    pulled = client.post("/api/data/pull", json={})
    assert pulled.status_code == 200, pulled.text
    assert pulled.json()["ok"] is True and len(pulled.json()["copied"]) == 3
    assert client.get("/api/data/store").json()["missing"] == []


def test_the_remote_routes(empty_project_root: Path) -> None:
    client = TestClient(create_app(project_root=empty_project_root))
    assert client.get("/api/data/remote").json() == {"location": None, "kind": None}
    none_yet = client.post("/api/data/push", json={})
    assert none_yet.status_code == 422 and "data remote set" in none_yet.json()["detail"]

    made = client.put("/api/data/remote", json={"location": "../remote"})
    assert made.status_code == 200, made.text
    assert made.json()["result"] == {"location": "../remote", "kind": "folder"} and made.json()["commit_sha"]
    assert client.get("/api/data/remote").json() == {"location": "../remote", "kind": "folder"}

    refused = client.put("/api/data/remote", json={"location": "https://user:pw@example.org/store"})
    assert refused.status_code == 422 and "never a credential" in refused.json()["detail"]
    assert "pw" not in refused.text  # what was refused isn't repeated
    assert client.get("/api/data/remote").json()["location"] == "../remote"

    pushed = client.post("/api/data/push", json={})
    assert pushed.status_code == 200
    assert pushed.json() == {"ok": True, "remote": "../remote", "needed": 0, "copied": [], "already_there": 0,
                             "missing": [], "refused": []}


def test_the_commands_and_their_exit_codes(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()
    monkeypatch.chdir(project)
    shown = runner.invoke(cli, ["data", "remote", "show"])
    assert shown.exit_code == 0 and "../remote" in shown.output and "folder" in shown.output
    pushed = runner.invoke(cli, ["--json", "data", "push"])
    assert pushed.exit_code == 0, pushed.output
    assert len(json.loads(pushed.output)["result"]["copied"]) == 3

    bad = _sha(OBJECTS[0])
    _remote_object(project, bad).write_bytes(b"changed on the remote")
    clone = _clone(project, tmp_path / "clone")
    monkeypatch.chdir(clone)
    status = runner.invoke(cli, ["data", "store", "status"])
    assert status.exit_code == 0 and "3 missing here" in status.output
    pulled = runner.invoke(cli, ["data", "pull"])
    assert pulled.exit_code == 1
    flat = pulled.output.replace("\n", "")
    assert "pulled 2 objects" in flat and "refused" in flat and bad in flat
    assert "changed on the remote" not in pulled.output

    set_ = runner.invoke(cli, ["data", "remote", "set", "s3://key:secret@bucket/x"])
    assert set_.exit_code != 0 and "never a credential" in set_.output.replace("\n", " ")
    assert "secret" not in set_.output  # what was refused isn't repeated


def test_no_remote_is_said_plainly(empty_project_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(empty_project_root)
    runner = CliRunner()
    assert "no remote" in runner.invoke(cli, ["data", "remote", "show"]).output
    push = runner.invoke(cli, ["data", "push"])
    assert push.exit_code != 0 and "data remote set" in push.output.replace("\n", " ")
