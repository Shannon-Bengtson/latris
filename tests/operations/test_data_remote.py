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
    return root, sorted([dataset.fingerprint, *(run.stored_as for run in outcome.runs if run.stored_as)])


def test_a_recipes_run_records_name_the_objects_the_project_needs(
    ran: tuple[Path, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(data_remote, "REFERRERS", list(data_remote.REFERRERS))  # Latris's own, without the tests'
    root, outputs = ran
    assert len(outputs) == 1 + 2  # the dataset's bytes, and two outputs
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
    version read: a clone pulls them all, so a dataset reads there as it does here (#363)."""
    from latris.operations import data_access, datasets

    monkeypatch.setattr(data_remote, "REFERRERS", list(data_remote.REFERRERS))
    root, needed = ran
    first = datasets.get_dataset("rain", root=root).fingerprint
    changed = tmp_path / "rain-2.csv"
    changed.write_text("station,day,rain\na,1,3.0\n", encoding="utf-8")
    second, _ = datasets.add_dataset(changed, name="rain", root=root)
    assert set(data_remote.needed_objects(root)) == {*needed, second.fingerprint} and first in needed
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")
    with pytest.raises(data_access.MissingDataError, match="rain"):
        data_access.load("rain", clone)  # the clone has the registration and none of the bytes
    assert data_remote.pull(root=clone).ok
    assert data_access.load("rain", clone).fingerprint == second.fingerprint
    assert data_remote.missing_objects(clone) == []
