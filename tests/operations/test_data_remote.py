"""Pushing and pulling the objects a project needs (``operations/data_remote.py``; #361).

Most of these tests give the project a referrer of their own, so they can name any objects: a committed
file ``data/needs.txt`` with one fingerprint per line, read from the current commit as the real ones are.
That is the extension point the real ones use (``data_remote.REFERRERS``). The last section runs a real
recipe, whose run records are the referrer Latris has today.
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


NEEDS = "data/needs.txt"


def _needs(commit: data_remote.Committed) -> list[str]:
    return (commit.read_text(NEEDS) or "").split()


def _refer_to(root: Path, fingerprints: list[str], *, commit: bool = True) -> None:
    """Make ``data/needs.txt`` name *fingerprints*, and commit it (unless told to leave it uncommitted)."""
    (root / NEEDS).write_text("".join(f"{fp}\n" for fp in fingerprints), encoding="utf-8")
    if commit:
        auto_commit(root, subject="Refer to stored objects", paths=[root / NEEDS])


@pytest.fixture(autouse=True)
def _a_referrer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data_remote, "REFERRERS", [*data_remote.REFERRERS, _needs])


@pytest.fixture
def project(empty_project_root: Path) -> Path:
    """A project that refers to three objects, holds all three, and names a folder remote beside it."""
    root = empty_project_root
    fingerprints = [store.put_bytes(root, data) for data in OBJECTS]
    _refer_to(root, fingerprints)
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
    _refer_to(project, [_sha(b"b"), _sha(b"a"), _sha(b"b")])
    assert data_remote.needed_objects(project) == sorted({_sha(b"a"), _sha(b"b")})


def test_a_referrer_that_names_no_fingerprint_is_refused(project: Path) -> None:
    _refer_to(project, ["not-a-fingerprint"])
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


def test_setting_the_remote_always_leaves_it_committed(empty_project_root: Path) -> None:
    """``remote set`` says "unchanged" only when the commit already names this remote: a file written by
    hand, edited, or unreadable is written again and committed."""
    root = empty_project_root
    file = root / "data" / "remote.yaml"

    file.write_text("location: ../by-hand\n", encoding="utf-8")  # never committed
    remote, sha = data_remote.set_remote("../by-hand", root=root)
    assert sha and not git.is_dirty(root) and git.show_file(root, "HEAD", "data/remote.yaml") == "location: ../by-hand\n"

    file.write_text("location: ../edited\n", encoding="utf-8")  # committed as one thing, edited to another
    remote, sha = data_remote.set_remote("../edited", root=root)
    assert sha and not git.is_dirty(root) and data_remote.get_remote(root=root) == remote

    file.write_text("location: ../drifted\n", encoding="utf-8")  # setting it back to what the commit says
    remote, sha = data_remote.set_remote("../edited", root=root)
    assert sha is None and not git.is_dirty(root) and file.read_text(encoding="utf-8") == "location: ../edited\n"

    for broken in ("location: [not, a, place\n", "password: hunter2\n", ""):
        file.write_text(broken, encoding="utf-8")
        remote, _ = data_remote.set_remote("../mended", root=root)
        assert not git.is_dirty(root) and data_remote.get_remote(root=root) == remote
        assert git.show_file(root, "HEAD", "data/remote.yaml") == "location: ../mended\n"
        data_remote.set_remote("../edited", root=root)

    file.unlink()  # deleted and not committed
    remote, sha = data_remote.set_remote("../edited", root=root)
    assert sha is None and not git.is_dirty(root) and data_remote.get_remote(root=root) == remote


def test_a_credential_is_never_written(empty_project_root: Path) -> None:
    with pytest.raises(ValueError, match="never a credential"):
        data_remote.set_remote("s3://key:secret@bucket/volunteers", root=empty_project_root)
    with pytest.raises(ValueError) as refused:
        data_remote.set_remote("https://example.org/store?sig=secret", root=empty_project_root)
    assert "secret" not in str(refused.value)
    assert not (empty_project_root / "data" / "remote.yaml").exists()


@pytest.mark.parametrize("location", ["s3://?sig=topsecret", "s3://#access_token=topsecret", "s3://[topsecret",
                                      "x://key:topsecret@"])
def test_a_malformed_url_carrying_a_key_is_refused_without_repeating_it(
    location: str, empty_project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError) as refused:
        data_remote.set_remote(location, root=empty_project_root)
    assert "topsecret" not in str(refused.value)
    assert not (empty_project_root / "data" / "remote.yaml").exists()
    monkeypatch.chdir(empty_project_root)
    said = CliRunner().invoke(cli, ["data", "remote", "set", location])
    assert said.exit_code != 0 and "topsecret" not in said.output


@pytest.mark.parametrize("written", ["s3://key:topsecret@bucket/x", "https://example.org/store?sig=topsecret",
                                     "s3://?sig=topsecret"])
def test_a_key_written_into_the_file_by_hand_is_never_repeated(
    written: str, empty_project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same fault one step along: a remote file edited by hand to carry a key was refused when read,
    with the value quoted in the error, on the command line and from the route."""
    root = empty_project_root
    (root / "data").mkdir(exist_ok=True)
    (root / "data" / "remote.yaml").write_text(f'location: "{written}"\n', encoding="utf-8")
    for act in (data_remote.get_remote, data_remote.push, data_remote.pull):
        with pytest.raises(ValueError, match="never a credential") as refused:
            act(root=root)
        assert "topsecret" not in str(refused.value) and "latris data remote set" in str(refused.value)
    monkeypatch.chdir(root)
    runner = CliRunner()
    for command in (["data", "remote", "show"], ["--json", "data", "remote", "show"], ["data", "push"], ["data", "pull"]):
        said = runner.invoke(cli, command)
        assert said.exit_code != 0 and "topsecret" not in said.output, command
    answer = TestClient(create_app(project_root=root)).get("/api/data/remote")
    assert answer.status_code == 422 and "topsecret" not in answer.text


