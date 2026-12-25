"""A shared project's data remote, reached with a credential from the collaboration service
(``operations/data_remote_shared.py``; #380).

The service is the fake control plane the sync tests use (``tests/sync/fake_control_plane.py``): its
data-credential route answers as the real one does, and nothing reaches a network. The place it "keeps"
a project's objects at is a folder that ends with the project's id, or fsspec's in-memory filesystem
where the test is about what the filesystem library is handed.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.operations import data_remote, data_remote_shared, sync
from latris.operations.commit import auto_commit
from latris.repo import store, store_remote
from latris.schema.common import now_utc
from tests.sync.fake_control_plane import SyncWorld

OBJECTS = [b"station,date,rain\nA,2020-01-01,3.2\n", b"x\n" * 20_000, b""]
NEEDS = "data/needs.txt"
ROUTE = "/data-credential"


def _needs(commit: data_remote.Committed) -> list[str]:
    return (commit.read_text(NEEDS) or "").split()


@pytest.fixture(autouse=True)
def _a_referrer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data_remote, "REFERRERS", [*data_remote.REFERRERS, _needs])


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SyncWorld:
    return SyncWorld.install(tmp_path, monkeypatch)


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str] | None]:
    """What each opening of a remote's place was handed as its credential (``None``: nothing)."""
    seen: list[dict[str, str] | None] = []
    real = store_remote.open_remote

    def spy(location: str, root: Path, options: Any = None) -> store_remote.Remote:
        seen.append(None if options is None else dict(options))
        return real(location, root, options)

    monkeypatch.setattr(store_remote, "open_remote", spy)
    return seen


def _asked(world: SyncWorld) -> int:
    """How many times the service was asked for a data credential."""
    return sum(1 for method, path in world.plane.requests if method == "POST" and path.endswith(ROUTE))


def _share(world: SyncWorld, root: Path, place: str | None = None) -> tuple[str, str]:
    """Alice signs in, shares the project at *root*, which refers to three objects it holds, and names
    the service's place for it as its data remote. Returns (project id, place)."""
    fingerprints = [store.put_bytes(root, data) for data in OBJECTS]
    (root / NEEDS).write_text("".join(f"{fp}\n" for fp in fingerprints), encoding="utf-8")
    auto_commit(root, subject="Refer to stored objects", paths=[root / NEEDS])
    world.sign_in("alice@example.org")
    pid = sync.share("Rain", root=root)["id"]
    place = (place or str(world.tmp_path / "service")) + f"/{pid}"
    world.plane.data_remotes[pid] = place
    data_remote.set_remote(place, root=root)
    sync.authed_push(root=root)
    return pid, place


@pytest.fixture
def shared(world: SyncWorld, empty_project_root: Path) -> tuple[Path, str, str]:
    """(root, project id, the service's place for it: a folder)."""
    return (empty_project_root, *_share(world, empty_project_root))


def _bobs_clone(world: SyncWorld, shared: tuple[Path, str, str]) -> Path:
    """Bob is added to the project, signs in and clones it: its files, none of its data."""
    root, pid, _ = shared
    sync.add_member("bob@example.org", "collaborator", root=root)
    world.sign_in("bob@example.org")
    return sync.clone_project(pid, world.tmp_path / "bob")


# ── A member reaches the project's data with nothing to configure ──────────────────────────────────────


def test_push_and_pull_fetch_a_credential_and_use_it(
    world: SyncWorld, shared: tuple[Path, str, str], opened: list[dict[str, str] | None]
) -> None:
    root, pid, place = shared
    sent = data_remote.push(root=root)
    assert sent.ok and len(sent.copied) == len(OBJECTS)
    assert _asked(world) == 1  # one credential served the whole push
    first = world.plane.credentials_issued[0]
    assert opened == [{"account_name": first["account"], "sas_token": first["sas_token"]}]
    assert (Path(place) / "objects").is_dir()

    clone = _bobs_clone(world, shared)
    assert data_remote.missing_objects(clone) == sorted(sent.copied)
    got = data_remote.pull(root=clone)
    assert got.ok and sorted(got.copied) == sorted(sent.copied)
    assert _asked(world) == 2  # Bob's own, asked as Bob
    second = world.plane.credentials_issued[1]
    assert opened[-1] == {"account_name": second["account"], "sas_token": second["sas_token"]}
    assert {b"".join(store.chunks(clone, fp)) for fp in got.copied} == set(OBJECTS)


