"""A credential handed over for a remote's place, and one that lapses (``repo/store_remote.py``; #380)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from latris.repo import store_remote


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()



def test_a_folder_needs_no_credential_and_ignores_one(tmp_path: Path) -> None:
    remote = store_remote.open_remote("remote", tmp_path, {"sas_token": "sig-secret"})
    remote.write(_sha(b"abc"), iter([b"abc"]))
    assert b"".join(remote.read(_sha(b"abc"))) == b"abc"
    assert not any(b"sig-secret" in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())


def test_a_url_is_opened_with_the_credential_and_not_kept_by_the_library(tmp_path: Path) -> None:
    fsspec = pytest.importorskip("fsspec")
    options = {"account_name": "acct", "sas_token": "sig-secret"}
    remote = store_remote.open_remote("memory://remote-with-options", tmp_path, options)
    assert remote._fs.storage_options == options  # type: ignore[attr-defined]
    assert remote._fs is not fsspec.filesystem("memory", **options)  # type: ignore[attr-defined]
    again = store_remote.open_remote("memory://remote-with-options", tmp_path, options)
    assert again._fs is not remote._fs  # type: ignore[attr-defined]


@pytest.mark.parametrize("call", ["has", "read", "write"])
def test_what_the_library_says_about_a_failure_never_repeats_the_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str
) -> None:
    """A storage library's error often quotes the request it made, signature and all."""
    pytest.importorskip("fsspec")
    options = {"account_name": "acct", "sas_token": "sig-secret-123"}
    remote = store_remote.open_remote(f"memory://remote-says-too-much-{call}", tmp_path, options)

    def fails(*args: object, **kwargs: object) -> None:
        raise PermissionError("403 for https://acct.example/objects?sig-secret-123 (signature sig-secret-123)")

    fs = remote._fs  # type: ignore[attr-defined]
    for name in ("isfile", "makedirs", "open"):
        monkeypatch.setattr(fs, name, fails)
    with pytest.raises(store_remote.RemoteError) as said:
        if call == "has":
            remote.has(_sha(b"abc"))
        elif call == "read":
            list(remote.read(_sha(b"abc")))
        else:
            remote.write(_sha(b"abc"), iter([b"abc"]))
    assert "sig-secret-123" not in str(said.value) and "(credential)" in str(said.value)
    # Nor is the library's own error chained, where a traceback would print it.
    assert said.value.__cause__ is None and said.value.__suppress_context__


def test_without_a_credential_the_librarys_error_is_chained_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-plain-failure", tmp_path)

    def fails(*args: object, **kwargs: object) -> None:
        raise PermissionError("refused")

    monkeypatch.setattr(remote._fs, "isfile", fails)  # type: ignore[attr-defined]
    with pytest.raises(store_remote.RemoteError, match="refused") as said:
        remote.has(_sha(b"abc"))
    assert isinstance(said.value.__cause__, PermissionError)


def test_a_renewed_remote_asks_first_when_used_and_again_near_the_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    start = datetime(2026, 1, 1, tzinfo=UTC)
    clock = {"now": start}
    monkeypatch.setattr(store_remote, "now_utc", lambda: clock["now"])
    given: list[store_remote.Access] = []

    def access() -> store_remote.Access:
        given.append(store_remote.Access(options={"sas_token": f"sig-{len(given) + 1}"},
                                         expires_at=clock["now"] + timedelta(hours=1)))
        return given[-1]

    remote = store_remote.RenewedRemote("remote", tmp_path, access)
    assert given == []  # naming a remote asks nobody
    remote.write(_sha(b"abc"), iter([b"abc"]))
    assert remote.has(_sha(b"abc")) and b"".join(remote.read(_sha(b"abc"))) == b"abc"
    assert len(given) == 1
    clock["now"] = start + timedelta(hours=1) - store_remote.RENEW_BEFORE - timedelta(seconds=1)
    assert remote.has(_sha(b"abc")) and len(given) == 1
    clock["now"] = start + timedelta(hours=1) - store_remote.RENEW_BEFORE
    assert remote.has(_sha(b"abc")) and len(given) == 2
    clock["now"] += timedelta(hours=3)  # long past the end of the second
    assert remote.has(_sha(b"abc")) and len(given) == 3


def test_a_renewed_remote_passes_on_why_no_credential_could_be_had(tmp_path: Path) -> None:
    def access() -> store_remote.Access:
        raise RuntimeError("sign in first")

    remote = store_remote.RenewedRemote("remote", tmp_path, access)
    with pytest.raises(RuntimeError, match="sign in first"):
        remote.has(_sha(b"abc"))


def test_a_short_value_that_is_no_secret_does_not_garble_the_message(tmp_path: Path) -> None:
    """An account's name of a letter or two is in every word; only values long enough to be a key or a
    signature are taken out."""
    pytest.importorskip("fsspec")
    with pytest.raises(store_remote.RemoteError) as said:
        store_remote.open_remote("nosuchscheme://place/x", tmp_path, {"account_name": "a", "sas_token": "sig-secret-123"})
    assert "(credential)" not in str(said.value) and "nosuchscheme" in str(said.value)