@pytest.mark.parametrize(
    "text",
    [
        b'location: "s3://key:topsecret@bucket/x\n',  # a quote never closed
        b"location: s3://key:topsecret@ bucket/x: [\n",  # not a mapping YAML can read
        b"- s3://key:topsecret@bucket/x\n",  # a list, not a remote
        b"location: {user: key, password: topsecret}\n",  # a mapping where a place belongs
        b"location: ../remote\nsig: topsecret\n",  # a field a remote doesn't have
        b"location: s3://bucket/x\n\xff\xfe topsecret\n",  # not text
    ],
    ids=["open-quote", "bad-mapping", "list", "nested", "extra-field", "not-text"],
)
def test_a_remote_file_that_cannot_be_read_is_refused_without_repeating_any_of_it(
    text: bytes, empty_project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second review: a file that isn't YAML was refused with the parser's message, which quotes the
    line it stopped at, key and all. Whatever is wrong with the file, nothing of it is repeated."""
    root = empty_project_root
    (root / "data").mkdir(exist_ok=True)
    (root / "data" / "remote.yaml").write_bytes(text)
    for act in (data_remote.get_remote, data_remote.push, data_remote.pull):
        with pytest.raises(ValueError, match="latris data remote set") as refused:
            act(root=root)
        assert "topsecret" not in str(refused.value) and "key" not in str(refused.value)
        chain = refused.value.__cause__ or (None if refused.value.__suppress_context__ else refused.value.__context__)
        assert chain is None  # no earlier error rides along to be printed with its quoted line
    monkeypatch.chdir(root)
    runner = CliRunner()
    for command in (["data", "remote", "show"], ["--json", "data", "remote", "show"], ["data", "push"], ["data", "pull"]):
        said = runner.invoke(cli, command)
        assert said.exit_code != 0 and "topsecret" not in said.output, command
    answer = TestClient(create_app(project_root=root)).get("/api/data/remote")
    assert answer.status_code == 422 and "topsecret" not in answer.text
    # Naming the remote again puts it right.
    data_remote.set_remote("../remote", root=root)
    assert data_remote.get_remote(root=root).location == "../remote"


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
    _refer_to(project, [*data_remote.needed_objects(project), new])
    pushed = data_remote.push(root=project)
    assert pushed.copied == [new] and pushed.already_there == 3


def test_what_is_needed_is_read_from_the_commit_not_the_working_files(project: Path, tmp_path: Path) -> None:
    """An edit nobody has committed sends no data anywhere, and asks for none."""
    committed = data_remote.needed_objects(project)
    uncommitted = store.put_bytes(project, b"named only in an edit that isn't committed")
    _refer_to(project, [*committed, uncommitted], commit=False)
    assert data_remote.needed_objects(project) == committed
    pushed = data_remote.push(root=project)
    assert sorted(pushed.copied) == committed and pushed.needed == 3
    assert not _remote_object(project, uncommitted).exists()

    # The other way: a reference deleted in the working files, still in the commit, is still needed.
    (project / NEEDS).unlink()
    assert data_remote.needed_objects(project) == committed
    # And a file the commit never had gives nothing.
    assert data_remote.Committed(project).read_text("data/absent.txt") is None
    assert {"data/needs.txt", "data/remote.yaml"} <= set(data_remote.Committed(project).files("data"))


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
    _refer_to(project, [*data_remote.needed_objects(project), gone])
    pushed = data_remote.push(root=project)
    assert not pushed.ok and pushed.missing == [gone] and len(pushed.copied) == 3

    clone = _clone(project, tmp_path / "clone")
    pulled = data_remote.pull(root=clone)
    assert not pulled.ok and pulled.missing == [gone] and len(pulled.copied) == 3


def test_a_push_from_a_copy_without_the_object_checks_what_the_remote_holds(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second review, round 2. A copy of the project that doesn't hold an object can't tell the
    remote its length, and a file under the object's name used to count as the object whatever it was:
    with part of an object left on the remote, a push from such a copy said all was well while neither
    side held the object. What the remote holds is now read and hashed first."""
    assert data_remote.push(root=project).ok
    clone = _clone(project, tmp_path / "clone")  # the project's files, none of its data
    whole = data_remote.push(root=clone)
    assert whole.ok and whole.already_there == 3 and whole.copied == [] and whole.missing == []
    assert _objects(clone) == {}  # reading the remote to check it keeps nothing here

    cut = _sha(OBJECTS[1])
    _remote_object(project, cut).write_bytes(OBJECTS[1][:1000])  # part of it, as a failed move leaves
    pushed = data_remote.push(root=clone)
    assert not pushed.ok and pushed.missing == [cut] and pushed.already_there == 2 and pushed.refused == []
    _remote_object(project, cut).write_bytes(b"x" * len(OBJECTS[1]))  # the right length, other bytes
    assert data_remote.push(root=clone).missing == [cut]

    monkeypatch.chdir(clone)
    said = CliRunner().invoke(cli, ["--json", "data", "push"])
    assert said.exit_code == 1, said.output
    answer = json.loads(said.output)["result"]
    assert answer["ok"] is False and answer["missing"] == [cut] and answer["already_there"] == 2
    plain = CliRunner().invoke(cli, ["data", "push"])
    assert plain.exit_code == 1 and cut in plain.output.replace("\n", "")

    # The copy that holds the object puts a part right (it tells a part by its length), and then the
    # other's push is well again.
    _remote_object(project, cut).write_bytes(OBJECTS[1][:1000])
    assert data_remote.push(root=project).copied == [cut]
    assert data_remote.push(root=clone).ok


def test_a_push_without_the_object_checks_a_url_remote_too(project: Path, tmp_path: Path) -> None:
    fsspec = pytest.importorskip("fsspec")
    data_remote.set_remote("memory://latris-test-unheld/volunteers", root=project)
    try:
        assert data_remote.push(root=project).ok
        clone = _clone(project, tmp_path / "clone")
        assert data_remote.push(root=clone).already_there == 3
        cut = _sha(OBJECTS[1])
        hexdigest = fingerprint_hex(cut)
        memory = fsspec.filesystem("memory")
        with memory.open(f"/latris-test-unheld/volunteers/objects/{hexdigest[:2]}/{hexdigest[2:]}", "wb") as out:
            out.write(OBJECTS[1][:1000])
        pushed = data_remote.push(root=clone)
        assert not pushed.ok and pushed.missing == [cut] and pushed.already_there == 2
    finally:
        fsspec.filesystem("memory").rm("memory://latris-test-unheld", recursive=True)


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
    needed = sorted(_sha(data) for data in OBJECTS)  # which objects, by name, not only how many
    here = TestClient(create_app(project_root=project)).get("/api/data/store").json()
    assert here["needed"] == needed and here["missing"] == [] and here["objects"] == 3

    clone = _clone(project, tmp_path / "clone")
    client = TestClient(create_app(project_root=clone))
    there = client.get("/api/data/store").json()
    assert there["needed"] == needed and there["missing"] == needed and there["objects"] == 0

    # One object arrives by hand: the commit still needs all three, and two are missing.
    store.put_bytes(clone, OBJECTS[0])
    partly = client.get("/api/data/store").json()
    assert partly["needed"] == needed and partly["missing"] == sorted(_sha(data) for data in OBJECTS[1:])

    assert data_remote.pull(root=clone).ok
    after = client.get("/api/data/store").json()
    assert after["needed"] == needed and after["missing"] == []


def test_the_remote_can_be_read_through_the_api_and_changed_only_by_command(empty_project_root: Path) -> None:
    """Showing the remote reaches nowhere, so it has a route. Setting it, pushing and pulling make the
    machine reach a place the caller names: commands only, until #403 is answered."""
    client = TestClient(create_app(project_root=empty_project_root))
    assert client.get("/api/data/remote").json() == {"location": None, "kind": None}
    data_remote.set_remote("../remote", root=empty_project_root)
    assert client.get("/api/data/remote").json() == {"location": "../remote", "kind": "folder"}

    for method, path in (("PUT", "/api/data/remote"), ("POST", "/api/data/remote"), ("POST", "/api/data/push"),
                         ("POST", "/api/data/pull")):
        refused = client.request(method, path, json={"location": "../elsewhere"})
        assert refused.status_code in (404, 405), (method, path, refused.status_code)
    assert data_remote.get_remote(root=empty_project_root).location == "../remote"
    assert not (empty_project_root.parent / "elsewhere").exists()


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
    said = status.output.replace("\n", "")
    assert all(f"{_sha(data)}  missing" in said for data in OBJECTS)  # each needed object, and that it isn't here
    pulled = runner.invoke(cli, ["data", "pull"])
    assert pulled.exit_code == 1
    flat = pulled.output.replace("\n", "")
    assert "pulled 2 objects" in flat and "refused" in flat and bad in flat
    assert "changed on the remote" not in pulled.output
    said = runner.invoke(cli, ["data", "store", "status"]).output.replace("\n", "")  # two arrived, one was refused
    assert "1 missing here" in said and f"{bad}  missing" in said
    assert all(f"{_sha(data)}  here" in said for data in OBJECTS[1:])

    made = runner.invoke(cli, ["--json", "data", "remote", "set", "../other"])
    assert made.exit_code == 0, made.output
    assert json.loads(made.output)["result"] == {"location": "../other", "kind": "folder"}
    assert json.loads(made.output)["commit_sha"]
    set_ = runner.invoke(cli, ["data", "remote", "set", "s3://key:secret@bucket/x"])
    assert set_.exit_code != 0 and "never a credential" in set_.output.replace("\n", " ")
    assert "secret" not in set_.output  # what was refused isn't repeated


def test_no_remote_is_said_plainly(empty_project_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(empty_project_root)
    runner = CliRunner()
    assert "no remote" in runner.invoke(cli, ["data", "remote", "show"]).output
    push = runner.invoke(cli, ["data", "push"])
    assert push.exit_code != 0 and "data remote set" in push.output.replace("\n", " ")


# ── An object is fetched when it is read, and the local store is kept under a size (#379) ───────────────


@pytest.fixture
def clone(project: Path, tmp_path: Path) -> Path:
    """A fresh clone of a project whose three objects are all on the remote: its files, none of its data."""
    assert data_remote.push(root=project).ok
    return _clone(project, tmp_path / "clone")


def test_reading_an_object_that_is_not_here_fetches_it_from_the_remote(clone: Path) -> None:
    wanted = _sha(OBJECTS[1])
    assert data_remote.ensure(clone, [wanted]) == [wanted]
    assert store.path(clone, wanted).read_bytes() == OBJECTS[1]
    store.verify(clone, wanted)
    assert data_remote.missing_objects(clone) == sorted(_sha(data) for data in (OBJECTS[0], OBJECTS[2]))
    assert data_remote.ensure(clone, [wanted]) == []  # it is here now: nothing is fetched twice


def test_an_object_changed_on_the_remote_is_refused_when_read_and_no_part_of_it_is_kept(clone: Path) -> None:
    wanted = _sha(OBJECTS[1])
    target = _remote_object(clone, wanted)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    target.write_bytes(OBJECTS[1][:-1] + b"!")
    with pytest.raises(store.CorruptObjectError) as refused:
        data_remote.ensure(clone, [wanted])
    assert refused.value.fingerprint == wanted
    assert not store.has(clone, wanted) and _objects(clone) == {}
    assert list(ProjectPaths(clone).store_tmp_dir.iterdir()) == []


def test_a_fetch_cut_short_leaves_no_part_of_the_object(clone: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from latris.repo import store_remote

    def cut(path: Path):
        yield OBJECTS[1][:10]
        raise OSError("the connection dropped")

    monkeypatch.setattr(store_remote, "_blocks", cut)
    with pytest.raises(store_remote.RemoteError, match="can't read the remote '../remote'"):
        data_remote.ensure(clone, [_sha(OBJECTS[1])])
    assert _objects(clone) == {} and list(ProjectPaths(clone).store_tmp_dir.iterdir()) == []


def test_with_no_remote_a_missing_object_fails_as_before_naming_it(empty_project_root: Path) -> None:
    wanted = _sha(b"never stored")
    with pytest.raises(store.MissingObjectError) as missing:
        data_remote.ensure(empty_project_root, [wanted])
    assert missing.value.fingerprint == wanted and wanted in str(missing.value)


def test_an_object_the_remote_lacks_too_is_missing_by_name(clone: Path) -> None:
    wanted = _sha(b"on neither side")
    with pytest.raises(store.MissingObjectError) as missing:
        data_remote.ensure(clone, [wanted])
    assert missing.value.fingerprint == wanted


def test_a_remote_that_cannot_be_used_is_said_as_the_remotes_failure(clone: Path) -> None:
    from latris.repo import store_remote

    ProjectPaths(clone).data_remote_yaml.write_text("location: [not, a, place]\n", encoding="utf-8")
    with pytest.raises(store_remote.RemoteError, match="data remote set"):
        data_remote.ensure(clone, [_sha(OBJECTS[0])])


@pytest.mark.parametrize(("written", "size"), [
    ("1234", 1234), ("500MB", 500_000_000), ("20 GB", 20_000_000_000), ("1.5tb", 1_500_000_000_000),
    ("2KiB", 2048), ("3MiB", 3 * 1024**2), ("1GiB", 1024**3), ("1TiB", 1024**4), ("7kb", 7000), ("0", 0),
    ("0.5KB", 500), ("1.9", 1),  # part of a byte is no byte
    ("9007199254740993", 9007199254740993), ("0.1TB", 100_000_000_000),  # exact: never through a float
    ("9" * 400, int("9" * 400)), ("1" + "0" * 400 + ".5GB", (10**400 * 2 + 1) * 500_000_000),
])
def test_the_limit_is_a_number_of_bytes_or_a_number_with_a_unit(
    written: str, size: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LATRIS_STORE_LIMIT", written)
    assert data_remote.store_limit() == size


def test_no_limit_unless_one_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LATRIS_STORE_LIMIT", raising=False)
    assert data_remote.store_limit() is None
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "  ")
    assert data_remote.store_limit() is None


@pytest.mark.parametrize("written", ["lots", "-5", "5 parsecs", "GB", "1e9", "5GB extra"])
def test_a_limit_that_is_not_a_size_is_refused_in_words(written: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATRIS_STORE_LIMIT", written)
    with pytest.raises(ValueError, match="LATRIS_STORE_LIMIT is .* isn't a size.*20GB"):
        data_remote.store_limit()


def _used_in_order(root: Path, fingerprints: list[str]) -> None:
    for when, fp in enumerate(fingerprints, start=1_000):
        os.utime(store.path(root, fp), (when, when))


def test_without_a_limit_nothing_is_ever_removed(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LATRIS_STORE_LIMIT", raising=False)
    assert data_remote.push(root=project).ok
    before = _objects(project)
    assert data_remote.make_room(project) == [] and _objects(project) == before


def test_an_object_that_was_never_pushed_is_never_removed(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The store stays over its limit rather than lose bytes nothing else holds."""
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "0")
    before = _objects(project)
    assert data_remote.make_room(project) == [] and _objects(project) == before  # nothing is on the remote
    unpushed = store.put_bytes(project, b"made since the push" * 10)
    _refer_to(project, [*(_sha(data) for data in OBJECTS[:2])])  # the commit no longer names the third
    assert data_remote.push(root=project).ok  # sends the two the commit names
    removed = data_remote.make_room(project)
    assert sorted(removed) == sorted(_sha(data) for data in OBJECTS[:2])
    assert store.has(project, unpushed) and store.has(project, _sha(OBJECTS[2]))  # neither was ever pushed
    assert store.path(project, unpushed).read_bytes() == b"made since the push" * 10


def test_an_object_whose_copy_on_the_remote_has_changed_is_never_removed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same length under its name proves nothing: the remote's copy is read and hashed before the one
    here goes, so a damaged remote can't cost the only good bytes."""
    assert data_remote.push(root=project).ok
    small, big, empty = (_sha(data) for data in OBJECTS)
    target = _remote_object(project, big)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    target.write_bytes(OBJECTS[1][:-1] + b"!")  # as long as the object, and not the object
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "0")
    assert sorted(data_remote.make_room(project)) == sorted([small, empty])
    assert store.path(project, big).read_bytes() == OBJECTS[1]
    store.verify(project, big)


def test_an_object_the_remote_cannot_be_read_for_is_never_removed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from latris.repo import store_remote

    assert data_remote.push(root=project).ok
    before = _objects(project)
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "0")
    monkeypatch.setattr(store_remote, "_blocks", lambda path: (_ for _ in ()).throw(OSError(5, "Input/output error")))
    assert data_remote.make_room(project) == [] and _objects(project) == before


def test_a_part_of_an_object_on_the_remote_does_not_let_the_object_go(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert data_remote.push(root=project).ok
    big = _sha(OBJECTS[1])
    target = _remote_object(project, big)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    target.write_bytes(OBJECTS[1][:100])  # a file of another length under its name: not the object
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "0")
    assert big not in data_remote.make_room(project)
    assert store.has(project, big)


def test_room_is_made_from_the_objects_used_longest_ago_and_never_from_the_ones_being_read(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert data_remote.push(root=project).ok
    small, big, empty = (_sha(data) for data in OBJECTS)
    _used_in_order(project, [big, small, empty])
    monkeypatch.setenv("LATRIS_STORE_LIMIT", str(len(OBJECTS[0])))
    # The one being read stays, though it was used longest ago and alone is over the limit.
    assert data_remote.make_room(project, keep=[big]) == [small, empty]
    assert store.has(project, big)
    assert data_remote.make_room(project) == [big]
    assert data_remote.store_limit() >= store.status(project).total_bytes


def test_nothing_is_removed_when_no_remote_is_set_or_it_cannot_be_reached(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from latris.repo import store_remote

    assert data_remote.push(root=project).ok
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "0")
    before = _objects(project)

    def unreachable(*_a: object, **_kw: object) -> bool:
        raise store_remote.RemoteError("the remote is away")

    monkeypatch.setattr(store_remote._FolderRemote, "has", unreachable)
    assert data_remote.make_room(project) == [] and _objects(project) == before
    monkeypatch.undo()
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "0")
    ProjectPaths(project).data_remote_yaml.unlink()
    assert data_remote.make_room(project) == [] and _objects(project) == before


def test_fetching_past_the_limit_makes_room_but_keeps_everything_asked_for_together(
    clone: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    small, big, empty = (_sha(data) for data in OBJECTS)
    monkeypatch.setenv("LATRIS_STORE_LIMIT", str(len(OBJECTS[1])))
    assert data_remote.ensure(clone, [small]) == [small]
    assert data_remote.ensure(clone, [big]) == [big]  # past the limit now: the one read before goes
    assert not store.has(clone, small) and store.has(clone, big)
    assert sorted(data_remote.ensure(clone, [small, big])) == [small]  # read together: both stay, over the limit
    assert store.has(clone, small) and store.has(clone, big)
    assert store.path(clone, small).read_bytes() == OBJECTS[0]


def test_status_shows_the_limit_and_the_use(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()
    monkeypatch.chdir(project)
    monkeypatch.delenv("LATRIS_STORE_LIMIT", raising=False)
    total = sum(len(data) for data in OBJECTS)
    plain = runner.invoke(cli, ["--json", "data", "store", "status"])
    assert json.loads(plain.output)["result"]["limit_bytes"] is None
    assert "LATRIS_STORE_LIMIT" not in runner.invoke(cli, ["data", "store", "status"]).output
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "1GB")
    result = json.loads(runner.invoke(cli, ["--json", "data", "store", "status"]).output)["result"]
    assert result["limit_bytes"] == 1_000_000_000 and result["total_bytes"] == total
    said = runner.invoke(cli, ["data", "store", "status"]).output.replace("\n", " ")
    assert "kept under 953.7 MB on this machine (LATRIS_STORE_LIMIT)" in said and "over" not in said
    with TestClient(create_app(project_root=project)) as client:
        assert client.get("/api/data/store").json()["limit_bytes"] == 1_000_000_000
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "10")
    over = runner.invoke(cli, ["data", "store", "status"]).output.replace("\n", " ")
    assert "kept under 10 bytes" in over and "over" in over
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "plenty")
    bad = runner.invoke(cli, ["data", "store", "status"])
    assert bad.exit_code == 2 and "isn't a size" in bad.output.replace("\n", " ")


def test_a_remote_that_fails_during_a_push_is_said_in_latris_words_with_no_traceback(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from latris.repo import store_remote

    def full(*_a: object, **_kw: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store_remote, "atomic_replace", full)
    monkeypatch.chdir(project)
    pushed = CliRunner().invoke(cli, ["data", "push"])
    flat = " ".join(pushed.output.split())
    assert pushed.exit_code == 1, pushed.output
    assert "can't write to the remote '../remote'" in flat and "No space left on device" in flat
    assert "Traceback" not in pushed.output and not isinstance(pushed.exception, OSError)
    assert [p for p in (project.parent / "remote").rglob("*") if p.is_file()] == []  # no object, no part


# ── A part of an object left on the remote ─────────────────────────────────────────────────────────────


def test_a_part_left_under_an_objects_name_is_not_already_there_and_a_push_mends_it(project: Path) -> None:
    """The second review: a push asked only whether a file was under the object's name, so part of an
    object left there by a failed write was "already there" for good. A push now tells the remote the
    object's length, and writes the whole object over a file of another length."""
    fingerprints = sorted(data_remote.needed_objects(project))
    assert data_remote.push(root=project).ok
    big = _sha(OBJECTS[1])
    target = _remote_object(project, big)
    target.write_bytes(OBJECTS[1][:1000])  # as a move that stopped part-way would leave it

    again = data_remote.push(root=project)

    assert again.ok and again.copied == [big] and again.already_there == len(fingerprints) - 1
    assert target.read_bytes() == OBJECTS[1]
    assert data_remote.push(root=project).copied == []


def test_a_push_after_a_write_that_could_not_be_mended_sends_the_object_again(
    empty_project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a URL remote: the move stops part-way, the mending write fails, and nothing can be removed. The
    push says so. Once the place can be written to, the next push sends the whole object, and never calls
    the part "already there"."""
    fsspec = pytest.importorskip("fsspec")
    from latris.repo import store_remote

    root = empty_project_root
    data = OBJECTS[1]
    fp = store.put_bytes(root, data)
    _refer_to(root, [fp])
    location = "memory://remote-after-a-failed-mending"
    data_remote.set_remote(location, root=root)
    memory = fsspec.filesystem("memory")
    target = "/".join((location.removeprefix("memory:/"), "objects", fingerprint_hex(fp)[:2], fingerprint_hex(fp)[2:]))
    real_open, real_mv, real_rm = memory.open, memory.mv, memory.rm
    state = {"down": True, "writes": 0}
    removed: list[str] = []

    def mv(source: str, dest: str, **kw: object) -> None:
        if not state["down"]:
            return real_mv(source, dest, **kw)
        with real_open(dest, "wb") as out:  # a move that copies, then deletes, and stops part-way
            out.write(data[:1000])
        raise OSError("the copy stopped")

    def open_(path: str, mode: str = "rb", **kw: object):
        if state["down"] and mode == "wb" and "/objects/" in path:
            raise OSError("no room left")
        return real_open(path, mode, **kw)

    def rm(path: str, **kw: object) -> None:
        removed.append(path)
        if state["down"] and "/objects/" in path:
            raise OSError("can't remove")
        return real_rm(path, **kw)

    cls = type(memory)
    monkeypatch.setattr(cls, "mv", lambda self, s, d, **kw: mv(s, d, **kw))
    monkeypatch.setattr(cls, "open", lambda self, path, mode="rb", **kw: open_(path, mode, **kw))
    monkeypatch.setattr(cls, "rm", lambda self, path, **kw: rm(path, **kw))
    try:
        with pytest.raises(store_remote.RemoteError, match="the copy stopped"):
            data_remote.push(root=root)
        assert not [path for path in removed if "/objects/" in path]
        with real_open(target, "rb") as left:
            assert left.read() == data[:1000]  # part of the object is under its name

        state["down"] = False  # the place can be written to again
        again = data_remote.push(root=root)
        assert again.ok and again.copied == [fp] and again.already_there == 0
        with real_open(target, "rb") as whole:
            assert whole.read() == data
        assert data_remote.push(root=root).already_there == 1
    finally:
        monkeypatch.undo()
        if memory.exists(location):
            memory.rm(location, recursive=True)


# ── A recipe's run: the referrer Latris has today ──────────────────────────────────────────────────────

STEPS = """
def fill(table, *, value=0.0):
    table["rain"] = table["rain"].fillna(value)
    return table


def totals(table):
    return table.groupby("station")["rain"].sum().to_frame("total")


def broken(table):
    raise KeyError("no column 'snow'")
"""


@pytest.fixture
def ran(empty_project_root: Path, tmp_path: Path) -> tuple[Path, list[str]]:
    """A project whose recipe has run (two steps stored, and a third that failed), committed, with a folder
    remote beside it; and the objects it refers to: its dataset's bytes and what its run records name."""
    from latris.operations import datasets, recipes

    root = empty_project_root
    csv = tmp_path / "rain.csv"
    csv.write_text("station,day,rain\na,1,2.0\na,2,\nb,1,5.5\n", encoding="utf-8")
    dataset, _ = datasets.add_dataset(csv, name="rain", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "rain.py").write_text(STEPS, encoding="utf-8")
    auto_commit(root, subject="Steps", paths=[steps / "rain.py"])
    recipes.create_recipe("wet", datasets={"rain": "rain"}, outputs=["totals"], root=root, steps=[
        {"name": "filled", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}},
        {"name": "totals", "run": "steps/rain.py:totals", "inputs": {"table": "filled"}},
    ])
    recipes.create_recipe("snow", datasets={"rain": "rain"}, outputs=["snow"], root=root, steps=[
        {"name": "snow", "run": "steps/rain.py:broken", "inputs": {"table": "rain"}},
    ])
    outcome, _ = recipes.run("wet", root=root)
    assert outcome.succeeded
    failed, _ = recipes.run("snow", root=root)
    assert not failed.succeeded and failed.runs[-1].stored_as is None
    data_remote.set_remote("../remote", root=root)
    assert dataset.table_stored_as is not None  # the Parquet copy of its table, made when it was registered
    return root, sorted([dataset.fingerprint, dataset.table_stored_as,
                         *(run.stored_as for run in outcome.runs if run.stored_as)])


def test_a_recipes_run_records_name_the_objects_the_project_needs(
    ran: tuple[Path, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(data_remote, "REFERRERS", list(data_remote.REFERRERS))  # Latris's own, without the tests'
    root, outputs = ran
    assert len(outputs) == 2 + 2  # the dataset's bytes and the copy of its table, and two outputs
    assert data_remote.needed_objects(root) == outputs  # the failed run stored nothing, and needs nothing
    assert data_remote.missing_objects(root) == []


def test_a_recipes_outputs_travel_to_a_fresh_clone_and_its_steps_are_reused_there(
    ran: tuple[Path, list[str]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from latris.operations import recipes

    monkeypatch.setattr(data_remote, "REFERRERS", list(data_remote.REFERRERS))
    root, outputs = ran
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")
    assert data_remote.missing_objects(clone) == outputs
    assert data_remote.pull(root=clone).ok
    assert data_remote.missing_objects(clone) == []
    again, _ = recipes.run("wet", root=clone)
    assert again.succeeded and sorted(again.reused) == ["filled", "totals"]  # nothing had to run again


def test_run_records_written_but_not_committed_need_nothing(ran: tuple[Path, list[str]],
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """Read from the commit, like every referrer: a run record nobody committed sends nothing anywhere."""
    monkeypatch.setattr(data_remote, "REFERRERS", list(data_remote.REFERRERS))
    root, outputs = ran
    runs = ProjectPaths(root).data_runs_jsonl
    text = runs.read_text(encoding="utf-8")
    first = json.loads(text.splitlines()[0])
    runs.write_text(text + json.dumps({**first, "stored_as": _sha(b"never committed")}) + "\n", encoding="utf-8")
    assert data_remote.needed_objects(root) == outputs


def test_a_datasets_bytes_and_its_earlier_versions_are_needed(ran: tuple[Path, list[str]], tmp_path: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """A dataset's registration names its bytes, and its history the earlier ones runs recorded before a new
    version read: a clone pulls them all, so a dataset reads there as it does here (#363). The copy of its
    table is the current version's alone (#438): a new version has its own, and the earlier one's is needed
    no longer."""
    from latris.operations import data_access, datasets

    monkeypatch.setattr(data_remote, "REFERRERS", list(data_remote.REFERRERS))
    root, needed = ran
    before = datasets.get_dataset("rain", root=root)
    first, first_copy = before.fingerprint, before.table_stored_as
    changed = tmp_path / "rain-2.csv"
    changed.write_text("station,day,rain\na,1,3.0\n", encoding="utf-8")
    second, _ = datasets.add_dataset(changed, name="rain", root=root)
    assert second.table_stored_as not in (None, first_copy)
    assert set(data_remote.needed_objects(root)) == {*needed, second.fingerprint, second.table_stored_as} - {first_copy}
    assert first in needed and first_copy in needed
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")
    with pytest.raises(data_access.MissingDataError, match="rain"):
        data_access.load("rain", clone)  # the clone has the registration and none of the bytes
    assert data_remote.pull(root=clone).ok
    assert data_access.load("rain", clone).fingerprint == second.fingerprint
    assert data_remote.missing_objects(clone) == []


# ── A step gets the objects it reads when it reads them, under a limit (#379) ──────────────────────────

CHAIN = """
def add(table, *, by=1.0):
    table["rain"] = table["rain"].fillna(0.0) + by
    return table
"""


@pytest.fixture
def chain(ran: tuple[Path, list[str]], monkeypatch: pytest.MonkeyPatch) -> Path:
    """The project that ran, with a recipe of four steps in a row, each reading the one before; nothing of
    it has run yet."""
    from latris.operations import recipes

    monkeypatch.setattr(data_remote, "REFERRERS", list(data_remote.REFERRERS))  # Latris's own
    monkeypatch.delenv("LATRIS_STORE_LIMIT", raising=False)
    root, _ = ran
    steps = ProjectPaths(root).data_steps_dir
    (steps / "chain.py").write_text(CHAIN, encoding="utf-8")
    auto_commit(root, subject="Chain steps", paths=[steps / "chain.py"])
    names = ["one", "two", "three", "four"]
    recipes.create_recipe("chain", datasets={"rain": "rain"}, outputs=names, root=root, steps=[
        {"name": name, "run": "steps/chain.py:add", "inputs": {"table": before}, "params": {"by": float(i)}}
        for i, (name, before) in enumerate(zip(names, ["rain", *names], strict=False), start=1)
    ])
    return root


def _rain(root: Path) -> str:
    """The store object the dataset's bytes are."""
    from latris.operations import datasets

    return datasets.get_dataset("rain", root=root).fingerprint


def test_a_step_reads_an_object_this_machine_does_not_have_and_gets_it(chain: Path, tmp_path: Path) -> None:
    from latris.operations import recipes

    first, _ = recipes.run("chain", output="two", root=chain)  # steps one and two, and no further
    assert first.succeeded and [run.step for run in first.runs] == ["one", "two"]
    one, two = (run.stored_as for run in first.runs)
    assert data_remote.push(root=chain).ok
    clone = _clone(chain, tmp_path / "clone")
    assert not store.has(clone, one) and not store.has(clone, two)

    there, _ = recipes.run("chain", root=clone)
    assert there.succeeded and there.reused == ["one", "two"]
    assert [run.step for run in there.runs] == ["one", "two", "three", "four"]
    # The dataset's bytes are a stored object too, fetched when the first step's inputs were read. A
    # reused step's output is in the store, unchanged, as reuse has always meant: each was fetched and
    # checked on arrival, and step three then read the second.
    assert there.fetched == [_rain(chain), one, two] and first.fetched == []
    store.verify(clone, _rain(chain))
    store.verify(clone, one)
    store.verify(clone, two)
    here, _ = recipes.run("chain", root=chain)  # the same steps where every object was at hand
    assert there.outputs == here.outputs


def test_the_command_says_what_a_run_fetched(chain: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from latris.operations import recipes

    first, _ = recipes.run("chain", output="two", root=chain)
    assert data_remote.push(root=chain).ok
    clone = _clone(chain, tmp_path / "clone")
    monkeypatch.chdir(clone)
    ran_ = CliRunner().invoke(cli, ["--json", "data", "run", "chain", "--output", "three"])
    assert ran_.exit_code == 0, ran_.output
    result = json.loads(ran_.output)["result"]
    assert result["fetched"] == [_rain(chain), *(run.stored_as for run in first.runs)]
    assert result["reused"] == ["one", "two"]
    said = " ".join(CliRunner().invoke(cli, ["data", "run", "chain"]).output.split())  # everything is here now
    assert "fetched" not in said
    clone2 = _clone(chain, tmp_path / "clone2")
    monkeypatch.chdir(clone2)
    said = " ".join(CliRunner().invoke(cli, ["data", "run", "chain"]).output.split())
    assert "fetched 3 objects from the remote" in said  # the dataset's bytes, and the two outputs reused


def test_a_reused_step_whose_output_is_on_neither_side_runs_again(chain: Path, tmp_path: Path) -> None:
    from latris.operations import recipes

    assert data_remote.push(root=chain).ok  # the dataset's bytes, before the chain has run at all
    first, _ = recipes.run("chain", output="two", root=chain)
    clone = _clone(chain, tmp_path / "clone")  # its outputs weren't pushed: the remote holds neither
    there, _ = recipes.run("chain", root=clone)
    assert there.succeeded and there.reused == [] and there.fetched == [_rain(chain)]
    assert there.outputs["two"] == first.outputs["two"]


# A dataset's bytes are a stored object as a step's output is (#363): a run fetches them too.


def test_a_run_fetches_the_bytes_of_a_dataset_this_machine_does_not_have(chain: Path, tmp_path: Path) -> None:
    from latris.operations import data_access, recipes

    here, _ = recipes.run("chain", output="one", fresh=True, root=chain)
    assert data_remote.push(root=chain).ok
    clone = _clone(chain, tmp_path / "clone")
    rain = _rain(chain)
    with pytest.raises(data_access.MissingDataError):
        data_access.load("rain", clone)  # the clone has the registration and none of the bytes
    there, _ = recipes.run("chain", output="one", fresh=True, root=clone)  # nothing is reused: the step runs here
    assert there.succeeded and there.fetched == [rain]  # once, though the run reads it twice
    store.verify(clone, rain)
    assert there.outputs == here.outputs
    assert data_access.load("rain", clone).fingerprint == rain


def test_a_dataset_whose_bytes_are_on_neither_side_stops_the_step_naming_it(chain: Path, tmp_path: Path) -> None:
    from latris.operations import recipes

    clone = _clone(chain, tmp_path / "clone")  # nothing was pushed
    there, _ = recipes.run("chain", root=clone)
    assert not there.succeeded and [run.step for run in there.runs] == ["one"] and there.fetched == []
    # As a read of it has always said: the dataset, its fingerprint, and where its bytes came from.
    error = there.runs[0].error or ""
    assert "MissingDataError" in error and "dataset 'rain'" in error and _rain(chain) in error
    assert "rain.csv" in error
    assert not store.has(clone, _rain(chain))


def test_a_datasets_bytes_changed_on_the_remote_are_refused_and_the_step_fails(chain: Path, tmp_path: Path) -> None:
    from latris.operations import recipes

    assert data_remote.push(root=chain).ok
    rain = _rain(chain)
    target = _remote_object(chain, rain)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    target.write_bytes(target.read_bytes()[:-2] + b"9\n")  # the same length, another number
    clone = _clone(chain, tmp_path / "clone")
    there, _ = recipes.run("chain", root=clone)
    assert not there.succeeded and there.fetched == []
    assert rain in (there.runs[0].error or "") and there.runs[0].stored_as is None
    assert not store.has(clone, rain)  # nothing of what arrived is kept, and no step ran on it


def test_a_try_fetches_the_dataset_and_its_draft_is_current_afterwards(chain: Path, tmp_path: Path) -> None:
    """A try runs the steps a draft reads, so it fetches as a run does; and what the draft was tried
    against is read once the data is here, so the draft isn't discarded as soon as it is made."""
    from latris.operations import recipe_drafts

    assert data_remote.push(root=chain).ok
    clone = _clone(chain, tmp_path / "clone")
    tried = recipe_drafts.try_step("chain", "five", run="steps/chain.py:add", inputs={"table": "rain"},
                                   params={"by": 5.0}, root=clone)
    assert tried.draft.run is not None and tried.draft.run.succeeded
    store.verify(clone, _rain(chain))
    assert [draft.id for draft in recipe_drafts.list_drafts("chain", root=clone)] == [tried.draft.id]


def test_an_output_changed_on_the_remote_is_not_reused_and_its_step_runs_again(
    chain: Path, tmp_path: Path
) -> None:
    from latris.operations import recipes

    first, _ = recipes.run("chain", output="two", root=chain)
    two = first.runs[-1].stored_as
    assert data_remote.push(root=chain).ok
    target = _remote_object(chain, two)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    target.write_bytes(target.read_bytes()[:-1] + b"!")  # the same length, other bytes
    clone = _clone(chain, tmp_path / "clone")
    there, _ = recipes.run("chain", root=clone)
    # What the remote holds isn't the output, so it is refused on arrival and the step isn't reused: it
    # runs again, here, and the run's results are the ones a sound remote would have given.
    assert there.succeeded and there.reused == ["one"]
    assert there.fetched == [_rain(chain), first.runs[0].stored_as]
    assert there.outputs["two"] == first.outputs["two"]
    store.verify(clone, two)


def test_a_part_of_a_final_output_on_the_remote_is_never_reported_as_reused(chain: Path, tmp_path: Path) -> None:
    from latris.operations import recipes

    first, _ = recipes.run("chain", root=chain)
    four = first.runs[-1].stored_as
    assert data_remote.push(root=chain).ok
    target = _remote_object(chain, four)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    target.write_bytes(target.read_bytes()[:50])  # part of the last output, which no step reads
    clone = _clone(chain, tmp_path / "clone")
    there, _ = recipes.run("chain", root=clone)
    assert there.succeeded and there.reused == ["one", "two", "three"]  # the fourth ran: its output is here
    assert there.outputs == first.outputs
    store.verify(clone, four)


def test_under_a_small_limit_a_run_keeps_the_store_under_it_and_gives_the_same_results(
    chain: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from latris.operations import recipes

    first, _ = recipes.run("chain", root=chain)
    assert first.succeeded and len({run.stored_as for run in first.runs}) == 4
    sizes = [store.size(chain, run.stored_as) for run in first.runs]
    assert data_remote.push(root=chain).ok
    clone = _clone(chain, tmp_path / "clone")
    limit = int(max(sizes) * 2.5)  # room for what a step reads and what it stores, not for all four
    assert limit < sum(sizes)
    monkeypatch.setenv("LATRIS_STORE_LIMIT", str(limit))

    seen: list[int] = []
    real = data_remote.make_room

    def watched(root: Path, **kw: object) -> list[str]:
        removed = real(root, **kw)
        seen.append(store.status(root).total_bytes)
        return removed

    monkeypatch.setattr(data_remote, "make_room", watched)
    there, _ = recipes.run("chain", fresh=True, root=clone)  # every step runs here
    assert there.succeeded and there.reused == []
    assert there.outputs == first.outputs
    assert [run.stored_as for run in there.runs] == [run.stored_as for run in first.runs]
    # After the dataset's bytes arrived, before each of the four steps, and when the run ends.
    assert len(seen) == 6 and max(seen) <= limit
    assert store.status(clone).total_bytes <= limit and store.status(clone).objects < 4

    seen.clear()
    reusing = _clone(chain, tmp_path / "reusing")  # and where every step is reused, each output fetched for it
    again, _ = recipes.run("chain", root=reusing)
    assert again.succeeded and again.reused == ["one", "two", "three", "four"]
    assert again.fetched == [_rain(chain), *(run.stored_as for run in first.runs)]
    assert again.outputs == first.outputs
    assert seen and max(seen) <= limit and store.status(reusing).total_bytes <= limit



def test_a_view_fetches_nothing_and_says_how_to_get_the_table(
    chain: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A view has a route, and no route makes the server reach a remote (#403): only a run fetches."""
    from latris.operations import recipes, step_view

    first, _ = recipes.run("chain", output="one", root=chain)
    assert data_remote.push(root=chain).ok
    clone = _clone(chain, tmp_path / "clone")
    monkeypatch.setattr(data_remote, "ensure", lambda *a, **kw: pytest.fail("a view fetched an object"))
    with pytest.raises(ValueError, match="data pull"):
        step_view.view_step("chain", "one", root=clone)
    with pytest.raises(LookupError, match="dataset 'rain'"):
        recipes._dataset_table(ProjectPaths(clone), "rain")  # what a view or a proposal reads a dataset through
    assert not store.has(clone, first.runs[0].stored_as)
    assert TestClient(create_app(project_root=clone)).get("/api/data/recipes/chain/steps/one/view").status_code == 422
    monkeypatch.undo()
    assert data_remote.pull(root=clone).ok
    assert step_view.view_step("chain", "one", root=clone)


def test_under_a_limit_a_table_nobody_pushed_is_never_removed(chain: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from latris.operations import recipes

    monkeypatch.setenv("LATRIS_STORE_LIMIT", "1")
    first, _ = recipes.run("chain", root=chain)  # the remote holds nothing of this
    assert first.succeeded
    assert all(store.has(chain, run.stored_as) for run in first.runs)
    assert store.status(chain).total_bytes > 1  # over the limit, and said so by status, rather than lost
    assert data_remote.missing_objects(chain) == []


def test_a_limit_that_cannot_be_read_stops_a_run_before_anything_runs(
    chain: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from latris.operations import recipes

    monkeypatch.setenv("LATRIS_STORE_LIMIT", "plenty")
    before = ProjectPaths(chain).data_runs_jsonl.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="LATRIS_STORE_LIMIT"):
        recipes.run("chain", root=chain)
    assert ProjectPaths(chain).data_runs_jsonl.read_text(encoding="utf-8") == before