def test_the_commands_do_it_too(world: SyncWorld, shared: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    root, _, _ = shared
    monkeypatch.chdir(root)
    pushed = CliRunner().invoke(cli, ["data", "push"])
    assert pushed.exit_code == 0, pushed.output
    clone = _bobs_clone(world, shared)
    monkeypatch.chdir(clone)
    pulled = CliRunner().invoke(cli, ["data", "pull"])
    assert pulled.exit_code == 0, pulled.output
    assert data_remote.missing_objects(clone) == []
    assert _asked(world) == 2


def test_a_credential_about_to_lapse_is_asked_for_again(
    world: SyncWorld, shared: tuple[Path, str, str], opened: list[dict[str, str] | None]
) -> None:
    """The first credential lasts a minute, which is inside the time a new one is asked for; the next
    lasts an hour. So the service is asked twice, and the rest of the push runs on the second."""
    root, _, _ = shared
    world.plane.credential_life = timedelta(minutes=1)
    remote = data_remote_shared.open_for(root, shared[2])
    fingerprints = data_remote.needed_objects(root)
    assert not remote.has(fingerprints[0])
    assert _asked(world) == 1
    world.plane.credential_life = timedelta(hours=1)
    sent = data_remote.push(root=root)  # asks (its own first), and never again: that one lasts
    assert sent.ok and _asked(world) == 2
    assert not remote.has("sha256:" + "0" * 64)  # the held one has under five minutes left: a new one
    assert _asked(world) == 3
    remote.write(fingerprints[0], store.chunks(root, fingerprints[0]))  # and that one lasts
    assert _asked(world) == 3
    tokens = [seen["sas_token"] for seen in opened if seen]
    assert tokens == [issued["sas_token"] for issued in world.plane.credentials_issued]
    assert len(set(tokens)) == 3


def test_a_credential_is_renewed_when_the_clock_reaches_its_end(
    world: SyncWorld, shared: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, place = shared
    remote = data_remote_shared.open_for(root, place)
    fp = data_remote.needed_objects(root)[0]
    remote.has(fp)
    remote.has(fp)
    assert _asked(world) == 1
    start = now_utc()
    monkeypatch.setattr(store_remote, "now_utc", lambda: start + timedelta(minutes=54))
    remote.has(fp)
    assert _asked(world) == 1  # an hour's credential, six minutes left: still used
    monkeypatch.setattr(store_remote, "now_utc", lambda: start + timedelta(minutes=56))
    remote.has(fp)
    assert _asked(world) == 2


def test_an_object_read_on_demand_is_fetched_with_the_members_credential(
    world: SyncWorld, shared: tuple[Path, str, str], opened: list[dict[str, str] | None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What a run does for each object a step reads (``data_remote.ensure``) opens a shared project's
    remote as push and pull do, and so does keeping the store under its limit (#379)."""
    root, _, _ = shared
    assert data_remote.push(root=root).ok
    clone = _bobs_clone(world, shared)
    wanted = sorted(data_remote.needed_objects(clone), key=lambda fp: store.size(root, fp))[-1]
    before = _asked(world)
    assert data_remote.ensure(clone, [wanted]) == [wanted]
    assert _asked(world) == before + 1  # Bob's own
    issued = world.plane.credentials_issued[-1]
    assert opened[-1] == {"account_name": issued["account"], "sas_token": issued["sas_token"]}
    store.verify(clone, wanted)
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "1")
    assert data_remote.make_room(clone) == [wanted]  # the remote holds it, read and hashed with a credential
    assert opened[-1] is not None and not store.has(clone, wanted)


def test_reading_on_demand_while_not_signed_in_says_to_sign_in_and_removes_nothing(
    world: SyncWorld, shared: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, place = shared
    assert data_remote.push(root=root).ok
    clone = _bobs_clone(world, shared)
    wanted = data_remote.needed_objects(clone)[0]
    sync.logout()
    with pytest.raises(store_remote.RemoteError, match="latris sync login"):
        data_remote.ensure(clone, [wanted])
    assert not store.has(clone, wanted)
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "1")
    held = store.status(root).objects
    assert data_remote.make_room(root) == []  # nobody to ask whether the remote holds them: they stay
    assert store.status(root).objects == held


# ── Not signed in, or not a member: the command says which ─────────────────────────────────────────────


def test_not_signed_in_says_to_sign_in(world: SyncWorld, shared: tuple[Path, str, str],
                                       monkeypatch: pytest.MonkeyPatch) -> None:
    root, _, place = shared
    sync.logout()
    before = _asked(world)
    with pytest.raises(sync.SyncError, match="latris sync login"):
        data_remote.push(root=root)
    assert _asked(world) == before  # nobody to ask as
    assert data_remote.pull(root=root).ok  # everything is here already: the remote is never opened
    assert not Path(place).exists()
    monkeypatch.chdir(root)
    said = CliRunner().invoke(cli, ["data", "push"])
    assert said.exit_code == 1
    assert "latris sync login" in " ".join(said.output.split())


def test_a_lapsed_sign_in_says_to_sign_in(world: SyncWorld, shared: tuple[Path, str, str]) -> None:
    world.plane.expire_sessions()
    with pytest.raises(sync.SyncError, match="latris sync login"):
        data_remote.push(root=shared[0])


def test_someone_who_is_not_a_member_is_told_to_ask_the_owner(
    world: SyncWorld, shared: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, pid, _ = shared
    data_remote.push(root=root)
    clone = _bobs_clone(world, shared)
    bob = world.plane.account("bob@example.org")
    world.plane.projects[pid]["members"] = [m for m in world.plane.projects[pid]["members"]
                                            if m["account_id"] != bob["id"]]
    with pytest.raises(sync.SyncError, match="isn't a member.*owner"):
        data_remote.pull(root=clone)
    assert data_remote.missing_objects(clone) == data_remote.needed_objects(clone)
    monkeypatch.chdir(clone)
    said = CliRunner().invoke(cli, ["data", "pull"])
    assert said.exit_code == 1
    words = " ".join(said.output.split())
    assert "isn't a member" in words and "owner" in words and "latris sync login" not in words


def test_a_service_with_no_storage_and_one_that_cannot_be_reached_say_so(
    world: SyncWorld, shared: tuple[Path, str, str]
) -> None:
    root, pid, _ = shared
    del world.plane.data_remotes[pid]
    with pytest.raises(sync.SyncError, match="gave no credential.*data storage isn't set up"):
        data_remote.push(root=root)
    world.plane.offline = True
    with pytest.raises(sync.SyncError, match="could not reach the sync server"):
        data_remote.push(root=root)


# ── Which remotes are the service's, and what a credential is used for ─────────────────────────────────


def test_a_remote_the_service_does_not_run_keeps_using_the_environment(
    world: SyncWorld, shared: tuple[Path, str, str], opened: list[dict[str, str] | None]
) -> None:
    """A shared project that names a remote of its own: the service is never asked, signed in or not."""
    root, pid, _ = shared
    data_remote.set_remote("../own-remote", root=root)
    assert data_remote_shared.shared_project_id(root, "../own-remote") is None
    assert data_remote.push(root=root).ok
    sync.logout()
    assert data_remote.pull(root=root).ok
    assert _asked(world) == 0 and opened == [None, None]


def test_a_project_that_is_not_shared_never_asks(world: SyncWorld, empty_project_root: Path) -> None:
    world.sign_in("alice@example.org")
    data_remote.set_remote("../proj_1", root=empty_project_root)
    assert data_remote_shared.shared_project_id(empty_project_root, "../proj_1") is None
    assert data_remote.push(root=empty_project_root).ok
    assert _asked(world) == 0


@pytest.mark.parametrize("place", ["/srv/data/{pid}", "/srv/data/{pid}/", "gs://bucket/{pid}",
                                   "C:\\data\\{pid}", "s3://bucket/a/b/{pid}"])
def test_the_services_place_ends_with_the_projects_id(world: SyncWorld, shared: tuple[Path, str, str],
                                                      place: str) -> None:
    root, pid, _ = shared
    assert data_remote_shared.shared_project_id(root, place.format(pid=pid)) == pid


@pytest.mark.parametrize("place", ["/srv/data/{pid}-old", "/srv/{pid}/data", "s3://{pid}/data", "x{pid}"])
def test_a_place_that_only_mentions_the_id_is_not_the_services(world: SyncWorld, shared: tuple[Path, str, str],
                                                               place: str) -> None:
    root, pid, _ = shared
    assert data_remote_shared.shared_project_id(root, place.format(pid=pid)) is None


def test_a_credential_for_another_place_is_never_used(
    world: SyncWorld, shared: tuple[Path, str, str], opened: list[dict[str, str] | None]
) -> None:
    """The project names a place of its own that happens to end with its id. The service answers for
    its own place, so its credential is not handed to the project's."""
    root, pid, place = shared
    elsewhere = str(world.tmp_path / "someone-elses" / pid)
    data_remote.set_remote(elsewhere, root=root)
    with pytest.raises(sync.SyncError) as refused:
        data_remote.push(root=root)
    assert "another place" in str(refused.value) and f"latris data remote set {place}" in str(refused.value)
    assert opened == [] and not Path(elsewhere).exists()
    assert world.plane.credentials_issued[-1]["sas_token"] not in str(refused.value)


@pytest.mark.parametrize("change", [{"expires_at": None}, {"expires_at": "soon"}, {"expires_at": "2026-01-01T00:00:00"},
                                    {"sas_token": ""}, {"account": None}])
def test_an_answer_that_is_not_a_credential_is_refused_without_repeating_it(
    world: SyncWorld, shared: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    root, _, place = shared
    answer = {"remote": place, "account": "fakeaccount", "sas_token": "sig-not-to-be-shown",
              "expires_at": "2099-01-01T00:00:00+00:00"} | change
    monkeypatch.setattr(sync, "data_credential", lambda pid: answer)
    with pytest.raises(sync.SyncError, match="isn't a credential this version of Latris can use") as refused:
        data_remote.push(root=root)
    assert "sig-not-to-be-shown" not in str(refused.value)


# ── Nothing long-lived, and nothing on disk ────────────────────────────────────────────────────────────


def test_nothing_of_a_credential_is_written_anywhere(world: SyncWorld, shared: tuple[Path, str, str]) -> None:
    root, _, _ = shared
    keys_before = dict(world.keyring.store)
    assert data_remote.push(root=root).ok
    clone = _bobs_clone(world, shared)
    keys_as_bob = dict(world.keyring.store)
    assert data_remote.pull(root=clone).ok
    assert world.keyring.store == keys_as_bob and set(keys_as_bob) == set(keys_before)
    tokens = [issued["sas_token"].encode() for issued in world.plane.credentials_issued]
    assert len(tokens) == 2
    for path in world.tmp_path.rglob("*"):
        if path.is_file():
            held = path.read_bytes()
            assert not any(token in held for token in tokens), path
    assert not any(token.decode() in value for value in world.keyring.store.values() for token in tokens)


def test_an_access_does_not_show_its_credential() -> None:
    access = store_remote.Access(options={"sas_token": "sig-secret"}, expires_at=now_utc())
    assert "sig-secret" not in repr(access)


# ── A URL remote: the filesystem library is handed the credential ──────────────────────────────────────


def test_a_url_remote_is_opened_with_the_credential_and_round_trips(
    world: SyncWorld, empty_project_root: Path
) -> None:
    fsspec = pytest.importorskip("fsspec")
    root = empty_project_root
    pid, place = _share(world, root, place=f"memory://service-{abs(hash(str(root)))}")
    try:
        remote = data_remote_shared.open_for(root, place)
        fingerprints = data_remote.needed_objects(root)
        assert not remote.has(fingerprints[0])
        issued = world.plane.credentials_issued[-1]
        inner = remote._current()  # type: ignore[attr-defined]
        assert inner._fs.storage_options == {"account_name": issued["account"], "sas_token": issued["sas_token"]}
        # Not one of the filesystems the library keeps and hands out again.
        assert inner._fs is not fsspec.filesystem("memory")
        assert data_remote.push(root=root).ok
        sync.add_member("bob@example.org", "collaborator", root=root)
        world.sign_in("bob@example.org")
        clone = sync.clone_project(pid, world.tmp_path / "bob")
        got = data_remote.pull(root=clone)
        assert got.ok and len(got.copied) == len(OBJECTS)
    finally:
        memory = fsspec.filesystem("memory")
        if memory.exists(place.rsplit("/", 1)[0]):
            memory.rm(place.rsplit("/", 1)[0], recursive=True)
